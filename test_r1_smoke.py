"""Synthetic regressions only. No Windows/HCL/COM/VM/network operations."""
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import patch, Mock
from pathlib import Path
import asyncio
import json

from bounded import Refused
from device_window import Target, Stop
from r1_smoke import cycle, identity, response_evidence, prompt_at_end, COMMANDS, PROJECT, ARCHIVE, DEVICE, clean
from r1_native_runtime import R1Runtime,node_state
from native_device_uia import TEXT,GROUP,SLIDER,BUTTON,TREE,TREE_ITEM,MENU,MENU_ITEM,WINDOW,LINK,SemanticSession
from test_device_window import E,Desk
import hcl_stdio

BASE='H3C boot ready\r\n<H3C>'
V='H3C Comware Software, Version 7.1.064, Release R0707'
I='Interface            Link Protocol Primary IP\nGE0/0                DOWN DOWN     --'

class Fake:
    def __init__(self,fail=None,initial='stopped',memory=384):
        self.fail=fail
        self.initial=self.st=initial
        self.amount,self.window=memory,None
        self.log=[]
    def at(self,stage):
        self.log.append(stage)
        if self.fail==stage:raise Stop(stage)
    def bind(self):self.at('bind')
    def state(self,v):
        self.at('observe_'+self.st)
        return self.st
    def open(self,k,mark):
        self.at('open_'+k)
        mark();self.window=k
    def memory(self):self.at('memory');return self.amount
    def power(self,a,m):
        self.at('do_'+a)
        m()
        self.at('after_'+a)
        self.st='running' if a=='start' else 'stopped'
    def close_child(self):self.at('close_'+self.window);self.window=None
    def has_child(self):return self.window is not None
    def ready(self):self.at('ready');return BASE
    def automated_query(self,*args):raise Stop("shared_console_requires_operator")
    def observe_query(self,before,cmd):
        self.at('response')
        return response_evidence(before,before+cmd+'\r\n'+(V if cmd==COMMANDS[1] else I)+'\r\n<H3C>',cmd)

