import unittest
from dataclasses import replace
from datetime import datetime
import sys

from .evidence import *
from .protocol import dry_run, initial_prompt, result, ScopeCheck

ACCESSTEST='0'*63+'1'
GUI='1'*64; WR='2'*64; VB='3'*64; BR='4'*64
P=39281  # deliberately NOT 30000+id; no endpoint is ever opened
VM='topo3-device1'
CFG=r'C:\Lab VMs\topo3\device1\topo3-device1.vbox'
GUID='16bf32d0-5247-49cd-83fe-03c38313ec44'
H=rf'2026-12-23 11:00:01,005 - HCL topo3 -  INFO: create_telnet_server success strPipeName:{win_pipe(VM)}, telnet_port:{P})'
R="2026-12-23 11:00:00,501 - INFO: SimwareWrapperRequestHandler MCPFlowR1 send_reply(done=1, errorCode=101, parameters=("+repr(win_pipe(VM))+", False))"
C=f'2026-12-23 11:00:00,047 - INFO: SimwareVM clone, strSettingFile = "{CFG}"'
START=datetime(2026,12,23,11);END=datetime(2026,12,23,11,0,2)
def route(h=(H,),w=(C,R),start=START,end=END):
    return parse_route(h,w,start=start,end=end)
def proc(pid,name,sha,parent=(1,1)):
    return Process(pid,pid*100,r'C:\Lab'+'\\'+name+'.exe',sha,parent)
def unit(s):
    g=proc(7103,'gui',GUI)
    w=proc(7131,'worker',WR,g.tag); v=proc(7182,'vm',VB); b=proc(7232,'bridge',BR,w.tag)
    return Scope(PROJECT,ARCHIVE,ACCESSTEST,r'C:\Staged\MCPFlowR1\MCPFlowR1.net','test:bookmarked-epoch',GUID,s,g,w,v,b)
A=unit(route())
PINS=tuple((p.path,p.digest) for p in (A.gui,A.wrapper,A.vm,A.bridge))
L=Row(LOOP,P,'Listen',A.bridge.pid)
E=Row(LOOP,P,'Established',A.bridge.pid,LOOP,49912)
SELF=Row(LOOP,49912,'Established',9322,LOOP,P)
VF=VMFacts(VM,CFG,GUID,GUID,("server,"+A.route.pipe,))
BEFORE=Sample(A,VF,True,True,False,(L,),(),True)
OPEN=replace(BEFORE,port_rows=(L,E),local_client_rows=(SELF,))
S=ScopeCheck(9322,49912)
def dry(**replace_with):
    values=dict(command='display version',expected=A,pins=PINS,pre=BEFORE,connected=OPEN,
        before_intent=OPEN,after_intent=OPEN,closed_response=OPEN,connection=S,peer=(LOOP,P),
        before_bytes=b'\r\n<R1>',new_bytes=b'display version\r\nH3C Comware Software, Version 7.1.064, Release 0001\r\n<R1>')
    values.update(replace_with);return dry_run(**values)
