"""Native read-only primitives, narrowly scoped to the audited Windows HCL 5.10.3/Oracle 6.0.14 installation."""
from contextlib import contextmanager, nullcontext
from datetime import datetime
from pathlib import Path
import hashlib,ntpath,os,re,subprocess,xml.etree.ElementTree as ET
from .evidence import Blocked,need,normpath,uuid_value

MANAGER=Path(r'C:\Program Files\Oracle\VirtualBox\VBoxManage.exe')
HEADLESS=Path(r'C:\Program Files\Oracle\VirtualBox\VBoxHeadless.exe')
M_SHA='7b8a7dbb34034a377cf19efdc4a2c94766b400a5ca6ddb87fda5b700a8e0831e'
V_SHA='318b26b07ea5f6da6997bf614a93beb6427001fa52e5483b7b3db25add889229'
W_SHA='a8c2654d3441b1e9040b1a1c565e441713676e6a78a3bc99db17eae8ce09705a'
G_SHA='9184330d3eec10d7039396e17c18f622c6543560c1ee63508b33d90c3d0328da'
def clean_view(s):
    return s.casefold()
def user():
    from ctypes import WinDLL,create_unicode_buffer,c_uint32,byref
    b=create_unicode_buffer(256);n=c_uint32(len(b));need(WinDLL('advapi32').GetUserNameW(b,byref(n)),'cannot_read_current_account')
    need(re.fullmatch(r'[A-Za-z0-9_\-]{1,64}',b.value),'unsupported_current_account')
    return b.value
@contextmanager
def open_native(p,*,share=7):
    """Disallow reparse links. Log reads permit read/write/delete so normal HCL rotation is never blocked."""
    from bounded import fixed_directory,plain
    import ctypes as c,msvcrt
    from ctypes import wintypes as w
    with fixed_directory(p.parent):
        before=p.lstat();plain(before)
        k=c.WinDLL('kernel32',use_last_error=True)
        f=k.CreateFileW;f.argtypes=(w.LPCWSTR,w.DWORD,w.DWORD,c.c_void_p,w.DWORD,w.DWORD,w.HANDLE);f.restype=w.HANDLE
        h=f(str(p),0x80000000,share,None,3,0x00200000,None);need(h and h!=c.c_void_p(-1).value,'cannot_lock_or_read_native_file')
        try:fd=msvcrt.open_osfhandle(h,os.O_RDONLY|os.O_BINARY)
        except Exception:
            close=k.CloseHandle;close.argtypes=[w.HANDLE];close(h);raise
        with os.fdopen(fd,'rb',buffering=0) as stream:
            current=os.fstat(fd);plain(current);need(current.st_ino and os.path.samestat(before,current),'native_file_identity_changed')
            yield stream
@contextmanager
def hold_image(path,pin):
    with open_native(path,share=1) as f:
        need(os.fstat(f.fileno()).st_size<=96*1024*1024,'unexpected_native_binary_size')
        h=hashlib.file_digest(f,'sha256').hexdigest()
        need(h==pin,'trusted_binary_fingerprint_changed')
        yield f
class Bookmark:
    def __init__(self,p):
        self.path=p;self.cursor=0;self.st=None;self.size=0;self.digest=None
        try:
            with open_native(p) as f:
                self.st=os.fstat(f.fileno());self.cursor=self.st.st_size
        except FileNotFoundError:pass
        self.start=datetime.now().timestamp()
    def fresh(self):
        with open_native(self.path) as f:
            st=os.fstat(f.fileno())
            if self.st:need(os.path.samestat(st,self.st),'native_log_was_rotated')
            else:
                need(getattr(st,'st_birthtime',st.st_ctime)>=self.start-.02,'log_was_not_created_this_run')
                self.st=st
            n=st.st_size-self.cursor
            need(self.size<=n<=256*1024,'log_truncated_or_excessive')
            f.seek(self.cursor);raw=f.read(n)
            need(len(raw)==n and (not raw or raw.endswith(b'\n')),'incomplete_native_log_write')
            need(self.digest is None or hashlib.sha256(raw[:self.size]).digest()==self.digest,'closed_or_replaced_log_generation')
            self.size=n;self.digest=hashlib.sha256(raw).digest()
        try:text=raw.decode('utf-8-sig')
        except UnicodeError:text=raw.decode('gb18030')
        lines=text.splitlines();need(len(lines)<=4096 and all(len(v)<=4096 for v in lines),'native_log_scope_too_large')
        return lines