class Flow(TestCase):
    def test_all_stages_synthetic_only_and_readback_is_not_write(self):
        for command in COMMANDS:
            f=Fake()
            r=cycle(f,command,mode='observe_operator')
            self.assertEqual(r['power'],{'initial':'stopped','post_start':'running','post_stop':'stopped'})
            self.assertEqual(r['configuration'],dict(method='offline_board_profile',expected_memory_mb=384,
                observed_memory_mb=384,matches=True,config_written_online=False))
            self.assertTrue(r['cli_response'])
            self.assertFalse(r['runtime_verified'])
            self.assertEqual(r['status'],'simulated')
            self.assertEqual(r['cleanup'],'stopped_observed')
            self.assertEqual(f.log[-3:],['do_stop','after_stop','observe_stopped'])

    def test_unowned_preexisting_running_device_never_stopped(self):
        f=Fake(initial='running');r=cycle(f,COMMANDS[0],mode='observe_operator')
        self.assertEqual(r['reason'],'not_observed_stopped_initially')
        self.assertFalse(any(r['requests'].values()))
        self.assertNotIn('do_stop',f.log)

    def test_384_mismatch_has_no_power_or_cli(self):
        f=Fake(memory=512);r=cycle(f,COMMANDS[0],mode='observe_operator')
        self.assertEqual(r['reason'],'configured_memory_mismatch')
        self.assertNotIn('do_start',f.log)
        self.assertIn('close_properties',f.log)
        self.assertFalse(r['configuration']['matches'])

    def test_start_call_which_fails_after_request_does_not_self_authorize_stop(self):
        f=Fake('after_start');r=cycle(f,COMMANDS[0],mode='observe_operator')
        self.assertTrue(r['requests']['start'])
        self.assertIsNone(r['power']['post_start'])
        self.assertFalse(r['requests']['stop'])
        self.assertEqual(r['cleanup'],'manual_check_required')

    def test_wrong_focus_or_identity_change_never_retries_or_cleans_up_by_guess(self):
        for reason in ('not_hcl_foreground','terminal_focus_changed','terminal_buffer_changed','session_changed',
                       'project_bytes_changed','result_window_not_verified','unexpected_operator_input'):
            f=Fake()
            f.observe_query=Mock(side_effect=Stop(reason))
            r=cycle(f,COMMANDS[1],mode='observe_operator')
            self.assertEqual(r['cleanup'],'manual_check_required')
            self.assertNotIn('do_stop',f.log)
            self.assertNotIn('close_cli',f.log)
            self.assertFalse(r['requests']['submit'])

    def test_missing_response_never_proves_query_but_can_stop_our_verified_router(self):
        f=Fake();f.observe_query=Mock(return_value=None);r=cycle(f,COMMANDS[0],mode='observe_operator')
        self.assertFalse(r['requests']['submit'])
        self.assertIsNone(r['cli_response']);self.assertFalse(r['runtime_verified'])
        self.assertEqual(r['cleanup'],'stopped_observed')
        self.assertEqual(r['status'],'incomplete')

    def test_missing_stop_observation_is_not_closed(self):
        class Pending(Fake):
            def state(self,v):
                if v=='stopped' and 'do_stop' in self.log:return 'running'
                return super().state(v)
        f=Pending();r=cycle(f,COMMANDS[0],mode='observe_operator')
        self.assertEqual(r['reason'],'no_stopped_readback')
        self.assertTrue(r['requests']['stop'])
        self.assertEqual(r['cleanup'],'manual_check_required')
        self.assertFalse(r['runtime_verified'])

    def test_arbitrary_command_rejected_before_touching_provider(self):
        for command in ('display version\nsave','reboot','show version','display clock','Display Version','display version;'):
            f=Fake();r=cycle(f,command,mode='observe_operator')
            self.assertEqual(r['reason'],'command_not_allowed');self.assertEqual(f.log,[])

    def test_mcp_and_boot_switch_default(self):
        args={'project':PROJECT,'archive_sha256':ARCHIVE,'device':DEVICE}
        self.assertEqual(hcl_stdio.dispatch(Path('.'),NS(),'hcl_r1_smoke_run',args)['reason'],'r1_smoke_disabled')
        for extra in ({'port':2000},{'target':'10.0.0.1'},{'command':'display version\nquit'},{'confirmed':True},
                      {'process_id':55},{'state':'running'},{'native_pair_sha256':'nope'}):
            with self.assertRaises(Refused):
                hcl_stdio.dispatch(Path('.'),NS(),'hcl_r1_smoke_run',{**args,**extra})
        tools=asyncio.run(hcl_stdio.list_tools())
        spec=next(x for x in tools if x.name=='hcl_r1_smoke_run')
        self.assertFalse(spec.inputSchema['additionalProperties'])
        self.assertEqual(set(spec.inputSchema['properties']['command']['enum']),set(COMMANDS))
        self.assertFalse(spec.annotations.readOnlyHint)

    def test_cross_target_even_with_correct_hash_never_reaches_validator(self):
        for p,h,n in ((PROJECT,ARCHIVE,'R10'),('UserLab',ARCHIVE,DEVICE),(PROJECT,'0'*64,DEVICE)):
            with self.assertRaisesRegex(Stop,'wrong_isolated_target'):
                identity(Path('.'),NS(),p,h,n,None,None)

    def test_endpoint_redacts_backend_provider_errors(self):
        loc=NS(enable_r1_smoke=True,enable_device_windows=True,platform='nt',profile='noadmin',gui_pin='pin')
        with patch('r1_smoke.identity',side_effect=RuntimeError('foreign window contents')):
            out=hcl_stdio.dispatch(Path('.'),loc,'hcl_r1_smoke_run',dict(project=PROJECT,archive_sha256=ARCHIVE,device=DEVICE))
        self.assertEqual(out['reason'],'provider_failed');self.assertNotIn('foreign',json.dumps(out))

