"""Fail closed before ShellExecute('runas') if the user's installation is writable.

This is deliberately stricter than ordinary launch. Only system-known Program
Files trees are eligible. Do not change an ACL to make a lab installation pass.
"""
from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import time
from bounded import Refused, plain

# Write/append (or directory create), write EA/attributes, delete child or
# object, write DACL or owner. These matter for the EXE AND adjacent loadable files.
MODIFY = 0x000D0156
DELETE_CHILD = 0x0040
MAX_OBJECTS = 6000


def protected_tree(exe, program_roots, access, *, clock=time.monotonic):
    """Pure policy + bounded metadata walk. Never open an item for writing."""
    deadline=clock()+7.0
    exe=Path(exe); directory=exe.parent
    matches=[Path(p) for p in program_roots if Path(p) in directory.parents]
    if not matches: return False
    anchor=max(matches,key=lambda p:len(p.parts))
    # No ordinary user may replace the Program Files entry from its parent.
    if access(anchor.parent)&DELETE_CHILD: return False
    path=anchor
    for part in (None,*directory.relative_to(anchor).parts):
        if part is not None:path=path/part
        plain(path.lstat(),True)
        if access(path)&MODIFY: return False
    todo=[directory];count=0;seen_exe=False
    while todo:
        with os.scandir(todo.pop()) as entries:
            for e in entries:
                count+=1
                if count>MAX_OBJECTS or clock()>deadline:return False
                item=Path(e.path);isd=e.is_dir(follow_symlinks=False)
                plain(e.stat(follow_symlinks=False),isd) # reject hard links or reparse points.
                if access(item)&MODIFY:return False
                if item==exe:seen_exe=True
                if isd:todo.append(item)
    return seen_exe


@contextmanager
def rights_reader(win):
    c,w=win.c,win.w
    adv=c.WinDLL("advapi32",use_last_error=True)
    get=win.api
    close=get(win.k,"CloseHandle",w.BOOL,w.HANDLE)
    token,imp=w.HANDLE(),w.HANDLE()
    process=get(win.k,"GetCurrentProcess",w.HANDLE)()
    opener=get(adv,"OpenProcessToken",w.BOOL,w.HANDLE,w.DWORD,c.POINTER(w.HANDLE))
    duplicate=get(adv,"DuplicateToken",w.BOOL,w.HANDLE,c.c_int,c.POINTER(w.HANDLE))
    if not opener(process,0x000a,c.byref(token)):raise c.WinError(c.get_last_error())
    try:
        if not duplicate(token,2,c.byref(imp)):raise c.WinError(c.get_last_error())
        try:
            class Mapping(c.Structure):
                _fields_=[("read",w.DWORD),("write",w.DWORD),("execute",w.DWORD),("all",w.DWORD)]
            mapping=Mapping(0x120089,0x120116,0x1200a0,0x1f01ff)
            desc=get(adv,"GetNamedSecurityInfoW",w.DWORD,w.LPCWSTR,c.c_int,w.DWORD,
                     w.LPVOID,w.LPVOID,w.LPVOID,w.LPVOID,c.POINTER(w.LPVOID))
            free=get(win.k,"LocalFree",w.HANDLE,w.HANDLE)
            check=get(adv,"AccessCheck",w.BOOL,w.LPVOID,w.HANDLE,w.DWORD,c.POINTER(Mapping),
                      w.LPVOID,c.POINTER(w.DWORD),c.POINTER(w.DWORD),c.POINTER(w.BOOL))
            def rights(path):
                sd=w.LPVOID()
                err=desc(str(path),1,7,None,None,None,None,c.byref(sd))
                if err or not sd:raise OSError("Cannot establish effective file access")
                try:
                    buf=c.create_string_buffer(8192)
                    size=w.DWORD(len(buf));granted=w.DWORD();status=w.BOOL()
                    if not check(sd,imp,0x02000000,c.byref(mapping),c.byref(buf),c.byref(size),
                                 c.byref(granted),c.byref(status)) or not status.value:
                        raise OSError("AccessCheck could not establish effective rights")
                    return granted.value
                finally:free(sd)
            yield rights
        finally:close(imp)
    finally:close(token)


def safe_for_consent(win, exe):
    c,w=win.c,win.w
    try:
        # Use Windows known folders, not the caller-controlled environment.
        known=win.api(win.shell,"SHGetFolderPathW",c.c_long,w.HWND,c.c_int,w.HANDLE,w.DWORD,w.LPWSTR)
        roots=set()
        for csidl in (0x26,0x2a):
            buf=c.create_unicode_buffer(260)
            if known(None,csidl,None,0,buf)==0 and buf.value:
                roots.add(Path(buf.value))
        with rights_reader(win) as rights:
            return protected_tree(exe,roots,rights)
    except (OSError,Refused,ValueError):
        return False
