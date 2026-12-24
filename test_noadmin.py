"""Fixed normal-user profile regressions. No HCL, Windows UI or device actions."""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from bounded import Refused
from hcl_stdio import TOOLS
from launcher_manifest import MAX_MANIFEST, ordinary_manifest
from local_hcl import (EXE,OTHER_HCL,HCL_AUX,GUI_SHA256,lifetime_contains,KNOWN_SHA256,NOADMIN_BYTES,NOADMIN_SHA256,
                       LocalHcl, Windows, add_launch_arguments, configured,
                       validate_pin, validate_profile_metadata)
from test_handoff_launch import FakeWindows

MANIFEST = b"""<?xml version="1.0" encoding="UTF-8"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
 <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3"><security><requestedPrivileges>
  <requestedExecutionLevel level="asInvoker" uiAccess="false" />
 </requestedPrivileges></security></trustInfo>
</assembly>"""


class Manifest(unittest.TestCase):
    def test_realistic_manifest_and_bom_utf16_are_accepted(self):
        self.assertTrue(ordinary_manifest(MANIFEST))
        self.assertTrue(ordinary_manifest(MANIFEST.decode().replace("UTF-8","UTF-16").encode("utf-16")))
        validate_profile_metadata("noadmin",NOADMIN_BYTES,MANIFEST,False)

    def test_elevated_uiaccess_malformed_and_nonunique_are_refused(self):
        level=b'<requestedExecutionLevel level="asInvoker" uiAccess="false" />'
        for data in (MANIFEST.replace(b"asInvoker",b"requireAdministrator"),MANIFEST.replace(b"asInvoker",b"highestAvailable"),
                     MANIFEST.replace(b'uiAccess="false"',b'uiAccess="true"'),MANIFEST.replace(b'uiAccess="false"',b''),
                     MANIFEST.replace(level,b""),MANIFEST.replace(level,level+level),MANIFEST.replace(b"asm.v3",b"asm.v2"),
                     MANIFEST.replace(b"<trustInfo",b"<broken"),b"",b"x"*(MAX_MANIFEST+1),
                     MANIFEST.replace(b"<assembly",b"<!DOCTYPE assembly []><assembly"),b"broken-encoding\xff"):
            with self.subTest(data_len=len(data)):
                self.assertFalse(ordinary_manifest(data))
                with self.assertRaises(Refused):validate_profile_metadata("noadmin",NOADMIN_BYTES,data,False)

    def test_size_and_external_manifest_checked_independently_of_xml(self):
        for size,external in [(NOADMIN_BYTES-1,False),(NOADMIN_BYTES+1,False),(NOADMIN_BYTES,True)]:
            with self.assertRaises(Refused):validate_profile_metadata("noadmin",size,MANIFEST,external)


class MockNoAdmin(FakeWindows):
    ordinary=True
    manifest=MANIFEST
    size=NOADMIN_BYTES
    external=False
    @contextmanager
    def trusted_exe(self,home,pin,*,profile="standard"):
        validate_pin(pin,profile)
        validate_profile_metadata(profile,self.size,self.manifest,self.external)
        yield home/(OTHER_HCL if profile=="noadmin" else EXE)
    def ordinary_caller(self):return self.ordinary
    def run_prompted(self,*args): raise AssertionError("NoAdmin must never runas")
    def consent_path_ok(self,*args): raise AssertionError("NoAdmin may not consider elevation")


