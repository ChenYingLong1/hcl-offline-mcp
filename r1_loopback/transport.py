"""Single connected-stream query for the named, verified local HCL test router. No external endpoint parameter."""
from __future__ import annotations
from dataclasses import replace
import os, select, socket, threading, time
from .evidence import Blocked,need,validate_sample,LOOP,Row
from .protocol import initial_prompt,result,normalized,LIMIT,PROMPTS
WIRE={'display version':b'display version\r','display interface brief':b'display interface brief\r'}
BANNERS=('Press ENTER to get started','Press ENTER to get started.')
_BUSY=threading.Lock()
def empty(query):
    return dict(status='blocked',reason='unverified',command=query if query in WIRE else None,
        real_socket_opened=False,connect_attempted=False,banner_wake_attempted=False,send_attempted=False,
        complete_line_accepted_by_socket=False,readback_verified=False,connection_close_verified=False,
        fully_verified=False,configuration_written=False,gui_used=False,other_device_action=False,
        native_host_verified=False,observed=None,operator_followup=None)

def _populated(source,expected,table,epid,ep):
    # Every call resamples live HCL/VM facts and OS listener/client ownership; no old ticket/caller JSON.
    facts=source.sample_current()
    ps,cs=table(expected.route.port,ep)
    obs=replace(facts,port_rows=ps,local_client_rows=cs)
    validate_sample(obs,expected,allowed_images=source.image_pins,client_pid=epid,ephemeral=ep)
    return obs

def _read(sock,verify,end,recognize,clock):
    """A positively recognized frame also needs a subsequent quiet read: not the prefix of mixed input."""
    data=b'';good=None
    for _ in range(160):
        need(clock()<end,'timeout_without_required_frame')
        verify();sock.settimeout(min(.12,max(.015,end-clock())))
        try:part=sock.recv(4096)
        except (socket.timeout,TimeoutError):
            if good is not None:
                verify();return good
            continue
        need(part,'stream_closed_before_clean_completion');data+=part
        need(len(data)<=LIMIT,'bounded_console_limit')
        # A trailing CR in a partial TCP frame may become CRLF. Keep collecting; reject any other C0.
        normalized(data[:-1] if data.endswith(b'\r') else data)
        good=recognize(data) if not data.endswith(b'\r') else None
    raise Blocked('frame_timeout_or_receive_limit')

def _first(data):
    s=normalized(data)
    # Exact idle prompt (no scrollback) or one precisely matching clean boot invitation.
    try:return ('ready',initial_prompt(data))
    except Blocked:pass
    t=s.removeprefix('\n').removesuffix('\n')
    if t in BANNERS:return ('wake',t)
    return None

def _echo(command,prompt,data):
    if not data.endswith(prompt.encode('ascii')):return None
    return result(command,prompt,data)

def _is_closed(ob,expected,server,client,ep):
    # Refuse other clients; only the own connection's TIME_WAIT is harmless after this socket has closed.
    possible=[r for r in server if r.state!='Listen']
    need(all(r.state=='TimeWait' and r.remote==LOOP and r.remote_port==ep and r.addr==LOOP and r.pid in (0,expected.bridge.pid)
             for r in possible),'not_settled_or_other_client')
    need(not client or all(r.state=='TimeWait' and r.addr==LOOP and r.remote==LOOP and r.remote_port==expected.route.port
                             and r.pid in (0,os.getpid()) for r in client),'not_settled_or_other_client')
    return replace(ob,port_rows=tuple(r for r in server if r.state=='Listen'),local_client_rows=())

