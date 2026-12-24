"""Private host integration. Nothing accepts an endpoint, pre-filled proof, process id, arbitrary path or command.
The host calls both hooks during the same approved startup; historical artifacts can never arm an endpoint.
"""
from __future__ import annotations
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
import hashlib, os, re, time, weakref
from dataclasses import dataclass
from .evidence import Blocked,need,Process,Scope,Sample,VMFacts,LOOP,validate_sample,verify_vbox,uuid_value,normpath,PROJECT,ARCHIVE
from .native_route import native_layout,native_route
from .win_tcp import table_pair
from . import collector_windows as W

_RUNS=weakref.WeakKeyDictionary()
START=re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3} - WARNING: SimwareWrapperRequestHandler do_simware_start\(\['1', '0'\]\)$")
def check_start(lines,h):
    starts=[l for l in lines if 'do_simware_start(' in l.casefold()]
    need(len(starts)==1 and START.fullmatch(starts[0]),'no_unique_new_native_R1_start')
    need(not any('do_simware_stop(' in l.casefold() or 'normal_close' in l.casefold() for l in lines),'R1_stopped_or_project_closed')
    i=lines.index(starts[0])
    tail=lines[i+1:]
    vm=[k for k,x in enumerate(tail) if x.endswith(' - INFO: SimwareVM start success')]
    topo=[k for k,x in enumerate(tail) if x.endswith(' - INFO: SimwareTopo startVM success')]
    need(len(vm)==len(topo)==1 and vm[0]<topo[0],'new_device_start_not_confirmed')
    bridges=[x for x in h if 'create_telnet_server success' in x.casefold()]
    need(len(bridges)==1 and starts[0][:23]<=tail[vm[0]][:23]<=tail[topo[0]][:23]<=bridges[0][:23],'no_current_post_start_bridge')

class Arm:
    def __init__(self,local,h,w):
        self.host=weakref.ref(local);self.h,self.w=h,w;self.launch=datetime.now();self.stamp=time.monotonic()
        self.before=None;self.failed=False;self.revoked=False;self.spent=False
    def guard(self):
        local=self.host();need(local is not None and not self.failed and not self.revoked,'old_or_revoked_R1_run')
        age=time.monotonic()-self.stamp
        need(0<=age<=8*60 and abs((datetime.now()-self.launch).total_seconds()-age)<2,'expired_or_changed_host_clock')
        need(local.r1_scope_live and local.pending is local.r1_scope_live.parent and
             local.r1_scope_live.generation,'no_verified_owned_single_R1_session')
        local.r1_scope_live.check(local.r1_session_root)
        return local

def before_hcl_start(local):
    try:
        from local_hcl import LocalHcl
        from single_r1_toolbar import WrapperCursor
        need(os.name=='nt' and type(local) is LocalHcl and local.r1_session_root is not None and
             local.pending is None and local not in _RUNS and local.gui_pin==W.G_SHA and local.profile=='noadmin'
             and local.enable_device_windows and local.enable_r1_loopback and not local.allow_uac_prompt,'native_host_not_armed')
        hst,hoff,when=local.r1_log_cursor
        wc=local.r1_wrapper_cursor
        need(isinstance(wc,WrapperCursor),'no_prelaunch_wrapper_bookmark')
        fn=W.user()+'-SimwareWrapper.log'
        need(wc.name in (None,fn) and abs(time.time()-when)<15 and abs(wc.captured-when)<8,'wrong_or_late_launch_bookmarks')
        h=W.bookmark_from_fixed(local.install/'Log'/'HCLLog'/'HCL.log',hst,hoff,when)
        w=W.bookmark_from_fixed(local.install/'Log'/'SimwareWrapperLog'/fn,wc.st,wc.offset,wc.captured)
        _RUNS[local]=Arm(local,h,w)
        return {'armed':True,'evidence':'log_bookmarks_only','network_io':False}
    except Blocked as e:return {'armed':False,'reason':str(e),'network_io':False}
    except Exception:return {'armed':False,'reason':'required_native_startup_evidence_missing','network_io':False}

def _site(local):
    from r1_native_binding import snapshot
    p,fields,pair=snapshot(local.r1_session_root)
    life=local.r1_scope_live
    need(life.generation[:3]==(p,pair,local.gui_birth) and os.path.normcase(p)==os.path.normcase(
         str(local.r1_session_root/'staged'/PROJECT/(PROJECT+'.net'))),'different_approved_project_generation')
    return p,pair

def _expected_cfg(vm,top):
    return Path.home()/'HCL VMs'/top/'device1'/(vm+'.vbox')

