"""Synthetic UI Automation tests, not evidence of live Windows/HCL operation."""
from argparse import ArgumentParser
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
import unittest

from bounded import Refused
from device_window import run, Target, Stop, validate_files, open_device_window
from handoff import open_project
from hcl_stdio import dispatch
from local_hcl import LocalHcl, configured, add_launch_arguments
from native_device_uia import (SemanticSession, WINDOW, TREE, TREE_ITEM, MENU, MENU_ITEM,
                               TAB, TAB_ITEM, TEXT, GROUP, PANE, BUTTON, LINK, RADIO, SLIDER,
                               EDIT, CUSTOM, project_caption)
import test_offline as base
import topology


class E:
    def __init__(self,typ,name="",handle=0,children=(),cls="",facts="",label=None,callback=None):
        self.CurrentName,self.CurrentControlType,self.CurrentNativeWindowHandle=name,typ,handle
        self.CurrentClassName,self.CurrentItemType=cls,facts
        self.CurrentProcessId=23
        self.CurrentHelpText=self.CurrentItemStatus=""
        self.CurrentIsEnabled=True
        self.CurrentIsOffscreen=self.CurrentIsSelected=False
        self.CurrentLabeledBy=label
        self.children=[];self.parent=None
        self.callback=callback
        for ch in children:self.add(ch)
    def add(self,e):self.children.append(e);e.parent=self
    def GetCurrentPattern(self,kind):return self
    def QueryInterface(self,kind):return self
    def ShowContextMenu(self):return self.callback()
    def Invoke(self):return self.callback()


class Desk:
    IUIAutomationElement3=IUIAutomationSelectionItemPattern=IUIAutomationInvokePattern=object()
    pid=23
    def __init__(self):
        self.ControlViewWalker=self
        self.curr=10
        self.nodes={};self.owners={};self.hidden=set()
        self.calls=[]
    def fg(self):return self.curr
    def owner_of(self,h,which):return self.owners.get(h,0)
    def visible(self,h):return h in self.nodes and h not in self.hidden
    def enabled(self,h):return True
    def minimized(self,h):return False
    def owned(self,h,main):return h in self.nodes and self.owners.get(h)==main
    def same_pid(self,h):return h in self.nodes
    def handles(self):return set(self.nodes)
    def ElementFromHandle(self,h):return self.nodes[h]
    def CompareElements(self,a,b):return a is b
    def GetFirstChildElement(self,e):return e.children[0] if e.children else None
    def GetParentElement(self,e):return e.parent
    def GetNextSiblingElement(self,e):
        if e.parent:
            group=e.parent.children
            i=group.index(e)
            if i+1<len(group):return group[i+1]
        return None