class Logs(unittest.TestCase):
    def test_accepts_actual_three_formats_and_uses_actual_port(self):
        x=route();self.assertEqual((x.vm,x.port,x.pipe),(VM,39281,win_pipe(VM)))
    def test_cannot_derive_port_from_id_or_missing_line(self):
        with self.assertRaises(Blocked):route(())
        with self.assertRaises(Blocked):route((H[:H.index('telnet_port:')]+'telnet_port:)',))
    def test_duplicate_stale_or_changed_project_rejected(self):
        for h,w in [((H,H),(C,R)),((H,),(C,R,R)),((H,),(C,R.replace(PROJECT,'Another'))),
                    ((H.replace('11:00:01','10:59:59'),),(C,R))]:
            with self.subTest(),self.assertRaises(Blocked):route(h,w)
    def test_mismatch_pipe_topology_and_traversal(self):
        for h,w in [((H.replace('HCL topo3','HCL topo4'),),(C,R)),((H,),(C,R.replace('topo3','topo4'))),
                    ((H.replace('device1','device2'),),(C,R)),((H,),(C.replace('Lab VMs','Lab VMs\\..\\Lab VMs'),R))]:
            with self.subTest(),self.assertRaises(Blocked):route(h,w)
    def test_file_not_equiv_with_casefold_or_alias(self):
        with self.assertRaises(Blocked):route((H,),(C.replace('device1\\topo3','device9\\topo3'),R))
    def test_no_stale_log_window(self):
        with self.assertRaises(Blocked):route(end=datetime(2026,12,23,13))
    def test_vbox_source_showvminfo_mode_and_uuid(self):
        r=route();self.assertEqual(verify_vbox(r,VM,CFG,GUID,'{'+GUID.upper()+'}',['server,'+r.pipe,'disconnected']),GUID)
        for m in [['tcpserver,39281'],['client,'+r.pipe],['server,'+r.pipe,'server,'+r.pipe],['server,'+r.pipe.replace('topo3','topo4')]]:
            with self.assertRaises(Blocked):verify_vbox(r,VM,CFG,GUID,GUID,m)
    def test_wrong_clone_path_or_uuid(self):
        r=route()
        for name,path,uid in [(VM,CFG+'x',GUID),(VM.replace('1','2'),CFG,GUID),(VM,CFG,GUID.replace('16bf','06bf'))]:
            with self.subTest(),self.assertRaises(Blocked):verify_vbox(r,name,path,GUID,uid,['server,'+r.pipe])

