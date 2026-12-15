"""Offline HCL prototype: narrowly scoped, no-overwrite local I/O."""
from __future__ import annotations

import os
import re
import secrets
import stat
from contextlib import ExitStack, contextmanager
from pathlib import Path


class Refused(ValueError):
    pass


def require(ok, reason):
    if not ok:
        raise Refused(reason)


def key(value: str) -> str:
    """Single local filename stem. No dots, separators, drives or alternate streams."""
    require(isinstance(value, str) and re.fullmatch(
        r"[A-Za-z0-9_\u4e00-\u9fff][A-Za-z0-9_\u4e00-\u9fff-]{0,47}", value),
        "标识应为 1–48 个中文、字母、数字、下划线或连字符。")
    require(not re.fullmatch(r"CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9]", value, re.I),
            "不能使用系统保留名。")
    return value


def project_id(value: str) -> str:
    """Conservative ASCII identifier for the native HCL 5.10.3 import screen."""
    require(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,47}", value),
            "HCL 工程标识仅支持英文字母、数字、下划线、短横；以字母、数字或下划线开头。")
    return key(value)


def local_root(root) -> Path:
    root = Path(root)
    require(root.is_absolute() and ".." not in root.parts and len(root.parts) >= 2,
            "启动时必须指定本地专用绝对目录，不能是磁盘根目录。")
    if os.name == "nt":
        import ctypes
        require(re.fullmatch(r"[A-Za-z]:", root.drive), "不接受 UNC 或设备路径。")
        require(ctypes.windll.kernel32.GetDriveTypeW(str(root.anchor)) == 3,
                "需要本机固定磁盘。")
        for component in root.parts[1:]:
            require(":" not in component and not component.endswith((" ", ".")),
                    "不接受备用数据流或歧义路径。")
    return root


def plain(st, directory=False):
    require(not getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
            "拒绝重解析点、软链接或目录联接。")
    if directory:
        require(stat.S_ISDIR(st.st_mode), "目录必须是普通目录。")
    else:
        require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1,
                "拒绝链接、设备文件或非普通文件。")


def lock_windows_dir(path, stack):
    # Lock every ancestor against replacement, without opening a reparse target.
    import ctypes as c
    from ctypes import wintypes as w
    k = c.WinDLL("kernel32", use_last_error=True)
    open_dir = k.CreateFileW
    open_dir.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
    open_dir.restype = w.HANDLE
    close = k.CloseHandle
    close.argtypes = [w.HANDLE]
    handle = open_dir(str(path), 0x80, 0x3, None, 3, 0x02000000 | 0x00200000, None)
    if handle == c.c_void_p(-1).value:
        if c.get_last_error() in (2, 3):
            raise FileNotFoundError("本地工作目录不存在。")
        raise Refused("无法锁定本地工作目录，请检查目录是否存在及权限。")
    stack.callback(close, handle)
    info = k.GetFileInformationByHandleEx
    info.argtypes = [w.HANDLE, c.c_int, w.LPVOID, w.DWORD]
    attrs = (w.DWORD * 2)()
    require(info(handle, 9, attrs, c.sizeof(attrs)) and attrs[0] & 0x10
            and not attrs[0] & 0x400, "拒绝重解析点或非目录。")
    plain(path.lstat(), True)


class Folder:
    """Use only with internal, validated file names. The root is set at process start."""
    def __init__(self, path, fd):
        self.path = path
        self.fd = fd

    def loc(self, filename):
        # No caller-supplied relative paths, even on POSIX.
        require(re.fullmatch(r"[A-Za-z0-9_\u4e00-\u9fff-]{1,55}\.[A-Za-z0-9]{1,8}", filename),
                "不接受路径或非法文件名。")
        key(filename.rsplit(".", 1)[0])
        return self.path / filename if self.fd is None else filename

    def names(self):
        # Bound both enumeration and reading. No subdirectories are traversed.
        names = []
        with os.scandir(self.path if self.fd is None else self.fd) as entries:
            for entry in entries:
                require(len(names) < 64, "专用目录文件过多。")
                names.append(entry.name)
        return names

    def read(self, name, limit, head=None):
        loc = self.loc(name)
        child = os.stat(loc, dir_fd=self.fd, follow_symlinks=False)
        plain(child)
        require(0 < child.st_size <= limit, "输入为空或超出大小上限。")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        flags |= getattr(os, "O_BINARY", 0)
        fd = os.open(loc, flags, dir_fd=self.fd)
        with os.fdopen(fd, "rb", buffering=0) as stream:
            before = os.fstat(stream.fileno())
            plain(before)
            require(os.path.samestat(child, before) and before.st_size == child.st_size,
                    "读取时文件发生替换。")
            wanted = min(head or limit, child.st_size)
            data = stream.read(wanted)
            after = os.fstat(stream.fileno())
            require(len(data) == wanted and before.st_mtime_ns == after.st_mtime_ns
                    and before.st_size == after.st_size, "读取不完整或文件正被写入。")
        return data, before.st_size

    def publish(self, name, data):
        """Same-directory atomic reveal only. No copy/replace fallback."""
        target = self.loc(name)
        temp = self.loc("part-" + secrets.token_hex(12) + ".part")
        flags = os.O_CREAT | os.O_WRONLY | os.O_EXCL | getattr(os, "O_BINARY", 0)
        fd = os.open(temp, flags, 0o600, dir_fd=self.fd)
        moved = False
        try:
            with os.fdopen(fd, "wb") as stream:
                require(stream.write(data) == len(data), "草稿写入不完整。")
                stream.flush()
                os.fsync(stream.fileno())
            require(self.read(str(temp.name) if self.fd is None else temp, len(data))[0] == data,
                    "草稿回读不一致。")
            try:
                if self.fd is None:
                    # Windows os.rename fails when the destination exists.
                    os.rename(temp, target)
                    moved = True
                else:
                    os.link(temp, target, src_dir_fd=self.fd, dst_dir_fd=self.fd,
                            follow_symlinks=False)
            except FileExistsError:
                raise Refused("同名草稿已存在，拒绝覆盖。") from None
        finally:
            if not moved:
                os.unlink(temp, dir_fd=self.fd)


@contextmanager
def fixed_directory(path):
    """An already authorized absolute directory, never a path from a tool argument."""
    path = local_root(path)
    with ExitStack() as stack:
        component = Path(path.anchor)
        fd = None
        if os.name != "nt":
            flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            fd = os.open(component, flags)
            stack.callback(os.close, fd)
        for name in path.parts[1:]:
            component /= name
            if os.name == "nt":
                lock_windows_dir(component, stack)
            else:
                fd = os.open(name, flags, dir_fd=fd)
                stack.callback(os.close, fd)
                plain(os.fstat(fd), True)
        yield Folder(path, fd)

@contextmanager
def folder(root, area, template=None):
    require(area in {"templates", "evidence", "staged", "catalog", "configs"}, "非法目录。")
    path = local_root(root) / area
    if template is not None:
        path /= key(template)
    with fixed_directory(path) as selected:
        yield selected
