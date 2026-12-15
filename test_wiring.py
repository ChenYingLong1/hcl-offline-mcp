"""Detached topology editing tests; no HCL or network commands."""
import json
from pathlib import Path
import unittest
from unittest import mock
import zipfile

from bounded import Refused
from handoff import open_project
import test_offline as base
import topology as t

HERE = Path(__file__).absolute().parent
PLAN = json.loads((HERE / "example" / "lab12-connection-plan.json").read_bytes())


class Wiring(unittest.TestCase):
    setUp = base.Fixture.setUp
    tearDown = base.Fixture.tearDown

    def blank(self):
        source = HERE / "example" / "templates" / "lab12-unwired"
        raw = (source / "lab12-unwired.net").read_bytes()
        info = (source / "project.json").read_bytes()
        (self.src/"demo.net").write_bytes(raw)
        (self.src/"project.json").write_bytes(info)
        self.stamp = t.fingerprint(raw, info)
        return raw, info

    def add(self, links=None, **kwargs):
        return t.connect(self.root, "demo", kwargs.get("stamp", self.stamp),
                         kwargs.get("project", "Lab12-Isolated"), PLAN["links"] if links is None else links)

    def test_ascii_required_for_fresh_stage_connect_and_handoff(self):
        self.blank()
        for name in ["实验12","Ab实验","-Bad","CON","lpt1","foo bar","../Lab12","L"*49]:
            with self.subTest(name=name), self.assertRaises(Refused):
                self.add(project=name)
            with self.subTest(name=name), self.assertRaises(Refused):
                t.stage(self.root,"demo",self.stamp,name)
            with self.subTest(name=name), self.assertRaises(Refused):
                open_project(self.root,name,"0"*64)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_vpcs_id_namespace_preserved_and_checked(self):
        net, info = self.blank()
        before = t.parse(net,info)
        self.assertEqual(before.nodes["DeviceA"]["device_id"], before.nodes["VPCS_1"]["device_id"])
        _, _, copied = t.draft(before,"Stage-A","preserve",{})
        self.assertEqual(before.nodes,copied.nodes)
        with self.assertRaisesRegex(Refused,"分区的设备 ID 重复"):
            t.parse(net.replace(b"[[VPCS VPCS_2]]\r\n        device_id = 2",b"[[VPCS VPCS_2]]\r\n        device_id = 1"),
                    info)

    def test_four_links_preserved_and_each_has_two_rows(self):
        source = self.blank()
        result=self.add()
        self.assertEqual(result["status"], "offline_connections_staged")
        self.assertEqual(result["runtime_status"], t.STATUS)
        self.assertEqual(result["added_link_count"],4)
        self.assertEqual(result["link_count"],4)
        self.assertEqual(result["mapping_status"],"scene_ports_explicit_cli_mapping_not_verified")
        archived=self.out/"Lab12-Isolated.zip"
        with zipfile.ZipFile(archived) as z:
            net=z.read("Lab12-Isolated.net")
            graph=t.parse(net,z.read("project.json"))
            self.assertEqual(graph.edges,result["added_links"])
            self.assertEqual(sum(line.lstrip().startswith(b"GE_") for line in net.splitlines()),8)
        self.assertEqual((self.src/"demo.net").read_bytes(),source[0])
        self.assertEqual((self.src/"project.json").read_bytes(),source[1])
        manual=open_project(self.root,"Lab12-Isolated",result["archive_sha256"])
        self.assertEqual(manual["status"],"manual_open_required")
        self.assertEqual(Path(manual["project_file"]).read_bytes(),net)

    def test_port_list_and_reject_unavailable_or_cli_spelling(self):
        self.blank()
        devices={n["name"]:n for n in t.inspect(self.root,"demo")["devices"]}
        self.assertEqual(devices["VPCS_1"]["allowed_scene_ports"],["GE_0/1"])
        self.assertEqual(devices["VPCS_1"]["occupied_scene_ports"],[])
        first=PLAN["links"][0]
        for bad in [{"a_port":"GE_0/0"},{"b_port":"GE_0/4"},{"b_port":"GigabitEthernet1/0/1"},
                    {"b_node":"missing"},{"b_node":"VPCS_1"},{"outside":"unsupported"}]:
            with self.subTest(bad=bad),self.assertRaises(Refused):
                self.add([{**first,**bad}])
        self.assertEqual(list(self.out.iterdir()),[])

    def test_duplicate_reverse_occupied_and_conflict_rejected_without_artifact(self):
        self.blank()
        link=PLAN["links"][0]
        reverse={"a_node":link["b_node"],"a_port":link["b_port"],"b_node":link["a_node"],"b_port":link["a_port"]}
        conflict={**link,"b_port":"GE_0/2"}
        for bad in [[link,link],[link,reverse],[link,conflict],[],[link]*33]:
            with self.assertRaises(Refused):
                self.add(bad)
        # A link occupying the port in the existing source must be respected.
        (self.src/"demo.net").write_bytes((self.src/"demo.net").read_bytes().replace(
            b"[[VPCS VPCS_1]]\r\n        device_id = 1", b"[[VPCS VPCS_1]]\r\n        device_id = 1\r\n        GE_0/1 = DeviceA GE_0/1").replace(
            b"[[F1090 DeviceA]]\r\n        device_id = 1", b"[[F1090 DeviceA]]\r\n        device_id = 1\r\n        GE_0/1 = VPCS_1 GE_0/1"))
        self.stamp=t.inspect(self.root,"demo")["source_sha256"]
        with self.assertRaisesRegex(Refused,"已占用"):
            self.add([link])
        self.assertEqual(list(self.out.iterdir()),[])
        placed=self.add(PLAN["links"][1:])
        self.assertEqual((placed["added_link_count"],placed["link_count"]),(3,4))

    def test_stale_source_and_no_overwrite(self):
        self.blank()
        with self.assertRaises(Refused):
            self.add(stamp="0"*64)
        result=self.add()
        with self.assertRaises(Refused):
            self.add()
        self.assertEqual(t.digest((self.out/"Lab12-Isolated.zip").read_bytes()),result["archive_sha256"])

    def test_source_rechecked_immediately_before_publish(self):
        self.blank()
        source=t.source
        count=0
        def changed(root,template,*extra):
            nonlocal count
            count += 1
            graph,stamp=source(root,template,*extra)
            return graph, ("0"*64 if count>1 else stamp)
        with mock.patch.object(t,"source",side_effect=changed),self.assertRaises(Refused):
            self.add()
        self.assertEqual(list(self.out.iterdir()),[])