def cfg_uuid(path,vm):
    with open_native(path) as f:
        x=f.read(2*1024*1024+1)
        need(0<len(x)<=2*1024*1024 and b'<!DOCTYPE' not in x.upper() and b'<!ENTITY' not in x.upper(),'unexpected_vm_settings_document')
        v=ET.fromstring(x);tail=lambda n:n.rsplit('}',1)[-1]
        machines=[a for a in v if tail(a.tag)=='Machine']
        need(tail(v.tag)=='VirtualBox' and len(machines)==1 and machines[0].get('name')==vm,'wrong_vm_settings_file')
        return uuid_value(machines[0].get('uuid'))

def vboxtext(data):
    # This reads only the exact machine requested; do not return the full config (adapters/disks/etc).
    if len(data)>2*1024*1024:raise Blocked('vbox_output_too_large')
    for codec in ('utf-8-sig','gb18030'):
        try:return data.decode(codec)
        except UnicodeError:pass
    raise Blocked('unknown_vbox_console_encoding')
def vbox_fields(text):
    fields={}
    for l in text.splitlines():
        m=re.fullmatch(r'(name|UUID|CfgFile|VMState|uartmode[1-4]|uart[1-4])="([^"\r\n]*)"',l)
        if m:
            k,v=m.groups();need(k not in fields,'duplicate_vbox_field');fields[k]=v
    return fields
def _cfg_matches(view,p):
    # VBox 6.0 outputMachineReadableString escapes backslashes in CfgFile;
    # uartmode uses RTPrintf directly. Do not decode unrelated escapes or path aliases.
    target=str(p)
    return view is not None and view.casefold() in (target.casefold(),target.replace('\\','\\\\').casefold())
def get_vm(name,*,before=False,manager_lease=False):
    need(re.fullmatch(r'topo[1-9][0-9]{0,5}-device1',name),'not_single_R1_vm')
    # If VBoxSVC was not already live from this HCL, a management call could activate COM; caller checks first.
    service=ensure_vbox_service()
    with (nullcontext() if manager_lease else hold_image(MANAGER,M_SHA)):
        r=subprocess.run([str(MANAGER),'showvminfo',name,'--machinereadable'],shell=False,stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=3,creationflags=subprocess.CREATE_NO_WINDOW,
                cwd=str(MANAGER.parent))
    need(service==ensure_vbox_service(),'existing_Oracle_server_changed_during_read')
    if r.returncode:
        err=vboxtext(r.stderr)
        if before and ("Could not find a registered machine named '"+name+"'") in err and 'VBOX_E_OBJECT_NOT_FOUND' in err:return None
        raise Blocked('selected_vm_state_not_readable')
    d=vbox_fields(vboxtext(r.stdout));need(d.get('name')==name and d.get('VMState') and 'UUID' in d and 'CfgFile' in d,'unrecognized_vbox_machine_facts')
    return d

def same_account_session(pid):
    import psutil,ctypes as c
    from ctypes import wintypes as w
    me=psutil.Process();p=psutil.Process(pid)
    f=c.WinDLL('kernel32',use_last_error=True).ProcessIdToSessionId
    f.argtypes=[w.DWORD,c.POINTER(w.DWORD)];f.restype=w.BOOL
    a=w.DWORD();b=w.DWORD();need(f(me.pid,c.byref(a)) and f(pid,c.byref(b)) and a.value!=0 and a.value==b.value and
         me.username().casefold()==p.username().casefold(),'native_process_account_or_desktop_session_changed')
    return b.value,p.username().casefold()

