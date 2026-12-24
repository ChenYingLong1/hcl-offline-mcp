"""UIA toolbar power for the fixed, disposable single-R1 host session only.

Internal library, not an MCP operation. It never starts VBoxManage's VMs, opens
a socket, injects input, closes dialogs or grants consent. A request is not a
power readback. Uses 0.4.5's scoped_call + native snapshot file guards.
"""
from contextlib import ExitStack
from dataclasses import dataclass,field
from datetime import datetime
import ntpath
import os
from pathlib import Path
import re
import subprocess
import time
from uuid import UUID
from xml.etree import ElementTree

from bounded import fixed_directory, plain
from device_window import Stop, check
from native_device_uia import BUTTON, INVOKE, MENU, WINDOW, TREE_ITEM, explicit_models
from r1_native_binding import ARCHIVE, PROJECT, DEVICE, MODEL
from r1_local_consent import _norm
from r1_smoke import PRESET_MB

PREFIX = 'MainWindow.centralWidget.frameTitleBar.frameTopToolBar.frameTitleTool.'
IDS = {'start': PREFIX+'toolButtonStartAll', 'stop': PREFIX+'toolButtonStopAll'}
TOPO = r'topo[1-9][0-9]{0,5}'
STAMP = re.compile(r'^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3}) - (.*)$')
OWNER = re.compile(r"WARNING: SimwareTopo __init__, TopoName is ("+TOPO+
                   r"), TopoPath is '([^']+)', TopoUDPPort is [0-9]+")
NODE = re.compile(r"WARNING: SimwareWrapperRequestHandler do_simware_create\(\['R1', '1', '0', '2100', '384', '600',")
VMFILE = re.compile(r'INFO: SimwareVM clone, strSettingFile = "([^"]+)"')
POWER = re.compile(r"WARNING: SimwareWrapperRequestHandler do_simware_(start|stop)\(\['1'(?:, '[0-9]+')*\]\)")
CLOSED = re.compile(r'(?:SimwareWrapperRequestHandler\s+mcpflowr1.*normal_close|ClearTopoInfo\s+mcpflowr1\b)',re.I)

def _purpose_ok(v,command):
    return (v is not None and getattr(v,'operation',None)=='hcl_r1_smoke_run' and
            getattr(v,'cli_mode',None)=='loopback' and command in ('display interface brief','display version') and
            getattr(v,'r1_command',None)==command)

def _host_view(local,root,runtime,*,command=None,expected_view=None,expected_tree=None):
    from local_hcl import GUI_SHA256
    from r1_session_scope import _CALL
    v=_CALL.get(); s=runtime.s;t=runtime.original
    check(os.name=='nt' and v is not None and not v.readonly and not v.closed and
          v is expected_view and _purpose_ok(v,command) and getattr(local,'enable_r1_loopback',False) and
          local.r1_session_root==root and
          local.r1_scope_live is not None and local.enable_r1_smoke and local.enable_device_windows and
          local.profile=='noadmin' and local.gui_pin==GUI_SHA256,'no_scoped_smoke_permission')
    pair=v.current(local,root)
    check((t.project,t.name,t.model)==(PROJECT,DEVICE,MODEL) and t.unique_project_directory
          and t.native_pair_sha256==pair and _norm(t.path) and _norm(t.path)==_norm(str(root/'staged'/PROJECT/(PROJECT+'.net')))
          and local.gui_birth[0]==s.o.pid,'wrong_isolated_target')
    life=local.r1_scope_live
    life.check(root,(t.path,pair,local.gui_birth,s))
    runtime.check_files()      # snapshot -> original archive, sole R1, MSR36-20, zero links
    s.app_project()
    check(s.qt_r1_session() and s.o.fg()==s.main and s.o.enabled(s.main) and
          not any(s.o.visible(h) and s.o.owned(h,s.main) for h in s.o.handles()) and
          not s.menu_roots(),'wrong_or_modal_workspace')
    tree,_,state=_check_live_tree(s,expected_tree)
    return life,tree,state