class NoAdmin(unittest.TestCase):
    def setUp(self):
        self.parser=argparse.ArgumentParser()
        add_launch_arguments(self.parser)
        self.home=Path.cwd()
        self.exe=self.home/OTHER_HCL
        self.args=["--enable-hcl-launch","--hcl-noadmin-exe",str(self.exe),"--hcl-sha256",NOADMIN_SHA256]
        self.os=MockNoAdmin()
        self.local=LocalHcl(self.home,NOADMIN_SHA256,platform="nt",backend=self.os,profile="noadmin")
        self.env=patch.dict(os.environ,{"__COMPAT_LAYER":""})
        self.env.start();self.addCleanup(self.env.stop)

    def test_explicit_path_and_pin_only_at_service_start(self):
        current=configured(self.parser.parse_args(self.args))
        self.assertEqual((current.profile,current.install,current.pin),("noadmin",self.home,NOADMIN_SHA256))
        self.assertFalse(current.allow_uac_prompt)
        self.assertEqual(configured(self.parser.parse_args([])).profile,"standard")
        self.assertTrue(configured(self.parser.parse_args(self.args+["--enable-device-windows"])).enable_device_windows)
        for tool in TOOLS:
            if tool.name in ("hcl_launch","hcl_status","hcl_open_device_window"):
                schema=tool.inputSchema["properties"]
                self.assertFalse({"profile","launcher_profile","variant","exe","path","hcl_noadmin_exe","sha256"}&schema.keys())

    def test_wrong_name_path_cross_pin_combined_modes_and_uac_are_refused(self):
        cases=[self.args[1:],self.args[:-2],self.args[:-1]+[KNOWN_SHA256],
               self.args+["--hcl-install",str(self.home)],self.args+["--allow-hcl-uac-prompt"],
               self.args[:2]+[str(self.home/EXE)]+self.args[3:],self.args[:2]+[OTHER_HCL]+self.args[3:],
               self.args[:2]+[str(self.home/"x"/".."/OTHER_HCL)]+self.args[3:],
               ["--enable-hcl-launch","--hcl-install",str(self.home),"--hcl-sha256",NOADMIN_SHA256]]
        for case in cases:
            with self.subTest(case=case),self.assertRaises(Refused):configured(self.parser.parse_args(case))

    def test_known_pin_manifest_observe_and_launch_without_duplicate(self):
        self.assertEqual(self.local.handle(launch=True)["status"],"start_requested")
        self.os.running={42};self.os.windows={42}
        r=self.local.handle(launch=True)
        self.assertEqual((r["status"],r["process_ids"],r["launcher_profile"]),("launcher_without_verified_gui",[42],"noadmin"))
        self.assertEqual([t for t in self.os.touched if t[0]=="run"],[("run",self.exe)])

    def test_nonordinary_host_and_compat_env_do_not_even_observe(self):
        self.os.ordinary=False
        self.assertEqual(self.local.handle(launch=True)["status"],"installation_unverified")
        self.os.ordinary=True
        with patch.dict(os.environ,{"__COMPAT_LAYER":"unexpected"}):
            self.assertEqual(self.local.handle(launch=True)["status"],"installation_unverified")
        self.assertEqual(self.os.touched,[])

    def test_false_manifest_blocks_process_observation_and_start(self):
        self.os.manifest=MANIFEST.replace(b"false",b"true")
        self.assertEqual(self.local.handle(launch=True)["status"],"installation_unverified")
        self.assertEqual(self.os.touched,[])

    def test_740_and_cancel_never_try_standard_or_runas(self):
        for status in (740,1223):
            self.setUp()
            error=OSError();error.winerror=status;self.os.error=error
            r=self.local.handle(launch=True)
            self.assertEqual((r["status"],r["windows_error"]),("noadmin_launch_refused",status))
            self.assertEqual([t for t in self.os.touched if t[0]=="run"],[("run",self.exe)])
        self.os.touched.clear()
        self.assertEqual(self.local.handle(launch=True,request_uac=True)["status"],"noadmin_uac_forbidden")
        self.assertEqual(self.os.touched,[])

    def test_coexistence_unknown_process_and_duplicate_are_not_a_visible_target(self):
        self.os.windows={41,42}
        for known,foreign in ((set(),True),({42},True),({41,42},False)):
            self.os.running=known;self.os.other=foreign
            self.assertEqual(self.local.handle(launch=True)["status"],"unverified_hcl_process")
        self.assertFalse(any(t[0]=="run" for t in self.os.touched))

    def test_selected_process_requires_exact_image_and_ordinary_token(self):
        class Process:
            def __init__(self,img,ordinary):self.img,self.ordinary,self.reads=img,ordinary,[]
            def image_path(self,h):self.reads.append(("image",h));return self.img
            def ordinary_process(self,h,pid):self.reads.append(("token",h,pid));return self.ordinary
        for image,normal,accept in [(str(self.exe),True,True),(str(self.exe),False,False),
                                    (str(self.home/EXE),True,False),
                                    (str(self.home/"elsewhere"/OTHER_HCL),True,False),("",True,False)]:
            p=Process(image,normal)
            self.assertEqual(Windows.selected_process(p,88,42,self.exe),accept)
            if image==str(self.exe):self.assertIn(("token",88,42),p.reads)
        p=Process(str(self.home/EXE),False)
        self.assertTrue(Windows.selected_process(p,88,42,self.home/EXE))
        self.assertEqual(p.reads,[("image",88)])


