"""Opt-in native Windows startup/observation for one reviewed standard HCL launcher.

Tool arguments never select executable, command line, window, user or privileges.
We never click, type, elevate, suppress prompts, use NoAdmin or open a project.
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

from bounded import Refused, fixed_directory, local_root, plain, require

EXE = "H3C Cloud Lab.exe"
OTHER_HCL = "H3C Cloud Lab NoAdmin.exe"
HCL_AUX = "SimwareClient.exe"  # Observe only as a caution, never start it.
# Exact bytes of the reviewed standard local launcher, not a vendor signature
# or a claim about every installer release. A different build fails closed.
KNOWN_SHA256 = "2cbe6ee66d75a761f94273699256829c07a0249b4d4470f7385370103a295b85"
LABEL = "仅观察已核验的 HCL 应用进程或窗口，不证明工程已打开、设备已启动或实验已完成。"


def add_launch_arguments(parser: argparse.ArgumentParser):
    parser.add_argument("--enable-hcl-launch", action="store_true", help="明确允许本机启动标准 HCL；默认关闭。")
    parser.add_argument("--hcl-install", type=Path, help="管理员自己指定的受信任本地 HCL 安装目录。")
    parser.add_argument("--hcl-sha256", help="人工核对的标准 exe SHA-256 校验值。")


def configured(args):
    requested = args.enable_hcl_launch or args.hcl_install is not None or args.hcl_sha256 is not None
    if not requested:
        return LocalHcl()
    require(args.enable_hcl_launch and args.hcl_install is not None and args.hcl_sha256 is not None,
            "启用启动功能须同时设置 --enable-hcl-launch、--hcl-install 和 --hcl-sha256。")
    validate_pin(args.hcl_sha256)
    return LocalHcl(local_root(args.hcl_install), args.hcl_sha256.lower())


def validate_pin(pin):
    require(isinstance(pin, str) and re.fullmatch(r"[0-9a-fA-F]{64}", pin)
            and pin.lower() == KNOWN_SHA256, "当前只允许经核对的标准 HCL 启动程序 SHA-256。")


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
    def trusted_exe(self, directory, pin):
        """Keep the exact regular executable locked against mutation through CreateProcess."""
        validate_pin(pin)
        c, w = self.c, self.w
        import msvcrt
        with fixed_directory(directory) as home:
            executable = home.path / EXE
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

    def app_processes(self, target):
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
        read_path = self.api(self.k, "QueryFullProcessImageNameW", w.BOOL, w.HANDLE, w.DWORD,
                             w.LPWSTR, c.POINTER(w.DWORD))
        process = self.api(self.k, "OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
        entry = Entry()
        entry.dwSize = c.sizeof(entry)
        known, other = set(), False
        try:
            valid = first(snapshot, c.byref(entry))
            if not valid:
                raise c.WinError(c.get_last_error())
            while valid:
                if entry.szExeFile.casefold() in {EXE.casefold(), OTHER_HCL.casefold(), HCL_AUX.casefold()}:
                    handle = process(0x1000, False, entry.th32ProcessID)
                    if handle:
                        try:
                            buf = c.create_unicode_buffer(32768)
                            length = w.DWORD(len(buf))
                            have_path = read_path(handle, 0, buf, c.byref(length))
                            if have_path and os.path.normcase(buf.value) == os.path.normcase(str(target)):
                                known.add(entry.th32ProcessID)
                            elif (entry.szExeFile.casefold() != HCL_AUX.casefold() or not have_path or
                                  os.path.normcase(buf.value) == os.path.normcase(str(target.parent / HCL_AUX))):
                                other = True
                        finally:
                            close(handle)
                    else:
                        other = True
                valid = step(snapshot, c.byref(entry))
            if c.get_last_error() != 18:  # ERROR_NO_MORE_FILES
                raise c.WinError(c.get_last_error())
        finally:
            close(snapshot)
        return known, other

    def visible_processes(self, known):
        if not known:
            return set()
        c, w = self.c, self.w
        signature = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        pid_of = self.api(self.user, "GetWindowThreadProcessId", w.DWORD, w.HWND, c.POINTER(w.DWORD))
        show = self.api(self.user, "IsWindowVisible", w.BOOL, w.HWND)
        owner = self.api(self.user, "GetWindow", w.HWND, w.HWND, w.UINT)
        found = set()

        @signature
        def visit(window, _):
            pid = w.DWORD()
            pid_of(window, c.byref(pid))
            if pid.value in known and show(window) and not owner(window, 4):  # GW_OWNER
                found.add(pid.value)
            return True

        completed = self.api(self.user, "EnumWindows", w.BOOL, signature, w.LPARAM)(visit, 0)
        if not completed:
            raise c.WinError(c.get_last_error())
        return found

    def run(self, exe):
        return subprocess.Popen([str(exe)], executable=str(exe), cwd=str(exe.parent),
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, shell=False, close_fds=True)


class LocalHcl:
    def __init__(self, install=None, pin=None, *, platform=None, backend=None, clock=None):
        self.install, self.pin = install, pin
        self.platform = platform if platform is not None else os.name
        self.backend = backend
        self.clock = clock or time.monotonic
        self.pending = None
        self.started_at = None

    @staticmethod
    def report(status, reason, **extra):
        return {"status": status, "hint": reason, "label": LABEL, **extra}

    def observe(self, exe):
        known, other = self.backend.app_processes(exe)
        visible = self.backend.visible_processes(known)
        if visible:
            return self.report("window_visible", "找到标准 HCL 的可见顶层窗口。", process_ids=sorted(visible))
        if known:
            return self.report("process_running_no_window", "找到标准 HCL 的进程，尚无可见顶层窗口。",
                               process_ids=sorted(known))
        if other:
            return self.report("unverified_hcl_process", "发现其他或无法核对的 HCL 进程，不重复启动。")
        if self.pending is not None:
            code = self.pending.poll()
            if code is not None and code != 0:
                return self.report("launcher_exited", "HCL 启动进程退出，未找到窗口。", exit_code=code)
            if self.clock() - self.started_at < 25 or code is None:
                return self.report("start_requested", "启动请求已提交，尚未确认可见顶层窗口。",
                                   process_id=self.pending.pid)
        return self.report("not_running", "未发现已核对的 HCL 进程。")

    def handle(self, launch=False):
        if self.platform != "nt":
            return self.report("unsupported_platform", "本机启动和窗口观察只支持 Windows。")
        if self.install is None:
            return self.report("disabled", "默认不访问本机 HCL。需要先在本机明确启用并提供核对值。")
        if self.backend is None:
            self.backend = Windows()
        try:
            with self.backend.trusted_exe(self.install, self.pin) as exe:
                observed = self.observe(exe)
                if not launch or observed["status"] not in {"not_running", "launcher_exited"}:
                    return observed
                if not self.backend.interactive_unprivileged():
                    return self.report("manual_launch_required", "请从本机正常桌面自行启动 HCL。"
                                       "本工具不在后台服务或管理员进程中代启。")
                self.pending = self.backend.run(exe)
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
