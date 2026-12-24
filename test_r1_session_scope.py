"""Offline identity/authority tests; no Windows, socket, GUI or operator input."""
import argparse, contextlib, contextvars, pathlib, tempfile, time, unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from bounded import Refused
from r1_native_binding import PROJECT, DEVICE, MODEL, ARCHIVE
from local_hcl import GUI_SHA256,NOADMIN_SHA256,OTHER_HCL,add_launch_arguments,configured
from r1_session_scope import Lifetime, start,scope,scoped_pair,STOPFILE
from r1_local_consent import current_pair,operation
from device_window import run,Target
class S(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=pathlib.Path(self.temp.name);self.p=str(self.root/'staged'/PROJECT/(PROJECT+'.net'))
        self.h='a'*64;self.source=[self.h]
        self.l=SimpleNamespace(r1_session_root=self.root,r1_local_approval_enabled=False,platform='nt',profile='noadmin',
            gui_pin=GUI_SHA256,enable_device_windows=True,enable_r1_smoke=True,pending=object(),backend=Mock(),
            gui_birth=(854,6334),r1_scope_live=None,install=self.root,r1_log_cursor=object())
        self.l.backend.process_times.return_value=(6334,0)
        start(self.l,self.l.pending);self.life=self.l.r1_scope_live;self.addCleanup(self.life.revoke)
        self.s=Mock();self.s.o.pid=854;self.s.main=111;self.s.o.fg.return_value=111;self.s.same.side_effect=lambda x,y:x is y
        self.s.ui.ElementFromHandle.return_value=self.s.root
        self.a=dict(project=PROJECT,device=DEVICE,archive_sha256=ARCHIVE,kind='properties')
        self.dirties=[]
        class Watch:
            def __init__(w,*a):w.dirty=False;self.dirties.append(w)
            def check(w):
                if w.dirty:raise Refused('changed')
        st=contextlib.ExitStack();self.addCleanup(st.close)
        for name,method in (('r1_session_scope.fixed_directory',lambda x:contextlib.nullcontext(SimpleNamespace(path=x))),
                            ('r1_session_scope.DirWatch',Watch),('r1_session_scope.LogWatch',Watch),
                            ('r1_session_scope.snapshot',lambda *a:(self.p,dict(id=1),self.source[0])),
                            ('native_device_uia.native_session',lambda *a:contextlib.nullcontext(self.s)),
                            ('r1_local_consent_ui.approve_locally',Mock(side_effect=AssertionError('no popup permitted')))):
            st.enter_context(patch(name,method))
    def call(self,**changes):return operation(self.root,self.l,'hcl_open_device_window',dict(self.a,**changes),None)
    def grant(self):
        with self.call() as p:self.assertEqual(current_pair(self.l,self.root),p)
    def test_probe_no_persistent_pin_no_gui_writes_no_refresh(self):
        expires=self.life.deadline
        with self.call(probe_only=True) as p:
            self.assertEqual(p,self.h)
            t=Target(PROJECT,DEVICE,MODEL,self.p,'properties',True,p)
            res=run(t,self.s,lambda:current_pair(self.l,self.root),probe_only=True,live=False)
            self.assertFalse(res['menu_requested']);self.assertFalse(res['action_requested'])
            self.s.show_menu.assert_not_called();self.s.prepare_invoke.assert_not_called()
        self.assertIsNone(self.life.generation);self.assertIsNone(self.life.guard);self.assertEqual(self.life.deadline,expires)
        with self.assertRaises(Refused):scoped_pair(self.l,self.root)
    def test_same_host_scope_covers_two_separate_calls(self):
        self.grant();prev=self.life.guard;expires=self.life.deadline
        with self.call(kind='cli') as p:self.assertEqual(p,self.h)
        self.assertIs(prev,self.life.guard);self.assertEqual(expires,self.life.deadline)
        with self.assertRaises(Refused):current_pair(self.l,self.root)
    def test_probe_without_host_session_does_not_allow_mutation(self):
        self.l.r1_session_root=None;self.l.r1_scope_live=None;self.l.r1_local_approval_enabled=True
        with self.call(probe_only=True) as p:self.assertEqual(p,self.h)
        with self.assertRaises(Refused),self.call():pass
    def test_wrong_device_root_path_no_grant(self):
        with self.assertRaises(Refused),self.call(device='R2'):pass
        with self.assertRaises(Refused):
            with operation(self.root/'other',self.l,'hcl_open_device_window',self.a,None):pass
        with self.assertRaises(Refused),self.call(native_pair_sha256='b'*64):pass
        self.assertIsNone(self.life.generation)
    def test_wrong_optional_bool_no_grant(self):
        for val in (1,'true',None):
            with self.subTest(v=val),self.assertRaises(Refused),self.call(probe_only=val):pass
    def test_bind_revoke_latches_after_change_and_restore(self):
        self.grant();self.source[0]='b'*64
        with self.assertRaises(Refused),self.call():pass
        self.source[0]=self.h
        with self.assertRaises(Refused),self.call():pass
    def test_reopened_same_project_while_between_requests(self):
        self.grant();self.life.log.dirty=True
        with self.assertRaises(Refused),self.call(probe_only=True):pass
        self.assertTrue(self.life.dead);self.assertIsNone(self.life.guard)
    def test_file_generation_during_request(self):
        with self.call():
            self.life.directory.dirty=True
            with self.assertRaises(Refused):current_pair(self.l,self.root)
        self.assertTrue(self.life.dead)
    def test_probe_does_not_extend_or_revive(self):
        self.grant();self.life.deadline=time.monotonic()-1
        with self.assertRaises(Refused),self.call(probe_only=True):pass
        self.assertTrue(self.life.dead)
    def test_changed_gui_or_parent_no_rebind(self):
        self.grant();self.s.o.pid+=1
        with self.assertRaises(Refused),self.call():pass
        self.assertTrue(self.life.dead)
    def test_same_process_handle_reuse_on_replaced_workspace(self):
        self.grant();self.s.root=Mock();self.s.ui.ElementFromHandle.return_value=self.s.root
        with self.assertRaises(Refused),self.call():pass
        self.assertTrue(self.life.dead)
    def test_revocation_marker_never_an_approval(self):
        (self.root/STOPFILE).touch()
        with self.assertRaises(Refused),self.call():pass
        (self.root/STOPFILE).unlink()
        with self.assertRaises(Refused),self.call():pass
        self.assertTrue(self.life.dead)
    def test_new_pending_same_pid_cannot_inherit(self):
        self.grant();self.l.pending=object()
        with self.assertRaises(Refused),self.call():pass
        with self.assertRaises(Refused):start(self.l,self.l.pending)
    def test_copy_of_request_not_reusable_between_calls(self):
        with self.call():cop=contextvars.copy_context()
        with self.assertRaises(Refused):cop.run(current_pair,self.l,self.root)
    def test_loss_of_foreground_pauses_only_this_probe_does_not_extend_session(self):
        from device_window import Stop
        self.grant();guard=self.life.guard;end=self.life.deadline
        with patch('native_device_uia.native_session',side_effect=Stop('not_hcl_foreground')):
            with self.assertRaises(Stop),self.call(probe_only=True):pass
        self.assertFalse(self.life.dead);self.assertIs(guard,self.life.guard);self.assertEqual(end,self.life.deadline)
        self.grant()
    def test_changed_files_even_while_other_app_in_foreground_revoke(self):
        from device_window import Stop
        self.grant();self.life.directory.dirty=True
        with patch('native_device_uia.native_session',side_effect=Stop('not_hcl_foreground')):
            with self.assertRaises(Refused),self.call(probe_only=True):pass
        self.assertTrue(self.life.dead)
    def test_missing_host_launch_cannot_adopt(self):
        self.l.r1_scope_live=None
        with self.assertRaises(Refused),self.call(probe_only=True):pass
    def test_only_explicit_cli_owns_startup_scope(self):
        pp=argparse.ArgumentParser();pp.add_argument('--workspace');add_launch_arguments(pp)
        wp=r'C:\HCLTest'; opts=['--workspace',wp,'--enable-hcl-launch','--enable-device-windows',
              '--hcl-noadmin-exe',str(self.root/OTHER_HCL),'--hcl-noadmin-gui-sha256',GUI_SHA256,'--hcl-sha256',NOADMIN_SHA256]
        argv=['--allow-r1-session-workspace',wp]
        # Windows spelling only; no Windows operation or drive access is simulated.
        with patch('local_hcl.local_root',side_effect=lambda p:pathlib.Path(p)):
            self.assertIsNotNone(configured(pp.parse_args(opts+argv)).r1_session_root)
            for args in (opts+argv+['--enable-r1-local-approval'],opts+argv+['--hcl-r1-native-pair-sha256',self.h],
                opts+['--allow-r1-session-workspace',wp+'other'],opts+['--allow-r1-session-workspace',r'\\host\share']):
                with self.assertRaises(Refused):configured(pp.parse_args(args))
if __name__=='__main__':unittest.main()
