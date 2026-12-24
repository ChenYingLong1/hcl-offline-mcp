"""Opt-in native Windows startup/observation for explicitly selected and pinned HCL launchers.

Tool arguments never select executable, command line, window, user or privileges.
The default path never elevates; an optional, explicitly requested shell verb
can show Windows' normal consent prompt for the standard launcher only. NoAdmin never elevates.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import re
import subprocess
import time
import threading

from bounded import Refused, fixed_directory, local_root, plain, require
from launcher_manifest import ordinary_manifest, read_process_manifest

EXE = "H3C Cloud Lab.exe"
OTHER_HCL = "H3C Cloud Lab NoAdmin.exe"
HCL_AUX = "SimwareClient.exe"  # Never launched directly.
HCL_WORKER = "SimwareWrapper.exe"  # Guards against duplicate launch; never a GUI identity.
GUI_SHA256 = "9184330d3eec10d7039396e17c18f622c6543560c1ee63508b33d90c3d0328da"
GUI_BYTES = 51229696
# Exact bytes of the reviewed standard local launcher, not a vendor signature
# or a claim about every installer release. A different build fails closed.
KNOWN_SHA256 = "2cbe6ee66d75a761f94273699256829c07a0249b4d4470f7385370103a295b85"
NOADMIN_SHA256 = "5cf666587b725471defbbb3f821e30a8b4a85519f942af95ac14d203bf9e5032"
NOADMIN_BYTES = 7626240
LABEL = "仅观察已核验的 HCL 应用进程或窗口，不证明工程已打开、设备已启动或实验已完成。"


def add_launch_arguments(parser: argparse.ArgumentParser):
    parser.add_argument("--enable-hcl-launch", action="store_true", help="明确允许本机启动已选择的固定 HCL 程序；默认关闭。")
    parser.add_argument("--allow-hcl-uac-prompt",action="store_true",help="仅在调用也显式请求且标准启动返回740时，允许系统提示人工批准固定的 HCL 程序。")
    parser.add_argument("--enable-device-windows", action="store_true", help="明确允许已绑定隔离工程的 Windows UIA 设备窗口操作；默认关闭。")
    parser.add_argument("--hcl-install", type=Path, help="管理员自己指定的受信任本地 HCL 安装目录。")
    parser.add_argument("--hcl-noadmin-exe", type=Path, help="单独选择普通权限 NoAdmin，必须显式提供已核验的完整本地路径，与 --hcl-install 互斥。")
    parser.add_argument("--allow-r1-session-workspace",metavar="ABSOLUTE_ROOT",help="本机操作者仅授权本次新建 HCL 的固定隔离单R1，限10分钟；须严格等于 --workspace，重开/变更/撤回失效。不能通过 MCP 设置。")
    parser.add_argument("--enable-r1-local-approval",action="store_true",help="仅本机普通权限窗口确认一次固定 R1 操作，不接受聊天或 MCP 提交批准。")
    parser.add_argument("--hcl-r1-native-pair-sha256",help="明确只授权已独立核验的单 R1 原生保存精确文件指纹，不能自动续认。")
    parser.add_argument("--hcl-noadmin-gui-sha256",help="仅在 NoAdmin 模式下显式允许认领本次正常启动产生的固定 SimwareClient 主窗口。")
    parser.add_argument("--hcl-sha256", help="与明确选择的 HCL 启动程序版本和模式相符的 SHA-256。")


def configured(args):
    enable_windows = getattr(args, "enable_device_windows", False)
    require(not enable_windows or args.enable_hcl_launch, "--enable-device-windows 还需配置受信任 HCL 启动参数。")
    allow_prompt = getattr(args,"allow_hcl_uac_prompt",False)
    require(not allow_prompt or args.enable_hcl_launch,"--allow-hcl-uac-prompt 需要受信任 HCL 启动参数。")
    noadmin=getattr(args,"hcl_noadmin_exe",None)
    gui_pin=getattr(args,"hcl_noadmin_gui_sha256",None)
    require(gui_pin is None or (noadmin is not None and isinstance(gui_pin,str) and gui_pin.lower()==GUI_SHA256),
            "随附 GUI 的固定指纹仅可与显式 NoAdmin 完整路径同时使用。")
    native_pin=getattr(args,"hcl_r1_native_pair_sha256",None)
    one=getattr(args,"enable_r1_local_approval",False)
    scope=getattr(args,"allow_r1_session_workspace",None)
    if scope is not None:
        raw=str(scope)
        import ntpath
        from r1_local_consent import _norm
        require(not one and native_pin is None and noadmin is not None and gui_pin is not None and enable_windows
                and args.enable_hcl_launch and not allow_prompt and _norm(raw) and len(raw)<=120 and
                _norm(raw)==_norm(str(getattr(args,"workspace",""))) and len(ntpath.splitdrive(raw)[1].strip("\\/"))>0,
                "固定单 R1 会话必须由本机显式提供与 --workspace 相同的短绝对专用 Windows 路径、普通权限和 GUI 指纹；不可叠加静态或短码授权。")
        scope=local_root(Path(scope))
    require(not one or (native_pin is None and noadmin is not None and gui_pin is not None and enable_windows
                        and args.enable_hcl_launch and not allow_prompt),
            "一次性本地确认须启用普通权限 NoAdmin、固定 GUI 及窗口操作，不能与静态 R1 指纹/UAC 混用。")
    require(native_pin is None or (isinstance(native_pin,str) and re.fullmatch(r"[0-9a-f]{64}",native_pin)
            and noadmin is not None and gui_pin is not None and enable_windows),
            "单 R1 原生绑定需要完整普通权限 NoAdmin、GUI 双指纹、设备窗口开关及小写新指纹。")
    requested=(args.enable_hcl_launch or args.hcl_install is not None or
               noadmin is not None or args.hcl_sha256 is not None)
    if not requested:
        return LocalHcl()
    require(args.enable_hcl_launch and args.hcl_sha256 is not None and
            ((args.hcl_install is None)!=(noadmin is None)),
            "须提供 --enable-hcl-launch、固定 SHA-256 以及唯一的安装目录或 NoAdmin EXE 路径。")
    if noadmin is None:
        profile,install="standard",local_root(args.hcl_install)
    else:
        noadmin=local_root(noadmin)
        require(noadmin.name==OTHER_HCL,"NoAdmin 仅接受已核验的原始文件名和本地绝对路径。")
        require(not allow_prompt,"NoAdmin 不允许请求 UAC；不要设置 --allow-hcl-uac-prompt。")
        profile,install="noadmin",local_root(noadmin.parent)
    validate_pin(args.hcl_sha256,profile)
    local=LocalHcl(install,args.hcl_sha256.lower(),profile=profile)
    local.gui_pin=gui_pin.lower() if gui_pin else None
    local.native_r1_pair_sha256=native_pin
    local.r1_local_approval_enabled=one
    local.r1_session_root=scope
    local.enable_device_windows=enable_windows
    local.allow_uac_prompt=allow_prompt
    return local


def validate_pin(pin, profile="standard"):
    expected={"standard":KNOWN_SHA256, "noadmin":NOADMIN_SHA256}.get(profile)
    require(expected and isinstance(pin,str) and re.fullmatch(r"[0-9a-fA-F]{64}",pin)
            and pin.lower()==expected, "启动程序模式或固定 SHA-256 不匹配。")


def validate_profile_metadata(profile, size, manifest, external):
    if profile=="noadmin":
        require(size==NOADMIN_BYTES and not external and ordinary_manifest(manifest),
                "NoAdmin 大小、唯一内嵌 asInvoker/uiAccess=false 清单或外部清单检查不符。")


def lifetime_contains(parent_start,parent_exit,child_start):
    return bool(parent_start > 0 and child_start >= parent_start and
                (not parent_exit or child_start <= parent_exit))


class Windows:
    """Native observations only. No UI automation provider."""
    def __init__(self):
        import ctypes as c
        from ctypes import wintypes as w
        self.c, self.w = c, w
        self.k = c.WinDLL("kernel32", use_last_error=True)
        self.user = c.WinDLL("user32", use_last_error=True)
        self.shell = c.WinDLL("shell32", use_last_error=True)
        self.invalid = c.c_void_p(-1).value

    def api(self, dll, name, returns, *args):
        method = getattr(dll, name)
        method.restype, method.argtypes = returns, list(args)
        return method

    @contextmanager
    def trusted_exe(self, directory, pin, *, profile="standard"):
        """Only one of the two startup programs can be selected."""
        validate_pin(pin,profile)
        with self._pinned_image(directory, profile) as exe:
            yield exe

    @contextmanager
    def trusted_gui(self,directory,pin):
        require(isinstance(pin,str) and pin==GUI_SHA256, "随附 GUI 指纹未确认。")
        with self._pinned_image(directory, "gui") as image:
            yield image

    @contextmanager
    def _pinned_image(self,directory,profile):
        # Three immutable local identities; the companion has no launch codepath.
        filename,pin={"standard":(EXE,KNOWN_SHA256),"noadmin":(OTHER_HCL,NOADMIN_SHA256),
                      "gui":(HCL_AUX,GUI_SHA256)}[profile]
        c, w = self.c, self.w
        import msvcrt
        with fixed_directory(directory) as home:
            executable = home.path / filename
            prior = executable.lstat()
            plain(prior)
            require(0 < prior.st_size <= 128 * 1024 * 1024, "启动程序大小不受支持。")
            create = self.api(self.k, "CreateFileW", w.HANDLE, w.LPCWSTR, w.DWORD, w.DWORD,
                              w.LPVOID, w.DWORD, w.DWORD, w.HANDLE)
            close = self.api(self.k, "CloseHandle", w.BOOL, w.HANDLE)
            handle = create(str(executable), 0x80000000, 1, None, 3, 0x00200000, None)
            if handle == self.invalid:
                raise c.WinError(c.get_last_error())
            fd = None
            try:
                attrs = (w.DWORD * 2)()
                info = self.api(self.k, "GetFileInformationByHandleEx", w.BOOL,
                                w.HANDLE, c.c_int, w.LPVOID, w.DWORD)
                require(info(handle, 9, attrs, c.sizeof(attrs)) and not (attrs[0] & (0x10 | 0x400)),
                        "不接受目录、重解析点或链接作为启动程序。")
                fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
                with os.fdopen(fd, "rb") as stream:
                    locked = os.fstat(stream.fileno())
                    plain(locked)
                    require(os.path.samestat(prior, locked) and prior.st_size == locked.st_size,
                            "启动程序在核对时发生变化。")
                    digest = hashlib.file_digest(stream, "sha256").hexdigest()
                    require(digest == pin.lower(), "HCL 启动程序 SHA-256 与核对值不一致。")
                    if profile in {"noadmin","gui"}:
                        # Re-check the already pinned image, independent of its name or caller's string.
                        try:
                            executable.with_name(executable.name+".manifest").lstat()
                            external=True
                        except FileNotFoundError:
                            external=False
                        manifest=read_process_manifest(self,executable)
                        if profile=="gui":
                            require(locked.st_size==GUI_BYTES and not external and ordinary_manifest(manifest),
                                    "随附 GUI 的固定大小或只读进程清单不符。")
                        else:
                            validate_profile_metadata(profile,locked.st_size,manifest,external)
                    yield executable
            finally:
                if fd is None:
                    close(handle)

    def interactive_unprivileged(self):
        c, w = self.c, self.w
        inside = self.api(self.k, "ProcessIdToSessionId", w.BOOL, w.DWORD, c.POINTER(w.DWORD))
        admin = self.api(self.shell, "IsUserAnAdmin", w.BOOL)
        class Flags(c.Structure):
            _fields_ = [("fInherit", w.BOOL), ("fReserved", w.BOOL), ("dwFlags", w.DWORD)]

        station = self.api(self.user, "GetProcessWindowStation", w.HANDLE)()
        get_info = self.api(self.user, "GetUserObjectInformationW", w.BOOL,
                            w.HANDLE, c.c_int, w.LPVOID, w.DWORD, c.POINTER(w.DWORD))
        current, size, flags = w.DWORD(), w.DWORD(), Flags()
        # UOI_FLAGS=1 and WSF_VISIBLE=1. No service/session-zero or admin launch.
        return bool(inside(os.getpid(), c.byref(current)) and current.value != 0 and not admin()
                    and station and get_info(station, 1, c.byref(flags), c.sizeof(flags), c.byref(size))
                    and flags.dwFlags & 1)

    def ordinary_process(self, process, pid):
        """Refuse elevated/UIAccess, session 0, foreign session or unreadable token."""
        c,w=self.c,self.w
        sessions=self.api(self.k,"ProcessIdToSessionId",w.BOOL,w.DWORD,c.POINTER(w.DWORD))
        own,other=w.DWORD(),w.DWORD()
        if (not sessions(os.getpid(),c.byref(own)) or not own.value or
                not sessions(pid,c.byref(other)) or own.value!=other.value):
            return False
        adv=c.WinDLL("advapi32",use_last_error=True)
        open_token=self.api(adv,"OpenProcessToken",w.BOOL,w.HANDLE,w.DWORD,c.POINTER(w.HANDLE))
        read=self.api(adv,"GetTokenInformation",w.BOOL,w.HANDLE,c.c_int,w.LPVOID,w.DWORD,c.POINTER(w.DWORD))
        token,own_token=w.HANDLE(),w.HANDLE()
        if not open_token(process,8,c.byref(token)): return False # TOKEN_QUERY
        try:
            caller=self.api(self.k,"GetCurrentProcess",w.HANDLE)()
            if not open_token(caller,8,c.byref(own_token)): return False
            def user_sid(tok):
                n=w.DWORD()
                read(tok,1,None,0,c.byref(n))  # TokenUser; symbolic comparison only, no SID logging
                if not c.sizeof(w.LPVOID)<=n.value<=65536:return None
                data=c.create_string_buffer(n.value)
                if not read(tok,1,c.byref(data),n.value,c.byref(n)): return None
                return data
            own_data,target_data=user_sid(own_token),user_sid(token)
            if own_data is None or target_data is None: return False
            a=c.cast(own_data,c.POINTER(w.LPVOID))[0]; b=c.cast(target_data,c.POINTER(w.LPVOID))[0]
            if not a or not b or not self.api(adv,"EqualSid",w.BOOL,w.LPVOID,w.LPVOID)(a,b): return False
            for field in (20,26):  # TokenElevation and TokenUIAccess: DWORDs
                value,count=w.DWORD(),w.DWORD()
                if (not read(token,field,c.byref(value),c.sizeof(value),c.byref(count)) or
                        count.value!=c.sizeof(value) or value.value!=0):
                    return False
            return True
        finally:
            closer=self.api(self.k,"CloseHandle",w.BOOL,w.HANDLE)
            if own_token:closer(own_token)
            closer(token)

    def ordinary_caller(self):
        handle=self.api(self.k,"GetCurrentProcess",self.w.HANDLE)()
        return self.interactive_unprivileged() and self.ordinary_process(handle,os.getpid())

    def image_path(self, handle):
        c,w=self.c,self.w
        buf=c.create_unicode_buffer(32768); n=w.DWORD(len(buf))
        query=self.api(self.k,"QueryFullProcessImageNameW",w.BOOL,w.HANDLE,w.DWORD,w.LPWSTR,c.POINTER(w.DWORD))
        return buf.value if query(handle,0,buf,c.byref(n)) else ""

    def selected_process(self, handle, pid, target):
        image=self.image_path(handle)
        return bool(image and os.path.normcase(image)==os.path.normcase(str(target)) and
                    (target.name not in {OTHER_HCL,HCL_AUX} or self.ordinary_process(handle,pid)))

    def process_times(self,handle):
        c,w=self.c,self.w
        t=[w.FILETIME() for _ in range(4)]
        f=self.api(self.k,"GetProcessTimes",w.BOOL,w.HANDLE,*([c.POINTER(w.FILETIME)]*4))
        if not f(handle,*(c.byref(x) for x in t)): return 0,0
        return tuple((int(x.dwHighDateTime)<<32)|int(x.dwLowDateTime) for x in t[:2])

    def wait_process(self,handle):
        # Only WAIT_TIMEOUT proves live; WAIT_OBJECT_0 proves exit. Never use an
        # undefined lpExitTime from a running process as a liveness indicator.
        return self.api(self.k,"WaitForSingleObject",self.w.DWORD,self.w.HANDLE,self.w.DWORD)(handle,0)

    def live_image(self,handle,pid,image,birth):
        return bool(self.wait_process(handle)==258 and
                    self.api(self.k,"GetProcessId",self.w.DWORD,self.w.HANDLE)(handle)==pid and
                    self.process_times(handle)[0]==birth and self.selected_process(handle,pid,image)
                    and self.wait_process(handle)==258)

    def direct_child_birth(self, pending, handle, pid, ppid):
        # Popen owns the original launcher HANDLE beyond exit; never adopt via PID/name alone.
        if pending is None or pid==ppid or pending.pid!=ppid: return 0
        parent=getattr(pending,"_handle",None)
        if not parent:return 0
        raw=int(parent)
        if self.api(self.k,"GetProcessId",self.w.DWORD,self.w.HANDLE)(raw)!=ppid:return 0
        if self.wait_process(handle)!=258:return 0
        child=self.process_times(handle)[0]
        state=self.wait_process(raw)
        if state not in (0,258): return 0
        start,exit_slot=self.process_times(raw)
        # The parent is still live after reading its already existing child's birth, or
        # is known exited and its exit time is now defined. Never trust an absent exit.
        if state==0 and (exit_slot<=0 or exit_slot<start):return 0
        end=exit_slot if state==0 else 0
        if not lifetime_contains(start,end,child) or self.wait_process(handle)!=258:return 0
        return child

    def app_processes(self, target, *, match_child=None):
        c, w = self.c, self.w

        class Entry(c.Structure):
            _fields_ = [("dwSize", w.DWORD), ("cntUsage", w.DWORD), ("th32ProcessID", w.DWORD),
                        ("th32DefaultHeapID", c.c_size_t), ("th32ModuleID", w.DWORD),
                        ("cntThreads", w.DWORD), ("th32ParentProcessID", w.DWORD),
                        ("pcPriClassBase", w.LONG), ("dwFlags", w.DWORD), ("szExeFile", w.WCHAR * 260)]

        snapshot = self.api(self.k, "CreateToolhelp32Snapshot", w.HANDLE, w.DWORD, w.DWORD)(2, 0)
        if snapshot == self.invalid:
            raise c.WinError(c.get_last_error())
        close = self.api(self.k, "CloseHandle", w.BOOL, w.HANDLE)
        first = self.api(self.k, "Process32FirstW", w.BOOL, w.HANDLE, c.POINTER(Entry))
        step = self.api(self.k, "Process32NextW", w.BOOL, w.HANDLE, c.POINTER(Entry))
        process = self.api(self.k, "OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
        entry = Entry()
        entry.dwSize = c.sizeof(entry)
        known, other, helper, unlinked = set(), False, False, False
        try:
            valid = first(snapshot, c.byref(entry))
            if not valid:
                raise c.WinError(c.get_last_error())
            while valid:
                if entry.szExeFile.casefold() in {EXE.casefold(), OTHER_HCL.casefold(), HCL_AUX.casefold(), HCL_WORKER.casefold()}:
                    access=0x101000 if match_child and entry.szExeFile.casefold()==HCL_AUX.casefold() else 0x1000
                    handle = process(access, False, entry.th32ProcessID)
                    if handle:
                        try:
                            leaf=entry.szExeFile.casefold()
                            if leaf==target.name.casefold() and self.selected_process(handle,entry.th32ProcessID,target):
                                known.add(entry.th32ProcessID)
                            elif leaf in {HCL_AUX.casefold(),HCL_WORKER.casefold()}:
                                candidate=self.image_path(handle)
                                filename=HCL_AUX if leaf==HCL_AUX.casefold() else HCL_WORKER
                                nearby=bool(candidate and os.path.normcase(candidate)==os.path.normcase(str(target.parent/filename)))
                                if filename==HCL_AUX and match_child and nearby and match_child(
                                        handle,entry.th32ProcessID,entry.th32ParentProcessID):
                                    known.add(entry.th32ProcessID)
                                else:
                                    helper=True
                                    if (filename==HCL_AUX or (candidate and not nearby)):unlinked=True
                                    if candidate and not nearby:other=True
                            else:
                                other=True
                        finally:
                            close(handle)
                    elif entry.szExeFile.casefold() in {HCL_AUX.casefold(),HCL_WORKER.casefold()}:
                        helper=True
                        if entry.szExeFile.casefold()==HCL_AUX.casefold():unlinked=True
                    else:
                        other=True
                valid = step(snapshot, c.byref(entry))
            if c.get_last_error() != 18:  # ERROR_NO_MORE_FILES
                raise c.WinError(c.get_last_error())
        finally:
            close(snapshot)
        return known, bool(other or (helper and not known) or (match_child and unlinked))

    def visible_processes(self,known):
        return set(self.visible_windows(known).values())

    def workspace_processes(self,image,births):
        from native_device_uia import workspace_pids
        if len(births)!=1:return set()
        pid,birth=next(iter(births.items()))
        # One immutable process HANDLE spans image/token/birth rechecks and UIA.
        # A new process reusing the PID is never accepted on class name alone.
        h=self.api(self.k,"OpenProcess",self.w.HANDLE,self.w.DWORD,self.w.BOOL,self.w.DWORD)(0x101000,False,pid)
        if not h:return set()
        try:
            if not self.live_image(h,pid,image,birth):return set()
            result=workspace_pids(self,{pid})
            if result!={pid} or not self.live_image(h,pid,image,birth):return set()
            return result
        finally:
            self.api(self.k,"CloseHandle",self.w.BOOL,self.w.HANDLE)(h)

    def visible_windows(self, known):
        if not known:
            return {}
        c, w = self.c, self.w
        signature = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        pid_of = self.api(self.user, "GetWindowThreadProcessId", w.DWORD, w.HWND, c.POINTER(w.DWORD))
        show = self.api(self.user, "IsWindowVisible", w.BOOL, w.HWND)
        owner = self.api(self.user, "GetWindow", w.HWND, w.HWND, w.UINT)
        found = {}

        @signature
        def visit(window, _):
            pid = w.DWORD()
            pid_of(window, c.byref(pid))
            if pid.value in known and show(window) and not owner(window, 4):  # GW_OWNER
                found[int(window)]=pid.value
            return True

        completed = self.api(self.user, "EnumWindows", w.BOOL, signature, w.LPARAM)(visit, 0)
        if not completed:
            raise c.WinError(c.get_last_error())
        return found

    def consent_path_ok(self, exe):
        from consent_path import safe_for_consent
        return safe_for_consent(self,exe)

    def run_prompted(self, exe):
        """Only reached after 740 with both opt-ins, inside trusted_exe's held lock."""
        c,w=self.c,self.w
        class Info(c.Structure):
            _fields_=[("cbSize",w.DWORD),("fMask",w.DWORD),("hwnd",w.HWND),
                      ("lpVerb",w.LPCWSTR),("lpFile",w.LPCWSTR),("lpParameters",w.LPCWSTR),
                      ("lpDirectory",w.LPCWSTR),("nShow",c.c_int),("hInstApp",w.HANDLE),
                      ("lpIDList",w.LPVOID),("lpClass",w.LPCWSTR),("hkeyClass",w.HANDLE),
                      ("dwHotKey",w.DWORD),("hIconOrMonitor",w.HANDLE),("hProcess",w.HANDLE)]
        require(exe.name==EXE and exe.is_absolute(),"只允许已核验的标准 HCL。")
        payload=Info()
        payload.cbSize=c.sizeof(Info)
        payload.fMask=0x40 | 0x100   # SEE_MASK_NOCLOSEPROCESS | SEE_MASK_NOASYNC
        payload.lpVerb="runas"
        payload.lpFile=str(exe)
        payload.lpDirectory=str(exe.parent)
        payload.nShow=1  # SW_SHOWNORMAL; no file association, extra args, PowerShell or cmd.
        if not self.api(self.shell,"ShellExecuteExW",w.BOOL,c.POINTER(Info))(c.byref(payload)):
            raise c.WinError(c.get_last_error())
        if not payload.hProcess:
            return None
        try:
            pid=self.api(self.k,"GetProcessId",w.DWORD,w.HANDLE)(payload.hProcess)
            return int(pid) if pid else None
        finally:
            self.api(self.k,"CloseHandle",w.BOOL,w.HANDLE)(payload.hProcess)

    def run(self, exe):
        return subprocess.Popen([str(exe)], executable=str(exe), cwd=str(exe.parent),
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, shell=False, close_fds=True)


