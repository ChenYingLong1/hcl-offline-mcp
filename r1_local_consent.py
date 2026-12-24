"""One local ordinary-Windows approval for one explicit single-R1 request. No approval RPC/files."""
from contextlib import contextmanager, ExitStack
from contextvars import ContextVar
from datetime import datetime
import hashlib, ntpath, os, re, secrets, threading, time
from bounded import Refused, fixed_directory, plain, require

_ACTIVE=ContextVar('one_r1_operation',default=None)
_GATE=threading.Lock()
MCP_NAMES={'hcl_open_device_window','hcl_r1_smoke_run'}
_WAIT=65
_LIFE=155
_HEX=re.compile('[0-9a-f]{64}')
_TS=re.compile(r'^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3}) - HCL (topo[1-9][0-9]*) -\s*(?:INFO|WARNING|DEBUG): (.*)$')
_EVENTS=('netfile::import_net_file(', 'import_net_file, path', 'dynagen::open_config(', 'workspace 1205 ---', 'workspace--load_net_file')
_SEAL=object()

def active_for(local):return bool(getattr(local,'r1_local_approval_enabled',False))

def _purpose(n,a):
    if n=='hcl_open_device_window':
        kind=a.get('kind')
        require(kind in ('properties','cli'),'本机核验请求无效。')
        return ('只读探测' if a.get('probe_only') else '仅打开')+(' R1 属性窗口' if kind=='properties' else ' R1 CLI 窗口')
    if n=='hcl_r1_smoke_run':
        c=a.get('command','display interface brief')
        require(c in ('display interface brief','display version') and a.get('cli_mode','auto') in ('auto','observe_operator','loopback'),'固定只读查询或模式无效。')
        mode=a.get('cli_mode','auto')
        readback='通过绑定的 Oracle VM 读回预置内存' if mode=='loopback' else '属性读回'
        return '单台 R1 '+readback+'、启动、固定只读查询与关闭；命令 '+c+'；模式 '+mode
    raise Refused('不支持本机一次性核验的请求。')

def _norm(s):
    # Never canonicalize '..' into a pass, strip an ellipsis or normalize an alias.
    if not isinstance(s,str):return None
    s=s.strip()
    if len(s)>=2 and s[0]==s[-1]=='"':s=s[1:-1]
    s=s.replace('/','\\')
    if not re.fullmatch(r'[a-zA-Z]:\\[^\\].+',s) or '...' in s or '…' in s:return None
    parts=s[3:].split('\\')
    if any(not p or p in ('.','..') or p.rstrip(' .')!=p or any(c in p for c in ':*?"<>|\x00') for p in parts):return None
    return s.casefold()
def _events(raw):
    require(len(raw)<=512*1024 and (not raw or raw.endswith(b'\n')),'原生日志不完整、超限或正在写入；不授权。')
    # Structural markers are ASCII; decode only our narrow slice, never echo unrelated output.
    try: s=raw.decode('utf-8-sig')
    except UnicodeError:
        try:s=raw.decode('gb18030')
        except UnicodeError:raise Refused('原生日志编码无法确定。') from None
    return s.splitlines()
def loaded_epoch(lines,path,birth,wall):
    state=0; topo=None;when=0.0
    expected=_norm(path)
    require(expected is not None,"审批工程须为严格本机绝对 .net 路径。")
    for l in lines:
        m=_TS.match(l)
        if not m:continue
        body=m[3].strip(); low=body.lower()
        if not any(sym in low for sym in _EVENTS):continue
        try:t=datetime.strptime(m[1],'%Y-%m-%d %H:%M:%S,%f').timestamp()
        except ValueError:raise Refused('工程日志时间无效。') from None
        if t<birth:continue
        require(t<=wall+2,'工程日志与进程时间不一致。')
        if low.startswith('netfile::import_net_file(') and body.endswith(')'):
            state=1 if _norm(body[body.index('(')+1:-1])==expected else 0;topo=m[2]
        elif low.startswith('netfile.py: import_net_file, path = '):
            if (m[2]!=topo or _norm(body.split('=',1)[1])!=expected):state=0
        elif low.startswith('dynagen::open_config(') and body.endswith(')'):
            state=2 if state==1 and m[2]==topo and _norm(body[body.index('(')+1:-1])==expected else 0
        elif low.startswith('workspace 1205 --- '):
            state=3 if state==2 and m[2]==topo and _norm(body.split('---',1)[1])==expected else 0;when=t
        elif low.startswith('workspace--load_net_file'):
            # On 5.10.3 these four lines carry the local timestamp, not a project
            # path or a state string. A different format is not evidence for this build.
            step=re.fullmatch(r'workspace--load_net_file ([1-4])\s+(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)(?:[.,]\d{0,6})?',low)
            try:stamp=datetime.strptime(step[2],'%Y-%m-%d %H:%M:%S').timestamp() if step else None
            except ValueError:stamp=None
            if (not step or stamp is None or abs(t-stamp)>5 or m[2]!=topo or state!=int(step[1])+2):state=0
            else:state+=1
        else:state=0
    require(state==7,'本次 GUI 的原生日志未完整证明正在使用指定工程。')
    return topo,when

