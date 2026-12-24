"""One isolated, opt-in MSR36-20 lifecycle exercise. No general power or shell API."""
from __future__ import annotations

import re

from bounded import Refused
from catalog import DEFAULT_CATALOG
from device_window import BUSY, Stop, check

PROJECT = 'MCPFlowR1'
ARCHIVE = '4e9d9dd8ad6b17989a7640f4fa3096fac0fa4cf578e6d0338e8aa2507b79ae59'
DEVICE, MODEL, PRESET_MB = 'R1', 'MSR36-20', 384
COMMANDS = ('display interface brief', 'display version')

def identity(root, local, project, archive_sha256, device, catalog, native_pair_sha256):
    check((project,archive_sha256,device)==(PROJECT,ARCHIVE,DEVICE), 'wrong_isolated_target')
    try:
        from r1_native_binding import validate_runtime_files
    except ModuleNotFoundError:
        raise Stop('native_binding_not_installed') from None
    target=validate_runtime_files(root,local,project,archive_sha256,device,'properties',catalog,
                                  native_pair_sha256=native_pair_sha256)
    check((target.project,target.name,target.model)==(PROJECT,DEVICE,MODEL), 'wrong_isolated_target')
    return target


def prompt_at_end(text):
    # User view only. No system view, unfinished command, setup/login or password fields.
    if not isinstance(text,str) or not text or len(text)>8192: return None
    tail=text.replace('\r\n','\n').replace('\r','\n').rstrip('\n').rsplit('\n',1)[-1]
    return tail if tail in {'<H3C>','<R1>'} else None


def clean(text):
    return text.replace('\r\n','\n').replace('\r','\n').rstrip('\n')


def response_evidence(before, after, command):
    """Verify new echo, positive command-specific result and returned prompt. No raw history escapes."""
    p=prompt_at_end(before)
    if not p or command not in COMMANDS or not isinstance(after,str) or len(after)>8192: return None
    baseline=clean(before); now=clean(after)
    if not now.startswith(baseline) or now==baseline: return None
    delta=now[len(baseline):]
    # No extra command/partial echo. Prompt is pinned to the starting CLI.
    rows=delta.split('\n')
    if len(rows)<3 or rows[0]!=command or rows[-1]!=p: return None
    body='\n'.join(rows[1:-1])
    if not body.strip() or re.search(r'(?im)(?:^\s*[%^]|----\s*more\s*----|error:|unrecognized command|permission denied|(?:^|\n)\s*[<\[][\w-]+[>\]])',body):
        return None
    if command=='display version':
        version=re.search(r'(?im)^\s*H3C Comware(?: Platform)? Software,?\s+Version\s+([0-9]+(?:[.][0-9]+){1,3})(?:\s|,|$)',body)
        if version:
            return {'result':'comware_version','version':version.group(1)}
        return None
    header=re.search(r'(?im)^\s*Interface\s+Link\s+(?:Protocol|Speed|Type)\b.*$',body)
    # Require an actual interface row after the table header. Restrict output to a count.
    if not header: return None
    interfaces=re.findall(r'(?im)^\s*((?:GE|GigabitEthernet)\d+/\d+(?:/\d+)?)\s+(?:UP|DOWN|ADM)\b',body[header.end():])
    if interfaces: return {'result':'interface_table','gigabit_rows_seen':len(set(s.casefold() for s in interfaces))}
    return None


def new_report(command,mode='auto'):
    return {'status':'blocked','reason':'','evidence':'none','runtime_verified':False,
            'project':PROJECT,'device':DEVICE,'model':MODEL,'readonly_command':command,
            'configuration':{'method':'offline_board_profile','expected_memory_mb':PRESET_MB,
                             'observed_memory_mb':None,'matches':False,'config_written_online':False},
            'power':{'initial':None,'post_start':None,'post_stop':None},
            'requests':{'properties':False,'start':False,'cli':False,'submit':False,'stop':False},
            'cli_response':None,'cli_mode':mode,'mcp_typed_any_text':False,'mcp_submitted_any_line':False,
            'fully_automated':False,'menu_request_count':0,'ui_after_failure':'unchanged_or_not_observed',
            'cleanup':'no_device_start_requested'}