# Fixed class IDs used by this version. Do not follow arbitrary ProgID target paths or another vendor class.
COM_CLASSES=(
 ('VirtualBox.VirtualBox','{b1a7a4f2-47b9-4a1e-82b2-07ccd5323c3f}','LocalServer32','VBoxSVC.exe'),
 ('VirtualBox.VirtualBoxClient','{dd3fc71d-26c0-4fe1-bf6f-67f633265bba}','InprocServer32','VBoxC.dll'),
 ('VirtualBox.Session','{3c02f46d-c9d2-4f11-a384-53f0cf917214}','InprocServer32','VBoxC.dll'),
)
def validate_com_view(value,dirpath):
    out=[]
    for prog,uid,sub,image in COM_CLASSES:
        got=value(prog+r'\CLSID').strip()
        need(got.casefold()==uid,'effective_Oracle_component_CLSID_changed')
        server=ntpath.join(str(dirpath),image)
        cmd=value('CLSID\\'+uid+'\\'+sub).strip()
        args=('',' /Embedding',' -Embedding') if sub=='LocalServer32' else ('',)
        need(any(cmd.casefold()==(p+a).casefold() for p in (server,'"'+server+'"') for a in args),
             'mixed_Oracle_other_provider_in_effective_COM_view')
        out.append((uid,sub,cmd.casefold()))
    return tuple(out)

def oracle_registration(server):
    import winreg
    def value(path):
        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT,path,0,winreg.KEY_READ|winreg.KEY_WOW64_64KEY) as k:
                val,kind=winreg.QueryValueEx(k,None)
                need(kind==winreg.REG_SZ and type(val) is str,'unexpected_Oracle_COM_value');return val
        except OSError:raise Blocked('required_Oracle_COM_mapping_unavailable') from None
    return validate_com_view(value,server.parent)

def ensure_vbox_service():
    # Only the current 64-bit merged COM view and an existing Oracle user service; no changes or activation.
    srv=MANAGER.parent/'VBoxSVC.exe';reg=oracle_registration(srv)
    ids=known_by_name('VBoxSVC.exe')
    need(len(ids)==1,'current_Oracle_VBoxSVC_not_unambiguous')
    import psutil
    account=same_account_session(ids[0]);p=psutil.Process(ids[0]);born=p.create_time()
    need(born>0 and p.is_running() and normpath(p.exe())==normpath(str(srv)),'current_VBoxSVC_not_Oracle_install')
    return (p.pid,born,account,reg)

def known_by_name(name):
    import psutil
    return [p.info['pid'] for p in psutil.process_iter(['pid','name']) if (p.info['name'] or '').casefold()==name.casefold()]
def frontend_uuid(pid):
    import psutil
    words=psutil.Process(pid).cmdline()
    need(words.count('--startvm')==1 and words.index('--startvm')+1<len(words),'VM_UUID_not_in_exact_frontend_command')
    return uuid_value(words[words.index('--startvm')+1])

def bookmark_from_fixed(path,st,offset,captured):
    need(type(offset) is int and 0<=offset and isinstance(captured,(int,float)),'missing_prelaunch_log_bookmark')
    b=Bookmark.__new__(Bookmark)
    b.path,b.st,b.cursor,b.size,b.digest,b.start=path,st,offset,0,None,captured
    return b

def hcl_terminal_open(host,pid,main):
    """Inspect only the already attributed HCL process's top-level windows; never click, focus, activate or type."""
    import ctypes as c
    from ctypes import wintypes as w
    u=host.backend.user
    def api(name,rest,*args):return host.backend.api(u,name,rest,*args)
    pidof=api('GetWindowThreadProcessId',w.DWORD,w.HWND,c.POINTER(w.DWORD))
    visible=api('IsWindowVisible',w.BOOL,w.HWND);getlen=api('GetWindowTextLengthW',c.c_int,w.HWND)
    gettext=api('GetWindowTextW',c.c_int,w.HWND,w.LPWSTR,c.c_int)
    who=w.DWORD();need(pidof(main,c.byref(who)) and who.value==pid,'original_HCL_window_closed')
    fn=c.WINFUNCTYPE(w.BOOL,w.HWND,w.LPARAM);bad=[]
    @fn
    def visit(h,_):
        p=w.DWORD()
        if pidof(h,c.byref(p)) and p.value==pid and h!=main:
            if visible(h):bad.append(True)
            elif 0<getlen(h)<=160:
                b=c.create_unicode_buffer(180);gettext(h,b,len(b));title=b.value.casefold()
                if title=='r1' or 'terminal' in title or 'console' in title or 'start cli' in title:bad.append(True)
        return True
    need(api('EnumWindows',w.BOOL,fn,w.LPARAM)(visit,0),'cannot_read_HCL_terminal_presence')
    return bool(bad)
