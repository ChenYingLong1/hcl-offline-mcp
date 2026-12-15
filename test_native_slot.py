"""Use only synthetic bytes carrying the verified HCL slot schema."""
from pathlib import Path
import unittest
import zipfile

from catalog import DEFAULT_CATALOG
from handoff import open_project
from plan import validate_plan, build
import test_offline as base
import topology as t

HERE = Path(__file__).absolute().parent


class NativeSlot(unittest.TestCase):
    setUp = base.Fixture.setUp
    tearDown = base.Fixture.tearDown

    def test_lab12_stage_preserves_source_and_adds_observed_board_to_copy(self):
        src=HERE/"example"/"templates"/"lab12"
        net=(src/"lab12.net").read_bytes()
        info=(src/"project.json").read_bytes()
        (self.src/"demo.net").write_bytes(net)
        (self.src/"project.json").write_bytes(info)
        stamp=t.fingerprint(net,info)
        made=t.stage(self.root,"demo",stamp,"Lab12-Native-Profile")
        with zipfile.ZipFile(self.out/"Lab12-Native-Profile.zip") as z:
            ghost=z.read("Lab12-Native-Profile.net")
        self.assertEqual(ghost.count(b"slot0 = F1060 768"),2)
        self.assertEqual(sum(line.strip().startswith(b"GE_") for line in ghost.splitlines()),8)
        self.assertEqual((self.src/"demo.net").read_bytes(),net)
        handoff=open_project(self.root,"Lab12-Native-Profile",made["archive_sha256"])
        self.assertEqual(Path(handoff["project_file"]).read_bytes(),ghost)

    def test_native_fields_shape_and_generic_build(self):
        spec={"project":"Firewall-Preview","devices":[{"name":"A","model":"F1090"}],"links":[]}
        checked=validate_plan(self.root,spec)
        build(self.root,spec,checked["plan_sha256"])
        with zipfile.ZipFile(self.out/"Firewall-Preview.zip") as z:
            net, info=z.read("Firewall-Preview.net"),z.read("project.json")
        self.assertEqual(net.count(b"slot0 = F1060 768"),1)
        native_style=net.replace(b"udp = 10000",b"workingdir = None\r\n    udp = 10000")
        native_style=native_style.replace(b"x = 100.0",b"x = 100.123456789012345")
        self.assertEqual(t.parse(native_style,info).nodes["A"]["slot0"],"F1060 768")
        self.assertEqual(DEFAULT_CATALOG.get("F1090").public()["native_import_status"],"not_verified")