def _exercise(source,query,*,factory,table,clock=time.monotonic,sleep=time.sleep,self_pid=None,live=False,pending=None):
    """Internal transport seam. Production never accepts source/factory/table from a request."""
    if pending is None:pending=lambda sk:bool(select.select([sk],[],[],0)[0])
    out=empty(query);sock=None;expected=None;ep=None;did_connect=False;verified=False
    if query not in WIRE:return {**out,'reason':'command_not_allowed'}
    if not _BUSY.acquire(blocking=False):return {**out,'reason':'another_R1_query_in_flight'}
    pid=os.getpid() if self_pid is None else self_pid
    try:
        expected=source.bound_and_unexpired();need(expected is not None,'native_R1_source_unavailable')
        need(len(WIRE[query])<64,'bad_compiled_query')
        _populated(source,expected,table,None,None)
        sock=factory()
        sock.settimeout(1.);sock.bind((LOOP,0)) # literal IPv4 loopback; never a name, wildcard or route outside the host
        local=sock.getsockname();ep=local[1]
        need(local[0]==LOOP and 0<ep<=65535 and ep!=expected.route.port,'client_not_local')
        _populated(source,expected,table,None,None)
        out['connect_attempted']=True
        sock.connect((LOOP,expected.route.port));did_connect=True;out['real_socket_opened']=bool(live)
        def verify():
            need(source.bound_and_unexpired()==expected and sock.getsockname()==(LOOP,ep) and
                 sock.getpeername()==(LOOP,expected.route.port),'source_or_peer_changed')
            return _populated(source,expected,table,pid,ep)
        verify();out['native_host_verified']=bool(live)
        def submit(mark,buf):
            verify()
            # Reject already-pending bytes (could be fresh input) immediately before this one write.
            # A point-in-time snapshot cannot prove perpetual exclusivity for an undocumented serial bridge.
            need(not pending(sock),'unexpected_input_before_submit')
            out[mark]=True
            n=sock.send(buf);need(n==len(buf),'partial_or_failed_write_no_retry')
            if mark=='send_attempted':out['complete_line_accepted_by_socket']=True
            verify()
        ready=_read(sock,verify,clock()+4.,_first,clock)
        if ready[0]=='wake':
            submit('banner_wake_attempted',b'\r') # never sent on an empty stream or generic login/pager
            ready=_read(sock,verify,clock()+4.,_first,clock)
        need(ready[0]=='ready' and ready[1] in PROMPTS,'no_fresh_idle_R1_prompt')
        submit('send_attempted',WIRE[query])
        answer=_read(sock,verify,clock()+9.,lambda d:_echo(query,ready[1],d),clock)
        verify();out['readback_verified']=True;out['observed']=answer;verified=True
    except (Blocked,OSError) as e:
        out['reason']=str(e) if isinstance(e,Blocked) else 'local_transport_or_OS_error'
    except Exception:
        out['reason']='native_provider_unavailable_or_changed'
    finally:
        if sock is not None:
            try:sock.close()
            except OSError:out['reason']='could_not_close_own_socket'
        if did_connect and expected is not None:
            for _ in range(8):
                try:
                    need(source.bound_and_unexpired()==expected,'source_changed_after_close')
                    obs=source.sample_current();sv,cl=table(expected.route.port,ep)
                    released=_is_closed(obs,expected,sv,cl,ep)
                    validate_sample(released,expected,allowed_images=source.image_pins)
                    out['connection_close_verified']=True;break
                except Exception:
                    sleep(.07)
            if not out['connection_close_verified']:out['operator_followup']='check_this_R1_console_and_ownership_before_stopping'
        if verified and out['connection_close_verified']:
            out.update(status='verified' if live else 'simulated',reason='own_fresh_echo_result_returned_and_connection_closed',
                       fully_verified=bool(live))
        elif verified:out['reason']='readback_seen_close_not_verified'
        if out['send_attempted'] and not out['readback_verified']:
            out['operator_followup']=('possible_unfinished_input_in_R1_do_not_clear_or_resend' if not out['complete_line_accepted_by_socket'] else 'do_not_resend_automatically')
        _BUSY.release()
    return out

def run_current(host,query):
    """Installed-host entry only. It cannot accept a port, endpoint, proof file, callback or free-form command."""
    if type(query) is not str or query not in WIRE:return {**empty(''),'reason':'query_not_allowed'}
    if os.name!='nt':return {**empty(query),'reason':'Windows_current_HCL_session_required'}
    try:
        # Shipping the transport on its own grants no access. No fallback to a pasted ticket.
        from .hcl_r1_native_collector import trusted_current_r1
        from .win_tcp import table_pair
        source=trusted_current_r1(host,query)
        need(source is not None,'missing_native_R1_attestation')
    except Blocked as e:return {**empty(query),'reason':str(e)}
    except ModuleNotFoundError as e:
        return {**empty(query),'reason':'native_psutil_dependency_missing' if e.name=='psutil' else 'no_reviewed_current_HCL_R1_collector'}
    except Exception:return {**empty(query),'reason':'no_reviewed_current_HCL_R1_collector'}
    try:
        return _exercise(source,query,factory=lambda:socket.socket(socket.AF_INET,socket.SOCK_STREAM,socket.IPPROTO_TCP),
                         table=table_pair,live=True)
    finally:source.close()
