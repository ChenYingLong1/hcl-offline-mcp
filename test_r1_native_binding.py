import argparse
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from bounded import Refused
from catalog import DEFAULT_CATALOG
from handoff import open_project
from local_hcl import add_launch_arguments,configured,NOADMIN_SHA256,GUI_SHA256,OTHER_HCL
from plan import validate_plan,build
from r1_native_binding import ARCHIVE,PROJECT,DEVICE,review_pair,snapshot,validate_runtime_files
from native_device_uia import vendor_directory_caption
from test_device_window import E,TAB,TAB_ITEM
import test_device_window as fixtures
from hcl_stdio import dispatch

def hashb(b):return sha256(b).hexdigest()

class R1Binding(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name)
        self.app=SimpleNamespace(native_r1_pair_sha256=None,profile="noadmin",gui_pin=GUI_SHA256,enable_device_windows=True,platform="posix")
        self.root=self.make("one")
        self.net=self.root/"staged"/PROJECT/(PROJECT+".net")
        self.meta=self.net.with_name("project.json")
        self.raw=self.net.read_bytes()
        self.observed=self.raw.replace(b"    udp = 10000",b"    workingdir = None\r\n    udp = 10000").replace(
            b"        slot0 =",b"        bridge_mac = 02-00-00-00-00-01\r\n        slot0 =").replace(
            b"    m11 = 1.0\r\n",b"    m11 = 1.7\r\n    m22 = 1.7\r\n")
    def make(self,name):
        root=self.base/name;(root/"staged").mkdir(parents=True)
        p={"project":PROJECT,"devices":[{"name":"R1","model":"MSR36-20","x":260,"y":100}],"links":[]}
        a=validate_plan(root,p);b=build(root,p,a["plan_sha256"]);self.assertEqual(b["archive_sha256"],ARCHIVE)
        open_project(root,PROJECT,ARCHIVE)
        return root
    def auth(self,root=None):
        root=root or self.root
        x=self.net if root==self.root else root/"staged"/PROJECT/(PROJECT+".net")
        h=hashb(x.read_bytes());return review_pair(root,h,h,hashb(x.with_name("project.json").read_bytes()))["native_pair_sha256"]
    def validate(self,call=None,project=PROJECT,archive=ARCHIVE,name=DEVICE,root=None):
        return validate_runtime_files(root or self.root,self.app,project,archive,name,"properties",DEFAULT_CATALOG,native_pair_sha256=call)
    def test_frozen_canonical_still_required_without_both_native_pins(self):
        self.assertTrue(self.validate().unique_project_directory)
        with self.assertRaises(Refused):self.auth()
        self.net.write_bytes(self.observed)
        with self.assertRaises(Refused):self.validate()
        p=self.auth()
        with self.assertRaises(Refused):self.validate(p)
        self.app.native_r1_pair_sha256=p
        with self.assertRaises(Refused):self.validate()
        with self.assertRaises(Refused):self.validate("0"*64)
        t=self.validate(p)
        self.assertEqual((t.name,t.model,t.native_pair_sha256,t.unique_project_directory),("R1","MSR36-20",p,True))
        self.assertEqual(self.net.read_bytes(),self.observed)
    def test_patch_after_approval_even_new_mac_or_zoom_rejected(self):
        self.net.write_bytes(self.observed);p=self.auth();self.app.native_r1_pair_sha256=p
        for redone in (self.observed.replace(b"00-01",b"00-02"),self.observed.replace(b"1.7",b"1.0"),
                       self.observed.replace(b"MSR36 384",b"MSR36 512")):
            self.net.write_bytes(redone)
            with self.assertRaises(Refused):self.validate(p)
    def test_project_name_device_id_links_fields_alias_and_external_paths_fail(self):
        for field,new in ((b"device_id = 1",b"device_id = 2"),(b"MSR36-20 R1",b"MSR36-20 R2"),
                          (b"    udp = 10000",b"    foo = bad"),(b" = None",b" = X:\\other"),
                          (b"    m22 = 1.7",b"    m22 = 2.0"),(b"    m22 = 1.7\r\n",b""),
                          (b"        x = 260.0",b"        GE_0/0 = Else GE_0/0\r\n        x = 260.0")):
            self.net.write_bytes(self.observed.replace(field,new))
            with self.assertRaises(Refused):self.auth()
        self.net.write_bytes(self.observed)
        original=self.meta.read_bytes();self.meta.write_bytes(original+b" ")
        with self.assertRaises(Refused):self.auth()
    def test_cannot_reuse_other_root_source_project_device_or_duplicate_filenames(self):
        self.net.write_bytes(self.observed);p=self.auth();self.app.native_r1_pair_sha256=p
        other=self.make("two");(other/"staged"/PROJECT/(PROJECT+".net")).write_bytes(self.observed)
        p2=self.auth(other);self.assertNotEqual(p,p2)
        with self.assertRaises(Refused):self.validate(p,root=other)
        for changes in ({"project":"Another"},{"archive":"0"*64},{"name":"R2"}):
            with self.assertRaises(Refused):self.validate(p,**changes)
        for name in ("Another.NET",PROJECT+".net.bak"):
            extra=self.net.with_name(name);extra.write_bytes(b"")
            with self.assertRaises(Refused):self.validate(p)
            extra.unlink()
    def test_both_measurements_and_host_flags_required_and_approval_is_not_automatic(self):
        self.net.write_bytes(self.observed)
        with self.assertRaises(Refused):review_pair(self.root,hashb(self.observed),"0"*64,hashb(self.meta.read_bytes()))
        p=self.auth();self.app.native_r1_pair_sha256=p
        for field,new in (("profile","standard"),("gui_pin",None),("enable_device_windows",False)):
            with patch.object(self.app,field,new),self.assertRaises(Refused):self.validate(p)
        parser=argparse.ArgumentParser();add_launch_arguments(parser)
        args=["--enable-hcl-launch","--hcl-sha256",NOADMIN_SHA256,"--hcl-noadmin-exe",str(self.base/OTHER_HCL),
              "--hcl-noadmin-gui-sha256",GUI_SHA256,"--enable-device-windows","--hcl-r1-native-pair-sha256",p]
        self.assertEqual(configured(parser.parse_args(args)).native_r1_pair_sha256,p)
        with self.assertRaises(Refused):configured(parser.parse_args([x for x in args if x!="--enable-device-windows"]))
    def test_dispatch_checks_receipt_before_any_desktop_operation(self):
        self.net.write_bytes(self.observed);p=self.auth();self.app.native_r1_pair_sha256=p
        req={"project":PROJECT,"device":DEVICE,"archive_sha256":ARCHIVE,"kind":"properties","probe_only":True}
        with self.assertRaises(Refused):dispatch(self.root,self.app,"hcl_open_device_window",req)
        ans=dispatch(self.root,self.app,"hcl_open_device_window",{**req,"native_pair_sha256":p})
        self.assertEqual(ans["reason"],"unsupported_platform")
        self.assertFalse(ans["verified"])
    def test_native_pin_through_real_stdio_fails_closed_even_after_approval(self):
        import asyncio,os,sys
        from mcp import ClientSession,StdioServerParameters
        from mcp.client.stdio import stdio_client
        if os.name=="nt":
            self.skipTest("offline SDK test intentionally never enters the Windows UI adapter")
        self.net.write_bytes(self.observed);newpin=self.auth()
        async def run():
            par=StdioServerParameters(command=sys.executable,args=["-X","utf8","-B",
                 str(Path(__file__).resolve().parent/"hcl_stdio.py"),"--workspace",str(self.root),
                 "--enable-hcl-launch","--enable-device-windows","--hcl-noadmin-exe",str(self.base/OTHER_HCL),
                 "--hcl-sha256",NOADMIN_SHA256,"--hcl-noadmin-gui-sha256",GUI_SHA256,"--hcl-r1-native-pair-sha256",newpin])
            args={"project":PROJECT,"device":DEVICE,"archive_sha256":ARCHIVE,"kind":"properties","probe_only":True}
            async with stdio_client(par) as (r,w),ClientSession(r,w) as client:
                await client.initialize()
                for extra in ({},{"native_pair_sha256":"0"*64}):
                    q=await client.call_tool("hcl_open_device_window",{**args,**extra})
                    self.assertTrue(q.isError)
                args["native_pair_sha256"]=newpin
                good=await client.call_tool("hcl_open_device_window",args)
                self.assertFalse(good.isError)
                self.assertEqual(good.structuredContent["reason"],"unsupported_platform")
                self.assertFalse(good.structuredContent["verified"])
                self.net.write_bytes(self.observed.replace(b"00-01",b"00-02"))
                self.assertTrue((await client.call_tool("hcl_open_device_window",args)).isError)
        asyncio.run(run())

    def test_staged_manifest_or_original_zip_mutation_fail_even_given_new_hash(self):
        self.net.write_bytes(self.observed)
        man=self.net.with_name("manifest.json");raw=man.read_bytes();man.write_bytes(raw+b" ")
        with self.assertRaises(Refused):self.auth()
        man.write_bytes(raw)
        z=self.root/"staged"/(PROJECT+".zip");z.write_bytes(z.read_bytes()+b" ")
        with self.assertRaises(Refused):self.auth()