class SemanticTests(TestCase):
    def setUp(self):
        self.t=Target("DeskTest","R1","MSR36-20",r"D:\lab\staged\DeskTest\DeskTest.net","properties")
        self.d=Desk()
        self.node=E(TREE_ITEM,"R1 (MSR36-20)",callback=self.popmenu)
        self.sibling=E(TREE_ITEM,"R10 (MSR36-20)")
        self.tree=E(TREE,"设备列表",children=[self.sibling,self.node])
        self.root=E(WINDOW,"H3C Cloud Lab - "+self.t.path,10,children=[self.tree])
        self.d.nodes[10]=self.root
        self.dialogtitle="Configure"
        self.dialoglabel="R1 (MSR36-20)"
        self.terminalclass=""
        self.result_parts=None
        self.prepare_result=lambda modal:None
        self.actionlabel="Configure"
        self.validmenu=True
        self.menu_first=None
        self.runstate="Stop"
        self.resultowner=10
        self.modalstatus=False

    def popmenu(self):
        self.d.calls.append("menu")
        item=E(MENU_ITEM,self.actionlabel,callback=self.open_result)
        self.m=E(MENU,"Context menu",children=[E(MENU_ITEM,self.runstate),item],
                 label=self.node if self.validmenu else None)
        self.root.add(self.m)
        if self.menu_first:self.menu_first()

    def open_result(self):
        self.d.calls.append("invoke")
        self.root.children.remove(self.m)
        self.d.curr=30
        self.d.hidden.discard(30)
        self.d.owners[30]=self.resultowner
        parts=self.result_parts
        if parts is None:
            if self.t.kind=="cli":
                parts=[E(PANE, cls=self.terminalclass)]
            elif self.t.model=="VPCS":
                # H3C Fig 60: two IP family groups with address mode controls + Apply.
                parts=[E(GROUP,"IPv4 Configuration",children=[E(RADIO,"DHCP")]),
                       E(GROUP,"IPv6 Configuration",children=[E(RADIO,"Manual")]),E(BUTTON,"Apply")]
            else:
                # H3C Fig 69: name/model, Memory slider, Device info and OK/Cancel.
                parts=[E(TEXT,"Memory:"),E(SLIDER),E(LINK,"Device info"),
                       E(BUTTON,"OK"),E(BUTTON,"Cancel")]
        result=E(WINDOW,self.dialogtitle,30,children=[E(TEXT,self.dialoglabel),*parts])
        self.prepare_result(result)
        self.d.nodes[30]=result

    def go(self, probe=False,check=lambda:None):
        s=SemanticSession(self.t,self.d,self.d,self.d)
        n=[0.]
        def tick(t):n[0]+=t
        return run(self.t,s,check,probe_only=probe,clock=lambda:n[0],sleep=tick,timeout=.16)

    def cli(self):
        self.t=Target(self.t.project,self.t.name,self.t.model,self.t.path,"cli")
        self.actionlabel="Start CLI"
        self.dialogtitle="R1"
        self.dialoglabel=""
        self.terminalclass="QTermWidget"

    def test_msr_manual_figure_generic_config_title_real_adapter_synthetic_tree(self):
        out=self.go()
        self.assertEqual((out["status"],self.d.calls),("simulated_transition",["menu","invoke"]))
        self.assertIs(out["verified"],False)

    def test_cli_plain_title_needs_matching_terminal_not_generic_form(self):
        self.cli()
        self.assertEqual(self.go()["status"],"simulated_transition")
        self.setUp();self.cli();self.terminalclass="QDialog"
        self.assertEqual(self.go()["reason"],"result_window_not_verified")

    def test_vpcs_configure_title_requires_running(self):
        for state,want in [("Stop","simulated_transition"),("Start","unverified")]:
            self.setUp()
            self.t=Target(self.t.project,"VPCS_1","VPCS",self.t.path,"properties")
            self.node.CurrentName="VPCS_1 (VPCS)"
            self.runstate=state
            self.dialogtitle="Configure VPCS_1"
            self.dialoglabel="IPv4"  # VPCS panel need not repeat the node title in its body.
            self.assertEqual(self.go()["status"],want)
            self.assertEqual("invoke" in self.d.calls,state=="Stop")

    def vpcs(self):
        self.t=Target(self.t.project,"VPCS_1","VPCS",self.t.path,"properties")
        self.node.CurrentName="VPCS_1 (VPCS)"
        self.dialogtitle="Configure VPCS_1"
        self.dialoglabel="IPv4"

    def test_all_cli_titles_require_live_terminal_structure_not_only_a_title(self):
        for title in ("CLI - R1", "R1", "R1 - Console"):
            for parts in ([], [E(TEXT,"Unable to connect"),E(BUTTON,"OK")],
                          [E(TEXT,"Connecting...")], [E(TEXT,"QTermWidget",cls="QTermWidget")]):
                with self.subTest(title=title, controls=len(parts)):
                    self.setUp();self.cli();self.dialogtitle=title;self.result_parts=parts
                    self.assertEqual(self.go()["reason"],"result_window_not_verified")
            self.setUp();self.cli();self.dialogtitle=title
            self.assertEqual(self.go()["status"],"simulated_transition")

    def test_all_property_titles_need_visible_confirmed_form_not_error_or_loading(self):
        for kind,title in (("router","Configure"),("router","Configure R1"),
                           ("pc","Configure VPCS_1")):
            for parts in ([],[E(TEXT,"Failed to connect to the device."),E(BUTTON,"OK")],
                          [E(TEXT,"Loading")],[E(EDIT,"Name"),E(BUTTON,"Apply")]):
                with self.subTest(kind=kind,title=title,controls=len(parts)):
                    self.setUp()
                    if kind=="pc":self.vpcs()
                    self.dialogtitle=title;self.result_parts=parts
                    self.assertEqual(self.go()["reason"],"result_window_not_verified")

    def test_hidden_disabled_foreign_and_nested_children_do_not_prove_result(self):
        for kind in ("router", "vpcs","cli"):
            for barrier in ("hidden","disabled","hidden_parent","disabled_parent","foreign","modal"):
                with self.subTest(kind=kind,barrier=barrier):
                    self.setUp()
                    if kind=="cli":self.cli();self.dialogtitle="CLI - R1"
                    if kind=="vpcs":self.vpcs()
                    def break_surface(modal):
                        original=modal.children[1:]
                        wrapper=E(WINDOW if barrier=="modal" else PANE)
                        modal.children=modal.children[:1]
                        for part in original:wrapper.add(part)
                        modal.add(wrapper)
                        if barrier in {"hidden","disabled"}:
                            for part in original:
                                if barrier=="hidden":part.CurrentIsOffscreen=True
                                else:part.CurrentIsEnabled=False
                        if barrier=="hidden_parent":wrapper.CurrentIsOffscreen=True
                        if barrier=="disabled_parent":wrapper.CurrentIsEnabled=False
                        if barrier=="foreign":wrapper.CurrentProcessId=999
                    self.prepare_result=break_surface
                    self.assertEqual(self.go()["reason"],"result_window_not_verified")

    def test_properties_positive_forms_labeled_by_live_scoped_controls(self):
        self.dialogtitle="Configure R1"
        memory=E(TEXT,"内存大小："); slider=E(SLIDER,label=memory)
        self.result_parts=[memory,slider,E(BUTTON,"确定")]
        self.assertEqual(self.go()["status"],"simulated_transition")
        self.setUp();self.vpcs()
        ip=E(TEXT,"IPv4 address:");mask=E(TEXT,"Subnet Mask:")
        self.result_parts=[ip,mask,E(EDIT,label=ip),E(EDIT,label=mask),E(BUTTON,"Apply")]
        self.assertEqual(self.go()["status"],"simulated_transition")

    def test_wrong_or_unbound_property_controls_never_substitute_for_live_fields(self):
        for kind in ("router","vpcs"):
            self.setUp()
            if kind=="router":
                self.result_parts=[E(SLIDER,"Brightness",label=E(TEXT,"Memory")),
                                   E(BUTTON,"OK")]
            else:
                self.vpcs()
                addr=E(TEXT,"IP address")
                self.result_parts=[addr,E(EDIT,label=addr),E(EDIT,label=E(TEXT,"Subnet Mask")),
                                   E(BUTTON,"Apply")]
            self.assertEqual(self.go()["reason"],"result_window_not_verified")

    def test_vpcs_mode_controls_must_belong_to_two_independent_visible_ip_groups(self):
        shapes=[[E(GROUP,"IPv4"),E(GROUP,"IPv6"),E(RADIO,"DHCP")],
                [E(GROUP,"IPv4", children=[E(GROUP,"IPv6", children=[E(RADIO,"DHCP")])])]]
        for shape in shapes:
            self.setUp();self.vpcs();self.result_parts=[*shape,E(BUTTON,"Apply")]
            self.assertEqual(self.go()["reason"],"result_window_not_verified")

    def test_foreign_partial_caption_is_not_a_device_identity_even_with_a_real_form(self):
        self.dialogtitle="Configure R10";self.dialoglabel="R1 (MSR36-20)"
        self.assertEqual(self.go()["reason"],"result_window_not_verified")

    def test_topology_summary_scope_still_requires_model_and_menu_binding(self):
        self.tree.CurrentName="Topology summary"
        self.assertEqual(self.go(probe=True)["status"],"simulated_target")
        self.node.CurrentName="R1 (F1090)"
        self.assertEqual(self.go(probe=True)["reason"],"model_unverified")

    def test_model_palette_is_not_an_instance_even_for_an_identically_named_device(self):
        for name in ("Devices and links","Devices & links","设备与链路","设备和连线"):
            for inner in ("Devices","Workspace","Device list","Topology summary"):
                with self.subTest(palette=name,inner=inner):
                    self.setUp()
                    self.t=Target(self.t.project,"MSR36-20","MSR36-20",self.t.path,"properties")
                    self.node.CurrentName="MSR36-20 (MSR36-20)"
                    self.root.children.clear()
                    self.tree.CurrentName=inner
                    self.root.add(E(PANE,name,children=[self.tree]))
                    out=self.go(probe=True)
                    self.assertEqual((out["reason"],self.d.calls),("target_missing_or_ambiguous",[]))

    def test_ambiguous_generic_scope_is_not_enough_and_parallel_palette_is_ignored(self):
        for name in ("Devices","Workspace"):
            self.setUp();self.tree.CurrentName=name
            self.assertEqual(self.go(probe=True)["reason"],"target_missing_or_ambiguous")
        self.setUp();self.tree.CurrentName="Topology summary"
        self.root.add(E(PANE,"Devices and links",children=[E(TREE,"Topology summary",
                      children=[E(TREE_ITEM,"R1 (MSR36-20)")])]))
        self.assertEqual(self.go(probe=True)["status"],"simulated_target")
    def test_cli_verifier_never_reads_or_iterates_the_terminal_buffer(self):
        self.cli();self.dialogtitle="Console - R1"
        terminal=E(PANE,cls="QTermWidget",children=[E(TEXT,"not to be read")])
        self.result_parts=[terminal]
        old=self.d.GetFirstChildElement
        def guard(e):
            if e is terminal: raise AssertionError("buffer traversed")
            return old(e)
        self.d.GetFirstChildElement=guard
        self.assertEqual(self.go()["status"],"simulated_transition")

    def test_vpcs_cli_never_offers_start(self):
        self.t=Target(self.t.project,self.t.name,"VPCS",self.t.path,"cli")
        self.node.CurrentName="R1 (VPCS)"
        self.assertEqual(self.go()["reason"],"cli_not_supported_for_model")
        self.assertEqual(self.d.calls,[])

    def test_inactive_or_basename_only_never_proves_path(self):
        self.root.CurrentName="H3C Cloud Lab - DeskTest"
        self.root.add(E(TEXT,self.t.path))
        self.assertEqual(self.go()["reason"],"project_identity_unverified")
        tab=E(TAB_ITEM,self.t.path); self.root.add(E(TAB,"Projects",children=[tab]))
        self.assertEqual(self.go()["reason"],"project_identity_unverified")
        tab.CurrentIsSelected=True
        self.assertEqual(self.go(probe=True)["status"],"simulated_target")
        self.assertEqual(self.d.calls,[])

    def test_project_with_same_leaf_name_and_different_path_unbound(self):
        for path in (r"D:\else\DeskTest\DeskTest.net",r"D:\lab\staged\DeskTest\DeskTest.net.bak"):
            self.root.CurrentName="H3C Cloud Lab - "+path
            self.assertEqual(self.go()["reason"],"project_identity_unverified")
            self.assertEqual(self.d.calls,[])

    def test_qualified_body_conflicting_with_title_is_not_success(self):
        self.dialogtitle="Configure R1"
        for label in ("R10 (MSR36-20)","R1 (F1090)"):
            self.setUp();self.dialogtitle="Configure R1";self.dialoglabel=label
            self.assertEqual(self.go()["reason"],"result_window_not_verified")

    def test_same_name_other_model_or_conflicting_model_sources_refuses(self):
        self.tree.add(E(TREE_ITEM,"R1 (F1090)"))
        self.assertEqual(self.go()["reason"],"target_missing_or_ambiguous")
        self.tree.children.pop()
        self.node.CurrentHelpText="Model: F1090"
        self.assertEqual(self.go()["reason"],"model_unverified")
        self.assertEqual(self.d.calls,[])

    def test_one_target_not_prefix_other_model_or_ambiguous(self):
        self.tree.children.remove(self.node)
        self.assertEqual(self.go()["reason"],"target_missing_or_ambiguous")
        self.tree.add(E(TREE_ITEM,"R1",facts="Model: OTHER"))
        self.assertEqual(self.go()["reason"],"model_unverified")
        self.tree.add(self.node)
        self.assertEqual(self.go()["reason"],"target_missing_or_ambiguous")
        self.assertEqual(self.d.calls,[])

    def test_conflicting_selected_tab_main_path_or_tab_path_refuses(self):
        for caption,selected in (("D:\\else\\DeskTest.net",self.t.path),
                                 (self.t.path,"D:\\else\\DeskTest.net")):
            self.setUp();self.root.CurrentName="HCL - "+caption
            tab=E(TAB_ITEM,selected);tab.CurrentIsSelected=True
            self.root.add(E(TAB,"Projects",children=[tab]))
            self.assertEqual(self.go()["reason"],"project_identity_unverified")
            self.assertEqual(self.d.calls,[])

    def test_menu_title_never_overrides_wrong_label_or_unsigned_popup(self):
        for label in ("sibling","none"):
            self.setUp()
            def conflicting():
                self.m.CurrentName="Device menu - R1"
                self.m.CurrentLabeledBy=self.sibling if label=="sibling" else None
            self.menu_first=conflicting
            self.assertEqual(self.go()["reason"],"unbound_context_menu")
            self.assertEqual(self.d.calls,["menu"])

    def test_submenu_configure_is_not_the_target_menu_action(self):
        def nest():
            item=self.m.children.pop()
            self.m.add(E(MENU_ITEM,"Other device",children=[E(MENU,"sub",children=[item])]))
        self.menu_first=nest
        self.assertEqual(self.go()["reason"],"menu_action_unavailable")
        self.assertEqual(self.d.calls,["menu"])

    def test_popup_between_menu_and_invoke_not_misattributed(self):
        def appear():
            self.d.nodes[30]=E(WINDOW,"Configure R1",30)
            self.d.owners[30]=10
        self.menu_first=appear
        out=self.go()
        self.assertEqual((out["reason"],out["action_requested"]),( "preexisting_surface",False))
        self.assertEqual(self.d.calls,["menu"])

    def test_postcondition_requires_two_observations_of_same_handle(self):
        with patch.object(SemanticSession,"result_window",side_effect=[30,31]):
            out=self.go()
        self.assertEqual((out["reason"],out["verified"]),("result_window_not_verified",False))

    def test_context_parent_or_retarget_never_invoked(self):
        self.validmenu=False
        self.assertEqual(self.go()["reason"],"unbound_context_menu")
        self.setUp();self.menu_first=lambda:setattr(self.m,"CurrentLabeledBy",self.sibling)
        self.assertEqual(self.go()["reason"],"unbound_context_menu")
        self.assertEqual(self.d.calls,["menu"])

    def test_focus_stolen_between_right_click_and_menu_never_invokes(self):
        self.menu_first=lambda:setattr(self.d,"curr",999)
        r=self.go()
        self.assertEqual((r["status"],r["reason"],self.d.calls),("unverified","not_hcl_foreground",["menu"]))

    def test_wrong_menu_and_disabled_cli_never_invoke(self):
        self.actionlabel="Start"
        self.assertEqual(self.go()["reason"],"menu_action_unavailable")
        self.setUp();self.cli();self.runstate="Start"
        self.assertEqual(self.go()["reason"],"running_not_observed")
        self.assertEqual(self.d.calls,["menu"])

    def test_matching_filename_in_other_window_or_stale_handle_not_success(self):
        for mode in ("foreign","old","R10","lowercase"):
            self.setUp()
            if mode=="foreign":self.resultowner=56
            if mode=="old":self.d.nodes[30]=E(WINDOW,handle=30);self.d.hidden.add(30)
            if mode=="R10":self.dialoglabel="R10 (MSR36-20)"
            if mode=="lowercase":self.dialogtitle="Configure r1";self.dialoglabel="r1 (MSR36-20)"
            self.assertEqual(self.go()["reason"],"result_window_not_verified", mode)

    def test_recheck_live_file_before_second_step_and_no_retry(self):
        count=[]
        def check_files():
            count.append(1)
            if len(count)==2:raise Refused("changed")
        self.assertEqual(self.go(check=check_files)["reason"],"project_bytes_changed")
        self.assertEqual(self.d.calls,["menu"])

    def test_existing_modal_is_not_this_invocation(self):
        self.d.nodes[30]=E(WINDOW,"R1 - Configure",30);self.d.owners[30]=10
        self.assertEqual(self.go()["reason"],"preexisting_surface")
        self.assertEqual(self.d.calls,[])

    def test_selftest_does_not_accept_ambient_titles_as_paths(self):
        self.assertTrue(project_caption("H3C Cloud Lab ["+self.t.path+"]",self.t.path))
        self.assertFalse(project_caption("Recent: "+self.t.path,self.t.path))