def _check_live_tree(s,expected_tree=None):
    # Only the fixed, already-bound toolbar cycle uses a fresh direct row here. Qt
    # recreates virtual row proxies; a row will never be the recipient of Invoke.
    # Keep the real tree identity stable. The separate properties/menu path still
    # requires its original leaf identity and never gets this proof.
    s.identity_gate='toolbar_topology_unverified'
    s.model_source='not_observed'
    check(s.qt_r1_session(),'wrong_or_modal_workspace')
    rows=[e for e in s.walk(s.root,stop=(MENU,WINDOW)) if s.qt_instance_tree(e)]
    check(len(rows)==1 and s.qt_ancestor_gate(rows[0])=='ok','not_single_live_r1')
    tree=rows[0]
    check(expected_tree is None or s.same(tree,expected_tree),'live_r1_tree_replaced')
    gate,row=s.unique_qt_child(tree)
    check(gate=='ok' and row is not None and row.CurrentProcessId==s.o.pid and row.CurrentName==DEVICE and
          row.CurrentControlType==TREE_ITEM and s.same(s.parent(row),tree) and s.qt_ancestor_gate(row)=='ok'
          and s.named_scope(row),
          'unavailable_single_live_r1')
    fields=(row.CurrentItemType,row.CurrentHelpText,row.CurrentItemStatus)
    facts=explicit_models(row.CurrentName,fields,s.t)
    check(not facts or facts=={MODEL},'current_r1_model_conflicts')
    model=re.compile(r'(?:(?:model|device model|type|device type|型号|设备型号|类型|设备类型)\s*[:：=]\s*)?'+re.escape(MODEL),re.I)
    status=re.compile(r'(?:(?:state|status|device state|状态|设备状态)\s*[:：]\s*)?(running|started|stopped|已启动|运行中|正在运行|已停止|已关闭)',re.I)
    check(not any((getattr(row,k,'') or '').strip() for k in ('CurrentAriaRole','CurrentAriaProperties')) and
          all(not line.strip() or model.fullmatch(line.strip()) or status.fullmatch(line.strip())
              for field in fields for line in (field or '').splitlines()),'unexpected_live_r1_metadata')
    s.identity_gate='bound_unique_r1_toolbar'
    s.model_source='native_file_model_and_current_single_R1_tree'
    # Distinguish genuinely absent UI state from contradictory state text. The
    # latter can never grant a new Invoke. Post-request evidence may settle
    # later than the GUI; it is checked independently via logs and Oracle VM.
    states={'stopped' if match[1].casefold() in ('stopped','已停止','已关闭') else 'running'
            for field in fields for line in (field or '').splitlines()
            if (match:=status.fullmatch(line.strip()))}
    state='conflict' if len(states)>1 else next(iter(states),None)
    return tree,row,state

def _button(s,kind):
    check(kind in IDS,'unknown_power_request')
    matches=[e for e in s.walk(s.root,stop=(MENU,WINDOW)) if e.CurrentAutomationId==IDS[kind]]
    check(len(matches)==1,'missing_or_duplicate_toolbar_button')
    e=matches[0]
    check(e.CurrentControlType==BUTTON and e.CurrentProcessId==s.o.pid and e.CurrentIsEnabled
          and not e.CurrentIsOffscreen and s.qt_ancestor_gate(e)=='ok','wrong_or_disabled_toolbar_button')
    try:
        p=e.GetCurrentPattern(INVOKE)
        invoke=p.QueryInterface(s.ty.IUIAutomationInvokePattern).Invoke if p else None
    except Exception:invoke=None
    check(callable(invoke),'no_targeted_invoke_pattern')
    return e,invoke

