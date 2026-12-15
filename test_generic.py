"""Default catalog, manual extensions and plans without any report/profile dependency."""
from copy import deepcopy
from pathlib import Path
from types import MappingProxyType
import unittest
import zipfile

from bounded import Refused
from catalog import DEFAULT_CATALOG, catalog_from_startup, parse_local_registry
from capabilities import matrix
from handoff import open_project
from hcl_stdio import dispatch
from local_hcl import LocalHcl
from plan import build, validate_plan
import test_offline as base
import topology as t

HERE = Path(__file__).absolute().parent
GENERIC = t.loads((HERE/"example"/"generic-plan.json").read_bytes())
DECLARED_SWITCH = {
    "schema": 1, "hcl_format": "5.10.3",
    "models": [{
        "model": "SyntheticStudySwitch", "category": "switch",
        "scene_ports": ["GE_0/1","XGE_1/2","M-GE_0/0"],
        "board": {"family":"StudyFamily","memory_mib":256},
    }],
}


class General(unittest.TestCase):
    setUp = base.Fixture.setUp
    tearDown = base.Fixture.tearDown

    def install_registry(self, value=DECLARED_SWITCH):
        store = self.root/"catalog"
        store.mkdir(exist_ok=True)
        raw=t.dump(value)
        (store/"models.json").write_bytes(raw)
        return catalog_from_startup(self.root, t.digest(raw))

    def test_builtin_readiness_and_optional_profile_independence(self):
        service=LocalHcl(platform="posix")
        catalog=dispatch(self.root,service,"hcl_catalog",{})
        self.assertEqual({model["model"] for model in catalog["models"]},{"F1090","VPCS","MSR36-20"})
        self.assertFalse(catalog["locally_pinned_extension"])
        caps=dispatch(self.root,service,"hcl_capabilities",{})
        self.assertEqual(set(caps["groups"]),{"project","design","evidence","simulator"})
        self.assertTrue(any(r["status"]=="unsupported" for r in caps["groups"]["simulator"]))
        self.assertTrue(dispatch(self.root,service,"hcl_report_profiles",{})["optional"])
        test=dispatch(self.root,service,"hcl_validate_plan",{"plan":GENERIC})
        self.assertEqual(test["status"],"offline_plan_validated")
        self.assertEqual(test["device_count"],3)
        self.assertEqual(test["link_count"],2)
        self.assertEqual(list(self.out.iterdir()),[])
        self.assertEqual({d["name"]:d for d in test["devices"]}["VPCS_1"]["display_label"], "左终端")
        result=dispatch(self.root,service,"hcl_build",{"plan":GENERIC,"plan_sha256":test["plan_sha256"]})
        self.assertEqual(result["status"],"offline_plan_staged")
        with zipfile.ZipFile(self.out/"Router-Workbench.zip") as z:
            net=z.read("Router-Workbench.net")
            self.assertNotIn("左终端".encode(),net)
            self.assertEqual(t.parse(net,z.read("project.json")).nodes["VPCS_2"]["device_id"],2)

    def test_extension_ignored_unless_local_pin_and_no_api_path(self):
        cat = self.install_registry()
        self.assertIsInstance(cat.models, MappingProxyType)
        self.assertEqual(cat.models["SyntheticStudySwitch"].source,"local_pinned_declaration")
        self.assertNotIn("SyntheticStudySwitch",catalog_from_startup(self.root).models)
        with self.assertRaises(Refused):
            catalog_from_startup(self.root,"0"*64)
        with self.assertRaises(Refused):
            dispatch(self.root,LocalHcl(platform="posix"),"hcl_catalog",{"path":"/somewhere"},cat)
        with self.assertRaises(Refused):
            dispatch(self.root,LocalHcl(platform="posix"),"hcl_catalog",{"commands":["ipt"]},cat)

    def test_registry_no_command_path_shadowing_unsupported_type_or_fields(self):
        for bad in [{"model":"MSR36-20"},{"model":"vpcs"},{"model":"../model"},{"model":"bad name"},
                    {"image":"foreign.vdi"},{"configPath":"config.cfg"},{"category":"host"},
                    {"board":{"family":"broken > name","memory_mib":128}},
                    {"board":{"family":"Demo","memory_mib":8193}},
                    {"scene_ports":["GE_0/1","GE_0/1"]},{"scene_ports":["../cfg"]},
                    {"scene_ports":["GigabitEthernet0/1"]},{"resource_version":"path/here"},
                    {"shell":"tool"}]:
            data=deepcopy(DECLARED_SWITCH)
            data["models"][0].update(bad)
            raw=t.dump(data)
            with self.subTest(bad=bad),self.assertRaises(Refused):
                parse_local_registry(raw,t.digest(raw))
        duplicate=b'{"schema": 1, "schema": 1, "hcl_format":"5.10.3", "models":[]}'
        with self.assertRaisesRegex(Refused,"重复键"):
            parse_local_registry(duplicate,t.digest(duplicate))

    def test_registry_refuses_shadow_directory_symlink(self):
        self.install_registry()
        store=self.root/"catalog"
        data=(store/"models.json").read_bytes()
        store.rename(self.root/"unchecked")
        try:
            store.symlink_to(self.root/"unchecked",target_is_directory=True)
        except (OSError,NotImplementedError):
            self.skipTest("平台未允许测试目录链接")
        with self.assertRaises(Refused):
            catalog_from_startup(self.root,t.digest(data))

    def test_local_declared_model_parse_build_and_handoff(self):
        cat=self.install_registry()
        spec={"project":"Switch-Preview","devices":[{"name":"VPCS_1","model":"VPCS"},
                                                   {"name":"SwitchA","model":"SyntheticStudySwitch"}],
              "links":[{"a_node":"VPCS_1","a_port":"GE_0/1","b_node":"SwitchA","b_port":"XGE_1/2"}]}
        with self.assertRaises(Refused):
            validate_plan(self.root,spec)
        ready=validate_plan(self.root,spec,catalog=cat)
        self.assertEqual(ready["native_import_status"],"not_verified")
        self.assertEqual({d["name"]:d for d in ready["devices"]}["SwitchA"]["allowed_scene_ports"],["GE_0/1","M-GE_0/0","XGE_1/2"])
        staged=build(self.root,spec,ready["plan_sha256"],catalog=cat)
        with self.assertRaises(Refused):
            open_project(self.root,spec["project"],staged["archive_sha256"])
        handoff=open_project(self.root,spec["project"],staged["archive_sha256"],catalog=cat)
        self.assertEqual(handoff["status"],"manual_open_required")
        self.assertIn(b"slot0 = StudyFamily 256",Path(handoff["project_file"]).read_bytes())

    def test_bind_compilation_to_plan_catalog_and_profile(self):
        plan=deepcopy(GENERIC)
        pin=validate_plan(self.root,plan)["plan_sha256"]
        plan["devices"][0]["x"]=888
        with self.assertRaises(Refused):
            build(self.root,plan,pin)
        with self.assertRaises(Refused):
            build(self.root,GENERIC,pin,catalog=self.install_registry())
        valid=build(self.root,GENERIC,pin)
        self.assertEqual(valid["source_kind"],"validated_plan")
        with self.assertRaises(Refused):
            build(self.root,GENERIC,pin)

    def test_native_vpcs_identity_and_wrong_or_duplicate_scene_ports(self):
        for patch in [{"devices":[{"name":"PC1","model":"VPCS"}]},
                      {"devices":[{"name":"VPCS_01","model":"VPCS"}]},
                      {"devices":[{"name":"VPCS_1","model":"VPCS"},{"name":"VPCS_1","model":"VPCS"}]},
                      {"links":[dict(GENERIC["links"][0],b_port="GigabitEthernet0/0")]},
                      {"links":[dict(GENERIC["links"][0],b_port="GE_0/5")]},
                      {"links":[GENERIC["links"][0],GENERIC["links"][0]]}]:
            with self.subTest(patch=patch),self.assertRaises(Refused):
                validate_plan(self.root,{**GENERIC,**patch})
        self.assertEqual(list(self.out.iterdir()),[])

    def test_legacy_scope_can_open_without_recataloguing(self):
        stage=t.stage(self.root,"demo",self.stamp,"Old-Draft")
        path=self.out/"Old-Draft.zip"
        with zipfile.ZipFile(path) as z:
            net, info, manifest=[z.read(n) for n in z.namelist()]
        original=t.loads(manifest)
        original["scope"]=t.DISCLAIMER
        payload=t.make_archive("Old-Draft",net,info,original)
        path.write_bytes(payload)
        handoff=open_project(self.root,"Old-Draft",t.digest(payload))
        self.assertEqual(handoff["status"],"manual_open_required")
        self.assertNotEqual(stage["archive_sha256"],t.digest(payload))
