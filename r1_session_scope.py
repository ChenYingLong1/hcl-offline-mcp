"""Bounded host opt-in for exactly one isolated local R1; no approval RPC, dialog, or HCL input."""
from contextlib import contextmanager,ExitStack
from contextvars import ContextVar
import os, pathlib, threading, time
from bounded import Refused,require,fixed_directory
from r1_local_consent import LogWatch,DirWatch,_HEX,_purpose
from r1_native_binding import PROJECT,DEVICE,MODEL,ARCHIVE,snapshot
from device_window import Stop,Target
from local_hcl import GUI_SHA256

LIMIT_SECONDS=600
STOPFILE='STOP-R1-SESSION'
_CALL=ContextVar('hcl_r1_scoped_call',default=None)
_GATE=threading.Lock()

def stop_marker(root):
    """Only a negative signal. No file format or untrusted text can grant a scope."""
    try:
        (root/STOPFILE).lstat()
    except FileNotFoundError:return False
    return True

class Lifetime:
    def __init__(self,local,parent,deadline):
        self.local=local;self.parent=parent;self.deadline=deadline
        self.lock=threading.RLock();self.dead=False;self.guard=None;self.generation=None
        self.original_node=None;self.thread=None
        self.expires=threading.Timer(max(0.,deadline-time.monotonic()),self.revoke)
        self.expires.daemon=True;self.expires.start()
    def revoke(self):
        with self.lock:
            self.dead=True
            if self.guard is not None:self.guard.close();self.guard=None
            # Do not release apartment-affine UIA references from the timer.
            self.expires.cancel()
    def baseline(self,root):
        require(not self.dead and self.local.r1_session_root==root and self.local.pending is self.parent
                and time.monotonic()<self.deadline and not stop_marker(root),
                '此宿主会话已撤回/超时/更换进程，不会自行恢复。')
    def check(self,root,record=None):
        with self.lock:
            try:
                self.baseline(root)
                if self.generation:
                    self.directory.check();self.log.check()
                    if record is not None:
                        p,pair,birth,s=record
                        require(self.thread==threading.get_ident() and
                                self.generation==(p,pair,birth,s.main) and s.same(self.original_node,s.root),
                                '已固定的窗口、精确工程文件或 GUI 身份改变。')
            except Exception:self.revoke();raise
    def bind(self,root,record,dirname):
        """The *startup flag* is the authority. Bind only on an actual non-probe request."""
        with self.lock:
            self.check(root,record)
            if self.generation:return
            p,pair,birth,s=record
            try:
                db=ExitStack()
                self.guard=db
                self.directory=DirWatch(self.local.backend,dirname,db)
                self.log=LogWatch(self.local.install/'Log'/'HCLLog',p,birth[1],self.local.r1_log_cursor,db)
                self.thread=threading.get_ident();self.original_node=s.root
                self.generation=(p,pair,birth,s.main)
                self.check(root,record)
            except Exception:self.revoke();raise


def start(local,pending):
    require(getattr(local,'r1_session_root',None) and getattr(local,'r1_scope_live',None) is None,
            '授权仅限本服务从零创建的一个 HCL GUI，重启后须另行明确选入。')
    local.r1_scope_live=Lifetime(local,pending,time.monotonic()+LIMIT_SECONDS)


class View:
    """Ephemeral capability; no reuse in another request, thread, or nested dispatch."""
    def __init__(self,local,root,pair,check,readonly):
        self.local,self.root,self.pair,self.check,self.readonly=local,root,pair,check,readonly
        self.thread=threading.get_ident();self.closed=False
    def current(self,local,root):
        require(not self.closed and self.thread==threading.get_ident() and local is self.local and root==self.root,
                '当前请求不具有设备绑定。')
        self.check();return self.pair

def scoped_pair(local,root):
    v=_CALL.get()
    if v is None:
        require(getattr(local,'r1_session_root',None) is None,'会话外不能取得用于设备操作的绑定。')
        return None
    return v.current(local,root)


