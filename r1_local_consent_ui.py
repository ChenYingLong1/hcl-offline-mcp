"""Ordinary desktop keyboard confirmation. Nothing here is exposed over MCP or saved to disk."""
from __future__ import annotations
import ntpath, os, secrets, time

KEYDOWN=0x0100

class TypedCode:
    def __init__(self,code,deadline,clock=time.monotonic):
        self.code=code
        self.deadline=deadline
        self.clock=clock
        self.typed=''
        self.accepted=False
        self.done=False
    def key(self,msg,vk,bits,*,origin,device,focused,mods,down):
        if self.done:return
        if self.clock()>=self.deadline:self.done=True;return
        if msg!=KEYDOWN:return
        if vk==27:self.done=True;return
        if (origin,device)!=(1,1) or not focused or mods or not down or (bits>>30)&1 or not (bits>>16)&255:
            self.typed='';return
        if vk==13:
            self.accepted=(self.typed==self.code);self.done=True
        elif vk==8:self.typed=self.typed[:-1]
        elif 48<=vk<=57 or 96<=vk<=105:
            self.typed=(self.typed+str(vk-(48 if vk<96 else 96)))[:7]
        else:self.typed=''


def details(purpose,path,fields):
    jsonpath=ntpath.join(ntpath.dirname(path),'project.json')
    return (chr(13)+chr(10)).join((
        '工程 MCPFlowR1 / R1，仅此次：'+purpose,
        'GUI PID：'+str(fields['gui_pid'])+'  创建 FILETIME：'+str(fields['gui_birth']),'',
        '.net 文件：'+path,'SHA-256：'+fields['net_sha256'],'',
        'JSON 文件：'+jsonpath,'SHA-256：'+fields['project_json_sha256'],'',
        '该文件对指纹：'+fields['native_pair_sha256']))