class LaunchWait(TestCase):
    def check(self, readings, seconds=2):
        c=[0.]; calls=[]
        app=LocalHcl(clock=lambda:c[0])
        def observe(launch=False):
            calls.append(launch)
            return {"status":readings[min(len(calls)-1,len(readings)-1)]}
        app.handle=observe
        result=app.launch_and_wait(seconds,sleep=lambda d:c.__setitem__(0,c[0]+d))
        self.assertEqual(calls.count(True),1)
        return result
    def test_cold_launch_only_once_observe_window(self):
        s=self.check(["start_requested","process_running_no_window","window_visible"])
        self.assertTrue(s["window_verified"]); self.assertFalse(s["wait_timed_out"])
    def test_poll_timeout_never_success(self):
        s=self.check(["process_running_no_window"])
        self.assertFalse(s["window_verified"]); self.assertTrue(s["wait_timed_out"])
    def test_uac_or_already_visible_does_not_try_again(self):
        for status in ("manual_launch_required","window_visible","disabled"):
            s=self.check([status])
            self.assertEqual(s["window_verified"],status=="window_visible")
            self.assertFalse(s["wait_timed_out"])
    def test_wait_range(self):
        for value in (-1,13,3.0,True):
            with self.assertRaises(Refused):LocalHcl().launch_and_wait(value)