class Tracked(MockNoAdmin):
    def __init__(self):
        super().__init__();self.items=[];self.parentpid=42;self.bad_hash=False
        self.visible_workspace=set();self.helper_only=False
    def app_processes(self,target,*,match_child=None):
        self.touched.append(("observe",target))
        known=set(self.running); has_unbound=False
        for kind,pid,ppid,birth,regular in self.items:
            if kind!="SimwareClient.exe" or not match_child:
                has_unbound=True
                continue
            if match_child((birth,regular),pid,ppid): known.add(pid)
            else:has_unbound=True
        return known,self.other or has_unbound or (self.helper_only and not known)
    def direct_child_birth(self,pending,handle,pid,ppid):
        birth,regular=handle
        return birth if pending and pending.pid==ppid and pid!=ppid and lifetime_contains(100,120,birth) else 0
    @contextmanager
    def trusted_gui(self,directory,pin):
        if self.bad_hash or pin!=GUI_SHA256:raise Refused("gui identity mismatch")
        yield directory/HCL_AUX
    def selected_process(self,handle,pid,target):
        return target.name==HCL_AUX and handle[1]
    def workspace_processes(self,image,births):return set(births)&self.visible_workspace


class GuiLineage(unittest.TestCase):
    def setUp(self):
        self.env=patch.dict(os.environ,{"__COMPAT_LAYER":""})
        self.env.start();self.addCleanup(self.env.stop)
        self.os=Tracked()
        self.home=Path.cwd()
        self.c=[10.]
        self.app=LocalHcl(self.home,NOADMIN_SHA256,platform="nt",backend=self.os,profile="noadmin",clock=lambda:self.c[0])
        self.app.gui_pin=GUI_SHA256
    def launch(self):
        r=self.app.handle(launch=True)
        self.assertEqual(r["status"],"start_requested")
        self.assertEqual(self.app.pending.pid,42)
    def child(self,**changes):
        record={"kind":HCL_AUX,"pid":83,"ppid":42,"birth":110,"regular":True}
        record.update(changes)
        return tuple(record.values())

    def test_parent_lifetime_includes_child_not_pid_only(self):
        for start,end,birth,ok in [(100,120,110,True),(100,120,99,False),(100,120,121,False),(100,0,101,True),(0,0,100,False)]:
            self.assertEqual(lifetime_contains(start,end,birth),ok)

    def test_real_shape_launcher_exits_gui_child_lives_wrapper_never_claimed(self):
        self.launch()
        self.os.items=[self.child()];self.os.visible_workspace={83,99}
        self.os.proc.poll.return_value=0;self.os.helper_only=True  # downstream worker may already exist
        r=self.app.handle(launch=True)
        self.assertEqual((r["status"],r["process_ids"],r["launcher_pid"],r["application_image"]),
                         ("window_visible",[83],42,"SimwareClient.exe"))
        self.assertEqual([t for t in self.os.touched if t[0]=="run"],[("run",self.home/OTHER_HCL)])

    def test_manual_existing_gui_not_adopted_or_relaunched(self):
        self.os.items=[self.child()];self.os.visible_workspace={83}
        r=self.app.handle(launch=True)
        self.assertEqual(r["status"],"unverified_hcl_process")
        self.assertIsNone(self.app.pending)
        self.assertFalse(any(t[0]=="run" for t in self.os.touched))

    def test_before_after_wrong_parent_wrong_user_elevated_or_duplicate_are_not_windows(self):
        self.launch();self.os.visible_workspace={83,84}
        for rows in ([self.child(ppid=92)],[self.child(birth=121)],[self.child(birth=95)],
                     [self.child(regular=False)],[self.child(),self.child(pid=84,birth=113)],
                     [self.child(kind="SimwareWrapper.exe")]):
            with self.subTest(rows=rows):
                self.os.items=rows
                self.assertEqual(self.app.handle(launch=True)["status"],"noadmin_child_not_verified")
        self.assertEqual(sum(t[0]=="run" for t in self.os.touched),1)

    def test_reused_pid_new_birth_and_helper_from_another_profile_are_not_adopted(self):
        self.launch();self.os.items=[self.child()];self.os.visible_workspace={83}
        self.assertEqual(self.app.handle()["status"],"window_visible")
        self.os.items=[self.child(birth=111)]
        self.assertEqual(self.app.handle()["status"],"noadmin_child_not_verified")
        self.os.items=[self.child()];self.os.other=True
        self.assertEqual(self.app.handle()["status"],"noadmin_child_not_verified")

    def test_missing_gui_pin_and_bad_binary_do_not_grant_gui_ownership(self):
        self.launch();self.os.items=[self.child()];self.os.visible_workspace={83}
        self.app.gui_pin=None
        self.assertEqual(self.app.handle(launch=True)["status"],"unverified_hcl_process")
        self.app.gui_pin=GUI_SHA256;self.os.bad_hash=True
        self.assertEqual(self.app.handle(launch=True)["status"],"installation_unverified")

    def test_missing_workspace_window_does_not_confirm_gui(self):
        self.launch();self.os.items=[self.child()]
        self.assertEqual(self.app.handle()["status"],"linked_gui_without_workspace")

    def test_transition_only_polls_no_second_spawn(self):
        self.launch()
        self.os.helper_only=True
        def tick(t):
            self.c[0]+=t
            self.os.items=[self.child()];self.os.visible_workspace={83}
        r=self.app.launch_and_wait(1,sleep=tick)
        self.assertTrue(r["window_verified"])
        self.assertEqual(sum(t[0]=="run" for t in self.os.touched),1)

    def test_workspace_control_is_exact_type_owner_visible_enabled_not_a_title(self):
        from native_device_uia import is_workspace,WINDOW,PANE
        from test_device_window import E
        e=E(WINDOW,"not a title match",10,cls="Workspace")
        self.assertTrue(is_workspace(e,10,23))
        for prop,value in [("CurrentClassName","QDialog"),("CurrentProcessId",99),("CurrentNativeWindowHandle",12),
                           ("CurrentIsOffscreen",True),("CurrentIsEnabled",False),("CurrentControlType",PANE)]:
            e=E(WINDOW,"HCL",10,cls="Workspace");setattr(e,prop,value)
            self.assertFalse(is_workspace(e,10,23))

    def test_companion_optin_requires_exact_pin_and_noadmin_profile(self):
        p=argparse.ArgumentParser()
        add_launch_arguments(p)
        a=["--enable-hcl-launch","--hcl-noadmin-exe",str(self.home/OTHER_HCL),"--hcl-sha256",NOADMIN_SHA256]
        self.assertEqual(configured(p.parse_args(a+["--hcl-noadmin-gui-sha256",GUI_SHA256])).gui_pin,GUI_SHA256)
        for opts in [a+["--hcl-noadmin-gui-sha256",NOADMIN_SHA256],
                     ["--hcl-noadmin-gui-sha256",GUI_SHA256],
                     ["--enable-hcl-launch","--hcl-install",str(self.home),"--hcl-sha256",KNOWN_SHA256,
                      "--hcl-noadmin-gui-sha256",GUI_SHA256]]:
            with self.assertRaises(Refused):configured(p.parse_args(opts))