class Response(TestCase):
    def test_version_success_returns_only_semantic_version(self):
        r=response_evidence(BASE,BASE+COMMANDS[1]+'\r\n'+V+'\r\n<H3C>',COMMANDS[1])
        self.assertEqual(r,{'result':'comware_version','version':'7.1.064'})

    def test_interface_success_requires_real_interface_not_headings(self):
        self.assertEqual(response_evidence(BASE,BASE+COMMANDS[0]+'\n'+I+'\n<H3C>',COMMANDS[0])['gigabit_rows_seen'],1)
        self.assertIsNone(response_evidence(BASE,BASE+COMMANDS[0]+'\nInterface Link Protocol Primary IP\n<H3C>',COMMANDS[0]))

    def test_no_result_pager_stale_prompt_injected_or_delayed_extra_commands(self):
        c=COMMANDS[1]
        for after in (BASE,BASE+c,BASE+c+'\n<H3C>',BASE+c+'\n'+V+'\n---- More ----',
                      BASE+c+'\n'+V+'\n<R2>',BASE+c+'\n'+V+'\n[R1]',BASE+c+'\n^\n'+V+'\n<H3C>',
                      BASE+c+'\n'+V+'\n<H3C>save\n<H3C>',BASE+c+'\n'+V+'\n% Error\n<H3C>',
                      BASE+'x'+c+'\n'+V+'\n<H3C>','<H3C>'+c+'\n'+V+'\n<H3C>'):
            self.assertIsNone(response_evidence(BASE,after,c),after)
        stale=BASE+c+'\n'+V+'\n<H3C>'
        self.assertIsNone(response_evidence(stale,stale,c))

    def test_right_prompt_only_no_config_password_or_partially_typed(self):
        for x in ('[R1]','<R10>','username:','<H3C>display ','<R1>quit','<R1> ','x'*8200+'<R1>'):
            self.assertIsNone(prompt_at_end(x))
        self.assertEqual(prompt_at_end(BASE),'<H3C>')

    def test_state_cannot_come_from_menu_echo_duration_color_or_contradiction(self):
        self.assertEqual(node_state('','R1\nType: MSR36-20\nState: Stopped\nStopped for: 0 mins'),'stopped')
        self.assertEqual(node_state('运行中','设备状态：已启动'),'running')
        for status,help in (('Stop',''),('','Stopped for: 0 mins'),('green','State: Running'),
              ('running','State: Starting'),('running','State: Stopped'),('','Start'),('','State: Restarting')):
            self.assertIsNone(node_state(status,help))