def startup_cursor(directory):
    """Capture EOF and file identity before the authorized NoAdmin launch; do not read history."""
    with fixed_directory(directory) as d:
        p=d.path/'HCL.log'
        try:st=p.lstat()
        except FileNotFoundError:return (None,0,time.time())
        plain(st);require(st.st_ino,'不能确定启动时日志的文件身份。')
        return (st,st.st_size,time.time())

class LogWatch:
    """Original log handle + current path identity + backward bytes anchor; no seeking into other logs."""
    def __init__(self,directory,path,gui_birth,cursor,stack):
        f=stack.enter_context(fixed_directory(directory))
        self.p=f.path/'HCL.log'
        plain(self.p.lstat())
        self.f=stack.enter_context(self.p.open('rb',buffering=0))
        a=os.fstat(self.f.fileno());plain(a)
        require(a.st_ino and os.path.samestat(a,self.p.lstat()),'不能确认原生日志的文件身份。')
        require(cursor and len(cursor)==3,'启动前没有日志起点，不能借用过去的工程记录。')
        st,start,captured=cursor
        self.st=a;self.pos=a.st_size;self.start=start
        if st is None:
            birth=getattr(a,'st_birthtime',a.st_ctime)
            require(start==0 and birth>=captured-0.01,'启动后的全新日志身份无法核验。')
        else:require(os.path.samestat(a,st),'启动后的日志已轮转，不能读取旧记录替代。')
        size=a.st_size-start
        require(0<size<=512*1024,'本次开启后的增量日志为空或超限；不访问此前内容。')
        self.f.seek(start);b=self.f.read(size);require(len(b)==size,'工程日志并发更新。')
        self.epoch=loaded_epoch(_events(b),path,(gui_birth-116444736000000000)/10_000_000,time.time())
        self.anchor=self.tail()
        self.check()
    def tail(self):
        n=min(self.pos-self.start,16384);self.f.seek(self.pos-n);b=self.f.read(n)
        require(len(b)==n,'原生日志截断。')
        return hashlib.sha256(b).digest()
    def check(self):
        st=self.p.lstat();plain(st)
        require(os.path.samestat(st,self.st) and self.pos<=st.st_size<=self.pos+128*1024
                and self.tail()==self.anchor,'原生日志已轮转、截断或改写。')
        if st.st_size!=self.pos:
            self.f.seek(self.pos); b=self.f.read(st.st_size-self.pos)
            require(len(b)==st.st_size-self.pos,'工程日志并发修改。')
            # Any fresh import/open/load line (including the same path) revokes this epoch.
            require(not any(any(m in l.casefold() for m in _EVENTS) for l in _events(b)),
                    '工程已重开/正在切换；须就当前代际重新确认。')
            self.pos=st.st_size;self.anchor=self.tail()

class DirWatch:
    def __init__(self,win,directory,stack):
        import ctypes as c
        from ctypes import wintypes as w
        self.win=win
        new=win.api(win.k,'FindFirstChangeNotificationW',w.HANDLE,w.LPCWSTR,w.BOOL,w.DWORD)
        self.h=new(str(directory),True,1|2|8|16)
        require(self.h and self.h!=c.c_void_p(-1).value,'无法监控当前工程的文件代际。')
        stack.callback(win.api(win.k,'FindCloseChangeNotification',w.BOOL,w.HANDLE),self.h)
    def check(self):
        require(self.win.wait_process(self.h)==258,'工程目录出现写入、改名或替换；之前批准作废。')

class Approval:
    """No persisted token. One in-memory request, same owner and thread only; failure permanently burns it."""
    def __init__(self,local,root,check,pair,monotonic=time.monotonic):
        self.local,self.root,self.observe,self.pair=local,root,check,pair
        self.clock=monotonic;self.thread=threading.get_ident();self.state='awaiting'
        self.deadline=self.clock()+_WAIT
        self.code=''.join(secrets.choice('0123456789') for _ in range(6))
        self.nonce=secrets.token_bytes(24)
    def burn(self):
        self.state='revoked';self.code=None;self.nonce=None
    def validate(self):
        try:
            require(self.thread==threading.get_ident() and self.state in ('awaiting','active') and self.clock()<self.deadline,
                    '此请求已过期、失效或被复制。')
            self.observe()
        except (KeyboardInterrupt,SystemExit):self.burn();raise
        except Exception:
            self.burn();raise Refused('本次工程、进程、窗口或文件代际已改变/不可验证。') from None
    def confirm(self,private_seal):
        require(private_seal is _SEAL and self.state=='awaiting','不得注入或重复提交本机确认。')
        self.validate();self.state='active';self.code=None;self.deadline=self.clock()+_LIFE
    def current(self,local,root):
        require(self.state=='active' and local is self.local and root==self.root,'无本请求的有效本机确认。')
        self.validate();return self.pair