def approve_locally(owner,purpose,path,fields,code,deadline):
    """Only a separate local top-level confirmed from its own keyboard messages succeeds.
    Windows IMO_HARDWARE includes approved UIAccess senders: not a secure desktop, attestation
    or a defense against a malicious admin/UIAccess driver. Never automate this confirmation.
    """
    if os.name!='nt':return False
    import ctypes as c
    from ctypes import wintypes as w
    u=c.WinDLL('user32',use_last_error=True)
    k=c.WinDLL('kernel32',use_last_error=True)
    def api(dll,name,result,*types):
        f=getattr(dll,name);f.restype=result;f.argtypes=types;return f
    hwnd=w.HWND; WP=c.c_size_t; LP=c.c_ssize_t
    WPROC=c.WINFUNCTYPE(LP,hwnd,w.UINT,WP,LP)
    class WC(c.Structure):
        _fields_=[('style',w.UINT),('proc',WPROC),('clsExtra',c.c_int),('wndExtra',c.c_int),
                  ('instance',w.HINSTANCE),('icon',w.HANDLE),('cursor',w.HANDLE),('background',w.HANDLE),
                  ('menu',w.LPCWSTR),('name',w.LPCWSTR)]
    class SRC(c.Structure):
        _fields_=[('device',c.c_int),('origin',c.c_int)]
    # Explicit MSG layout (including the reserved private DWORD) on 32/64 bit Windows.
    class MSG(c.Structure):
        _fields_=[('hwnd',hwnd),('msg',w.UINT),('wp',WP),('lp',LP),('time',w.DWORD),
                  ('pt',w.POINT),('private',w.DWORD)]
    inst=api(k,'GetModuleHandleW',w.HINSTANCE,w.LPCWSTR)(None)
    default=api(u,'DefWindowProcW',LP,hwnd,w.UINT,WP,LP)
    fg=api(u,'GetForegroundWindow',hwnd);focus=api(u,'GetFocus',hwnd)
    key=api(u,'GetKeyState',c.c_short,c.c_int)
    src=api(u,'GetCurrentInputMessageSource',w.BOOL,c.POINTER(SRC))
    settext=api(u,'SetWindowTextW',w.BOOL,hwnd,w.LPCWSTR)
    destroy=api(u,'DestroyWindow',w.BOOL,hwnd)
    alive=api(u,'IsWindow',w.BOOL,hwnd)
    rc=TypedCode(code,deadline)
    label=0
    @WPROC
    def router(h,m,wp,lp):
        try:
            if m==0x0201:api(u,'SetFocus',hwnd,hwnd)(h);return 0
            if m==0x0008:rc.typed='';return 0 # WM_KILLFOCUS, no carried-over partial consent
            if m==0x0010 or m==0x0002:rc.done=True;return 0 # CLOSE or DESTROY
            if m==KEYDOWN:
                s=SRC()
                if not src(c.byref(s)):s.device=0;s.origin=0
                rc.key(m,wp,lp,origin=s.origin,device=s.device,focused=fg()==h and focus()==h,
                       mods=any(key(v)&0x8000 for v in (16,17,18,91,92)),down=bool(key(wp)&0x8000))
                if label:settext(label,'已输入：'+str(len(rc.typed))+' / 6 位。按 Esc 取消。')
                return 0
            if m in (0x0102,0x0302,0x0111):return 0 # no WM_CHAR, paste or control-notification approval
            return default(h,m,wp,lp)
        except Exception:
            rc.accepted=False;rc.done=True;return 0
    classname='HclR1Owner_'+secrets.token_hex(8)
    cls=WC(0,router,0,0,inst,None,None,6,None,classname)
    register=api(u,'RegisterClassW',w.ATOM,c.POINTER(WC))
    unregister=api(u,'UnregisterClassW',w.BOOL,w.LPCWSTR,w.HINSTANCE)
    create=api(u,'CreateWindowExW',hwnd,w.DWORD,w.LPCWSTR,w.LPCWSTR,w.DWORD,c.c_int,c.c_int,c.c_int,c.c_int,hwnd,w.HMENU,w.HINSTANCE,c.c_void_p)
    if not register(c.byref(cls)):return False
    h=None
    try:
        h=create(0,classname,'HCL · 单 R1 本机确认',0x00CA0000,55,45,800,515,owner,None,inst,None)
        if not h:return False
        jsonpath=ntpath.join(ntpath.dirname(path),'project.json')
        if max(len(path),len(jsonpath))>190:return False # do not truncate a material path in this view
        message=details(purpose,path,fields)
        # Native read-only scrollable details keep the complete material paths/hashes visible, even at DPI zoom.
        area=create(0,'EDIT',message,0x50A00844,18,12,748,270,h,None,inst,None)
        line='核对无误后点下方空白，再用键盘输入 '+code+' 并按 Enter。不要把码发到聊天。'
        prompt=create(0,'STATIC',line,0x50000080,18,300,750,42,h,None,inst,None)
        label=create(0,'STATIC','已输入：0 / 6 位。按 Esc 或关闭取消。',0x50000080,18,352,750,38,h,None,inst,None)
        if not area or not prompt or not label:return False
        api(u,'ShowWindow',w.BOOL,hwnd,c.c_int)(h,5)
        api(u,'UpdateWindow',w.BOOL,hwnd)(h)
        # This window accepts keys only after *it* is actually foreground; no SendInput or global hook.
        if fg()==h:api(u,'SetFocus',hwnd,hwnd)(h)
        peek=api(u,'PeekMessageW',w.BOOL,c.POINTER(MSG),hwnd,w.UINT,w.UINT,w.UINT)
        dispatch=api(u,'DispatchMessageW',LP,c.POINTER(MSG))
        msg=MSG()
        while not rc.done and time.monotonic()<deadline and alive(h):
            if peek(c.byref(msg),h,0,0,1):dispatch(c.byref(msg))
            else:time.sleep(0.025)
        return bool(rc.done and rc.accepted and time.monotonic()<deadline)
    finally:
        if h and alive(h):destroy(h)
        unregister(classname,inst)
