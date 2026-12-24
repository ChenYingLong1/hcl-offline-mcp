"""No Windows or HCL operations. Observed toolbar excerpt below is separately identified."""
from dataclasses import replace
from types import SimpleNamespace as N
import unittest
from unittest.mock import patch
from single_r1_toolbar import (IDS,Binding,Observation,_Turn,_binding,_button,_vm_info,
    _xml_vm,_route,_power_history,_host_view,_check_live_tree,_service_fact,_cursor_start,_purpose_ok,WrapperCursor,startup_wrapper_cursor,is_local_power_baseline,PowerBaseline,Stop,BUTTON,INVOKE)
# Stable control IDs observed in HCL 5.10.3, reproduced here in a synthetic fixture.
DEDICATED_CAPTURE=((27,'button','MainWindow.centralWidget.frameTitleBar.frameTopToolBar.frameTitleTool.toolButtonStartAll'),
                   (28,'button','MainWindow.centralWidget.frameTitleBar.frameTopToolBar.frameTitleTool.toolButtonStopAll'))
ROOT=r'C:\Users\Fixture\HclDemo\staged\MCPFlowR1'
PROFILE=r'C:\Users\Fixture'
CF=PROFILE+r'\HCL VMs\topo1\device1\topo1-device1.vbox'
UID='10203040-0111-4222-a333-999999999999'
TS=1.
def rows():
    return [(TS,f"WARNING: SimwareTopo __init__, TopoName is topo1, TopoPath is '{ROOT}', TopoUDPPort is 10000"),
            (2.,"WARNING: SimwareWrapperRequestHandler do_simware_create(['R1', '1', '0', '2100', '384', '600', 'fixture'])"),
            (3.,f'INFO: SimwareVM clone, strSettingFile = "{CF}"')]
def xml():
    return f'<?xml version="1.0"?><!-- VirtualBox generated file --><VirtualBox xmlns="http://www.virtualbox.org/"><Machine uuid="{{{UID}}}" name="topo1-device1"/></VirtualBox>'.encode()
class RecordedWindowsNames(unittest.TestCase):
    def test_observed_names_and_roles_only_not_pattern_or_invocation(self):
        self.assertEqual(tuple(IDS[k] for k in ('start','stop')),tuple(x[2] for x in DEDICATED_CAPTURE))
        self.assertEqual(tuple(x[1] for x in DEDICATED_CAPTURE),('button','button'))
        self.assertTrue(all(len(x)==3 for x in DEDICATED_CAPTURE))