class InFlightPersistence(unittest.TestCase):
    def test_save_during_preflight_never_publishes_fresh_probe_or_clicks_menu(self):
        case=fixtures.SemanticTests();case.setUp()
        def changed():raise Refused("test changed")
        for probe in (False,True):
            result=case.go(probe=probe,check=changed)
            self.assertEqual(result["reason"],"project_bytes_changed")
            self.assertFalse(result["verified"])
            self.assertEqual(case.d.calls,[])
    def test_save_between_pattern_resolution_and_invoke_and_during_result_check(self):
        for callback_n,made in ((3,["menu"]),(5,["menu","invoke"])):
            case=fixtures.SemanticTests();case.setUp()
            steps=[]
            def gate():
                steps.append(1)
                if len(steps)==callback_n:raise Refused("test change")
            result=case.go(check=gate)
            self.assertEqual(result["reason"],"project_bytes_changed")
            self.assertFalse(result["verified"])
            self.assertEqual(case.d.calls,made)

class R1Caption(unittest.TestCase):
    def test_only_whole_bound_directory_is_evidence_and_conflicts_win(self):
        case=fixtures.SemanticTests();case.setUp()
        case.t=replace(case.t,project=PROJECT,name=DEVICE,path=r"D:\lab\staged\MCPFlowR1\MCPFlowR1.net",unique_project_directory=True)
        good=r"HCL - MCPFlowR1[D:\lab\staged\MCPFlowR1]"
        case.root.CurrentName=good;self.assertEqual(case.go(probe=True)["status"],"simulated_target")
        self.assertTrue(vendor_directory_caption(good.lower(),case.t))
        self.assertIsNone(vendor_directory_caption(good,replace(case.t,unique_project_directory=False)))
        for bad in (r"HCL - MPCFlowR1[D:\lab\staged\MCPFlowR1]",r"HCL - MCPFlowR1[D:\p\MCPFlowR1]",
                    r"HCL - MCPFlowR1[D:\lab\staged\MCPFlowR1.net.bak]",r"HCL - MCPFlowR1[D:\lab\staged\..\MCPFlowR1]"):
            case.root.CurrentName=bad;self.assertEqual(case.go(probe=True)["reason"],"project_identity_unverified")
        case.root.CurrentName=good
        tab=E(TAB_ITEM,r"D:\else\MCPFlowR1.net");tab.CurrentIsSelected=True
        case.root.add(E(TAB,"Projects",children=[tab]))
        self.assertEqual(case.go(probe=True)["reason"],"project_identity_unverified")