class Native(TestCase):
    def setUp(self):
        t=Target(PROJECT,DEVICE,'MSR36-20',r'D:\t\MCPFlowR1\MCPFlowR1.net','properties')
        self.d=Desk()
        self.n=E(TREE_ITEM,'R1 (MSR36-20)')
        self.n.CurrentItemStatus='stopped'
        self.sc=E(TREE,'topology summary',children=[self.n])
        self.root=E(WINDOW,'H3C Cloud Lab - '+t.path,10,[self.sc])
        self.d.nodes[10]=self.root
        self.s=SemanticSession(t,self.d,self.d,self.d)
        self.now=0.
        self.io=R1Runtime(self.s,lambda:t,clock=lambda:self.now,sleep=lambda x:setattr(self,'now',self.now+x))
        self.io.bind()

    def menus(self,candidates,target=None):
        def show():
            self.m=E(MENU,'menu',children=candidates,label=self.n if target is None else target)
            self.root.add(self.m)
        self.n.callback=show

    def test_named_node_state_changes_without_sharing_menu_or_text_from_other_nodes(self):
        self.assertEqual(self.io.state('stopped'),'stopped')
        self.n.CurrentItemStatus='';self.n.CurrentHelpText='Type: MSR36-20\nState: Running'
        self.assertEqual(self.io.state('running'),'running')
        self.d.curr=99
        with self.assertRaisesRegex(Stop,'not_hcl_foreground'):self.io.state('running')

    def test_single_exact_positive_start_and_late_state(self):
        fired=[]
        def act():
            fired.append('Start')
            self.root.children.remove(self.m)
        self.menus([E(MENU_ITEM,'Start all devices',callback=lambda:fired.append('all')),
                    E(MENU_ITEM,'Start',callback=act)])
        self.io.power('start',lambda:fired.append('request'))
        self.assertEqual(fired,['request','Start'])
        # We deliberately leave the node in stopped state. An Invoke result proves nothing.
        self.io.first=False
        with self.assertRaisesRegex(Stop,'no_running_readback'):self.io.state('running')

    def test_wrong_menu_premade_menu_and_live_conflicting_controls_refused(self):
        for mode in ('r10','preexisting','both_states','only_all','duplicate'):
            self.setUp()
            def bad():self.fail('must not invoke')
            e=[E(MENU_ITEM,'Start',callback=bad)]
            target=None
            if mode=='r10':target=E(TREE_ITEM,'R10 (MSR36-20)')
            if mode=='preexisting':self.root.add(E(MENU,'Old',label=self.n))
            if mode=='both_states':e.append(E(MENU_ITEM,'Stop'))
            if mode=='only_all':e=[E(MENU_ITEM,'Start All Devices',callback=bad)]
            if mode=='duplicate':e.append(E(MENU_ITEM,'启动',callback=bad))
            self.menus(e,target)
            with self.assertRaises(Stop):self.io.power('start',bad)

    def test_stale_dialog_cannot_be_claimed(self):
        self.d.nodes[30]=E(WINDOW,'Configure R1',30)
        self.d.owners[30]=10
        with self.assertRaisesRegex(Stop,'preexisting_surface'):self.io.open('properties',lambda:None)

    def test_memory_label_slider_and_original_device_dialog_are_required(self):
        slider=E(SLIDER)
        slider.CurrentValue=384;slider.CurrentMinimum=256;slider.CurrentMaximum=2048
        self.d.IUIAutomationRangeValuePattern=object()
        label=E(TEXT,'384 MB')
        self.dlg=E(WINDOW,'Configure',30,children=[E(TEXT,'R1 (MSR36-20)'),E(TEXT,'Memory:'),
                slider,E(LINK,'Device info'),E(BUTTON,'OK'),E(BUTTON,'Cancel'),label])
        def op():
            self.root.children.remove(self.m);self.d.curr=30
            self.d.nodes[30]=self.dlg;self.d.owners[30]=10
        self.menus([E(MENU_ITEM,'Start'),E(MENU_ITEM,'Configure',callback=op)])
        self.io.open('properties',lambda:None)
        self.assertEqual(self.io.memory(),384)
        slider.CurrentValue=2
        with self.assertRaisesRegex(Stop,'memory_unit_or_readback_ambiguous'):self.io.memory()
        slider.CurrentValue=384
        self.dlg.add(E(TEXT,'512 MB'))
        with self.assertRaisesRegex(Stop,'memory_readback_unavailable'):self.io.memory()
        self.d.curr=77
        with self.assertRaises(Stop):self.io.memory()

    def test_changed_file_aborts_before_power(self):
        self.io.files=Mock(side_effect=OSError('changed'))
        with self.assertRaisesRegex(Stop,'project_bytes_changed'):self.io.power('start',self.fail)

    def test_shared_line_even_last_instant_concurrent_input_is_never_submitted_by_server(self):
        r=object.__new__(R1Runtime)
        # No read+send API exists. Whether another user types while a focus check
        # is happening, or immediately after it, auto mode sends zero characters.
        for suffix in ('', ' ', 'save', 'display version;something'):
            r.transcript=Mock(return_value=BASE+suffix)
            with self.assertRaisesRegex(Stop,'shared_console_requires_operator'):
                r.automated_query(COMMANDS[1],BASE)
            r.transcript.assert_not_called()
            self.assertFalse(hasattr(r,'char'))
            self.assertFalse(hasattr(r,'send'))
        f=Fake()
        out=cycle(f,COMMANDS[1])
        self.assertEqual(out['reason'],'shared_console_requires_operator')
        self.assertEqual(out['cleanup'],'stopped_observed')
        self.assertFalse(out['mcp_submitted_any_line'])
        self.assertFalse(out['requests']['submit'])
        self.assertFalse(out['mcp_typed_any_text'])
        self.assertIsNone(out['cli_response'])

    def test_attended_native_observer_rejects_other_input_and_only_reads_actual_result(self):
        r=object.__new__(R1Runtime)
        r.idle_text=clean(BASE)
        r.wait=lambda fn,*args:fn()
        for more in ('display clock','display version ', 'save', 'system-view'):
            r.transcript=lambda:BASE+more
            with self.assertRaisesRegex(Stop,'unexpected_operator_input'):
                r.observe_query(BASE,COMMANDS[1])
        r.transcript=lambda:BASE+COMMANDS[1]+'\n'+V+'\n<H3C>'
        self.assertEqual(r.observe_query(BASE,COMMANDS[1]),{'result':'comware_version','version':'7.1.064'})
        r.transcript=lambda:BASE+COMMANDS[1]+'\n^ error\n<H3C>'
        with self.assertRaisesRegex(Stop,'no_verified_new_cli_response'):
            r.observe_query(BASE,COMMANDS[1])

    def test_no_blind_receiver_mutation_on_early_observation_failure(self):
        f=Fake()
        f.observe_query=Mock(side_effect=Stop('unexpected_operator_input'))
        out=cycle(f,COMMANDS[1],mode='observe_operator')
        self.assertEqual(out['cleanup'],'manual_check_required')
        self.assertEqual(out['ui_after_failure'],'owned_dialog_may_remain_open')
        self.assertFalse(out['mcp_typed_any_text'])
        self.assertFalse(out['mcp_submitted_any_line'])
        self.assertNotIn('close_cli',f.log)

    def test_operator_begins_another_line_after_valid_response_or_changes_mode(self):
        for suffix in ('<H3C>d','<H3C>display clock\n<H3C>','[R1]', '<R2>'):
            r=object.__new__(R1Runtime);r.idle_text=clean(BASE)
            r.wait=lambda fn,*a:fn()
            r.transcript=lambda:BASE+COMMANDS[1]+'\n'+V+'\n'+suffix
            f=Fake();f.observe_query=r.observe_query
            out=cycle(f,COMMANDS[1],mode='observe_operator')
            self.assertEqual(out['reason'],'unexpected_operator_input')
            self.assertEqual(out['cleanup'],'manual_check_required')
            self.assertNotIn('close_cli',f.log)
            self.assertNotIn('do_stop',f.log)
            self.assertIsNone(out['cli_response'])

    def test_incomplete_command_or_read_only_query_pending_at_timeout_keeps_router_and_cli(self):
        for extra,reason in (('display vers','operator_input_in_progress'),
                             ('display version','operator_input_in_progress'),
                             ('display version\nStarting...','operator_command_pending'),
                             ('display version\n---- More ----','operator_command_pending')):
            r=object.__new__(R1Runtime);r.idle_text=clean(BASE)
            r.transcript=lambda:BASE+extra
            def timeout(fn,secs,why):
                self.assertEqual(secs,55);self.assertIsNone(fn());raise Stop(why)
            r.wait=timeout
            f=Fake();f.observe_query=r.observe_query
            out=cycle(f,COMMANDS[1],mode='observe_operator')
            self.assertEqual(out['reason'],reason)
            self.assertEqual(out['cleanup'],'manual_check_required')
            self.assertNotIn('close_cli',f.log)
            self.assertNotIn('do_stop',f.log)

    def test_automatic_refusal_cannot_close_cli_or_stop_if_its_idle_snapshot_changed(self):
        f=Fake()
        close=f.close_child
        def safe():
            if f.window=='cli':raise Stop('operator_input_in_progress')
            close()
        f.close_child=safe
        out=cycle(f,COMMANDS[1])
        self.assertEqual(out['reason'],'operator_input_in_progress')
        self.assertEqual(out['cleanup'],'manual_check_required')
        self.assertNotIn('close_cli',f.log);self.assertNotIn('do_stop',f.log)