class HeldIdentityTests(unittest.TestCase):
    def test_child_lifetime_uses_native_wait_not_undefined_active_exit_slot(self):
        from types import SimpleNamespace
        class Backend:
            k=object()
            w=SimpleNamespace(DWORD=int,HANDLE=int)
            def api(self,k,name,*types):
                selftest.assertEqual(name,"GetProcessId")
                return lambda h:42
            def wait_process(self,h): return self.waits[h].pop(0)
            def process_times(self,h):return self.times[h]
        selftest=self;b=Backend()
        def run(pstate,parenttimes,childtimes,cwait):
            b.waits={101:[pstate],102:list(cwait)};b.times={101:parenttimes,102:childtimes}
            return Windows.direct_child_birth(b,SimpleNamespace(pid=42,_handle=101),102,83,42)
        self.assertEqual(run(258,(90,5),(100,4),[258,258]),100)
        self.assertEqual(run(0,(90,107),(100,777),[258,258]),100)
        for state,pair,child,w in [(0,(90,0),(100,4),[258]),(0,(90,92),(100,100),[258]),
                                    (4294967295,(90,0),(100,0),[258]),(258,(90,0),(100,0),[0]),
                                    (258,(90,0),(100,0),[258,0])]:
            self.assertEqual(run(state,pair,child,w),0)
    def test_status_workspace_retains_same_process_and_checks_it_after_uia(self):
        from types import SimpleNamespace
        class Backend:
            k=None
            w=SimpleNamespace(DWORD=int,HANDLE=int,BOOL=bool)
            def api(self,k,name,*args):
                if name=="OpenProcess":
                    def op(access,inherit,pid):
                        selftest.assertEqual((access,inherit,pid),(0x101000,False,83));self.events.append("open");return 23
                    return op
                if name=="CloseHandle":
                    return lambda h:self.events.append(("close",h))
                raise AssertionError(name)
            def live_image(self,h,pid,image,birth):
                self.events.append(("check",h,pid,image,birth))
                return self.answers.pop(0)
        selftest=self;b=Backend()
        def root(win,pids):
            self.assertEqual(pids,{83});win.events.append("UIA")
            return {83}
        for answers,expected in [([True,True],{83}),([False],set()),([True,False],set())]:
            b.events=[];b.answers=answers[:]
            with patch("native_device_uia.workspace_pids",side_effect=root):
                self.assertEqual(Windows.workspace_processes(b,"image",{83:110}),expected)
            check_record=("check",23,83,"image",110)
            self.assertEqual(b.events,["open",check_record]+(["UIA",check_record] if answers[0] else [])+[("close",23)])