class Evidence(unittest.TestCase):
    def test_synthetic_only(self):
        d=dry();self.assertEqual(d['result'],{'comware_version':'7.1.064'})
        self.assertFalse(d['network_io'] or d['native_verified'] or d['command_was_sent'])
    def test_wildcard_and_competing_listener_rejected(self):
        for rows in [(replace(L,addr='0.0.0.0'),),(L,replace(L,addr='::')),(replace(L,pid=A.vm.pid),)]:
            d=dry(pre=replace(BEFORE,port_rows=rows));self.assertFalse(d['would_allow_fixed_query_in_scenario'])
    def test_wrong_socket_partner_or_extra_client(self):
        for sm in [replace(OPEN,local_client_rows=(replace(SELF,pid=8822),)),
                replace(OPEN,port_rows=(L,E,replace(E,remote_port=5555))),
                replace(OPEN,port_rows=(L,replace(E,remote='192.0.2.1'))),
                replace(OPEN,port_rows=(L,replace(E,state='TimeWait')))]:
            self.assertFalse(dry(before_intent=sm)['would_allow_fixed_query_in_scenario'])
    def test_live_sample_checks_vm_control_and_uart_every_time(self):
        for wrong in [replace(VF,frontend_process_arg_uuid=GUID.replace('16bf','06bf')),
                      replace(VF,uart_modes=('tcpserver,39281',)),replace(VF,cfg=CFG+'1')]:
            self.assertFalse(dry(before_intent=replace(OPEN,vbox=wrong))['would_allow_fixed_query_in_scenario'])
            self.assertIsNone(dry(closed_response=replace(OPEN,vbox=wrong))['result'])
    def test_same_installation_other_hcl_instance_wrapper_is_not_trusted(self):
        b=replace(A,wrapper=replace(A.wrapper,parent=(A.gui.pid,A.gui.born-10)))
        with self.assertRaisesRegex(Blocked,'wrapper_lineage'):
            validate_sample(replace(BEFORE,scope=b),b,allowed_images=PINS)
    def test_same_pid_different_process_snapshot_fails(self):
        bad=replace(A,wrapper=replace(A.wrapper,pid=A.gui.pid))
        with self.assertRaises(Blocked):validate_sample(replace(BEFORE,scope=bad),bad,allowed_images=PINS)
    def test_initial_existing_client_or_terminal_or_insufficient_access(self):
        for sm in [OPEN,replace(BEFORE,other_terminal_open=True),replace(BEFORE,complete=False),replace(BEFORE,started_here_and_running=False)]:
            self.assertFalse(dry(pre=sm)['would_allow_fixed_query_in_scenario'])
    def test_process_birth_exe_hash_full_path_and_tool_pid_needed(self):
        for obs in [replace(A,bridge=replace(A.bridge,born=A.bridge.born+3)),
                    replace(A,bridge=replace(A.bridge,path=r'E:\Unrelated\bridge.exe')),
                    replace(A,bridge=replace(A.bridge,digest='9'*64))]:
            self.assertFalse(dry(connected=replace(OPEN,scope=obs))['would_allow_fixed_query_in_scenario'])
        with self.assertRaises(Blocked):validate_sample(OPEN,A,allowed_images=PINS,client_pid=A.gui.pid,ephemeral=49912)
        bad=replace(A,bridge=replace(A.bridge,parent=(555,22)))
        with self.assertRaises(Blocked):validate_sample(replace(BEFORE,scope=bad),bad,allowed_images=PINS)
    def test_new_epoch_new_files_new_listener_after_send_break_entire_result(self):
        for item in [replace(OPEN,scope=replace(A,bookmark_epoch='different')),replace(OPEN,scope=replace(A,native_sha='3'*64)),
                 replace(OPEN,port_rows=(L,E,replace(E,remote_port=55171)))]:
            d=dry(after_intent=item); self.assertTrue(d['would_allow_fixed_query_in_scenario']);self.assertIsNone(d['result']);self.assertFalse(d['command_was_sent'])
    def test_mode_and_injection_and_remote_peer_rejected(self):
        for c in ['display version\r','display version\nreboot','display version | include X','Display version','']:
            self.assertFalse(dry(command=c)['would_allow_fixed_query_in_scenario'])
        for a in [('0.0.0.0',P),('localhost',P),('127.0.0.1',30001),('::1',P)]:
            self.assertFalse(dry(peer=a)['would_allow_fixed_query_in_scenario'])
    def test_no_login_wakeup_buf_or_negotiation(self):
        for buf in [b'',b'Password:',b'Press Enter to get started',b'<R1>undo ',b'\xff\xfb\x01<R1>',b'<R1>\n<R1>',b'[R1]',b'<R1>\n']:
            self.assertFalse(dry(before_bytes=buf)['would_allow_fixed_query_in_scenario'])
    def test_partial_or_old_response_not_evidence(self):
        for buf in [b'',b'<R1>',b'H3C Comware Software, Version 7.1\r\n<R1>',b'display version\r\n---- More ----\r\n<R1>',
                    b'display version\r\nH3C Comware Software, Version 7.1\r\n<R1>x',b'display version\r\n% Unknown\r\n<R1>']:
            self.assertIsNone(dry(new_bytes=buf)['result'])
    def test_line_mismatch_or_extra_command_not_evidence(self):
        b=b'display version\r\nH3C Comware Software, Version 7.1\r\n<R1>reset\r\n<R1>'
        self.assertIsNone(dry(new_bytes=b)['result'])
    def test_indented_other_prompt_or_configuration_view_is_not_version_body(self):
        for mixed in (b'  <R1>display clock',b'\t<R2>',b'   [H3C-Interface2]'):
            b=b'display version\r\nH3C Comware Software, Version 7.1\r\n'+mixed+b'\r\n<R1>'
            self.assertIsNone(dry(new_bytes=b)['result'])
    def test_interface_body(self):
        d=dry(command='display interface brief',new_bytes=b'display interface brief\r\nInterface Link Protocol Primary IP\r\nGE0/0 UP UP\r\nGE0/1 DOWN DOWN\r\n<R1>')
        self.assertEqual(d['result'],{'gigabit_rows_seen':2});self.assertFalse(d['native_verified'])
    def test_nothing_reads_from_real_socket(self):
        import ast,pathlib
        for file in ('evidence.py','protocol.py'):
            tree=ast.parse(pathlib.Path(__file__).with_name(file).read_text())
            for n in ast.walk(tree):
                if isinstance(n,ast.ImportFrom):
                    self.assertNotIn(n.module,('socket','ssl','ctypes','subprocess','os'))
                if isinstance(n,ast.Import):
                    self.assertFalse({x.name for x in n.names}&{'socket','ssl','ctypes','subprocess','os'})
if __name__=='__main__':unittest.main()
