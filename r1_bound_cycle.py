"""One *explicit*, local R1 exercise in the already open HCL project. No generic power/console tool."""
from contextlib import ExitStack
import re
from device_window import Stop, check
from r1_smoke import COMMANDS,PRESET_MB,new_report

# Fixed local failure tags only: never reveal log contents, process IDs, addresses, or paths.
_GATE_TAGS=frozenset({
    'native_host_not_armed','no_prelaunch_wrapper_bookmark','wrong_or_late_launch_bookmarks',
    'required_native_startup_evidence_missing','real_toolbar_power_state_receipt_required',
    'no_fresh_or_unique_prelaunch_bookmark','prior_start_or_console_in_this_run',
    'different_approved_project_generation','no_positive_poweroff_for_this_exact_R1',
    'no_current_verified_R1_poweroff_start_and_route','prestart_VM_UUID_disagrees',
    'different_or_unsealed_poweroff_receipt','post_start_native_log_cursor_changed',
    'prestart_native_identity_not_confirmed','not_active_owned_R1_loopback_query_scope',
    'current_Oracle_VBoxSVC_not_unambiguous','current_VBoxSVC_not_Oracle_install',
    'effective_COM_owner_is_not_the_Oracle_install','unexpected_Oracle_COM_value','no_exact_Oracle_COM_class',
    'existing_Oracle_server_changed_during_read','effective_Oracle_component_CLSID_changed',
    'mixed_Oracle_other_provider_in_effective_COM_view','required_Oracle_COM_mapping_unavailable',
    'native_process_account_or_desktop_session_changed','native_VM_unverified','different_project_loaded',
    'missing_or_ambiguous_topology_root','not_single_current_project_load','wire_generation_mismatch',
    'additional_or_missing_device_create','missing_or_ambiguous_clone','wrong_R1_native_identity',
    'native_vm_outside_approved_per_user_VM_directory','native_log_was_rotated','incomplete_native_log_write',
    'selected_vm_state_not_readable','native_file_identity_changed','trusted_binary_fingerprint_changed',
    'log_truncated_or_excessive','project_closed','different_topology_root',
})
def safe_gate(result):
    reason=result.get('reason') if type(result) is dict else None
    return reason if type(reason) is str and reason in _GATE_TAGS else 'native_evidence_not_confirmed'

def record_prelaunch(local):
    """Called only by a configured local launcher BEFORE creating its child. Never inspect old labs."""
    local.r1_loopback_prelaunch=None;local.r1_wrapper_cursor=None
    local.r1_loopback_start_gate=None
    try:
        from single_r1_toolbar import startup_wrapper_cursor
        from r1_loopback.hcl_r1_native_collector import before_hcl_start
        local.r1_wrapper_cursor=startup_wrapper_cursor(local.install/'Log'/'SimwareWrapperLog')
        result=before_hcl_start(local)
        if result and result.get('armed') is True:local.r1_loopback_prelaunch=True
        else:local.r1_loopback_start_gate=safe_gate(result)
    except Exception:local.r1_loopback_start_gate='native_evidence_not_confirmed'

class Native:
    def __init__(self,root,local,io):self.root=root;self.local=local;self.io=io;self.last_gate=None
    def ready(self,command):
        from r1_session_scope import _CALL
        v=_CALL.get()
        check(self.local.platform=='nt' and self.local.enable_r1_loopback and self.local.enable_r1_smoke
              and self.local.r1_session_root==self.root and self.local.profile=='noadmin'
              and v and not v.readonly and not v.closed and v.local is self.local and v.root==self.root
              and v.operation=='hcl_r1_smoke_run' and v.cli_mode=='loopback' and v.r1_command==command
              and command in COMMANDS,'loopback_not_scoped')
        if self.local.r1_loopback_prelaunch is not True or self.local.r1_wrapper_cursor is None:
            self.last_gate={'stage':'before_hcl_launch','reason':safe_gate({'reason':getattr(self.local,'r1_loopback_start_gate',None)})}
        check(self.local.r1_loopback_prelaunch is True and self.local.r1_wrapper_cursor is not None,
              'loopback_startup_evidence_not_armed')
        v.current(self.local,self.root)
    def turn(self,stack,command):
        from single_r1_toolbar import bind_toolbar_in_smoke
        from r1_loopback.hcl_r1_native_collector import before_r1_start
        def arm(baseline):
            # The collector must independently verify current native stopped state and project.
            # Never provide prior start or runtime evidence from the tool caller.
            result=before_r1_start(self.local,baseline)
            if not result or result.get('armed') is not True:
                self.last_gate={'stage':'before_device_start','reason':safe_gate(result)}
                raise Stop('loopback_prestart_evidence_not_armed')
        return bind_toolbar_in_smoke(self.root,self.local,self.io,stack,command=command,before_start_observer=arm)
    def query(self,command):
        from r1_loopback.transport import run_current
        return run_current(self.local,command)

def native_loopback_cycle(root,local,io,command):
    return _cycle(io,Native(root,local,io),command,live=True)

