"""An offline, non-transport state machine for the single known school-lab R1.
No sockets are created; only a future independently reviewed trusted Windows adapter could use the decisions.
"""
from dataclasses import dataclass
import re
from .evidence import Blocked, need, validate_sample

COMMANDS=('display version','display interface brief')
PROMPTS=('<H3C>','<R1>')
PROMPT=re.compile(r'^<[^>\r\n]{1,32}>')
REJECT=re.compile(r'(?im)^\s*(?:%|\^|login\s*:|username\s*:|password\s*:|error\s*:|----\s*more\s*----|.*press\s+(?:enter|return)|.*(?:unrecognized command|permission denied))')
V=re.compile(r'(?im)^\s*H3C Comware(?: Platform)? Software,?\s+Version\s+([0-9]+(?:\.[0-9]+){1,3})(?:\s|,|$)')
HDR=re.compile(r'(?im)^\s*Interface\s+Link\s+(?:Protocol|Speed|Type)\b[^\n]*$')
ROW=re.compile(r'(?im)^\s*((?:GE|GigabitEthernet)[0-9]+/[0-9]+(?:/[0-9]+)?)\s+(?:UP|DOWN|ADM)\b')
LIMIT=16384
def normalized(data):
    need(type(data) is bytes and len(data)<=LIMIT,'oversize_or_missing_stream')
    # Unknown Telnet options/control sequences are not silently discarded or blindly acknowledged.
    need(all(0x20<=n<0x7f or n in (9,10,13) for n in data),'unsupported_wire_encoding_or_negotiation')
    # Only CRLF or LF. Standalone CR could rewrite displayed content.
    text=data.replace(b'\r\n',b'\n')
    need(b'\r' not in text,'unknown_terminal_cursor_state')
    return text.decode('ascii')
def initial_prompt(fresh):
    s=normalized(fresh)
    need(s!='' and not REJECT.search(s),'not_a_ready_prompt')
    # Strict by design. No blind Return to solicit a prompt; no historical prompt scrollback.
    need(s in PROMPTS or s.removeprefix('\n') in PROMPTS,'missing_or_ambiguous_fresh_prompt')
    return s.split('\n')[-1]
def result(command,prompt,new_bytes):
    need(command in COMMANDS and prompt in PROMPTS,'unbound_query')
    s=normalized(new_bytes)
    lines=s.split('\n')
    need(len(lines)>=3 and lines[0]==command and lines[-1]==prompt,'new_echo_or_prompt_missing')
    body='\n'.join(lines[1:-1])
    need(not REJECT.search(body) and not any(PROMPT.match(v) or re.match(r'^\[[^\]]+\]',v) for v in (line.lstrip(' \t') for line in lines[1:-1])),
         'unexpected_input_or_pager')
    if command==COMMANDS[0]:
        m=V.search(body)
        need(bool(m),'not_a_version_result')
        return {'comware_version':m[1]}
    m=HDR.search(body); need(bool(m),'not_an_interface_table')
    rows=ROW.findall(body[m.end():]);need(bool(rows),'no_gigabit_row')
    return {'gigabit_rows_seen':len(set(x.lower() for x in rows))}

@dataclass(frozen=True)
class ScopeCheck:
    # Exact client_port must come from getsockname(), peer must be confirmed as (127.0.0.1,route.port)
    self_pid:int
    client_port:int
    def verify(self,obs,expected,pins):
        return validate_sample(obs,expected,allowed_images=pins,client_pid=self.self_pid,ephemeral=self.client_port)

def dry_run(command,expected,pins,pre,connected,before_intent,after_intent,closed_response,
            connection,peer,before_bytes,new_bytes):
    """Test/replay only. No real send, no claimed execution, no to-be-sent user string.
    A real adapter must poll continuously from connection to final result and establish post-close ownership separately.
    """
    out={'evidence':'offline_synthetic_or_replay','network_io':False,'native_verified':False,
         'command_was_sent':False,'would_allow_fixed_query_in_scenario':False,'result':None}
    try:
        need(type(command) is str and command in COMMANDS,'query_not_allowed')
        validate_sample(pre,expected,allowed_images=pins)
        need(peer==('127.0.0.1',expected.route.port),'peer_not_the_bound_loopback')
        connection.verify(connected,expected,pins)
        prompt=initial_prompt(before_bytes)
        connection.verify(before_intent,expected,pins)
        out['would_allow_fixed_query_in_scenario']=True
        # A later transport, if approved, would emit only compiled COMMANDS[index] + CR once.
        # It must never reuse GUI focus or a terminal's arbitrary edit buffer.
        connection.verify(after_intent,expected,pins)
        observed=result(command,prompt,new_bytes)
        connection.verify(closed_response,expected,pins)
        out['result']=observed
        out['reason']='fresh_result_in_scenario_only'
    except Blocked as ex:
        out['reason']=str(ex)
    return out
