"""The action-oriented questions are proven read-only, not synthetic execution tests."""
from pathlib import Path
from unittest import mock, TestCase

from bounded import Refused
from hcl_stdio import SCHEMAS, dispatch
from lifecycle import DeviceAction, handoff
from local_hcl import LocalHcl
from plan import build, validate_plan
import test_offline as base
import topology as t

PLAN=t.loads((Path(__file__).parent/"example"/"generic-plan.json").read_bytes())


class DeviceHandoff(TestCase):
    setUp=base.Fixture.setUp
    tearDown=base.Fixture.tearDown

    def args(self, device="RouterA"):
        pre=validate_plan(self.root,PLAN)
        actual=build(self.root,PLAN,pre["plan_sha256"])
        return {"project":PLAN["project"],"archive_sha256":actual["archive_sha256"],"device":device}

    def state(self):
        return {str(path.relative_to(self.root)):(path.stat().st_mtime_ns,path.read_bytes())
                for path in self.root.rglob("*") if path.is_file()}

    def test_every_intent_is_read_only_and_unknown(self):
        args=self.args()
        prior=self.state()
        # Even if someone supplied a runtime, the read-only device guidance must not reach it.
        local=mock.Mock(spec=LocalHcl)
        local.handle.side_effect=AssertionError("Should never query or launch the native process.")
        for action in DeviceAction:
            out=dispatch(self.root,local,"hcl_device_handoff",{**args,"action":action.value})
            self.assertEqual(out["status"],"manual_required")
            self.assertEqual(out["device_runtime_status"],"unknown_unobserved")
            self.assertEqual(out["native_device_adapter"],"unavailable")
            self.assertEqual(out["evidence_level"],"offline_artifact_only")
            self.assertFalse(out["execution_performed"])
            self.assertEqual(out["device"]["name"],"RouterA")
            self.assertEqual(out["device"]["model"],"MSR36-20")
            self.assertEqual(out["device"]["wired_scene_ports"],["GE_0/0","GE_0/1"])
        local.handle.assert_not_called()
        self.assertEqual(prior,self.state())
        self.assertTrue(all(name not in SCHEMAS for name in
                            ("hcl_start_device","hcl_stop_device","hcl_open_device_config")))

    def test_unsupported_scope_and_cross_target_fingerprint(self):
        args=self.args()
        before=self.state()
        bad_input=[
            {"project":"Different-Project"},{"device":"Missing"},{"device":"../elsewhere"},
            {"archive_sha256":"0"*64},{"action":"start_all"},{"pid":123},{"host":"127.0.0.1"},
            {"path":"current-project.net"},{"adapter":"powershell"},{"run":True},
        ]
        for extra in bad_input:
            with self.subTest(extra=extra), self.assertRaises((Refused,OSError)):
                dispatch(self.root,None,"hcl_device_handoff",{**args,**extra})
        self.assertEqual(before,self.state())

    def test_same_configure_answer_differs_by_node_kind(self):
        args=self.args()
        r=handoff(self.root,**args,action="configure")
        v=handoff(self.root,**{**args,"device":"VPCS_1"},action="configure")
        self.assertEqual(r["references"][0]["url"].split("#")[1],"page=60")
        self.assertEqual(v["references"][0]["url"].split("#")[1],"page=52")
        self.assertIn("内存"," ".join(r["steps"]))
        self.assertIn("完全启动"," ".join(v["steps"]))
        self.assertEqual(r["device_runtime_status"],v["device_runtime_status"])
        cli=handoff(self.root,**{**args,"device":"VPCS_1"},action="open_cli")
        self.assertIn("未在此 HCL 版本验证"," ".join(cli["steps"]))
        self.assertNotIn("Start CLI"," ".join(cli["steps"]))