def _events(data,birth):
    try: text=data.decode('utf-8-sig')
    except UnicodeError:text=data.decode('gb18030')
    check(not text or text.endswith('\n'),'incomplete_native_log')
    events=[]
    for line in text.splitlines():
        m=STAMP.fullmatch(line)
        if not m:continue
        ts=datetime.strptime(m[1],'%Y-%m-%d %H:%M:%S,%f').timestamp()
        if ts<birth:continue
        check(ts<=time.time()+2,'native_log_clock_mismatch')
        events.append((ts,m[2]))
    return events

@dataclass(frozen=True)
class Binding:
    topo:str
    first:float
    clone:float
    cfg:str

def _binding(events,project_dir,profile):
    records=[(i,t,m) for i,(t,line) in enumerate(events) if (m:=OWNER.fullmatch(line))]
    check(len(records)==1 and _norm(project_dir) and _norm(records[0][2][2])==_norm(project_dir),'wrong_or_mixed_wrapper_epoch')
    idx,t,m=records[0];topo=m[1];items=events[idx+1:]
    check(not any(CLOSED.search(row) for _,row in items),'wrapper_epoch_closed')
    creates=[(i,row) for i,(_,row) in enumerate(items) if 'SimwareWrapperRequestHandler do_simware_create(' in row]
    check(len(creates)==1 and NODE.match(creates[0][1]),'ambiguous_or_foreign_device')
    expected=ntpath.join(profile,'HCL VMs',topo,'device1',topo+'-device1.vbox')
    cfgs=[(n,ts,c[1]) for n,(ts,row) in enumerate(items) if (c:=VMFILE.fullmatch(row))]
    check(len(cfgs)==1 and cfgs[0][0]>creates[0][0] and _norm(expected) and _norm(cfgs[0][2])==_norm(expected),'wrong_vm_clone')
    return Binding(topo,t,cfgs[0][1],_norm(expected))

def _uid(v):
    check(isinstance(v,str),'bad_uuid')
    try:u=UUID(v.strip('{}'))
    except (ValueError,TypeError):raise Stop('bad_uuid') from None
    check(u.int!=0,'bad_uuid')
    return str(u)

def _xml_vm(data,b):
    check(b'<!DOCTYPE' not in data.upper() and b'<!ENTITY' not in data.upper() and len(data)<=512*1024,'invalid_vbox_xml')
    try:
        root=ElementTree.fromstring(data); machines=root.findall('{http://www.virtualbox.org/}Machine')
        check(len(machines)==1 and machines[0].get('name')==b.topo+'-device1','wrong_vbox_xml')
        return _uid(machines[0].get('uuid'))
    except (ElementTree.ParseError,ValueError):raise Stop('invalid_vbox_xml') from None

def _vm_info(data,b,uid):
    check(isinstance(data,str) and len(data)<=1024*1024,'invalid_vm_query')
    vals={}
    for row in data.splitlines():
        k,_,v=row.partition('=')
        if k not in ('name','UUID','CfgFile','VMState','memory'):continue
        check(k not in vals,'ambiguous_vm_query')
        if k=='memory':
            check(re.fullmatch(r'[1-9][0-9]{0,5}',v),'invalid_vm_memory')
            vals[k]=int(v)
        else:
            check(len(v)>=2 and v[0]==v[-1]=='"','ambiguous_vm_query')
            vals[k]=v[1:-1]
    path=vals.get('CfgFile','')
    # VBox 6.0 prints machine-readable strings with escaped backslashes.
    if chr(92)*2 in path:path=path.replace(chr(92)*2,chr(92))
    check(_norm(path)==b.cfg and vals.get('name')==b.topo+'-device1' and _uid(vals.get('UUID'))==uid,
          'vm_query_binding_changed')
    state=vals.get('VMState')
    check(state in ('poweroff','running','starting','stopping'),'unexpected_vmstate')
    check('memory' in vals,'missing_vm_memory')
    return state,vals['memory']