def before_r1_start(local,baseline):
    """Called by the in-process, read-back-verified native start action just before Invoke. No GUI operation here."""
    arm=None
    try:
        from single_r1_toolbar import is_local_power_baseline
        need(is_local_power_baseline(baseline),'real_toolbar_power_state_receipt_required')
        arm=_RUNS.get(local);need(arm and arm.before is None,'no_fresh_or_unique_prelaunch_bookmark')
        arm.guard();p,pair=_site(local);view,query=_scope(local)
        h,w=arm.h.fresh(),arm.w.fresh()
        need(not any('create_telnet_server success' in x.casefold() for x in h)
             and not any('do_simware_start(' in x.casefold() or 'do_simware_stop(' in x.casefold() for x in w),
             'prior_start_or_console_in_this_run')
        top,vm,cfg=native_layout(h,w,path=p,start=arm.launch,end=datetime.now())
        anchor=_expected_cfg(vm,top);need(normpath(str(anchor))==cfg,'native_vm_outside_approved_per_user_VM_directory')
        W.ensure_vbox_service();result=W.get_vm(vm,before=True)
        # Require a registered, positively poweroff machine; no automatic inference from absent disks.
        need(result is not None and result.get('VMState')=='poweroff' and W._cfg_matches(result.get('CfgFile'),anchor),'no_positive_poweroff_for_this_exact_R1')
        uid=W.cfg_uuid(anchor,vm);need(uuid_value(result['UUID'])==uid,'prestart_VM_UUID_disagrees')
        check_baseline(baseline,local,p,pair,uid,top,anchor,arm)
        arm.before=(len(h),len(w),p,pair,top,vm,cfg,uid,local.pending,local.gui_birth,view,query)
        return {'armed':True,'evidence':'verified_poweroff_exact_VM_before_native_start','network_io':False}
    except Blocked as e:
        if arm:arm.failed=True
        return {'armed':False,'reason':str(e),'network_io':False}
    except Exception:
        if arm:arm.failed=True
        return {'armed':False,'reason':'prestart_native_identity_not_confirmed','network_io':False}

def _scope(local):
    from r1_session_scope import _CALL,View
    v=_CALL.get()
    import threading
    need(type(v) is View and not v.closed and not v.readonly and v.thread==threading.get_ident() and
         v.operation=='hcl_r1_smoke_run' and v.cli_mode=='loopback' and v.local is local and
         v.root==local.r1_session_root and local.enable_r1_loopback and
         v.r1_command in ('display version','display interface brief'),'not_active_owned_R1_loopback_query_scope')
    return v,v.r1_command

def check_baseline(base,local,p,pair,uid,top,cfg,arm):
    from single_r1_toolbar import is_local_power_baseline
    need(is_local_power_baseline(base) and base.observed_state=='poweroff' and
         base.wrapper_open_cursor is local.r1_wrapper_cursor and base.gui_birth==local.gui_birth and
         base.topo==top and normpath(base.vm_file)==normpath(str(cfg)) and uuid_value(base.uuid)==uid and
         base.native_pair==pair and normpath(base.project_path)==normpath(p),'different_or_unsealed_poweroff_receipt')
    for mark,book in ((base.hcl_start,arm.h),(base.wrapper_start,arm.w)):
        need(book.st and mark.file_id==(book.st.st_dev,book.st.st_ino) and
             mark.end==book.cursor+book.size,'post_start_native_log_cursor_changed')

def powered_uart_modes(fields):
    found=[]
    for i in range(1,5):
        state=fields.get('uart'+str(i))
        mode=fields.get('uartmode'+str(i))
        if mode is not None:
            if mode not in ('disconnected','off'):
                need(isinstance(state,str) and re.fullmatch(r'0x[0-9a-fA-F]+,[0-9]+',state),
                     'UART_not_confirmed_enabled_for_exact_local_bridge')
            found.append(mode)
    return tuple(found)