def cycle(io, command, *, mode='auto',live=False):
    """io is solely internal. Requests are 'may have reached provider', not state changes."""
    r=new_report(command,mode)
    r['evidence']='native_hcl_uia' if live else 'synthetic_test_double'
    owned=False
    step= 'preflight'
    def mark(key):
        return lambda:r['requests'].__setitem__(key,True)
    try:
        check(command in COMMANDS,'command_not_allowed')
        check(mode in ('auto','observe_operator'),'invalid_cli_mode')
        io.bind()
        # Do not disturb a recognized already-running router. An empty Qt
        # status is *not* an obstacle to reading the bound properties window.
        peek=getattr(io,'peek_state',None)
        early=peek() if peek else io.state('stopped')
        if early is not None and early!='stopped':
            r['power']['initial']=early
            raise Stop('not_observed_stopped_initially')
        step='configuration'
        io.open('properties',mark('properties'))
        memory=io.memory()
        r['configuration']['observed_memory_mb']=memory
        check(memory==PRESET_MB,'configured_memory_mismatch')
        r['configuration']['matches']=True
        io.close_child()
        step='prestart'
        st=io.state('stopped')
        r['power']['initial']=st
        check(st=='stopped','not_observed_stopped_initially')
        step='start'
        io.power('start',mark('start'))
        observed=io.state('running')
        r['power']['post_start']=observed
        check(observed=='running','no_running_readback')
        owned=True
        step='cli'
        io.open('cli',mark('cli'))
        baseline=io.ready()
        check(prompt_at_end(baseline),'no_verified_user_prompt')
        # No ordinary Qt input primitive atomically executes exactly a fixed query.
        # The enabled assisted mode observes a typed query; no automatic Enter.
        if mode=='auto':
            io.automated_query(command,baseline)
            raise Stop('shared_console_requires_operator')
        payload=io.observe_query(baseline,command)
        check(payload is not None,'no_verified_new_cli_response')
        r['cli_response']=payload
    except Stop as ex:
        r['reason']=str(ex)
    except Exception:
        r['reason']='provider_failed'
    finally:
        needs_stop=r['requests']['start']
        # Cleanup may only close our positively identified, newly opened dialog; never alter focus.
        uncertain=r['reason'] in {
            'not_hcl_foreground','session_changed','terminal_buffer_changed','terminal_focus_changed',
            'terminal_replaced','project_bytes_changed','unbound_context_menu','project_identity_unverified',
            'preexisting_surface','result_window_not_verified','target_missing_or_ambiguous',
            'new_dialog_not_verified','provider_failed','unexpected_operator_input',
            'operator_input_in_progress','operator_command_pending'}
        if io.has_child() and not uncertain:
            try: io.close_child()
            except Exception as exc:
                uncertain=True
                why=(str(exc) if isinstance(exc,Stop) else 'owned_child_close_unverified')
                r['cleanup_reason']=why
                if not r['reason'] or why in {'operator_input_in_progress','operator_command_pending'}:
                    r['reason']=why
        if needs_stop:
            r['cleanup']='manual_check_required'
            try:
                # A sent click without a running readback is NOT ownership. Never issue Stop on its basis.
                if owned and not uncertain and not io.has_child():
                    # This must still be the same foreground project, process, node and running state.
                    check(io.state('running')=='running','running_ownership_lost')
                    io.power('stop',mark('stop'))
                    state=io.state('stopped')
                    r['power']['post_stop']=state
                    check(state=='stopped','no_stopped_readback')
                    r['cleanup']='stopped_observed'
            except Stop as ex:
                if not r['reason']: r['reason']=str(ex)
            except Exception:
                if not r['reason']: r['reason']='cleanup_unverified'
        elif r['requests']['properties'] and io.has_child():
            r['cleanup']='close_owned_dialog_manually'
        r['menu_request_count']=getattr(io,'menu_requests',0)
        gui=getattr(io,'s',None)
        r['identity_gate']=getattr(gui,'identity_gate','not_evaluated')
        r['model_source']=getattr(gui,'model_source','not_observed')
        if io.has_child():
            r['ui_after_failure']='owned_dialog_may_remain_open'
        elif r['reason'] and (r['menu_request_count'] or r['requests']['properties']):
            r['ui_after_failure']='workspace_or_menu_check_required'
    if (not r['reason'] and r['configuration']['matches'] and r['cli_response'] and
        r['power']=={'initial':'stopped','post_start':'running','post_stop':'stopped'}):
        r['status']='verified_with_operator_query' if live else 'simulated'
        r['runtime_verified']=bool(live)
        r['reason']='complete'
    else:
        r['status']='incomplete' if any(r['requests'].values()) else 'blocked'
        if not r['reason']:r['reason']='unverified'
        r['failed_step']=step if not r['cli_response'] else 'cleanup'
    return r


def smoke_run(root,local,project,archive_sha256,device,command='display interface brief',
              native_pair_sha256=None,cli_mode='auto',*,catalog=DEFAULT_CATALOG):
    out=new_report(command,cli_mode)
    def denied(reason):
        out['reason']=reason
        return out
    if not getattr(local,'enable_r1_smoke',False) or not getattr(local,'enable_device_windows',False):
        return denied('r1_smoke_disabled')
    if local.platform!='nt':return denied('unsupported_platform')
    if not (local.profile=='noadmin' and local.gui_pin):
        return denied('pinned_noadmin_profile_required')
    if command not in COMMANDS:return denied('command_not_allowed')
    if not BUSY.acquire(blocking=False):return denied('another_request_in_progress')
    try:
        def checked():
            return identity(root,local,project,archive_sha256,device,catalog,native_pair_sha256)
        target=checked()
        from native_device_uia import native_session
        from r1_native_runtime import R1Runtime
        with native_session(local,target) as s:
            io=R1Runtime(s,checked)
            if cli_mode=='loopback':
                from r1_bound_cycle import native_loopback_cycle
                return native_loopback_cycle(root,local,io,command)
            return cycle(io,command,mode=cli_mode,live=True)
    except Stop as ex: return denied(str(ex))
    except (Refused, OSError):return denied('project_binding_unverified')
    except Exception:return denied('provider_failed')
    finally: BUSY.release()
