"""Test only typed, offline private-lab configuration drafts."""
from copy import deepcopy
from pathlib import Path
import unittest
import zipfile

from bounded import Refused
from config_drafts import export, preview
from hcl_stdio import dispatch
from local_hcl import LocalHcl
from plan import build, validate_plan
import test_offline as base
import topology as t

HERE=Path(__file__).absolute().parent
TOPO=t.loads((HERE/"example"/"config-topology-plan.json").read_bytes())
PLAN=t.loads((HERE/"example"/"config-plan.json").read_bytes())


class Config(unittest.TestCase):
    setUp = base.Fixture.setUp
    tearDown = base.Fixture.tearDown

    def stage(self):
        ready=validate_plan(self.root,TOPO)
        result=build(self.root,TOPO,ready["plan_sha256"])
        self.assertFalse((self.root/"configs").exists())
        (self.root/"configs").mkdir()
        return result

    def call(self, staged, plan=PLAN):
        return preview(self.root,TOPO["project"],staged["archive_sha256"],plan)

    def test_preview_export_immutable_and_hashes(self):
        staged=self.stage()
        byte=(self.out/"Config-Workbench.zip").read_bytes()
        result=self.call(staged)
        self.assertFalse(list((self.root/"configs").iterdir()))
        self.assertIn("手工填写表",result["preview_files"]["VPCS_1.txt"])
        self.assertIn("ip route-static 10.2.0.0 255.255.255.0 10.0.0.2",result["preview_files"]["RouterA.txt"])
        self.assertTrue(result["manual_review_required"])
        self.assertEqual(result,self.call(staged))
        with self.assertRaises(Refused):
            export(self.root,staged["project"],staged["archive_sha256"],PLAN,"Drafts","0"*64)
        artifact=export(self.root,staged["project"],staged["archive_sha256"],PLAN,"Drafts",result["plan_sha256"])
        payload=self.root/artifact["artifact"]
        self.assertEqual(t.digest(payload.read_bytes()),artifact["config_archive_sha256"])
        with zipfile.ZipFile(payload) as z:
            self.assertEqual(set(z.namelist()),{"manifest.json",*result["preview_files"]})
            self.assertIsNone(z.testzip())
            meta=t.loads(z.read("manifest.json"))
            self.assertEqual(meta["archive_sha256"],staged["archive_sha256"])
            for name, sha in meta["files"].items():
                self.assertEqual(sha,t.digest(z.read(name)))
                self.assertNotIn(b"startup.cfg",z.read(name))
        with self.assertRaises(Refused):
            export(self.root,staged["project"],staged["archive_sha256"],PLAN,"Drafts",result["plan_sha256"])
        self.assertEqual((self.out/"Config-Workbench.zip").read_bytes(),byte)
        self.assertFalse((self.out/"Config-Workbench").exists())

    def test_rfc1918_limited_and_no_hidden_addresses(self):
        staged=self.stage()
        for bad in ["2.2.3.1/24","127.0.0.1/24","169.254.1.2/24","224.0.0.1/24","0.0.0.0/0",
                    "10.1.0.255/24","10.1.0.0/24","010.1.0.2/24","10.1.0.2/31","10.1.0.2/24\nsave"]:
            plan=deepcopy(PLAN)
            plan["devices"][0]["ipv4"]=bad
            with self.subTest(bad=bad),self.assertRaises(Refused):
                self.call(staged,plan)

    def test_forbid_default_and_unknown_destination_and_nonpeer_hop(self):
        staged=self.stage()
        for field,bad in [("destination","0.0.0.0/0"),("destination","8.8.8.0/24"),("destination","10.3.0.0/24"),
                          ("destination","10.2.0.2/24"),("destination","10.0.0.0/30"),("next_hop","10.0.0.1"),
                          ("next_hop","10.1.0.2"),("next_hop","10.28.1.9"),("next_hop","2.2.2.2")]:
            plan=deepcopy(PLAN)
            plan["devices"][1]["routes"][0][field]=bad
            with self.subTest(field=field,bad=bad),self.assertRaises(Refused):
                self.call(staged,plan)

    def test_wrong_gateway_duplicate_and_mask_mismatch(self):
        staged=self.stage()
        for change in [("gateway","10.1.0.3"),("gateway","10.0.0.1"),("ipv4","10.1.0.1/24"),("ipv4","10.1.0.2/25")]:
            plan=deepcopy(PLAN)
            plan["devices"][0][change[0]]=change[1]
            with self.subTest(change=change),self.assertRaises(Refused):
                self.call(staged,plan)

    def test_wrong_port_escaped_device_wrong_models_and_command_fields(self):
        staged=self.stage()
        for port in ["GE_0/2","GE_0/3","GigabitEthernet 0/1","GE_0/1\nsave"]:
            plan=deepcopy(PLAN)
            plan["devices"][1]["interfaces"][0]["scene_port"]=port
            with self.subTest(port=port),self.assertRaises(Refused):
                self.call(staged,plan)
        for fields in [
            {"name":"VPCS_1","kind":"msr","interfaces":[]},
            {"name":"../RouterA","kind":"msr","interfaces":[]},
            {**PLAN["devices"][1],"command":"save"},
            {**PLAN["devices"][1],"interfaces":[*PLAN["devices"][1]["interfaces"],PLAN["devices"][1]["interfaces"][0]]},
        ]:
            plan=deepcopy(PLAN)
            plan["devices"][1]=fields
            with self.subTest(fields=fields),self.assertRaises(Refused):
                self.call(staged,plan)

    def test_f1090_slot_does_not_authorize_cli(self):
        topo=deepcopy(TOPO)
        topo["devices"][1]["model"]="F1090"
        checked=validate_plan(self.root,topo)
        staged=build(self.root,topo,checked["plan_sha256"])
        with self.assertRaisesRegex(Refused,"F1090"):
            self.call(staged)

    def test_sha_and_no_extra_tool_arguments(self):
        staged=self.stage()
        local=LocalHcl(platform="posix")
        args={"project":staged["project"],"archive_sha256":staged["archive_sha256"],"plan":PLAN}
        with self.assertRaises(Refused):
            dispatch(self.root,local,"hcl_config_preview",dict(args,arbitrary_path="example"))
        with self.assertRaises(Refused):
            dispatch(self.root,local,"hcl_config_preview",dict(args,archive_sha256="0"*64))
        result=dispatch(self.root,local,"hcl_config_preview",args)
        for slug in ["../elsewhere","LPT1","中文"]:
            with self.subTest(slug=slug),self.assertRaises(Refused):
                export(self.root,staged["project"],staged["archive_sha256"],PLAN,slug,result["plan_sha256"])
        self.assertFalse(list((self.root/"configs").iterdir()))