class NormalWindowsConsent(TestCase):
    @staticmethod
    def err(code):
        e=OSError("simulated Windows status"); e.winerror=code;return e
    def setUp(self):
        from test_handoff_launch import FakeWindows
        from local_hcl import KNOWN_SHA256
        from unittest.mock import Mock
        self.os=FakeWindows()
        self.os.run_prompted=Mock(return_value=111)
        self.os.consent_path_ok=Mock(return_value=True)
        self.local=LocalHcl(Path.cwd(),KNOWN_SHA256,platform="nt",backend=self.os)
        self.os.error=self.err(740)
    def test_both_optins_required_and_no_generic_prompt(self):
        self.assertEqual(self.local.handle(launch=True,request_uac=True)["status"],"uac_prompt_not_enabled")
        self.os.run_prompted.assert_not_called()
        self.local.allow_uac_prompt=True
        self.assertEqual(self.local.handle(launch=True)["status"],"manual_launch_required")
        self.os.run_prompted.assert_not_called()
    def test_decline_no_retry_plain_exe_only(self):
        from local_hcl import EXE
        self.local.allow_uac_prompt=True
        self.os.run_prompted.side_effect=self.err(1223)
        v=self.local.launch_and_wait(2,request_uac=True)
        self.assertEqual((v["status"],v["window_verified"]),("uac_declined",False))
        self.os.run_prompted.assert_called_once_with(Path.cwd()/EXE)
    def test_mutable_or_non_system_install_cannot_prompt(self):
        self.os.consent_path_ok.return_value=False
        self.local.allow_uac_prompt=True
        v=self.local.handle(launch=True,request_uac=True)
        self.assertEqual((v["status"],v["reason"]),("manual_launch_required","protected_install_unverified"))
        self.os.run_prompted.assert_not_called()

    def test_prompt_request_accepted_is_not_visible_status(self):
        self.local.allow_uac_prompt=True
        self.assertEqual(self.local.handle(launch=True,request_uac=True)["status"],"start_requested")
        self.assertEqual(self.local.handle(launch=True,request_uac=True)["status"],"start_requested")
        self.os.run_prompted.assert_called_once()
        self.os.running={111};self.os.windows={111}
        self.assertTrue(self.local.launch_and_wait(1,request_uac=True)["window_verified"])
        self.os.run_prompted.assert_called_once()
    def test_other_error_no_elevation_and_bad_pin_or_noninteractive_no_prompt(self):
        self.local.allow_uac_prompt=True
        self.os.error=self.err(5)
        self.assertEqual(self.local.handle(launch=True,request_uac=True)["status"],"local_hcl_unavailable")
        self.os.error=self.err(740)
        self.os.interactive=False
        self.assertEqual(self.local.handle(launch=True,request_uac=True)["status"],"manual_launch_required")
        self.local.pin="0"*64
        self.assertEqual(self.local.handle(launch=True,request_uac=True)["status"],"installation_unverified")
        self.os.run_prompted.assert_not_called()