def _power_history(rows,b):
    """Native dispatch context + explicit id + same project's actual acknowledgement.
    Generic 'VM start success'/'stopVM' has no node identity and is ignored.
    """
    header=re.compile(r"INFO: handle_one_request ([^,]{1,70}), command is 'do_simware_([A-Za-z_0-9]+)'\.")
    reply=re.compile(r"INFO: SimwareWrapperRequestHandler ([^ ]+) send_reply\(done=1, errorCode=100, parameters=None\)")
    current=None;pending=False;ops=[];acked=[]
    for ts,line in rows:
        if ts<b.clone:continue
        if h:=header.fullmatch(line):
            check(not pending,'overlapping_or_unacked_power_dispatch')
            current=(h[1].casefold(),h[2]);continue
        if line.startswith(('WARNING: SimwareWrapperRequestHandler do_simware_start(',
                            'WARNING: SimwareWrapperRequestHandler do_simware_stop(')):
            op=POWER.fullmatch(line)
            check(op is not None and not pending and current==(PROJECT.casefold(),op[1]),
                  'unattributed_or_foreign_power_dispatch')
            ops.append(op[1]);pending=True;continue
        if pending and ' send_reply(' in line:
            a=reply.fullmatch(line)
            check(a and a[1].casefold()==PROJECT.casefold(),'unverified_power_reply')
            acked.append(current[1]);pending=False;current=None
    return ops.count('start'),ops.count('stop'),tuple(acked)

def _route(rows,topo):
    needle=re.compile(r'HCL '+topo+r' -\s*INFO: create_telnet_server success strPipeName:'
        +re.escape(r'\\.\pipe'+'\\'+topo+'-device1')+r', telnet_port:([1-9]\d{0,4})\)')
    result=[(ts,int(m[1])) for ts,row in rows if (m:=needle.fullmatch(row))]
    check(len(result)<=1 and (not result or 1024<=result[0][1]<=65535),'ambiguous_native_bridge')
    return result[0] if result else None

@dataclass(frozen=True)
class Observation:
    binding:Binding
    uuid:str
    state:str
    starts:int
    stops:int
    bridge:tuple|None
    memory_mb:int
    acknowledgements:tuple=()

@dataclass(frozen=True)
class WrapperCursor:
    name:str|None
    st:object
    offset:int
    captured:float

def _wrapper_names(d):
    return [x for x in d.names() if re.fullmatch(r'[^\\/:]{1,128}-SimwareWrapper\.log',x,re.I)]

def startup_wrapper_cursor(directory):
    """Called once *before* the authorized HCL launch. Examine file metadata only, never old log bytes."""
    with fixed_directory(directory) as d:
        names=_wrapper_names(d)
        check(len(names)<=1,'ambiguous_wrapper_log')
        if not names:return WrapperCursor(None,None,0,time.time())
        stat=(d.path/names[0]).lstat();plain(stat)
        check(stat.st_ino and stat.st_size>=0,'wrapper_identity_unavailable')
        return WrapperCursor(names[0],stat,stat.st_size,time.time())

def _cursor_start(cursor,name,stat,birth):
    check(type(cursor) is WrapperCursor and cursor.captured<=birth+0.01 and stat.st_ino,'missing_prelaunch_wrapper_cursor')
    if cursor.st is None:
        check(cursor.name is None and cursor.offset==0 and
              getattr(stat,'st_birthtime',stat.st_ctime)>=cursor.captured-.01,'old_file_not_captured')
    else:
        check(cursor.name==name and os.path.samestat(cursor.st,stat) and
              cursor.offset==cursor.st.st_size and 0<=cursor.offset<=stat.st_size,'wrapper_rotated_or_truncated')
    return cursor.offset

_BASELINE=object()
@dataclass(frozen=True)
class FileMark:
    file_id:tuple
    end:int