class StartupImageLease:
    """Read-only fixed image lease spanning CreateProcess and first child binding.
    A bounded timer releases it even if the caller never polls again.
    """
    def __init__(self, cm):
        self.cm=cm
        self.guard=threading.Lock()
        self.state="open"
        self.timer=None
        cm.__enter__()
    def arm(self):
        self.timer=threading.Timer(25., self.release, kwargs={"expired":True})
        self.timer.daemon=True
        self.timer.start()
    def release(self, *, expired=False):
        with self.guard:
            if self.state=="open":
                self.state="expired" if expired else "released"
                if self.timer is not None:self.timer.cancel()
                self.cm.__exit__(None,None,None)
            return self.state=="released"


class LocalHcl:
    def __init__(self, install=None, pin=None, *, platform=None, backend=None, clock=None, profile="standard"):
        self.enable_device_windows = False
        self.gui_pin = None
        self.native_r1_pair_sha256 = None
        self.r1_local_approval_enabled = False
        self.r1_log_cursor = None
        self.r1_session_root = None
        self.r1_scope_live = None
        self.enable_r1_loopback=False
        self.r1_loopback_prelaunch=None
        self.r1_wrapper_cursor=None
        self.gui_birth = None
        self.gui_lease = None
        self.allow_uac_prompt = False
        self.install, self.pin, self.profile = install, pin, profile
        self.platform = platform if platform is not None else os.name
        self.backend = backend
        self.clock = clock or time.monotonic
        self.pending = None
        self.started_at = None
        self.prompted_at = None
        self.prompted_pid = None

    def bound_exe(self,backend):
        validate_pin(self.pin,self.profile)
        if self.profile=="noadmin":
            require(not os.environ.get("__COMPAT_LAYER") and not self.allow_uac_prompt,
                    "NoAdmin 要求无兼容层的普通会话且禁用 UAC 请求。")
            require(backend.ordinary_caller(),"NoAdmin 仅支持普通非提权、无 UIAccess 的交互式会话。")
            return backend.trusted_exe(self.install,self.pin,profile="noadmin")
        return backend.trusted_exe(self.install,self.pin)

    def report(self,status, reason, **extra):
        return {"status": status, "hint": reason, "launcher_profile":self.profile, "label": LABEL, **extra}

    def inventory(self,win,exe):
        if self.profile!="noadmin" or not self.gui_pin or self.pending is None:
            known,other=win.app_processes(exe)
            return known,other,{}
        children={}
        def check_child(handle,pid,ppid):
            birth=win.direct_child_birth(self.pending,handle,pid,ppid)
            if not birth or self.gui_birth not in (None,(pid,birth)):
                return False
            with win.trusted_gui(self.install,self.gui_pin) as gui:
                if not win.selected_process(handle,pid,gui):
                    return False
            children[pid]=birth
            return True
        known,other=win.app_processes(exe,match_child=check_child)
        own_launchers=known-set(children)
        if len(children)>1 or (own_launchers and own_launchers!={self.pending.pid}):
            other=True
        if children and not other:
            if self.gui_lease is not None and not self.gui_lease.release():
                # The unbroken startup image hold expired before a direct child was attributed.
                return known,True,{}
            self.gui_birth=next(iter(children.items()))
        return known,other,children

    def observe(self, exe):
        known,other,children=self.inventory(self.backend,exe)
        if other or len(known-set(children))>1:
            if self.profile=="noadmin" and self.pending is not None and self.gui_pin:
                return self.report("noadmin_child_not_verified","尚无唯一可归属的 GUI：可能仅见辅助进程、遇到其他实例或归属不符。仅等待/停止，不再启动。")
            return self.report("unverified_hcl_process", "发现未绑定、其他版本或多个 HCL 进程；不重复启动或认领窗口。")
        if children:
            with self.backend.trusted_gui(self.install,self.gui_pin) as image:
                real=self.backend.workspace_processes(image,children)
            common={"application_image":HCL_AUX,"process_ids":sorted(children),
                    "launcher_pid":self.pending.pid,"process_evidence":"current_launch_direct_child"}
            if real==set(children):
                return self.report("window_visible","已确认本次 NoAdmin 直接子进程及 HCL Workspace 主窗。",**common)
            return self.report("linked_gui_without_workspace","已认出直接子进程，尚未从可见顶层窗口确认 Workspace（需要可用 UIA）。",**common)
        if self.profile=="noadmin" and known:
            return self.report("launcher_without_verified_gui","仅见 NoAdmin 启动器，尚未确认本次启动的 GUI 主窗。",process_ids=sorted(known))
        visible = self.backend.visible_processes(known)
        if visible:
            return self.report("window_visible", "找到当前明确选定版本的 HCL 可见顶层窗口。", process_ids=sorted(visible))
        if known:
            return self.report("process_running_no_window", "找到当前选定版本的 HCL 进程，尚无可见顶层窗口。",
                               process_ids=sorted(known))
        if self.prompted_at is not None and self.clock()-self.prompted_at < 25:
            return self.report("start_requested", "Windows 已接受标准 HCL 启动请求，但仍未确认可见窗口。",
                               process_id=self.prompted_pid)
        if self.pending is not None:
            code = self.pending.poll()
            if code is not None and code != 0:
                return self.report("launcher_exited", "HCL 启动进程退出，未找到窗口。", exit_code=code)
            if self.clock() - self.started_at < 25 or code is None:
                return self.report("start_requested", "启动请求已提交，尚未确认可见顶层窗口。",
                                   process_id=self.pending.pid)
        return self.report("not_running", "未发现已核对的 HCL 进程。")

    def launch_and_wait(self, wait_seconds=0, *, request_uac=False, sleep=time.sleep):
        """Issue at most one launch request; polling only observes the approved EXE."""
        require(type(wait_seconds) is int and 0 <= wait_seconds <= 12, "等待时间应是 0–12 的整数秒。")
        state = self.handle(launch=True, request_uac=True) if request_uac else self.handle(launch=True)
        if wait_seconds == 0:
            return state
        pending = {"start_requested", "process_running_no_window","launcher_without_verified_gui","linked_gui_without_workspace","noadmin_child_not_verified"}
        deadline = self.clock() + wait_seconds
        while state["status"] in pending and self.clock() < deadline:
            sleep(min(.25, max(0, deadline-self.clock())))
            state = self.handle(launch=False)
        return {**state, "window_verified": state["status"] == "window_visible",
                "wait_timed_out": state["status"] in pending}

    def handle(self, launch=False, *, request_uac=False):
        if self.profile=="noadmin" and request_uac:
            return self.report("noadmin_uac_forbidden","NoAdmin 只按普通权限运行，不请求 UAC、不改用标准版。")
        if request_uac and (not launch or not self.allow_uac_prompt):
            return self.report("uac_prompt_not_enabled", "未启用本次系统 UAC 提示。需要启动参数 --allow-hcl-uac-prompt 和单次 request_uac:true。")
        if self.platform != "nt":
            return self.report("unsupported_platform", "本机启动和窗口观察只支持 Windows。")
        if self.install is None:
            return self.report("disabled", "默认不访问本机 HCL。需要先在本机明确启用并提供核对值。")
        if self.backend is None:
            self.backend = Windows()
        try:
            with self.bound_exe(self.backend) as exe:
                observed = self.observe(exe)
                if not launch or observed["status"] not in {"not_running", "launcher_exited"}:
                    return observed
                if not self.backend.interactive_unprivileged():
                    return self.report("manual_launch_required", "请从本机正常桌面自行启动 HCL。"
                                       "本工具不在后台服务或管理员进程中代启。")
                try:
                    lease=None
                    if self.profile=="noadmin" and self.gui_pin:
                        # Verify companion BEFORE any side effect; never execute it directly.
                        if self.gui_lease is not None:self.gui_lease.release()
                        lease=StartupImageLease(self.backend.trusted_gui(self.install,self.gui_pin))
                    try:
                        if self.r1_session_root is not None:
                            from r1_session_scope import stop_marker
                            require(self.r1_scope_live is None and not stop_marker(self.r1_session_root),
                                    "本次会话仅一个启动；撤回、超时或已启动后不能再次启动并认领。")
                        if self.r1_local_approval_enabled or self.r1_session_root is not None:
                            from r1_local_consent import startup_cursor
                            self.r1_log_cursor=startup_cursor(self.install/'Log'/'HCLLog')
                        if self.r1_session_root is not None and self.enable_r1_loopback:
                            # No previous project text or stdout: record *only* current native files' identity/EOF.
                            # Inability to arm leaves loopback unusable; does not prevent regular HCL launch.
                            from r1_bound_cycle import record_prelaunch
                            record_prelaunch(self)
                        self.pending = self.backend.run(exe)
                        self.gui_birth=None
                        if self.r1_session_root is not None:
                            from r1_session_scope import start
                            start(self,self.pending)
                        self.gui_lease=lease
                        if lease is not None:lease.arm()
                    except BaseException:
                        if lease is not None:lease.release()
                        raise
                except OSError as e:
                    if self.profile=="noadmin":
                        if getattr(e,"winerror",None) in (740,1223):
                            return self.report("noadmin_launch_refused","Windows 未以普通权限启动 NoAdmin；已停止，不请求提升或改用标准版。",windows_error=e.winerror)
                        raise
                    if getattr(e,"winerror",None) != 740 or not request_uac:
                        raise
                    # Re-observe after 740; never present a second prompt for another live/unknown HCL.
                    observed = self.observe(exe)
                    if observed["status"] not in {"not_running","launcher_exited"}:
                        return observed
                    if not self.backend.consent_path_ok(exe):
                        return {**self.report("manual_launch_required",
                            "已核对 EXE，但未确认整个安装目录位于系统 Program Files 且当前用户不可修改。请正常手动启动；不会修改权限或请求 UAC。",
                            windows_error=740),"reason":"protected_install_unverified"}
                    try:
                        self.prompted_pid = self.backend.run_prompted(exe)
                    except OSError as prompt_error:
                        code=getattr(prompt_error,"winerror",None)
                        if code==1223:
                            return self.report("uac_declined","Windows 启动确认已取消，本次不重试。",windows_error=code)
                        return self.report("uac_launch_failed","Windows 未完成正常的 HCL 启动请求，不重试或绕过权限。",windows_error=code)
                    self.prompted_at=self.clock()
                    return self.report("start_requested","已向 Windows 请求启动标准 HCL，未确认应用窗口。",
                                       process_id=self.prompted_pid)
                self.started_at = self.clock()
                return self.report("start_requested", "启动请求已提交，需另外检查 HCL 状态。",
                                   process_id=self.pending.pid)
        except Refused as error:
            return self.report("installation_unverified", str(error))
        except OSError as error:
            if launch and getattr(error, "winerror", None) == 740:
                return self.report("manual_launch_required",
                                   "标准 HCL 请求管理员权限。请自行打开正常 HCL 快捷方式，"
                                   "并自行决定 Windows 权限提示；没有自动提权。", windows_error=740)
            return self.report("local_hcl_unavailable", "无法访问、核对或启动本地 HCL。未尝试改动权限。")