class OfflineBinding(unittest.TestCase):
    def setUp(self):self.b=_binding(rows(),ROOT,PROFILE)
    def test_recover_single_bound_clone(self):
        self.assertEqual((self.b.topo,self.b.cfg),('topo1',CF.lower()))
        self.assertEqual(_xml_vm(xml(),self.b),UID)
    def test_wrong_root_device_duplicate_or_reused_rejected(self):
        for r in ([*rows(),rows()[0]],rows()[1:],rows()[0:2],
                  [rows()[0],(2.,rows()[1][1].replace('R1','R11')),rows()[2]],
                  [*rows(),(4.,'INFO: ClearTopoInfo mcpflowr1 delete dictionary')],
                  [*rows(),rows()[1]],[*rows(),rows()[2]],
                  [rows()[0],rows()[1],(3.,rows()[2][1].replace('topo1\\device1','topo9\\device1'))]):
            with self.subTest(r=r),self.assertRaises(Stop):_binding(r,ROOT,PROFILE)
        with self.assertRaises(Stop):_binding(rows(),ROOT+'x',PROFILE)
    def test_wrong_model_board_or_memory_rejected(self):
        for old,new in (('2100','9999'),('384','128'),("'0', '2100'","'2', '2100'")):
            r=rows();r[1]=(2.,r[1][1].replace(old,new))
            with self.assertRaises(Stop):_binding(r,ROOT,PROFILE)
    def test_prelaunch_wrapper_cursor_metadata_only(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import os,time
        with TemporaryDirectory() as tmp:
            d=Path(tmp);f=d/'user-SimwareWrapper.log';f.write_bytes(b'OLD PRIVATE DATA\n')
            with patch.object(Path,'open',side_effect=AssertionError('must not read log')):
                cur=startup_wrapper_cursor(d)
            self.assertEqual(cur.offset,17)
            with f.open('ab') as a:a.write(b'new\n')
            end=_cursor_start(cur,f.name,f.stat(),time.time()+.05)
            with f.open('rb') as a:a.seek(end);self.assertEqual(a.read(),b'new\n')
            f.write_bytes(b'x')
            with self.assertRaises(Stop):_cursor_start(cur,f.name,f.stat(),time.time()+.1)
            with self.assertRaises(Stop):_cursor_start(None,f.name,f.stat(),time.time()+.1)
            newer=replace(cur,captured=time.time()+20)
            with self.assertRaises(Stop):_cursor_start(newer,f.name,f.stat(),time.time())
            stat=f.stat();absent=WrapperCursor(None,None,0,stat.st_ctime+1.0)
            with self.assertRaises(Stop):_cursor_start(absent,f.name,stat,absent.captured+.1)
    def test_only_process_local_sealed_baseline_can_feed_collector(self):
        self.assertFalse(is_local_power_baseline({}))
        self.assertFalse(is_local_power_baseline(PowerBaseline(ROOT,'x',(1,2),'topo1',CF,UID,'poweroff',None,None,None)))
    def test_malformed_xml_and_wrong_machine_rejected(self):
        for buf in (b'<!DOCTYPE x>',b'<!ENTITY xx>',xml().replace(b'topo1-device1',b'other'),
                    xml().replace(UID.encode(),b'bad'),b'X'):
            with self.subTest(buf=buf[:15]),self.assertRaises(Stop):_xml_vm(buf,self.b)
    def machine(self):
        return 'name="topo1-device1"\nCfgFile="'+CF.replace('\\','\\\\')+'"\nUUID="'+UID+'"\nVMState="poweroff"\nmemory=384'
    def test_registered_vm_uuid_cfg_and_state(self):
        self.assertEqual(_vm_info(self.machine(),self.b,UID),('poweroff',384))
        self.assertEqual(_vm_info(self.machine().replace('poweroff','running'),self.b,UID),('running',384))
    def test_registered_memory_must_be_an_unambiguous_vbox_readback(self):
        for row in ('','memory="384"','memory=+384','memory=384 MB','memory=384\nmemory=384','memory=9999999999'):
            data=self.machine().replace('memory=384',row)
            with self.subTest(row=row),self.assertRaises(Stop):_vm_info(data,self.b,UID)
        self.assertEqual(_vm_info(self.machine().replace('384','512'),self.b,UID),('poweroff',512))
    def test_missing_vm_not_treated_as_off(self):
        for s in ('',self.machine().replace('VMState=','Foreign='),self.machine().replace('poweroff','saved'),
                  self.machine().replace('R1x','R1x')+'\nVMState="poweroff"',self.machine().replace('102030','202030'),
                  self.machine().replace('topo1-device1','topo1-device11')):
            with self.subTest(s=s[-30:]),self.assertRaises(Stop):_vm_info(s,self.b,UID)
    def test_power_dispatch_must_have_matching_project_device_and_reply(self):
        args=lambda p,k:f"INFO: handle_one_request {p}, command is 'do_simware_{k}'."
        request=lambda k,n:f"WARNING: SimwareWrapperRequestHandler do_simware_{k}(['{n}', '0'])"
        reply=lambda p:f"INFO: SimwareWrapperRequestHandler {p} send_reply(done=1, errorCode=100, parameters=None)"
        def hist(lines):return _power_history([(10+i,l) for i,l in enumerate(lines)],self.b)
        for op in ('start','stop'):
            base=[args('mcpflowr1',op),request(op,'1')]
            self.assertEqual(hist(base)[2],())
            self.assertEqual(hist(base+[reply('mcpflowr1')])[2],(op,))
            for xs in (base+[reply('other')],[args('other',op),request(op,'1')], [request(op,'1')],
                       [args('mcpflowr1',op),request(op,'2')],base+[args('mcpflowr1',op)]):
                with self.assertRaises(Stop):hist(xs)
    def test_route_cannot_be_guessed(self):
        entry='HCL topo1 -  INFO: create_telnet_server success strPipeName:'+r'\\.\pipe\topo1-device1'+', telnet_port:31873)'
        self.assertEqual(_route([(40.,entry)],'topo1'),(40.,31873))
        self.assertIsNone(_route([(40.,entry.replace('device1','device2'))],'topo1'))
        with self.assertRaises(Stop):_route([(40.,entry),(41.,entry)],'topo1')

class El:
    def __init__(self,kind,owner):
        self.owner=owner;self.CurrentAutomationId=IDS[kind];self.CurrentControlType=BUTTON
        self.CurrentIsEnabled=True; self.CurrentIsOffscreen=False;self.CurrentProcessId=452
        self.kind=kind;self.callable=True;self.parent_ok=True
    def GetCurrentPattern(self,p):
        return self if p==INVOKE and self.callable else None
    def QueryInterface(self,i):return self
    def Invoke(self):self.owner.invoke(self.kind)

class Fake:
    def __init__(self):
        self.calls=[];self.guardcalls=0;self.t=0.;self.closed=False;self.bad_after=False;self.throw=False
        self.ui_state=None
        self.start=El('start',self);self.stop=El('stop',self)
        self.o=N(pid=452);self.ty=N(IUIAutomationInvokePattern=object());self.root=object()
        self.nodes=[self.start,self.stop];self.obs=Observation(_binding(rows(),ROOT,PROFILE),UID,'poweroff',0,0,None,384)
        self.turn=_Turn(self,self.guard,self,clock=lambda:self.t,sleep=self.adv)
    def walk(self,*aa,**kw):return iter(self.nodes)
    def qt_ancestor_gate(self,x):return 'ok' if x.parent_ok else 'bad'
    def same(self,x,y):return x is y
    def adv(self,dt):self.t+=1
    def guard(self):
        self.guardcalls+=1
        if self.closed:raise Stop('scope_revoked')
        return self.ui_state
    def observe(self):return self.obs
    def invoke(self,kind):
        self.calls.append(kind)
        if self.throw:raise RuntimeError('late COM exception')
        if self.bad_after:return
        self.obs=(replace(self.obs,starts=1,bridge=(20.,31234),state='running',acknowledgements=('start',)) if kind=='start'
                  else replace(self.obs,stops=1,state='poweroff',acknowledgements=('start','stop')))

class SyntheticFlow(unittest.TestCase):
    def test_simulated_cycle_no_second_request_and_no_live_claims(self):
        f=Fake()
        for k in ('start','stop'):
            r=f.turn.power(k)
            self.assertTrue(r['requested']);self.assertEqual(r['status'],'simulated')
            self.assertFalse(r['runtime_verified']);self.assertEqual(r['evidence'],'synthetic_test_double')
        self.assertFalse(f.turn.power('start')['requested']);self.assertEqual(f.calls,['start','stop'])
    def test_real_grant_not_available_without_windows_scoped_host(self):
        with self.assertRaises(Stop):_host_view(N(),None,N(s=N(),original=N()))
    def test_distinct_elements_and_invoke_required(self):
        for mode in ('duplicate','wrong_type','hidden','disabled','other_pid','parent','no_invoke','lookalike','changed','missing'):
            f=Fake();e=f.start
            if mode=='duplicate':f.nodes.append(El('start',f))
            elif mode=='wrong_type':e.CurrentControlType=50004
            elif mode=='hidden':e.CurrentIsOffscreen=True
            elif mode=='disabled':e.CurrentIsEnabled=False
            elif mode=='other_pid':e.CurrentProcessId+=1
            elif mode=='parent':e.parent_ok=False
            elif mode=='no_invoke':e.callable=False
            elif mode=='lookalike':e.CurrentAutomationId+='1'
            elif mode=='changed':f.same=lambda x,y:False
            elif mode=='missing':f.nodes=[]
            with self.subTest(mode=mode):
                self.assertFalse(f.turn.power('start')['requested']);self.assertEqual(f.calls,[])
    def test_foreign_preexisting_running_or_previous_attempt(self):
        for k,v in (('state','running'),('starts',1),('bridge',(12.,1234)),('stops',1)):
            f=Fake();f.obs=replace(f.obs,**{k:v})
            self.assertFalse(f.turn.power('start')['requested'])
    def test_prestart_memory_mismatch_and_changed_memory_deny_actuation_or_ownership(self):
        f=Fake();f.obs=replace(f.obs,memory_mb=512)
        r=f.turn.power('start')
        self.assertEqual((r['observed_memory_mb'],r['reason'],f.calls),(512,'configured_memory_mismatch',[]))
        f=Fake();normal=f.invoke
        def altered(k):
            normal(k);f.obs=replace(f.obs,memory_mb=256)
        f.invoke=altered
        self.assertEqual(f.turn.power('start')['reason'],'configured_memory_changed')
        self.assertFalse(f.turn.power('stop')['requested']);self.assertEqual(f.calls,['start'])
    def test_prestart_observer_failure_or_changed_state_cannot_send_request(self):
        f=Fake();f.turn.before_start_observer=lambda b:None
        self.assertFalse(f.turn.power('start')['requested'])  # no baseline provider
        f.baseline=lambda obs:'synthetic';book=[]
        def other(b):book.append(b);f.obs=replace(f.obs,state='running')
        f.turn.before_start_observer=other
        self.assertFalse(f.turn.power('start')['requested']);self.assertEqual(book,['synthetic'])
    def test_toolbar_uses_only_the_single_native_r1_with_consistent_or_absent_model(self):
        from test_hcl5103_identity import example
        from native_device_uia import SemanticSession
        for label,allowed in (('Model: MSR36-10',False),('Model: MSR36-20',True),
                     ('Model: MSR36-20\n型号：MSR36-10',False),('switch',False),('',True)):
            f=example(); s=SemanticSession(f.t,f.d,f.d,f.d)
            f.node.CurrentHelpText=label
            with self.subTest(label=label):
                if allowed:self.assertEqual(_check_live_tree(s),(f.tree,f.node,None))
                else:
                    with self.assertRaises(Stop):_check_live_tree(s)
                self.assertFalse(f.d.calls)
    def test_fresh_virtual_row_proxies_do_not_weaken_properties_gate(self):
        from copy import copy
        from test_hcl5103_identity import example
        from native_device_uia import SemanticSession
        f=example(); s=SemanticSession(f.t,f.d,f.d,f.d)
        original=f.d.GetFirstChildElement; siblings=f.d.GetNextSiblingElement
        proxies=[]
        def fresh(el):
            first=original(el)
            if first is not f.node:return first
            clone=copy(f.node);proxies.append(clone);return clone
        f.d.GetFirstChildElement=fresh
        f.d.GetNextSiblingElement=lambda e:None if e in proxies else siblings(e)
        with self.assertRaisesRegex(Stop,'model_unverified'):s.target_node()
        self.assertEqual(s.identity_gate,'topology_unique_row_changed')
        tree,a,state=_check_live_tree(s);tree2,b,state2=_check_live_tree(s,tree)
        self.assertIsNone(state);self.assertIsNone(state2)
        self.assertIs(tree,tree2);self.assertIsNot(a,b);self.assertFalse(f.d.calls)
    def test_toolbar_rejects_foreign_hidden_nested_and_duplicate_rows_or_replacement_tree(self):
        from test_hcl5103_identity import example
        from native_device_uia import SemanticSession,TREE_ITEM,PANE
        from test_device_window import E
        for kind in ('foreign_row','hidden_row','extra_row','nested_palette','duplicate_tree','tree_replaced','unexpected_aria'):
            with self.subTest(kind=kind):
                f=example();s=SemanticSession(f.t,f.d,f.d,f.d);tree,_,_=_check_live_tree(s)
                if kind=='foreign_row':f.node.CurrentProcessId+=1
                if kind=='hidden_row':f.node.CurrentIsOffscreen=True
                if kind=='extra_row':f.tree.add(E(TREE_ITEM,'R2'))
                if kind=='unexpected_aria':f.node.CurrentAriaRole='switch'
                if kind=='nested_palette':
                    f.root.children.remove(f.tree);f.root.add(E(PANE,'Devices and links',children=[f.tree]))
                if kind in ('duplicate_tree','tree_replaced'):
                    other=example().tree
                    if kind=='tree_replaced':f.root.children.remove(f.tree)
                    f.root.add(other)
                with self.assertRaises(Stop):_check_live_tree(s,tree)
                self.assertFalse(f.d.calls)
    def test_ui_state_distinguishes_absent_consistent_and_contradictory_labels(self):
        from test_hcl5103_identity import example
        from native_device_uia import SemanticSession
        for labels,want in ((('', ''),None),(('Model: MSR36-20','停止') ,None),
                           (('State: Running','已启动'),'running'),
                           (('State: Stopped','已关闭'),'stopped'),
                           (('State: Running','已停止'),'conflict'),
                           (('Running\nStopped',''),'conflict')):
            with self.subTest(labels=labels):
                f=example();s=SemanticSession(f.t,f.d,f.d,f.d)
                f.node.CurrentHelpText,f.node.CurrentItemStatus=labels
                if labels[1]=='停止':
                    with self.assertRaises(Stop):_check_live_tree(s)
                else:self.assertEqual(_check_live_tree(s)[2],want)
                self.assertFalse(f.d.calls)
    def test_explicit_ui_state_must_match_oracle_before_start_and_stop(self):
        for state in ('running','conflict'):
            f=Fake();f.ui_state=state;r=f.turn.power('start')
            self.assertEqual(r['reason'],'contradictory_live_r1_power_state');self.assertFalse(r['requested'])
            self.assertEqual(f.calls,[])
        for state in ('stopped','conflict'):
            f=Fake();f.ui_state='stopped';self.assertEqual(f.turn.power('start')['status'],'simulated')
            f.ui_state=state;r=f.turn.power('stop')
            self.assertEqual(r['reason'],'contradictory_live_r1_power_state');self.assertFalse(r['requested'])
            self.assertEqual(f.calls,['start'])
        f=Fake();f.ui_state='stopped';self.assertEqual(f.turn.power('start')['status'],'simulated')
        f.ui_state='running';self.assertEqual(f.turn.power('stop')['status'],'simulated')
    def test_state_change_at_final_toolbar_resolve_denies_dispatch(self):
        for kind in ('start','stop'):
            f=Fake()
            if kind=='stop':self.assertEqual(f.turn.power('start')['status'],'simulated')
            e=f.start if kind=='start' else f.stop;old=e.GetCurrentPattern;seen=[]
            def resolve(pid):
                seen.append(pid)
                if len(seen)==2:f.ui_state='running' if kind=='start' else 'stopped'
                return old(pid)
            e.GetCurrentPattern=resolve
            r=f.turn.power(kind)
            self.assertEqual(r['reason'],'contradictory_live_r1_power_state');self.assertFalse(r['requested'])
            self.assertEqual(f.calls,[] if kind=='start' else ['start'])
    def test_current_user_vboxsvc_must_already_exist_and_match_exact_manager(self):
        from pathlib import PureWindowsPath as Path
        manager=Path(r'C:\Program Files\Oracle\VirtualBox\VBoxManage.exe')
        for bad in ('', 'absent','foreign_user','wrong_file','wrong_session','stopped','wrong_manager'):
            p=N(pid=43,username=lambda:'dom\\user' if bad!='foreign_user' else 'dom\\another',
                create_time=lambda:1.5,exe=lambda:str(manager.parent/('MuMuVBoxSVC.exe' if bad=='wrong_file' else 'VBoxSVC.exe')),
                is_running=lambda:bad!='stopped')
            me=N(pid=42,username=lambda:'DOM\\User')
            w=N(MANAGER=(manager if bad!='wrong_manager' else manager.parent/'other.exe'),
                ensure_vbox_service=lambda:None,known_by_name=lambda name:[] if bad=='absent' else [43])
            ps=N(Process=lambda pid=None:me if pid is None else p);sid=lambda pid:2 if bad=='wrong_session' and pid==43 else 1
            with self.subTest(bad=bad):
                if bad:
                    with self.assertRaises(Stop):_service_fact(manager,w,ps,sid)
                else:self.assertEqual(_service_fact(manager,w,ps,sid),(43,1.5,1))
    def test_phase_is_bound_to_original_loopback_command_not_generic_smoke(self):
        v=N(operation='hcl_r1_smoke_run',cli_mode='loopback',r1_command='display version')
        self.assertTrue(_purpose_ok(v,'display version'))
        for c in ('display interface brief','display another',''):self.assertFalse(_purpose_ok(v,c))
        for mode in ('auto','observe_operator'):
            v.cli_mode=mode;self.assertFalse(_purpose_ok(v,'display version'))
        v.cli_mode='loopback';v.operation='hcl_open_device_window';self.assertFalse(_purpose_ok(v,'display version'))
    def test_no_power_when_revoked(self):
        f=Fake();f.closed=True;self.assertFalse(f.turn.power('start')['requested'])
    def test_no_stop_if_not_owned_or_identity_changed(self):
        f=Fake();self.assertFalse(f.turn.power('stop')['requested']);f.turn.power('start')
        f.obs=replace(f.obs,uuid='different')
        self.assertFalse(f.turn.power('stop')['requested'])
    def test_requested_not_verified_no_retry_after_transport_error(self):
        for mode in ('no_readback','invoke_failure'):
            f=Fake();f.throw=mode=='invoke_failure';f.bad_after=mode=='no_readback'
            r=f.turn.power('start')
            self.assertEqual((r['status'],r['requested'],r['runtime_verified']),('requested_unverified',True,False))
            self.assertFalse(f.turn.power('start')['requested'])
            self.assertFalse(f.turn.power('stop')['requested'])
    def test_late_invoke_timeout_still_requires_both_native_readbacks(self):
        f=Fake();normal=f.invoke
        def after_dispatch(kind):
            normal(kind)
            raise TimeoutError('mock native provider timeout after dispatch')
        f.invoke=after_dispatch
        for kind in ('start','stop'):
            with self.subTest(kind=kind):
                r=f.turn.power(kind)
                self.assertEqual(r['status'],'simulated')
                self.assertEqual(r['invoke_outcome'],'provider_exception')
                self.assertEqual(r['reason'],'native_vm_and_hcl_readback_after_invoke_exception')
                self.assertFalse(r['runtime_verified'])
                self.assertFalse(f.turn.power(kind)['requested'])
        self.assertEqual(f.calls,['start','stop'])
    def test_needs_both_native_legs(self):
        for mode in ('nodispatch','noroute','wrongstate','replaced','noack'):
            f=Fake();normal=f.invoke
            def one(k):
                normal(k)
                if mode=='nodispatch':f.obs=replace(f.obs,starts=0)
                if mode=='noroute':f.obs=replace(f.obs,bridge=None)
                if mode=='wrongstate':f.obs=replace(f.obs,state='starting')
                if mode=='replaced':f.obs=replace(f.obs,uuid='different')
                if mode=='noack':f.obs=replace(f.obs,acknowledgements=())
            f.invoke=one;r=f.turn.power('start');self.assertTrue(r['requested'])
            self.assertFalse(r['runtime_verified']);self.assertEqual(r['status'],'requested_unverified')