@dataclass(frozen=True)
class PowerBaseline:
    project_path:str
    native_pair:str
    gui_birth:tuple
    topo:str
    vm_file:str
    uuid:str
    observed_state:str
    wrapper_open_cursor:WrapperCursor
    hcl_start:FileMark
    wrapper_start:FileMark
    _seal:object=field(default=None,repr=False)

def is_local_power_baseline(x):
    return type(x) is PowerBaseline and x._seal is _BASELINE

def _service_fact(exe,W,ps,session_id):
    # Do not let a read-only VBoxManage command become the action that starts the service or activates another backend.
    W.ensure_vbox_service()
    ids=W.known_by_name('VBoxSVC.exe')
    manager=_norm(str(exe))
    expected_service=_norm(ntpath.join(ntpath.dirname(str(exe)),'VBoxSVC.exe'))
    check(len(ids)==1 and manager and expected_service and _norm(str(W.MANAGER))==manager,'no_unique_running_Oracle_service')
    proc=ps.Process(ids[0]);caller=ps.Process()
    user=caller.username();pid=proc.pid; born=proc.create_time(); ss=session_id(pid)
    check(user and proc.username().casefold()==user.casefold() and ss==session_id(caller.pid)
          and _norm(proc.exe())==expected_service and proc.is_running(),
          'no_current_user_Oracle_service')
    return (pid,born,ss)

def _session_id(pid):
    import ctypes as c
    from ctypes import wintypes as w
    f=c.WinDLL('kernel32',use_last_error=True).ProcessIdToSessionId
    f.argtypes=[w.DWORD,c.POINTER(w.DWORD)];f.restype=w.BOOL
    sid=w.DWORD()
    check(f(pid,c.byref(sid)),'cannot_verify_Oracle_service_session')
    return sid.value