def current_pair(local,root):
    from r1_session_scope import scoped_pair
    session_value=scoped_pair(local,root)
    if session_value is not None:return session_value
    if not active_for(local):return None
    a=_ACTIVE.get()
    require(a is not None,'请针对当前隔离 R1，从可信本机窗口完成一次性核验。')
    return a.current(local,root)

@contextmanager
def operation(root,local,name,args,catalog):
    if name=='hcl_r1_smoke_run' and args.get('cli_mode')=='loopback':
        require(getattr(local,'r1_session_root',None) is not None and getattr(local,'enable_r1_loopback',False),
                '本地控制台仅限明确启用的临时固定 R1 宿主会话，不使用调用方路径或其他终端。')
    if name in MCP_NAMES and (getattr(local,'r1_session_root',None) is not None or
            (active_for(local) and name=='hcl_open_device_window' and args.get('probe_only') is True)):
        from r1_session_scope import scope
        with scope(root,local,name,args,catalog) as verified_pair:
            yield verified_pair
        return
    if not active_for(local) or name not in MCP_NAMES:
        yield;return
    from r1_native_binding import PROJECT,DEVICE,MODEL,ARCHIVE,snapshot
    from device_window import Target
    from native_device_uia import native_session
    from local_hcl import GUI_SHA256
    from r1_local_consent_ui import approve_locally
    require((args.get('project'),args.get('archive_sha256'),args.get('device'))==(PROJECT,ARCHIVE,DEVICE)
            and _HEX.fullmatch(args.get('native_pair_sha256') or '') and local.platform=='nt'
            and local.profile=='noadmin' and local.gui_pin==GUI_SHA256
            and local.enable_device_windows and local.pending is not None
            and not getattr(local,'native_r1_pair_sha256',None),'一次性确认只限本次普通权限 HCL、固定单 R1 及调用方明确选择的当前指纹。')
    require(name!='hcl_r1_smoke_run' or getattr(local,'enable_r1_smoke',False),'固定 R1 演练未启用，不显示确认窗口。')
    purpose=_purpose(name,args)
    require(_GATE.acquire(blocking=False),'已有一项本地确认请求。')
    try:
        with ExitStack() as stack:
            dirname=stack.enter_context(fixed_directory(root/'staged'/PROJECT)).path
            win=local.backend
            require(win is not None,'尚无本服务启动并验证的 HCL。')
            dirt=DirWatch(win,dirname,stack)
            path,fields,pair=snapshot(root,catalog);caller=args['native_pair_sha256']
            require(pair==caller,'调用方给出的不是当前 .net 和 project.json 精确组合。')
            target=Target(PROJECT,DEVICE,MODEL,path,'properties',unique_project_directory=True,native_pair_sha256=pair)
            sess=stack.enter_context(native_session(local,target))
            sess.app_project()
            parent=local.pending; birth=local.gui_birth
            require(birth and birth[0]==sess.o.pid,'NoAdmin GUI 身份尚未核验。')
            sess.deadline=time.monotonic()+_WAIT+_LIFE+15
            log=LogWatch(local.install/'Log'/'HCLLog',path,birth[1],local.r1_log_cursor,stack)
            def observe():
                dirt.check();log.check()
                require(local.pending is parent and local.gui_birth==birth and sess.o.same_pid(sess.main) and sess.same(sess.root,sess.ui.ElementFromHandle(sess.main)) and
                        win.process_times(sess.o.proc)[0]==birth[1],'已绑定的 HCL GUI 或服务改变。')
                sess.app_project()
                p,f,v=snapshot(root,catalog)
                require((p,f,v)==(path,fields,pair),'绝对路径或精确文件指纹改变。')
                dirt.check();log.check()
            a=Approval(local,root,observe,pair)
            stack.callback(a.burn)
            a.validate()
            ok=approve_locally(sess.main,purpose,path,{**fields,'native_pair_sha256':pair,'gui_pid':birth[0],'gui_birth':birth[1]},a.code,a.deadline)
            require(ok,'未收到本机用户此次前台键盘确认；不操作设备。')
            a.confirm(_SEAL)
            # Only the normal HCL workspace must once again be foreground. No SetForegroundWindow.
            until=time.monotonic()+8
            while sess.o.fg()!=sess.main and time.monotonic()<until:time.sleep(.08)
            require(sess.o.fg()==sess.main,'请切回原 HCL 工作区后重新发起，当前确认不沿用。')
            a.validate()
            token=_ACTIVE.set(a)
            try:yield
            finally:_ACTIVE.reset(token)
    finally:_GATE.release()
