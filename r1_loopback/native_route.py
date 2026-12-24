"""Current-epoch native project/device witnesses. Slices must originate after THIS HCL start.
Pure parser, never a way for a caller to send its own evidence to the public runtime.
"""
from datetime import datetime
import ntpath,re
from .evidence import parse_route,CFG_LINE,TS,TOPO,one,need,normpath,PROJECT,Blocked

_INIT=re.compile(TS+r" - WARNING: SimwareTopo __init__, TopoName is (?P<top>"+TOPO+r"), TopoPath is '(?P<dir>[^'\r\n]+)', TopoUDPPort is [0-9]{1,5}")
_CREATE=re.compile(TS+r" - WARNING: SimwareWrapperRequestHandler do_simware_create\(\['R1', '1', '0', '2100', '384', .{1,1500}\]\)")
_H=re.compile(TS+r' - HCL (?P<top>'+TOPO+r') -\s*(?:INFO|WARNING|DEBUG): (?P<body>.*)')
def native_layout(hcl,wrapper,*,path,start,end):
    approved=normpath(path)
    need(approved.endswith('\\mcpflowr1\\mcpflowr1.net'),'wrong_net_name')
    init=one([m for l in wrapper if (m:=_INIT.fullmatch(l))],'missing_or_ambiguous_topology_root')
    topo=init['top']
    def stamp(m):return datetime.strptime(m['t'],'%Y-%m-%d %H:%M:%S,%f')
    def strict(v):
        raw=v.strip().replace('/','\\')
        need(len(raw)>=5 and raw[1:3]==':\\' and
             not ('...' in raw or '…' in raw or any(not x or x.rstrip(' .')!=x or x in ('.','..') for x in raw[3:].split('\\'))),
             'unverified_project_path_spelling')
        return normpath(raw)
    need(strict(path)==approved,'wrong_project_path')
    state=0
    for line in hcl:
        m=_H.fullmatch(line)
        low=line.casefold()
        # Never treat an unrecognized spelling of a lifecycle transition as inert.
        need(not any(x in low for x in ('normal_close','final finish successfully','close_project','close project')),'project_closed')
        if not any(x in low for x in ('import_net_file','dynagen::open_config','workspace 1205','workspace--load_net_file')):continue
        need(m and m['top']==topo and start<=stamp(m)<=end,'foreign_or_unknown_load_evidence')
        body=m['body'];v=body.casefold()
        if state==0 and v.startswith('netfile::import_net_file(') and body.endswith(')'):
            need(strict(body[body.index('(')+1:-1])==approved,'different_project_loaded')
        elif state==1 and v.startswith('netfile.py: import_net_file, path = '):
            need(strict(body.split('=',1)[1])==approved,'different_project_loaded')
        elif state==2 and v.startswith('dynagen::open_config(') and body.endswith(')'):
            need(strict(body[body.index('(')+1:-1])==approved,'different_project_loaded')
        elif state==3 and v.startswith('workspace 1205 --- '):
            need(strict(body.split('--- ',1)[1])==approved,'different_workspace')
        elif 4<=state<=7:
            frag=re.fullmatch(r'workspace--load_net_file ([1-4])\s+(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)(?:[.,]\d{0,6})?',v)
            need(frag and int(frag[1])==state-3,'unexpected_reload_or_stage')
            try:actual=datetime.strptime(frag[2],'%Y-%m-%d %H:%M:%S')
            except ValueError:raise Blocked('invalid_workspace_stage_time') from None
            need(abs((stamp(m)-actual).total_seconds())<=5,'invalid_workspace_stage_time')
        else:raise Blocked('foreign_or_reopened_project')
        state+=1
    need(state==8,'not_single_current_project_load')
    need(not any('normal_close' in line.lower() or 'final finish successfully' in line.lower() for line in wrapper),'wrapper_closed')
    inits=[m for line in wrapper if (m:=_INIT.fullmatch(line))]
    init=one(inits,'missing_or_ambiguous_topology_root')
    need(start<=stamp(init)<=end and init['top']==topo and normpath(init['dir'])==ntpath.dirname(approved),'different_topology_root')
    creates=[l for l in wrapper if ' do_simware_create(' in l]
    create=_CREATE.fullmatch(one(creates,'additional_or_missing_device_create'))
    need(create and stamp(init)<=stamp(create)<=end,'wrong_R1_native_identity')
    vm=topo+'-device1'
    cfg=one([m for l in wrapper if (m:=CFG_LINE.fullmatch(l)) and ntpath.basename(m['path']).casefold()==vm+'.vbox'],
            'missing_or_ambiguous_clone')
    need(start<=stamp(cfg)<=end,'old_vm_setting_path')
    return topo,vm,strict(cfg['path'])
def native_route(hcl,wrapper,*,path,start,end):
    topo,vm,cfg=native_layout(hcl,wrapper,path=path,start=start,end=end)
    r=parse_route(hcl,wrapper,start=start,end=end)
    need((vm,cfg)==(r.vm,r.cfg),'project_map_or_vm_cfg_mismatch')
    return r
