"""READ-ONLY/offline R1 bridge study. No socket, subprocess, GUI, HTTP or outbound adapter."""
from dataclasses import dataclass
from datetime import datetime, timedelta
import ntpath
import re
from uuid import UUID

PROJECT, DEVICE = 'MCPFlowR1', 'R1'
ARCHIVE = '4e9d9dd8ad6b17989a7640f4fa3096fac0fa4cf578e6d0338e8aa2507b79ae59'
LOOP = '127.0.0.1'
TS = r'(?P<t>\d{4}-\d{2}-\d{2} \d\d:\d\d:\d\d,\d{3})'
TOPO = r'topo[1-9][0-9]{0,5}'
PIPE = r'\\\\\.\\pipe\\(?P<vm>'+TOPO+r'-device1)'
BRIDGE_LINE = re.compile(TS+r' - HCL (?P<top>'+TOPO+r') -\s*INFO: create_telnet_server success strPipeName:'+PIPE+r', telnet_port:(?P<port>[1-9]\d{0,4})\)')
WRAPPER_REPLY_LINE = re.compile(TS+r" - INFO: SimwareWrapperRequestHandler (?P<project>[A-Za-z0-9_ -]{1,100}) send_reply\(done=1, errorCode=101, parameters=\('(?P<reprpipe>[^'\r\n]{5,110})', False\)\)")
CFG_LINE = re.compile(TS+r' - INFO: SimwareVM clone, strSettingFile = "(?P<path>[^"\r\n]{6,500})"')
SHA = re.compile('[0-9a-f]{64}')
class Blocked(ValueError):
    """No permission to open any endpoint follows from this study's output."""
def need(flag,msg):
    if not flag: raise Blocked(msg)
def ts(m): return datetime.strptime(m['t'],'%Y-%m-%d %H:%M:%S,%f')
def normpath(path):
    need(isinstance(path,str) and re.match(r'^[A-Za-z]:[\\/]',path)
         and len(path)<=500 and not re.search('[\x00-\x1f"<>\x7f]',path)
         and not ({'.','..'} & set(re.split(r'[\\/]+',path))) and ':' not in path[2:],
         'unsafe_absolute_path')
    return ntpath.normcase(ntpath.normpath(path))
def win_pipe(vm): return '\\\\.\\pipe\\'+vm
def one(e,reason):
    need(len(e)==1,reason)
    return e[0]
@dataclass(frozen=True)
class Route:
    vm:str
    cfg:str
    pipe:str
    port:int

def parse_route(hcl_new,wrapper_new,*,start,end):
    """Feed only bounded slices appended after new start; actual file-ID/bookmarks are the host's job.
    5.10.3 known spellings only. An unrecognised format is not a reason to infer port from device ID.
    """
    need(start.tzinfo is None and end.tzinfo is None and timedelta(0)<end-start<=timedelta(minutes=8),'bad_log_window')
    for lines in (hcl_new,wrapper_new):
        need(isinstance(lines,(list,tuple)) and len(lines)<=4096 and all(isinstance(l,str) and len(l)<=4096 for l in lines),'invalid_new_log_slice')
    bridges=[m for l in hcl_new if (m:=BRIDGE_LINE.fullmatch(l))]
    bridge=one(bridges,'absent_or_ambiguous_bridge')
    vm=bridge['vm']
    need(vm==bridge['top']+'-device1','different_topo')
    pipe=win_pipe(vm)
    replies=[m for l in wrapper_new if (m:=WRAPPER_REPLY_LINE.fullmatch(l)) and m['reprpipe']==pipe.replace('\\','\\\\')]
    reply=one(replies,'absent_or_ambiguous_native_project_pipe')
    need(reply['project']==PROJECT,'wrong_native_project')
    cfgs=[]
    for l in wrapper_new:
        m=CFG_LINE.fullmatch(l)
        if m and ntpath.basename(m['path']).lower()==vm+'.vbox':
            cfgs.append(m)
    cf=one(cfgs,'absent_or_ambiguous_vm_cfg')
    cfg=normpath(cf['path'])
    need(cfg.endswith('\\'+bridge['top']+'\\device1\\'+vm+'.vbox'),'vm_cfg_mismatch')
    need(start<=ts(cf)<=ts(bridge)<=end and start<=ts(reply)<=ts(bridge),'not_current_log_epoch')
    port=int(bridge['port'])
    need(1024<=port<=65535,'invalid_runtime_console_port')
    return Route(vm,cfg,pipe,port)

def uuid_value(s):
    need(isinstance(s,str) and re.fullmatch(r'\{?[A-Fa-f0-9]{8}(?:-[A-Fa-f0-9]{4}){3}-[A-Fa-f0-9]{12}\}?',s)
         and (s.startswith('{')==s.endswith('}')),'bad_vm_uuid')
    uid=UUID(s.strip('{}'))
    need(uid.int!=0,'zero_vm_uuid')
    return str(uid)
