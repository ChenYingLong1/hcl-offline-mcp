"""Read only the pinned launcher's embedded CREATEPROCESS_MANIFEST_RESOURCE_ID.

The Windows loader maps this as data/image resources, never as executable code.
No file extraction, executable patching, compatibility layer or system change.
"""
from xml.etree import ElementTree as ET
from bounded import require, Refused

MAX_MANIFEST = 128 * 1024
ASM1 = "{urn:schemas-microsoft-com:asm.v1}"
ASM3 = "{urn:schemas-microsoft-com:asm.v3}"


def ordinary_manifest(data):
    if not isinstance(data,bytes) or not 0 < len(data) <= MAX_MANIFEST:
        return False
    try:
        if data.startswith((b"\xff\xfe", b"\xfe\xff")):
            enc = "utf-16"
        elif data[:4] == b"<\0?\0":
            enc = "utf-16-le"
        else:
            enc = "utf-8-sig"
        raw=data.decode(enc).rstrip("\0")
        if "<!doctype" in raw.casefold() or "<!entity" in raw.casefold(): return False
        root=ET.fromstring(raw)
        req="requestedExecutionLevel"
        path="/".join(ASM3+s for s in ("trustInfo","security","requestedPrivileges",req))
        levels=root.findall(path)
        all_levels=[e for e in root.iter() if e.tag.rsplit("}",1)[-1]==req]
        return (root.tag == ASM1+"assembly" and len(levels)==len(all_levels)==1
                and levels[0] is all_levels[0] and levels[0].get("level")=="asInvoker"
                and levels[0].get("uiAccess")=="false")
    except (UnicodeError, ET.ParseError,ValueError):
        return False


def read_process_manifest(win, path):
    """RT_MANIFEST=24, resource id=1. Datafile-only, no DllMain or imports."""
    c,w=win.c,win.w
    load=win.api(win.k,"LoadLibraryExW",w.HMODULE,w.LPCWSTR,w.HANDLE,w.DWORD)
    free=win.api(win.k,"FreeLibrary",w.BOOL,w.HMODULE)
    h=load(str(path),None,0x40|0x20)  # AS_DATAFILE_EXCLUSIVE | AS_IMAGE_RESOURCE
    require(h,"无法以只读资源方式核对 NoAdmin 内嵌清单。")
    try:
        res=win.api(win.k,"FindResourceW",w.HANDLE,w.HMODULE,w.LPVOID,w.LPVOID)(h,1,24)
        require(res,"没有 NoAdmin 的进程清单资源。")
        n=win.api(win.k,"SizeofResource",w.DWORD,w.HMODULE,w.HANDLE)(h,res)
        require(0<n<=MAX_MANIFEST,"NoAdmin 清单长度不受支持。")
        ref=win.api(win.k,"LoadResource",w.HANDLE,w.HMODULE,w.HANDLE)(h,res)
        require(ref,"无法读取 NoAdmin 清单。")
        ptr=win.api(win.k,"LockResource",w.LPVOID,w.HANDLE)(ref)
        require(ptr,"无法核对 NoAdmin 清单。")
        return c.string_at(ptr,n)
    finally:
        free(h)
