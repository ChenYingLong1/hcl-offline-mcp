import argparse, contextlib, contextvars, os, pathlib, tempfile, threading, unittest
from datetime import datetime,timedelta
from types import SimpleNamespace
from unittest.mock import Mock,patch
from bounded import Refused
from local_hcl import LocalHcl,configured,add_launch_arguments,GUI_SHA256,NOADMIN_SHA256,OTHER_HCL
from r1_native_binding import PROJECT,DEVICE,ARCHIVE
import r1_local_consent as g
from r1_local_consent_ui import TypedCode,KEYDOWN,approve_locally
P=r'C:\HCL Work\staged\MCPFlowR1\MCPFlowR1.net'
H='a'*64
BASE=datetime(2026,12,23,10,56,10)
def rows(p=P,t=BASE,topo='topo1'):
    d=t.strftime('%Y-%m-%d %H:%M:%S,%f')[:-3]
    return [f'{d} - HCL {topo} -  INFO: {e}' for e in (
        'NETFile::import_net_file('+p+')','NETFile.py: import_net_file, path = '+p,'Dynagen::open_config('+p+')',
        'Workspace 1205 --- '+p,*['Workspace--load_NET_file '+str(i)+' '+t.strftime('%Y-%m-%d %H:%M:%S.') for i in range(1,5)])]