def verify_vbox(route,name,cfgpath,uuid,vm_process_arg_uuid,uart_modes):
    """A host collector must independently bind these to the exact VBox process and settings file.
    Both string fields are already-decoded VBox output, not interpolated shell commands.
    """
    need(name==route.vm and normpath(cfgpath)==route.cfg,'vbox_name_or_cfg_disagrees')
    uid=uuid_value(uuid)
    need(uid==uuid_value(vm_process_arg_uuid),'vbox_process_different_uuid')
    need(isinstance(uart_modes,(list,tuple)) and len(uart_modes)<=4 and
          [x for x in uart_modes if x not in ('disconnected','off')]==['server,'+route.pipe],
          'different_or_ambiguous_guest_uart')
    return uid

@dataclass(frozen=True)
class Process:
    pid:int
    born:int     # OS creation identity, not a wall clock guessed from a log
    path:str
    digest:str
    parent:tuple # (pid, birth identity) of independently verified OS parent, if applicable
    @property
    def tag(self): return self.pid,self.born
@dataclass(frozen=True)
class Row:
    addr:str
    port:int
    state:str
    pid:int
    remote:str='0.0.0.0'
    remote_port:int=0
@dataclass(frozen=True)
class Scope:
    # This type models a trusted local collector, NOT a tool, RPC or accepted JSON ticket.
    project:str
    original_sha:str
    native_sha:str
    net_path:str
    bookmark_epoch:str
    vm_uuid:str
    route:Route
    gui:Process
    wrapper:Process
    vm:Process
    bridge:Process
@dataclass(frozen=True)
class VMFacts:
    name:str
    cfg:str
    uuid:str
    frontend_process_arg_uuid:str
    uart_modes:tuple
@dataclass(frozen=True)
class Sample:
    scope:Scope
    vbox:VMFacts
    exact_project_open:bool
    started_here_and_running:bool
    other_terminal_open:bool
    port_rows:tuple         # all IPv4 AND IPv6 OS states for ONLY this local port
    local_client_rows:tuple # reverse tuple from the OS for self's ephemeral port
    complete:bool           # read permissions and both address families checked (not inferred)

def validate_sample(obs,expected,*,allowed_images,client_pid=None,ephemeral=None):
    """Gate for an independently bound test. current == expected is rechecked before & after.
    A frozen expected scope/pins must be created by a trusted host before any adapter can exist.
    It is never accepted via an MCP argument. An empty connection table is not an exclusivity proof.
    """
    a=obs.scope
    need(obs.complete and obs.exact_project_open and obs.started_here_and_running and not obs.other_terminal_open,
         'runtime_or_terminal_not_clear')
    need(a==expected and a.project==PROJECT and a.original_sha==ARCHIVE and SHA.fullmatch(a.native_sha)
         and a.bookmark_epoch and normpath(a.net_path).endswith('\\mcpflowr1\\mcpflowr1.net'),'changed_or_wrong_project_epoch')
    need(re.fullmatch(TOPO+r'-device1',a.route.vm) and a.route.pipe==win_pipe(a.route.vm)
         and type(a.route.port) is int and 1024<=a.route.port<=65535,'invalid_received_r1_route')
    vb=obs.vbox
    need(verify_vbox(a.route,vb.name,vb.cfg,vb.uuid,vb.frontend_process_arg_uuid,vb.uart_modes)==uuid_value(a.vm_uuid),
         'vm_disagrees_with_bound_session')
    procs=(a.gui,a.wrapper,a.vm,a.bridge)
    need(len(allowed_images)==4,'missing_host_image_pins')
    for p,(path,digest) in zip(procs,allowed_images):
        need(type(p.pid) is int and type(p.born) is int and p.pid>0 and p.born>0 and
             normpath(p.path)==normpath(path) and SHA.fullmatch(digest) and p.digest==digest,'process_image_or_birth_not_bound')
    for p in procs:
        for q in procs:
            need(p.pid!=q.pid or p==q,'pid_reused_or_ambiguous')
    # A bridge may be in GUI/wrapper itself. Do not assume every user's HCL has an external piped.exe.
    # Unknown process ownership/chain is never reconstructed from a TCP port number or basename.
    need(a.wrapper==a.gui or a.wrapper.parent==a.gui.tag,'unknown_runtime_wrapper_lineage')
    need(a.bridge in (a.gui,a.wrapper) or a.bridge.parent in (a.gui.tag,a.wrapper.tag),'unknown_bridge_lineage')
    need(all(type(e) is Row and e.port==a.route.port for e in obs.port_rows),'invalid_port_row_scope')
    ls=[e for e in obs.port_rows if e.state=='Listen']
    listener=one(ls,'not_exactly_one_listener')
    need(listener.addr==LOOP and listener.pid==a.bridge.pid,'listener_is_wildcard_remote_or_foreign')
    active=[e for e in obs.port_rows if e.state!='Listen']
    if client_pid is None and ephemeral is None:
        need(not active and not obs.local_client_rows,'existing_or_uncertain_other_client')
    else:
        need(type(client_pid) is int and client_pid>0 and type(ephemeral) is int and
             1<=ephemeral<=65535 and ephemeral!=a.route.port,'bad_self_endpoint')
        need(active==[Row(LOOP,a.route.port,'Established',a.bridge.pid,LOOP,ephemeral)]
             and obs.local_client_rows==(Row(LOOP,ephemeral,'Established',client_pid,LOOP,a.route.port),),
             'other_client_or_unproven_socket_pair')
    return True