class Source:
    def __init__(self,local,arm,query):
        self.local,self.arm,self.query=local,arm,query;self.resources=ExitStack();self.procs={};self.expected=None
        try:
            self._construct()
            self.expected=self._sample().scope
        except BaseException:
            self.resources.close();raise
    def close(self):self.resources.close()
    def _ongoing(self):
        l=self.arm.guard()
        check=self.arm.before
        view,query=_scope(l)
        need(view is check[10] and query==self.query==check[11],'different_smoke_call_or_fixed_query')
        need(l is self.local and check[8] is l.pending and check[9]==l.gui_birth and _site(l)==check[2:4],'launch_or_file_generation_changed')
        h,w=self.arm.h.fresh(),self.arm.w.fresh()
        check_start(w[check[1]:],h[check[0]:])
        route=native_route(h,w,path=check[2],start=self.arm.launch,end=datetime.now())
        need((route.vm,route.cfg)==(check[5],check[6]),'different_VM_after_start')
        return route
    def _native_process(self,pid,path,sha,parent=None):
        import psutil
        w=self.local.backend
        self.resources.enter_context(W.hold_image(path,sha));t=w.w
        h=w.api(w.k,'OpenProcess',t.HANDLE,t.DWORD,t.BOOL,t.DWORD)(0x00101000,False,pid)
        need(h,'unreadable_required_process')
        self.resources.callback(w.api(w.k,'CloseHandle',t.BOOL,t.HANDLE),h)
        born=w.process_times(h)[0]
        need(born and w.ordinary_process(h,pid) and w.live_image(h,pid,path,born),'native_process_token_image_or_lifetime_disagrees')
        W.same_account_session(pid)
        ppid=psutil.Process(pid).ppid()
        if parent:need(ppid==parent.pid and parent.born<=born,'wrong_native_dispatch_parent')
        result=Process(pid,born,str(path),sha,parent.tag if parent else (ppid,0))
        self.procs[pid]=(h,path,born,result)
        return result
    def _construct(self):
        r=self._ongoing();l=self.local
        # Every process is mapped from an OS PID + process birth or a singleton exact exe.
        gp,gb=l.gui_birth
        self.gui=self._native_process(gp,l.install/'SimwareClient.exe',W.G_SHA)
        need(self.gui.born==gb and self.gui.parent[0]==l.pending.pid and l.backend.direct_child_birth(l.pending,self.procs[gp][0],gp,self.gui.parent[0])==gb,'HCL_process_not_this_NoAdmin_child')
        self.resources.enter_context(W.hold_image(W.MANAGER,W.M_SHA))
        wp=W.known_by_name('SimwareWrapper.exe')
        need(len(wp)==1,'missing_or_ambiguous_Wrapper')
        self.wrapper=self._native_process(wp[0],l.install/'SimwareWrapper.exe',W.W_SHA,self.gui)
        vp=W.known_by_name('VBoxHeadless.exe');need(len(vp)==1,'cannot_isolate_one_exact_Oracle_VM_frontend')
        self.vm=self._native_process(vp[0],W.HEADLESS,W.V_SHA)
        ps,cs=table_pair(r.port)
        need(len(ps)==1 and ps[0].addr==LOOP and ps[0].state=='Listen' and not cs,'not_single_unused_loopback_listener')
        need(ps[0].pid in (self.gui.pid,self.wrapper.pid),'listener_owner_not_one_of_the_audited_HCL_images')
        self.bridge=self.procs[ps[0].pid][3]
        self.image_pins=tuple((p.path,p.digest) for p in (self.gui,self.wrapper,self.vm,self.bridge))
        self.epoch=hashlib.sha256(repr((l.gui_birth,self.arm.launch,self.arm.before[:8])).encode()).hexdigest()
    def _sample(self):
        r=self._ongoing();l=self.local;w=l.backend
        for pid,(h,path,born,_) in self.procs.items():
            need(w.ordinary_process(h,pid) and w.live_image(h,pid,path,born),'native_process_or_ordinary_token_replaced')
        _,_,p,pair,top,vm,cfg,uid,_,birth=self.arm.before[:10]
        vpath=_expected_cfg(vm,top)
        W.ensure_vbox_service();vf=W.get_vm(vm,manager_lease=True)
        need(vf['VMState']=='running' and W._cfg_matches(vf['CfgFile'],vpath) and
             W.cfg_uuid(vpath,vm)==uid and uuid_value(vf['UUID'])==uid,'wrong_or_stopped_VM')
        modes=powered_uart_modes(vf)
        arg=W.frontend_uuid(self.vm.pid)
        verify_vbox(r,vm,str(vpath),uid,arg,modes)
        need(not W.hcl_terminal_open(l,self.gui.pid,l.r1_scope_live.generation[3]),'another_HCL_window_or_terminal')
        sc=Scope(PROJECT,ARCHIVE,pair,p,self.epoch,uid,r,self.gui,self.wrapper,self.vm,self.bridge)
        return Sample(sc,VMFacts(vm,str(vpath),uid,arg,modes),True,True,False,(),(),True)
    def bound_and_unexpired(self):
        self.arm.guard();v,q=_scope(self.local)
        need(v is self.arm.before[10] and q==self.query,'query_scope_changed');return self.expected
    def sample_current(self):return self._sample()

def trusted_current_r1(host,query):
    from local_hcl import LocalHcl
    need(os.name=='nt' and type(host) is LocalHcl,'native_local_MCP_host_required')
    arm=_RUNS.get(host)
    need(arm and arm.before and not arm.failed and not arm.revoked,'no_current_verified_R1_poweroff_start_and_route')
    view,cmd=_scope(host);need(view is arm.before[10] and cmd==query==arm.before[11],'query_or_request_does_not_match_start')
    need(not arm.spent,'this_R1_command_was_already_attempted');arm.spent=True
    return Source(host,arm,query)