class _WinReader:
    """Reads one fixed host native log, one VM XML and one read-only Oracle query. No RPC input paths."""
    def __init__(self,local,runtime,life,stack):
        from consent_path import safe_for_consent
        import ctypes as c
        from ctypes import wintypes as w
        self.io,self.life=runtime,life
        known=local.backend.api(local.backend.shell,'SHGetFolderPathW',c.c_long,w.HWND,c.c_int,w.HANDLE,w.DWORD,w.LPWSTR)
        def folder(id):
            buf=c.create_unicode_buffer(260);check(known(None,id,None,0,buf)==0,'missing_system_folder')
            return Path(buf.value)
        self.executable=folder(0x26)/'Oracle'/'VirtualBox'/'VBoxManage.exe'
        check(safe_for_consent(local.backend,self.executable),'oracle_program_files_unverified')
        from r1_loopback import collector_windows as W
        import psutil
        self.W,self.ps=W,psutil
        self.service=_service_fact(self.executable,W,psutil,_session_id)
        self.profile=str(folder(0x28));self.project_dir=ntpath.dirname(runtime.original.path)
        self.birth=(local.gui_birth[1]-116444736000000000)/10000000
        self.hlog=life.log
        base=stack.enter_context(fixed_directory(local.install/'Log'/'SimwareWrapperLog'))
        names=_wrapper_names(base)
        check(len(names)==1,'ambiguous_wrapper_log')
        self.wpath=base.path/names[0]; plain(self.wpath.lstat())
        self.wrapper=stack.enter_context(self.wpath.open('rb',buffering=0)); self.ws=os.fstat(self.wrapper.fileno())
        self.wcur=getattr(local,'r1_wrapper_cursor',None)
        self.base=_cursor_start(self.wcur,names[0],self.ws,self.birth)
        self.gui_birth=local.gui_birth
        self.anchored_end=None;self.anchor=None
        check(self.ws.st_ino and os.path.samestat(self.wpath.lstat(),self.ws),'wrapper_log_changed')
    def baseline(self,seen):
        check(seen.state=='poweroff' and seen.starts==seen.stops==0 and not seen.bridge and
              not seen.acknowledgements and seen.memory_mb==PRESET_MB and
              self.anchored_end is not None,'invalid_prestart_baseline')
        def fid(st): return (st.st_dev,st.st_ino)
        return PowerBaseline(self.io.original.path,self.io.original.native_pair_sha256,self.gui_birth,
                seen.binding.topo,seen.binding.cfg,seen.uuid,seen.state,self.wcur,
                FileMark(fid(self.hlog.st),self.hlog.pos),FileMark(fid(self.ws),self.base+self.anchored_end),_BASELINE)
    def observe(self):
        from hashlib import sha256
        self.hlog.check(); file=self.hlog.f; file.seek(self.hlog.start)
        hdata=file.read(self.hlog.pos-self.hlog.start)
        st=self.wpath.lstat();plain(st)
        n=st.st_size-self.base
        check(os.path.samestat(st,self.ws) and st.st_size>=self.ws.st_size and 0<=n<=768*1024,'wrapper_log_rotated_or_large')
        self.wrapper.seek(self.base);wdata=self.wrapper.read(n)  # never read a byte before the prelaunch cursor
        check(len(wdata)==n and os.path.samestat(self.wpath.lstat(),st),'wrapper_log_changed')
        if self.anchored_end is not None:
            check(len(wdata)>=self.anchored_end and sha256(wdata[:self.anchored_end]).digest()==self.anchor,
                  'wrapper_log_rewritten')
        self.anchored_end=len(wdata);self.anchor=sha256(wdata).digest()
        wl=_events(wdata,self.birth);hl=_events(hdata,self.birth)
        b=_binding(wl,self.project_dir,self.profile)
        check(b.topo==self.hlog.epoch[0],'hcl_wrapper_different_topology')
        check(not any('RequestHandler mcpflowr1 final finish' in line for _,line in hl),'hcl_epoch_closed')
        cfg=Path(b.cfg)
        with fixed_directory(cfg.parent) as d:data=d.read(cfg.name,512*1024)[0]
        uid=_xml_vm(data,b)
        kwargs=dict(stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=4,
                    cwd=self.executable.parent,creationflags=subprocess.CREATE_NO_WINDOW)
        with self.W.hold_image(self.executable,self.W.M_SHA):
            check(self.service==_service_fact(self.executable,self.W,self.ps,_session_id),'current_Oracle_service_replaced')
            query=subprocess.run([str(self.executable),'showvminfo',uid,'--machinereadable'],**kwargs)
            check(self.service==_service_fact(self.executable,self.W,self.ps,_session_id),'current_Oracle_service_replaced')
        check(query.returncode==0,'vm_query_unavailable')
        try:out=query.stdout.decode('utf8')
        except UnicodeError:out=query.stdout.decode('mbcs')
        state,memory_mb=_vm_info(out,b,uid)
        ns,np,acks=_power_history(wl,b)
        return Observation(b,uid,state,ns,np,_route(hl,b.topo),memory_mb,acks)

_LIVE=object()

