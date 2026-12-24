"""Cross-module policy tests: fake GUI, no VM, no real input, never creates a socket."""
import unittest,contextlib,os
from types import SimpleNamespace as NS
from unittest.mock import patch,Mock
from pathlib import Path
from bounded import Refused
from device_window import Stop
from r1_smoke import COMMANDS,PROJECT,ARCHIVE,DEVICE
from r1_bound_cycle import _cycle,Native,record_prelaunch
from r1_local_consent import operation
import hcl_stdio

class IO:
    def __init__(self):self.events=[]

class Bound:
    def __init__(self,io):
        self.io=io;self.block=None;self.patch=None;self.start_patch={};self.stop_patch={}
    def ready(self,q):
        self.io.events.append('armed')
        if self.block:raise Stop(self.block)
    def turn(self,stack,command):self.io.events.append('toolbar-bound');return self
    def power(self,k):
        self.io.events.append('power-'+k)
        r=dict(action=k,requested=True,status='simulated',runtime_verified=False,evidence='synthetic_test_double',reason='fakevm')
        if k=='start':r.update(initial_state='poweroff',observed_memory_mb=384)
        return {**r,**(self.start_patch if k=='start' else self.stop_patch)}
    def query(self,q):
        self.io.events.append('loopback-query')
        r=dict(command=q,real_socket_opened=False,connect_attempted=True,send_attempted=True,
               complete_line_accepted_by_socket=True,readback_verified=True,connection_close_verified=True,
               fully_verified=False,native_host_verified=False,observed=({'comware_version':'7.1.064'} if q=='display version' else {'gigabit_rows_seen':2}),status='simulated',
               reason='synthetic',operator_followup=None)
        return {**r,**(self.patch or {})}
