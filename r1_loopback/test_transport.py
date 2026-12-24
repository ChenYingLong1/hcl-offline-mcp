import socket, struct, unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock,patch
from .test_evidence import A,PINS,BEFORE,L,E,SELF,P,START,END,H,C,R
from .transport import _exercise,run_current
from .evidence import Blocked
from .win_tcp import decode
from .native_route import native_route

ANS=b'display version\r\nH3C Comware Software, Version 7.1.064, Release 0001\r\n<R1>'
Q='display version'
class Sock:
    def __init__(self,buf):
        self.buf=list(buf);self.sent=[];self.up=False;self.closed=False;self.partial=False
    def settimeout(self,t):pass
    def bind(self,l):assert l==('127.0.0.1',0)
    def connect(self,d):assert d==('127.0.0.1',P);self.up=True
    def getsockname(self):return ('127.0.0.1',SELF.port)
    def getpeername(self):return ('127.0.0.1',P)
    def recv(self,n):
        if not self.buf:raise socket.timeout
        v=self.buf.pop(0)
        if v is None:raise socket.timeout
        return v
    def send(self,p):self.sent.append(p);return (len(p)-1) if self.partial else len(p)
    def close(self):self.closed=True
class Transport(unittest.TestCase):
    def go(self,buf,*,bypass=False,partial=False,rewrite=None,pending=lambda s:False,q=Q):
        sk=Sock(buf);sk.partial=partial;self.sk=sk
        src=SimpleNamespace(bound_and_unexpired=lambda:A,sample_current=lambda:BEFORE,image_pins=PINS)
        def table(port,ep):
            if sk.closed or not sk.up:v=((L,),())
            else:v=((L,E),(SELF,))
            return rewrite(sk,ep,v) if rewrite else v
        return _exercise(src,q,factory=lambda:sk,table=table,sleep=lambda t:None,self_pid=SELF.pid,pending=pending)
    def test_fixed_query_echo_match_and_clean_close(self):
        r=self.go([b'<R',b'1>',None,b'display ver',ANS[len(b'display ver'):],None])
        self.assertEqual(r['status'],'simulated');self.assertEqual(self.sk.sent,[b'display version\r'])
        self.assertTrue(r['readback_verified']);self.assertFalse(r['fully_verified']);self.assertTrue(r['connection_close_verified'])
    def test_only_exact_boot_banner_allows_single_empty_carriage_return(self):
        r=self.go([b'\r\nPress ENTER to get started.\r\n',None,b'<R1>',None,ANS,None])
        self.assertTrue(r['readback_verified']);self.assertEqual(self.sk.sent,[b'\r',b'display version\r'])
        r=self.go([b'Press ENTER to get started.',None,b'Press ENTER to get started.',None])
        self.assertFalse(r['send_attempted']);self.assertEqual(self.sk.sent,[b'\r'])
    def test_no_wake_on_silence_login_partial_or_telnet_negotiation(self):
        for b in ([],[b'Password:'],[b'Press Enter to continue'],[b'<R1>display'],[b'\xff\xfd\x03']):
            r=self.go(b)
            self.assertEqual(self.sk.sent,[]);self.assertFalse(r['send_attempted'])
    def test_never_general_commands(self):
        for q in ('display version\nsave','save','quit','system-view'):
            r=self.go([],q=q);self.assertFalse(self.sk.up);self.assertFalse(r['send_attempted'])
    def test_remote_wildcard_foreign_concurrent_or_stale_pid(self):
        for bad in (replace(L,addr='0.0.0.0'),replace(L,addr='::'),replace(L,pid=L.pid+1)):
            r=self.go([],rewrite=lambda s,e,v:((bad,),()));self.assertFalse(r['connect_attempted'])
        r=self.go([b'<R1>',None],rewrite=lambda s,e,v:((L,E,replace(E,remote_port=54088)),(SELF,)) if s.up else v)
        self.assertTrue(r['connect_attempted']);self.assertFalse(r['send_attempted'])
    def test_other_fresh_input_before_submit(self):
        r=self.go([b'<R1>',None],pending=lambda s:True)
        self.assertFalse(r['send_attempted']);self.assertEqual(self.sk.sent,[])
    def test_partial_write_not_retried(self):
        r=self.go([b'<R1>',None,ANS,None],partial=True)
        self.assertTrue(r['send_attempted']);self.assertFalse(r['complete_line_accepted_by_socket']);self.assertEqual(len(self.sk.sent),1);self.assertIn('unfinished',r['operator_followup'])
    def test_missing_echo_foreign_prompt_or_pager_does_not_pass(self):
        for b in (ANS[15:],ANS.replace(b'<R1>',b'<R2>'),ANS.replace(b'Release 0001',b'Release 0001\r\n---- More ----')):
            r=self.go([b'<R1>',None,b,None]);self.assertFalse(r['readback_verified']);self.assertEqual(len(self.sk.sent),1)
    def test_competing_after_query_rejects_result(self):
        def replay(sk,ep,v):
            if sk.sent and not sk.closed:return ((L,E,replace(E,remote_port=54088)),(SELF,))
            return v
        r=self.go([b'<R1>',None,ANS,None],rewrite=replay)
        self.assertTrue(r['send_attempted']);self.assertFalse(r['readback_verified'])
    def test_nocollector_never_uses_socket(self):
        with patch('r1_loopback.transport.os.name','nt'),patch('r1_loopback.transport.socket.socket',side_effect=AssertionError):
            r=run_current(object(),Q)
            self.assertFalse(r['connect_attempted']);self.assertIn(r['reason'],('no_reviewed_current_HCL_R1_collector','native_local_MCP_host_required'))
    def test_IP_helper_scope_v4v6(self):
        def dword(p):return struct.pack('<I',socket.htons(p))
        v=struct.pack('<I',1)+struct.pack('<I',2)+bytes([127,0,0,1])+dword(P)+b'\0'*8+struct.pack('<I',L.pid)
        self.assertEqual(decode(v,4,{P}),(L,));self.assertEqual(decode(v,4,{31}),())
        v6=struct.pack('<I',1)+b'\0'*20+dword(P)+b'\0'*24+struct.pack('<II',2,L.pid)
        self.assertEqual(decode(v6,6,{P})[0].addr,'::')
        with self.assertRaises(Blocked):decode(v6[:-1],6,{P})
    def test_anchored_current_hcl_and_exact_wrapper_project_identity(self):
        path=A.net_path;h0='2026-12-23 11:00:00,001 - HCL topo3 -  INFO: '
        hs=[h0+'NETFile::import_net_file('+path+')',h0+'NETFile.py: import_net_file, path = '+path,h0+'Dynagen::open_config('+path+')',h0+'Workspace 1205 --- '+path]+[h0+'Workspace--load_NET_file '+str(i)+' 2026-12-23 11:00:00.' for i in range(1,5)]+[H]
        w0="2026-12-23 11:00:00,001 - WARNING: SimwareTopo __init__, TopoName is topo3, TopoPath is '"+path.rsplit('\\',1)[0]+"', TopoUDPPort is 10000"
        w1="2026-12-23 11:00:00,011 - WARNING: SimwareWrapperRequestHandler do_simware_create(['R1', '1', '0', '2100', '384', '600', 'msr36_b75.vmdk'])"
        ws=[w0,w1,C,R]
        self.assertEqual(native_route(hs,ws,path=path,start=START,end=END).port,P)
        for foreign in ('NetFile::import_net_file(C:\\Elsewhere\\Q.net)','Dynagen::open_config(C:\\Elsewhere\\Q.net)','Workspace--load_NET_file 1 2026-12-23 11:00:01.'):
            with self.assertRaises(Blocked):native_route(hs+[h0+foreign],ws,path=path,start=START,end=END)
        for a,b in ((hs,ws+[w1]),(hs+[h0+'normal_close'],ws),(hs,ws+[w0]),(hs,[w0,w1.replace('R1','R2'),C,R])):
            with self.assertRaises(Blocked):native_route(a,b,path=path,start=START,end=END)