def matches_command(command,result):
    if type(result) is not dict:return False
    if command=='display version':
        value=result.get('comware_version')
        return (set(result)=={'comware_version'} and type(value) is str and len(value)<=48
                and re.fullmatch(r'[0-9]+(?:[.][0-9]+){1,3}',value) is not None)
    if command=='display interface brief':
        count=result.get('gigabit_rows_seen')
        return set(result)=={'gigabit_rows_seen'} and type(count) is int and 0<count<=1024
    return False

def _cycle(io,b,command,*,live=False):
    """Private test seam. Only native_loopback_cycle binds the installed Windows adapter."""
    r=new_report(command,'loopback');r['evidence']='hcl_windows_uia_oracle_and_loopback' if live else 'synthetic_test_double'
    r.update(configuration_source='offline_preset_and_bound_oracle_vm',checkbox_or_keyboard_used=False,
             external_network_used=False,cli_transport='pinned_local_hcl_loopback',console=None,
             power_evidence={},actions_after_project_open_automated=False)
    r['configuration'].update(method='offline_board_profile_and_bound_oracle_vm',
                              observed_source=None,properties_window_read=False)
    action='preflight';turn=None;owned=False;safe_to_stop=False
    def check_power(rec,kind):
        r['power_evidence'][kind]=rec
        r['requests'][kind]=rec.get('requested') is True
        if kind=='start':
            state=rec.get('initial_state')
            if state in ('poweroff','running','starting','stopping'):
                r['power']['initial']='stopped' if state=='poweroff' else state
            amount=rec.get('observed_memory_mb')
            if state=='poweroff' and type(amount) is int and amount>0 and rec.get('evidence')==(
                    'native_windows' if live else 'synthetic_test_double'):
                r['configuration'].update(observed_memory_mb=amount,matches=amount==PRESET_MB,
                    observed_source='bound_oracle_vm' if live else 'synthetic_test_double')
        check(rec.get('action')==kind and r['requests'][kind] and
              ((live and rec.get('status')=='verified' and rec.get('runtime_verified') is True and rec.get('evidence')=='native_windows') or
               (not live and rec.get('status')=='simulated' and rec.get('runtime_verified') is False and rec.get('evidence')=='synthetic_test_double')),
              rec.get('reason') or 'no_verified_'+kind+'_result')
        if kind=='start':
            check(r['power']['initial']=='stopped' and r['configuration']['matches'],'no_bound_VM_preset_readback')
    def safe_error(e):
        return str(e) if isinstance(e,Stop) else 'native_binding_or_provider_failed'
    with ExitStack() as stack:
        try:
            check(command in COMMANDS,'command_not_allowed');b.ready(command)
            # No device/menu/UI property action in this mode. An independent
            # native Oracle readback (after exact project/tree/generation bind)
            # confirms the offline board preset before the toolbar can run.
            action='prestart';turn=b.turn(stack,command)
            action='start';start=turn.power('start');check_power(start,'start')
            owned=True;r['power']['post_start']='running'
            action='cli';c=b.query(command);r['console']=c
            r['requests']['cli']=c.get('connect_attempted') is True
            r['requests']['submit']=c.get('send_attempted') is True
            r['mcp_submitted_any_line']=c.get('complete_line_accepted_by_socket') is True
            # Anything ambiguous (including another listener/client, a partial command or
            # failed channel closure) leaves the router untouched for the operator to inspect.
            check(c.get('command')==command and c.get('status')==('verified' if live else 'simulated')
                  and c.get('fully_verified') is live and c.get('native_host_verified') is live
                  and c.get('real_socket_opened') is live and c.get('connection_close_verified') is True
                  and r['requests']['cli'] and r['requests']['submit'] and r['mcp_submitted_any_line']
                  and c.get('readback_verified') is True and matches_command(command,c.get('observed')) and not c.get('operator_followup'),
                  c.get('reason') or 'no_verified_r1_query')
            r['cli_response']=c['observed'];safe_to_stop=True
        except Exception as exc:r['reason']=safe_error(exc)
        finally:
            if r['requests']['start']:
                r['cleanup']='manual_check_required'
            if owned and safe_to_stop:
                action='stop'
                try:
                    stop=turn.power('stop');check_power(stop,'stop')
                    r['power']['post_stop']='stopped';r['cleanup']='stopped_observed'
                except Exception as exc:r['reason']=safe_error(exc)
            r['source_gate']=getattr(b,'last_gate',None)
            r['menu_request_count']=getattr(io,'menu_requests',0)
            s=getattr(io,'s',None)
            r['identity_gate']=getattr(s,'identity_gate','not_evaluated')
            r['model_source']=getattr(s,'model_source','not_observed')
    if not r['reason'] and owned and r['cli_response'] and r['cleanup']=='stopped_observed':
        r.update(reason='complete_within_preopened_project',status='verified_native_loopback_cycle' if live else 'simulated',runtime_verified=live,actions_after_project_open_automated=live)
    else:
        r['failed_step']=action;r['status']='incomplete' if any(r['requests'].values()) else 'blocked'
    return r