class Confirm(unittest.TestCase):
    def feed(self,code='298654',now=0,msg=KEYDOWN,bits=1<<16,**kwargs):
        c=TypedCode(code,1,lambda:now)
        args=dict(origin=1,device=1,focused=True,mods=False,down=True);args.update(kwargs)
        for v in [ord(x) for x in '298654']+[13]:c.key(msg,v,bits,**args)
        return c
    def test_hardware_only(self):
        self.assertTrue(self.feed().accepted)
        for kw in (dict(origin=0),dict(origin=2),dict(origin=4),dict(device=2),dict(device=0),dict(focused=False),
                   dict(mods=True),dict(down=False),dict(bits=0),dict(bits=(1<<30)|(1<<16)),dict(msg=0x0102),
                   dict(msg=0x0302),dict(msg=0x0111),dict(now=1),dict(code='000000')):
            with self.subTest(kw=kw):self.assertFalse(self.feed(**kw).accepted)
    def test_all_identity_fields_separate_visible_lines(self):
        from r1_local_consent_ui import details
        f=dict(gui_pid=5151,gui_birth=37,net_sha256='a'*64,project_json_sha256='b'*64,native_pair_sha256='c'*64)
        v=details('R1 属性',P,f);lines=v.splitlines()
        self.assertEqual(v.count('\r\n'),9)
        self.assertNotIn(r'\r\n',v)
        self.assertIn('SHA-256：'+'a'*64,lines);self.assertIn('SHA-256：'+'b'*64,lines)
        self.assertIn('.net 文件：'+P,lines);self.assertTrue(next(q for q in lines if q.startswith('JSON 文件：')).endswith(r'\MCPFlowR1\project.json'))
    def test_no_nonwindows_approval(self):
        if os.name!='nt':self.assertFalse(approve_locally(0,'',P,{},'111111',100))
    def test_disabled_default(self):
        l=LocalHcl()
        self.assertIsNone(g.current_pair(l,'r'))
        with g.operation('r',l,'hcl_r1_smoke_run',{},None):pass
    def test_flags(self):
        p=argparse.ArgumentParser();add_launch_arguments(p)
        good=['--enable-hcl-launch','--enable-device-windows','--hcl-noadmin-exe',str(pathlib.Path.cwd()/OTHER_HCL),
              '--hcl-noadmin-gui-sha256',GUI_SHA256,'--hcl-sha256',NOADMIN_SHA256,'--enable-r1-local-approval']
        l=configured(p.parse_args(good));self.assertTrue(l.r1_local_approval_enabled);self.assertIsNone(l.native_r1_pair_sha256)
        for a in ([good[-1]],good+['--hcl-r1-native-pair-sha256',H],good+['--allow-hcl-uac-prompt'],[x for x in good if x!='--enable-device-windows']):
            with self.assertRaises(Refused):configured(p.parse_args(a))
    def test_no_approval_from_normal_tool(self):
        l=SimpleNamespace(r1_local_approval_enabled=True)
        with g.operation('r',l,'hcl_status',{},None):
            with self.assertRaises(Refused):g.current_pair(l,'r')
        with self.assertRaises(Refused):g._purpose('hcl_r1_smoke_run',{'command':'save'})
    def test_explicit_exact_intent(self):
        l=SimpleNamespace(r1_local_approval_enabled=True,platform='nt',profile='noadmin',gui_pin=GUI_SHA256,
                          enable_device_windows=True,pending=object(),enable_r1_smoke=True)
        a=dict(native_pair_sha256=H,device=DEVICE,project=PROJECT,archive_sha256=ARCHIVE)
        for diff in ({'device':'R2'},{'native_pair_sha256':None},{'native_pair_sha256':'1'},{'project':'other'},{'archive_sha256':'f'*64}):
            with self.assertRaises(Refused),patch('r1_local_consent_ui.approve_locally',side_effect=AssertionError):
                with g.operation('r',l,'hcl_r1_smoke_run',dict(a,**diff),None):raise AssertionError
    def test_one_use_bound_owner_thread_copy(self):
        local=SimpleNamespace(r1_local_approval_enabled=True);r='r'
        a=g.Approval(local,r,lambda:None,H);other=g.Approval(local,r,lambda:None,H)
        self.assertNotEqual(a.nonce,other.nonce)
        with self.assertRaises(Refused):a.confirm(object())
        a.confirm(g._SEAL);tok=g._ACTIVE.set(a)
        try:
            copy=contextvars.copy_context()
            self.assertEqual(g.current_pair(local,r),H)
            with self.assertRaises(Refused):a.confirm(g._SEAL)
            with self.assertRaises(Refused):g.current_pair(local,'other')
            with self.assertRaises(Refused):a.current(object(),r)
        finally:g._ACTIVE.reset(tok);a.burn()
        self.assertIsNone(a.nonce)
        with self.assertRaises(Refused):copy.run(g.current_pair,local,r)
    def test_burn_when_change_reverted_or_timed_out(self):
        flag=[True];now=[2.]
        def check():
            if not flag[0]:raise Refused('changed')
        a=g.Approval(self,'r',check,H,lambda:now[0]);a.confirm(g._SEAL);flag[0]=False
        with self.assertRaises(Refused):a.current(self,'r')
        flag[0]=True
        with self.assertRaises(Refused):a.current(self,'r')
        b=g.Approval(self,'r',check,H,lambda:now[0]);b.confirm(g._SEAL);now[0]+=156
        with self.assertRaises(Refused):b.current(self,'r')
    def test_other_thread_revoked(self):
        a=g.Approval(self,'r',lambda:None,H);a.confirm(g._SEAL);errs=[]
        def f():
            try:a.current(self,'r')
            except Refused:errs.append(1)
        t=threading.Thread(target=f);t.start();t.join();self.assertEqual(errs,[1]);self.assertEqual(a.state,'revoked')
    def test_directory_latched(self):
        d=g.DirWatch.__new__(g.DirWatch);d.h=1;d.win=Mock();d.win.wait_process.side_effect=[258,0,0];d.check()
        for _ in range(2):
            with self.assertRaises(Refused):d.check()
    def test_log_exact_sequence(self):
        t=BASE.timestamp()-1
        self.assertEqual(g.loaded_epoch(rows(),P,t,t+3)[0],'topo1')
        for bad in (rows(t=BASE-timedelta(minutes=2)),rows()[:5],rows()[2:],rows()+[rows()[0]],
                    rows()+[rows()[4].replace('topo1','topo7')],rows()[:4]+[rows()[4]+' '+P.replace('MCPFlowR1.net','Other.net')]+rows()[5:]):
            with self.assertRaises(Refused):g.loaded_epoch(bad,P,t,t+3)
    def test_no_alias_unc_or_ellipsis(self):
        for p in (r'\\host\share\MCPFlowR1.net',P.replace('staged\\','staged\\old\\..\\'),P.replace('staged\\','staged\\.\\'),
                  P.replace('HCL Work','HCL…'),P.replace('HCL Work','HCL...'),P.replace('staged\\','staged\\\\')):
            self.assertIsNone(g._norm(p),p)
            with self.assertRaises(Refused):g.loaded_epoch(rows(p),P,BASE.timestamp()-1,BASE.timestamp()+1)
    def watch(self,d,s,cur):
        ft=int((BASE.timestamp()-.1)*1e7)+116444736000000000
        with patch.object(g.time,'time',return_value=BASE.timestamp()+1):return g.LogWatch(d,P,ft,cur,s)
    def test_log_reads_only_post_launch_and_revokes_on_reopen(self):
        with tempfile.TemporaryDirectory() as td,contextlib.ExitStack() as s:
            d=pathlib.Path(td);f=d/'HCL.log';f.write_bytes(b'\xff\x00\xce'+b'x'*25000);cur=g.startup_cursor(d)
            with f.open('ab') as out:out.write(('\n'.join(rows())+'\n').encode())
            w=self.watch(d,s,cur);w.check()
            with f.open('ab') as out:out.write(b'ok\n')
            w.check()
            with f.open('ab') as out:out.write((rows()[0]+'\n').encode())
            with self.assertRaises(Refused):w.check()
    def test_old_content_or_truncation_cannot_pass(self):
        with tempfile.TemporaryDirectory() as td,contextlib.ExitStack() as s:
            d=pathlib.Path(td);f=d/'HCL.log';f.write_text('\n'.join(rows())+'\n');cur=g.startup_cursor(d)
            with self.assertRaises(Refused):self.watch(d,s,cur)
            with f.open('ab') as out:out.write(('\n'.join(rows())+'\n').encode())
            w=self.watch(d,s,cur);f.write_bytes(b'')
            with self.assertRaises(Refused):w.check()
    def test_full_scope_with_explicit_synthetic_decision(self):
        # Pure seam test: never display a real window, create an approval receipt, or claim user action.
        import types
        args=dict(project=PROJECT,device=DEVICE,archive_sha256=ARCHIVE,native_pair_sha256=H,kind='properties')
        root=pathlib.Path('/isolated')
        for result,case in ((True,'ok'),(False,'denied'),(True,'changed_during_review'),(True,'wrong_expected_pair')):
            l=types.SimpleNamespace(r1_local_approval_enabled=True,platform='nt',profile='noadmin',gui_pin=GUI_SHA256,
                                    enable_device_windows=True,pending=object(),backend=Mock(),gui_birth=(318,77),
                                    install=pathlib.Path('/fixed'),r1_log_cursor=object())
            l.backend.process_times.return_value=(77,0)
            session=Mock();session.main=551;session.o.pid=318;session.o.fg.return_value=551
            fields=dict(net_sha256='c'*64,project_json_sha256='b'*64);trace=[];cur=[H]
            def fake_viewer(h,n,p,f,code,deadline):
                trace.append('synthetic_confirmation_requested')
                self.assertEqual(f['native_pair_sha256'],H);self.assertEqual(f['gui_pid'],318)
                self.assertEqual(h,551);self.assertRegex(code,'^[0-9]{6}$')
                if case=='changed_during_review':cur[0]='b'*64
                return result
            effective=dict(args,native_pair_sha256=('d'*64 if case=='wrong_expected_pair' else H))
            with contextlib.ExitStack() as stack:
                for sym,val in (('r1_local_consent.fixed_directory',lambda r:contextlib.nullcontext(SimpleNamespace(path=r))),
                                ('r1_local_consent.DirWatch',Mock()),('r1_local_consent.LogWatch',Mock()),
                                ('r1_native_binding.snapshot',lambda *ignored:(P,fields,cur[0])),
                                ('native_device_uia.native_session',lambda *ignored:contextlib.nullcontext(session)),
                                ('r1_local_consent_ui.approve_locally',fake_viewer)):
                    stack.enter_context(patch(sym,val))
                if case=='ok':
                    with g.operation(root,l,'hcl_open_device_window',effective,None):
                        self.assertEqual(g.current_pair(l,root),H)
                        with self.assertRaises(Refused):
                            with g.operation(root,l,'hcl_open_device_window',effective,None):pass
                else:
                    with self.assertRaises(Refused):
                        with g.operation(root,l,'hcl_open_device_window',effective,None):self.fail('simulated failure was accepted')
            self.assertEqual(bool(trace),case!='wrong_expected_pair')
            with self.assertRaises(Refused):g.current_pair(l,root)
    def test_no_new_mcp_approval_endpoint(self):
        c=(pathlib.Path(__file__).parent/'hcl_stdio.py').read_text()
        self.assertNotIn('definition("hcl_approve',c)
        self.assertEqual(c.count('with operation(workspace,local,name,arguments,catalog)'),1)

if __name__=='__main__':unittest.main()