class CompanionPreflightAndLease(unittest.TestCase):
    setUp=GuiLineage.setUp
    launch=GuiLineage.launch
    child=GuiLineage.child
    def test_initial_mismatch_fails_before_parent_spawn(self):
        self.os.bad_hash=True
        self.assertEqual(self.app.handle(launch=True)["status"],"installation_unverified")
        self.assertFalse(any(t[0]=="run" for t in self.os.touched))
        self.assertIsNone(self.app.pending)
    def test_read_lock_spans_handoff_until_child_binds(self):
        log=[]
        @contextmanager
        def locked(home,pin):
            log.append("lock")
            try:yield home/HCL_AUX
            finally:log.append("unlock")
        self.os.trusted_gui=locked
        action=self.os.run
        def start(exe):
            self.assertEqual(log,["lock"]);log.append("start");return action(exe)
        self.os.run=start
        self.launch()
        self.assertEqual(log,["lock","start"])
        self.os.items=[self.child()];self.os.visible_workspace={83}
        self.assertEqual(self.app.handle()["status"],"window_visible")
        self.assertEqual(self.app.gui_lease.state,"released")
        self.assertEqual(log.count("lock"),log.count("unlock"))
    def test_expired_lease_never_claims_child_after_gap(self):
        self.launch()
        self.assertFalse(self.app.gui_lease.release(expired=True))
        self.os.items=[self.child()];self.os.visible_workspace={83}
        self.assertEqual(self.app.handle(launch=True)["status"],"noadmin_child_not_verified")
        self.assertEqual(sum(t[0]=="run" for t in self.os.touched),1)
    def test_failed_start_releases_preflight_lock_without_a_desktop_action(self):
        log=[]
        @contextmanager
        def lock(home,pin):
            log.append("lock")
            try:yield home/HCL_AUX
            finally:log.append("unlock")
        self.os.trusted_gui=lock
        def denied(exe):
            y=OSError("denied");y.winerror=740;raise y
        self.os.run=denied
        self.assertEqual(self.app.handle(launch=True)["status"],"noadmin_launch_refused")
        self.assertEqual(log,["lock","unlock"])