class _Turn:
    def __init__(self,s,guard,reader,*,clock=time.monotonic,sleep=time.sleep,seal=None,before_start_observer=None):
        self.before_start_observer=before_start_observer
        self.live=seal is _LIVE
        self.s,self.guard,self.reader,self.clock,self.sleep=s,guard,reader,clock,sleep
        self.started=None;self.sent_start=False;self.sent_stop=False;self.closed=False
    def power(self,kind):
        # Mark *before* COM invocation; a late COM error can still have delivered the request.
        r=dict(status='blocked',reason='',requested=False,no_retry=False,runtime_verified=False,action=kind,
               evidence='native_windows' if self.live else 'synthetic_test_double',
               topology_icon_verified=False,cli_verified=False,console_port_closure_verified=False,
               invoke_outcome='not_requested',observed_memory_mb=None,initial_state=None)
        try:
            check(not self.closed and kind in IDS,'turn_closed_or_bad_request')
            check((kind=='start' and not self.sent_start) or (kind=='stop' and self.started and not self.sent_stop),
                  'already_requested_or_not_owned')
            ui_before=self.guard()
            before=self.reader.observe()
            if kind=='start':
                r['initial_state']=before.state
                check(before.state=='poweroff' and before.starts==before.stops==0 and before.bridge is None and
                      not before.acknowledgements,'not_clean_powered_off_r1')
                r['observed_memory_mb']=before.memory_mb
                check(before.memory_mb==PRESET_MB,'configured_memory_mismatch')
            else:check(before==self.started,'not_our_same_running_device')
            expected_ui='stopped' if kind=='start' else 'running'
            def confirm_ui(state):
                check(state in (None,expected_ui),'contradictory_live_r1_power_state')
            def pre_guard():confirm_ui(self.guard())
            confirm_ui(ui_before)
            first,_=_button(self.s,kind)
            pre_guard()
            check(self.reader.observe()==before,'native_state_changed_before_request')
            if kind=='start' and self.before_start_observer is not None:
                self.before_start_observer(self.reader.baseline(before))
                pre_guard()
                check(self.reader.observe()==before,'native_state_changed_during_bookmark')
            pre_guard()
            second,method=_button(self.s,kind)
            check(self.s.same(first,second),'toolbar_changed')
            pre_guard()
            if kind=='start':self.sent_start=True
            else:self.sent_stop=True
            r.update(status='requested_unverified',requested=True,no_retry=True)
            try:
                method()
                r['invoke_outcome']='returned'
            except Exception:
                # COM may time out *after* HCL acted; also possible it never did.
                # Do not issue a second Invoke or infer ownership. Only the same
                # bounded, post-request native evidence can settle this outcome.
                r['invoke_outcome']='provider_exception'
            deadline=self.clock()+18
            stable=None
            while self.clock()<deadline:
                self.guard();after=self.reader.observe()
                check((before.binding,before.uuid)==(after.binding,after.uuid),'vm_replaced')
                check(after.memory_mb==before.memory_mb,'configured_memory_changed')
                if kind=='start':
                    ok=after.state=='running' and (after.starts,after.stops)==(1,0) and after.bridge is not None and after.acknowledgements==('start',)
                else:
                    ok=after.state=='poweroff' and (after.starts,after.stops)==(1,1) and after.bridge==before.bridge and after.acknowledgements==('start','stop')
                if ok and stable==after:
                    self.guard()
                    check(self.clock()<deadline,'state_readback_not_verified')
                    if kind=='start':self.started=after
                    reason=('native_vm_and_hcl_readback_after_invoke_exception' if r['invoke_outcome']=='provider_exception' else
                            'native_vm_and_hcl_readback')
                    r.update(status='verified' if self.live else 'simulated',reason=reason,runtime_verified=self.live)
                    return r
                stable=after if ok else None
                self.sleep(.18)
            raise Stop('state_readback_not_verified')
        except Stop as err:r['reason']=str(err)
        except Exception:r['reason']='scoped_readback_or_provider_failed'
        return r

def bind_toolbar_in_smoke(root,local,io,stack:ExitStack,*,command=None,before_start_observer=None):
    """Requires dispatch scope.View.operation set by trusted host to its actual operation (not an MCP arg).
    Missing operation, collector, role, UID, current data or Invoke -> no UI action; no fallback to coordinates.
    Hold stack around *both* start + stop. A separately indicated TCP adapter must verify CLI and port closure.
    """
    from r1_session_scope import _CALL
    owner=_CALL.get()
    tree=None;life=None
    def guard():
        nonlocal life,tree
        life,tree,state=_host_view(local,root,io,command=command,expected_view=owner,expected_tree=tree)
        return state
    guard();turn=_Turn(io.s,guard,_WinReader(local,io,life,stack),seal=_LIVE,
                            before_start_observer=before_start_observer)
    def close():turn.closed=True
    stack.callback(close)
    return turn