class InstallAclPolicy(TestCase):
    def test_protected_tree_and_untrusted_paths_and_files(self):
        from tempfile import TemporaryDirectory
        from consent_path import protected_tree, MODIFY
        with TemporaryDirectory() as tmp:
            base=Path(tmp);program=base/"Program Files";app=program/"HCL";lib=app/"Plugins"
            lib.mkdir(parents=True)
            exe=app/"H3C Cloud Lab.exe";exe.write_bytes(b"fixture")
            plug=lib/"Qt.dll";plug.write_bytes(b"fixture")
            self.assertTrue(protected_tree(exe,[program],lambda _:0))
            self.assertFalse(protected_tree(exe,[base/"Else"],lambda _:0))
            for bad in (base,program,lib,plug,exe):
                self.assertFalse(protected_tree(exe,[program],lambda p: MODIFY if p==bad else 0))
            link=app/"other"
            try:link.symlink_to(base,target_is_directory=True)
            except (NotImplementedError,OSError):return
            with self.assertRaises(Refused):protected_tree(exe,[program],lambda _:0)

class MCPBoundary(TestCase):
    setUp=base.Fixture.setUp
    tearDown=base.Fixture.tearDown

    def args(self,prepare=True):
        x=topology.stage(self.root,"demo",self.stamp,"WindowCheck")
        a={"project":"WindowCheck","archive_sha256":x["archive_sha256"]}
        if prepare:open_project(self.root,**a)
        return {**a,"device":"R1","kind":"properties"}

    def test_disabled_no_native_modules_or_operations(self):
        local=LocalHcl()
        with patch("native_device_uia.native_session",side_effect=AssertionError("no desktop")):
            out=dispatch(self.root, local,"hcl_open_device_window",self.args())
            self.assertEqual(out["reason"],"experimental_control_disabled")
            self.assertFalse(out["action_requested"])

    def test_path_hash_mismatch_or_foreign_argument_rejected(self):
        a=self.args()
        for bad in ({"project":"../bad"},{"archive_sha256":"0"*64},{"device":"R10"},
                    {"kind":"start"},{"cmd":"info"},{"hwnd":100},{"focus":True},
                    {"path":"D:\\not-trusted"},{"loc":[0,0]},{"provider":"fake"},{"probe_only":"true"}):
            with self.subTest(bad=bad),self.assertRaises(Refused):
                dispatch(self.root,LocalHcl(),"hcl_open_device_window",{**a,**bad})

    def test_live_handoff_must_be_published_and_match_archive(self):
        a=self.args(prepare=False)
        with self.assertRaises(Refused):dispatch(self.root,LocalHcl(),"hcl_open_device_window",a)
        open_project(self.root,a["project"],a["archive_sha256"])
        (self.out/a["project"]/"project.json").write_bytes(b"{}")
        with self.assertRaises(Refused):dispatch(self.root,LocalHcl(),"hcl_open_device_window",a)

    def test_platform_and_optin_no_read_of_desktop(self):
        a=self.args()
        l=LocalHcl(platform="posix")
        l.enable_device_windows=True
        self.assertEqual(dispatch(self.root,l,"hcl_open_device_window",a)["reason"],"unsupported_platform")
        parser=ArgumentParser()
        add_launch_arguments(parser)
        with self.assertRaises(Refused):configured(parser.parse_args(["--enable-device-windows"]))


if __name__=="__main__":unittest.main()