@contextmanager
def scope(root,local,name,args,catalog):
    from native_device_uia import native_session
    readonly=(name=='hcl_open_device_window' and args.get('probe_only') is True)
    flag=getattr(local,'r1_session_root',None)
    require(flag is not None or (readonly and getattr(local,'r1_local_approval_enabled',False)),
            '没有普通本机操作者的会话许可。')
    require((args.get('project'),args.get('archive_sha256'),args.get('device'))==(PROJECT,ARCHIVE,DEVICE)
            and local.platform=='nt' and local.profile=='noadmin' and local.gui_pin==GUI_SHA256 and local.pending is not None
            and local.enable_device_windows and not getattr(local,'native_r1_pair_sha256',None),
            '此范围只接受本次普通权限启动的固定单 R1、零连线工程。')
    require(name!='hcl_r1_smoke_run' or getattr(local,'enable_r1_smoke',False),'该本机未启用单设备演练。')
    require('probe_only' not in args or type(args['probe_only']) is bool,'探测开关须为布尔值。')
    _purpose(name,args)
    require(flag is None or flag==root,'不能从设备调用重新选择宿主许可的绝对工作区。')
    life=getattr(local,'r1_scope_live',None) if flag is not None else None
    require(flag is None or life is not None,'本服务尚无亲自启动的 HCL 实例；不会接管既有窗口。')
    require(_GATE.acquire(blocking=False),'同一 R1 只允许顺序访问。')
    verified=False
    try:
        if life:life.check(root)
        with ExitStack() as st:
            dirname=st.enter_context(fixed_directory(root/'staged'/PROJECT)).path
            win=local.backend
            require(win is not None,'没有经过验证的 HCL 启动器。')
            dw=DirWatch(win,dirname,st)
            path,fields,pair=snapshot(root,catalog)
            exact=root/'staged'/PROJECT/(PROJECT+'.net')
            require(os.path.normcase(str(exact))==os.path.normcase(path),'本次文件绝对路径与固定工程不一致。')
            if 'native_pair_sha256' in args:
                expected=args['native_pair_sha256']
                require(isinstance(expected,str) and _HEX.fullmatch(expected) and expected==pair,'显式文件指纹不同，不会替换。')
            target=Target(PROJECT,DEVICE,MODEL,path,args.get('kind','properties'),unique_project_directory=True,native_pair_sha256=pair)
            s=st.enter_context(native_session(local,target));s.app_project()
            birth=local.gui_birth;parent=local.pending
            require(birth and birth[0]==s.o.pid,'当前窗口并非本次直接启动的 GUI。')
            s.deadline=time.monotonic()+155
            lw=LogWatch(local.install/'Log'/'HCLLog',path,birth[1],local.r1_log_cursor,st)
            record=(path,pair,birth,s)
            def observe():
                try:
                    require(local.pending is parent and local.gui_birth==birth and s.o.same_pid(s.main) and
                            win.process_times(s.o.proc)[0]==birth[1] and s.same(s.root,s.ui.ElementFromHandle(s.main)),
                            '本次 GUI 身份改变。')
                    dw.check();lw.check()
                    if life:life.check(root,record)
                    s.app_project()
                    require(snapshot(root,catalog)==(path,fields,pair),'当前 .net、元数据或设备集合发生变化。')
                    dw.check();lw.check()
                except Exception:
                    if life:life.revoke()
                    raise
            observe()
            if not readonly:
                require(life is not None,'仅探测不会授予设备操作权限。')
                life.bind(root,record,dirname);observe()
            v=View(local,root,pair,observe,readonly)
            v.operation=name;v.cli_mode=args.get('cli_mode','auto')
            v.r1_command=args.get('command','display interface brief') if name=='hcl_r1_smoke_run' else None
            token=_CALL.set(v);verified=True
            try:yield pair
            finally:
                v.closed=True;_CALL.reset(token)
    except Stop as ex:
        # Looking at another foreground app is not a changed HCL identity. This
        # request did nothing; do not renew time or skip the next full revalidation.
        if life and life.generation and not verified:
            if str(ex)=='not_hcl_foreground':life.check(root)
            else:life.revoke()
        raise
    except Exception:
        # Once any established identity cannot be proven, never silently rebind
        # it even if the old files reappear. Probe cannot create/refresh a grant.
        if life and life.generation and not verified:life.revoke()
        raise
    finally:_GATE.release()