class Combined(unittest.TestCase):
    def setUp(self):self.io=IO();self.b=Bound(self.io)
    def runit(self,q=COMMANDS[1],live=False):return _cycle(self.io,self.b,q,live=live)
    def test_expected_order_and_no_simulated_live_or_online_write(self):
        r=self.runit();self.assertEqual(r['status'],'simulated');self.assertFalse(r['runtime_verified'])
        self.assertFalse(r['fully_automated']);self.assertFalse(r['configuration']['config_written_online'])
        self.assertTrue(r['mcp_submitted_any_line']);self.assertFalse(r['mcp_typed_any_text'])
        self.assertEqual(self.io.events,['armed','toolbar-bound','power-start','loopback-query','power-stop'])
        self.assertEqual(r['configuration']['observed_source'],'synthetic_test_double')
        self.assertFalse(r['requests']['properties']);self.assertFalse(r['configuration']['properties_window_read'])
    def test_no_permission_before_gui(self):
        self.b.block='loopback_startup_evidence_not_armed';r=self.runit();self.assertEqual(self.io.events,['armed'])
        self.assertFalse(any(r['requests'].values()))
    def test_bad_command_before_any_touch(self):
        for cmd in ('display clock','system-view','display version\nquit',None):
            r=self.runit(cmd);self.assertEqual(r['reason'],'command_not_allowed');self.assertEqual(self.io.events,[])
    def test_running_machine_never_opens_form_sends_native_action_or_queries(self):
        self.b.start_patch=dict(status='blocked',requested=False,initial_state='running',
            observed_memory_mb=None,reason='not_clean_powered_off_r1')
        r=self.runit()
        self.assertFalse(any(r['requests'].values()));self.assertEqual(self.io.events,['armed','toolbar-bound','power-start'])
        self.assertEqual(r['power']['initial'],'running')
    def test_bad_memory_readback_never_opens_form_or_sends_power(self):
        self.b.start_patch=dict(status='blocked',requested=False,observed_memory_mb=512,reason='configured_memory_mismatch')
        r=self.runit();self.assertEqual(r['reason'],'configured_memory_mismatch')
        self.assertFalse(r['requests']['start']);self.assertFalse(r['configuration']['matches'])
        self.assertEqual(r['configuration']['observed_memory_mb'],512)
    def test_claimed_start_without_same_bound_preset_never_queries_or_stops(self):
        for change in ({'observed_memory_mb':None},{'observed_memory_mb':512},{'initial_state':'running'},
                       {'initial_state':None},{'evidence':'unknown'}):
            self.setUp();self.b.start_patch=change;r=self.runit()
            self.assertEqual((r['status'],r['cleanup']),('incomplete','manual_check_required'),change)
            self.assertEqual(self.io.events,['armed','toolbar-bound','power-start'])
    def test_unverified_start_is_never_ownership_for_command_or_stop(self):
        self.b.start_patch=dict(status='requested_unverified',reason='state_readback_not_verified')
        r=self.runit();self.assertEqual(r['cleanup'],'manual_check_required');self.assertEqual(self.io.events[-1],'power-start')
    def test_synthetic_start_not_live_in_real_encoder(self):
        r=self.runit(live=True);self.assertFalse(r['runtime_verified']);self.assertEqual(self.io.events[-1],'power-start')
    def test_unverified_response_or_close_or_other_client_never_triggers_stop(self):
        for patch1 in ({'readback_verified':False},{'connection_close_verified':False},{'send_attempted':False},
                       {'complete_line_accepted_by_socket':False},{'observed':None},{'command':'display interface brief'},
                       {'operator_followup':'different_client'},{'fully_verified':True},{'native_host_verified':True}):
            self.setUp();self.b.patch=patch1;r=self.runit()
            self.assertEqual(self.io.events[-1],'loopback-query',patch1);self.assertFalse(r['requests']['stop']);self.assertEqual(r['cleanup'],'manual_check_required')
    def test_unproven_stop_preserves_query_but_does_not_claim_stopped(self):
        self.b.stop_patch=dict(status='requested_unverified',reason='no_new_stop_vmstate')
        r=self.runit();self.assertTrue(r['cli_response']);self.assertIsNone(r['power']['post_stop']);self.assertEqual(r['reason'],'no_new_stop_vmstate')
    def test_api_never_accepts_run_state_free_text_host_or_port_from_request(self):
        a=dict(project=PROJECT,archive_sha256=ARCHIVE,device=DEVICE,cli_mode='loopback')
        for change in ({'host':'127.0.0.1'},{'binding':{'runtime_verified':True}},{'port':30001},{'terminal':42},{'command':'display this'}):
            with self.assertRaises(Refused):hcl_stdio.dispatch(Path('.'),NS(), 'hcl_r1_smoke_run',{**a,**change})
    def test_no_legacy_or_unselected_grant_dispatch(self):
        for l in (NS(),NS(enable_r1_loopback=True,r1_session_root=None),NS(r1_session_root=Path('abc'))):
            with self.assertRaises(Refused),operation(Path('abc'),l,'hcl_r1_smoke_run',{'cli_mode':'loopback'},None):pass
    def test_view_scope_has_only_the_command_selected_for_this_request(self):
        local=NS(platform='nt',enable_r1_loopback=True,enable_r1_smoke=True,r1_session_root='only',
                 profile='noadmin',r1_loopback_prelaunch=True,r1_wrapper_cursor=(3,))
        v=NS(local=local,closed=False,readonly=False,root='only',operation='hcl_r1_smoke_run',cli_mode='loopback',
             r1_command='display version',current=Mock())
        native=Native('only',local,None)
        with patch('r1_session_scope._CALL') as call:
            call.get.return_value=v
            native.ready('display version');v.current.assert_called_once_with(local,'only')
            for field,value in [('readonly',True),('closed',True),('operation','hcl_open_device_window'),('cli_mode','observe_operator'),('r1_command','display interface brief')]:
                orig=getattr(v,field);setattr(v,field,value)
                with self.assertRaises(Stop):native.ready('display version')
                setattr(v,field,orig)

    def test_result_semantics_exact_command_and_real_socket_are_not_guessed(self):
        from r1_bound_cycle import matches_command
        for cmd,good,bads in [('display version',{'comware_version':'7.1.064'},
             ({'gigabit_rows_seen':1},{'comware_version':''},{'comware_version':'R1'},{'comware_version':'7.1','unexpected':'raw'})),
             ('display interface brief',{'gigabit_rows_seen':1},({'gigabit_rows_seen':0},{'gigabit_rows_seen':True},{'comware_version':'7.1'}))]:
            self.assertTrue(matches_command(cmd,good))
            for bad in bads:
                self.assertFalse(matches_command(cmd,bad));self.setUp();self.b.patch={'observed':bad}
                r=self.runit(cmd);self.assertNotEqual(r['status'],'simulated');self.assertFalse(r['requests']['stop'])
        self.setUp();self.b.patch={'real_socket_opened':True};r=self.runit();self.assertFalse(r['requests']['stop'])
        self.setUp();self.assertEqual(self.runit('display interface brief')['cli_response'],{'gigabit_rows_seen':2})
class DiagnosticTests(unittest.TestCase):
    def test_only_known_local_failure_tags_escape_to_report(self):
        from r1_bound_cycle import safe_gate
        self.assertEqual(safe_gate({'reason':'no_positive_poweroff_for_this_exact_R1'}),'no_positive_poweroff_for_this_exact_R1')
        for value in (None,{}, {'reason':['malformed']}, {'reason':r'C:\other\user\private.cfg'}, {'reason':'unrecognized_provider_log'}):
            self.assertEqual(safe_gate(value),'native_evidence_not_confirmed')
