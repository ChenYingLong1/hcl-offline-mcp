"""Synthetic header-only fixtures; no experiment results or image pixels."""
import json
from pathlib import Path
import struct
import zlib
import unittest
from unittest import mock

from bounded import Refused
from report_checklist import checklist
import topology as t
import test_offline as base

HERE = Path(__file__).absolute().parent


def header_png():
    block = b"IHDR" + struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
    header = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + block + struct.pack(">I", zlib.crc32(block))
    return header.ljust(57, b"\x00")  # Not a displayable image; header-level test only.


def header_pcap():
    return struct.pack("<IHHIIII", 0xa1b2c3d4, 2, 4, 0, 0, 65535, 1)


def header_pcapng(endian):
    return struct.pack(endian + "IIIHHqI", 0x0A0D0D0A, 28, 0x1A2B3C4D, 1, 0, -1, 28)


class Checklist(unittest.TestCase):
    setUp = base.Fixture.setUp
    tearDown = base.Fixture.tearDown

    def use_source(self, report):
        first = HERE / "example" / "templates" / report
        # Use safe, local copies in temp; never edit supplied templates.
        files = {p.name: p.read_bytes() for p in first.iterdir()}
        (self.src / "demo.net").write_bytes(files[report + ".net"])
        (self.src / "project.json").write_bytes(files["project.json"])
        self.stamp = t.fingerprint(files[report + ".net"], files["project.json"])

    def index(self, items, stamp=None):
        (self.ev / "index.json").write_bytes(t.dump(
            {"source_sha256": stamp or self.stamp, "files": items}))

    def check(self, report="lab12"):
        return checklist(self.root, "demo", report)

    def test_original_placeholders_and_subchecks(self):
        for lab, slots, placeholders, nodes, edges in [("lab12", 6, 4, 5, 4), ("lab13", 9, 6, 4, 3)]:
            self.use_source(lab)
            report = self.check(lab)
            self.assertEqual((report["device_count"], report["link_count"]), (nodes, edges))
            self.assertEqual(report["manual_observation_required"], slots)
            self.assertEqual(report["placeholder_count"], placeholders)
            self.assertFalse(report["manifest_present"])
            self.assertTrue(report["topology_roles_and_edges_match"])
            self.assertTrue(report["sample_models_match"])
            self.assertEqual(report["slot_counts"], {"topology_draft": 1, "header_only_metadata": 0,
                                                     "awaiting_manual_observation": slots - 1})
            constituents = [n for place in report["template_placeholders"] for n in place["constituents"]]
            self.assertCountEqual(constituents, [row["id"] for row in report["slots"]])

    def test_actual_wrong_topology_does_not_count_draft(self):
        wrong = self.check()
        self.assertFalse(wrong["topology_roles_and_edges_match"])
        self.assertEqual(wrong["slot_counts"]["topology_draft"], 0)
        self.assertEqual(wrong["slot_counts"]["awaiting_manual_observation"], 6)
        with self.assertRaises(Refused):
            self.check("lab99")

    def test_vbox_port_patterns_do_not_certify_experiment(self):
        self.use_source("lab12")
        rows = (self.src/"demo.net").read_bytes()
        rows = rows.replace(b"GE_0/1 = HostA", b"GE_0/3 = HostA").replace(
            b"DeviceA GE_0/1", b"DeviceA GE_0/3")
        (self.src/"demo.net").write_bytes(rows)
        result = self.check()
        self.assertTrue(result["topology_roles_and_edges_match"])
        self.assertEqual(result["status"], t.STATUS)
        self.assertEqual(result["manual_observation_required"], 6)

    def test_combined_screenshot_header_two_slots_no_proof(self):
        self.use_source("lab12")
        (self.ev/"test.png").write_bytes(header_png())
        (self.ev/"extra.png").write_bytes(header_png())
        self.index([{"slots": ["Device-A-SA", "device-b-sa"], "name": "test.png"},
                    {"slot": "unrelated", "name": "extra.png"}])
        result = self.check()
        self.assertTrue(result["manifest_present"])
        self.assertEqual(result["unused_slot_count"], 1)
        self.assertEqual(result["slot_counts"]["header_only_metadata"], 2)
        self.assertEqual(result["manual_observation_required"], 6)
        self.assertNotIn("test.png", json.dumps(result))
        self.assertEqual(result["status"], t.STATUS)

    def test_pcap_header_insufficient_when_missing_payload_or_wrong_slot(self):
        self.use_source("lab13")
        (self.ev/"blank.pcap").write_bytes(header_pcap())
        (self.ev/"blank.pcapng").write_bytes(header_pcapng("<"))
        self.index([{"slot": "esp", "name": "blank.pcapng"}, {"slot": "pc3-ip", "name": "blank.pcap"}])
        rows = {row["id"]: row for row in self.check("lab13")["slots"]}
        self.assertTrue(rows["esp"]["header"]["header_only_file"])
        self.assertEqual(rows["esp"]["status"], "awaiting_manual_observation")
        self.assertEqual(rows["pc3-ip"]["status"], "awaiting_manual_observation")
        self.assertIn("不接受", rows["pc3-ip"]["header_note"])

    def test_container_with_extra_bytes_is_metadata_not_screenshot(self):
        self.use_source("lab13")
        # Non-packet sentinel bytes; intentionally no valid packet blocks.
        (self.ev/"not-captured.pcapng").write_bytes(header_pcapng("<") + b"TEST")
        self.index([{"slot": "esp", "name": "not-captured.pcapng"}])
        row = {row["id"]: row for row in self.check("lab13")["slots"]}["esp"]
        self.assertEqual(row["status"], "header_only_metadata")
        self.assertIn("仍需真实 Wireshark 截图", row["header_note"])

    def test_role_match_is_distinct_from_sample_model(self):
        self.use_source("lab13")
        for name in ("demo.net", "project.json"):
            file = self.src / name
            raw = file.read_bytes().replace(b"MSR36-20", b"F1090").replace(
                b'"router"', b'"firewall"').replace(b"        slot0 = MSR36 384\r\n", b"")
            file.write_bytes(raw)
        result = self.check("lab13")
        self.assertTrue(result["topology_roles_and_edges_match"])
        self.assertFalse(result["sample_models_match"])
        self.assertEqual(result["manual_observation_required"], 9)

    def test_pcapng_shb_metadata_only(self):
        for endian in ["<", ">"]:
            shb = header_pcapng(endian)
            meta = t.media_header("test.pcapng", shb, 28)
            self.assertEqual(meta["format"], "PCAPNG")
            self.assertTrue(meta["header_only_file"])
            self.assertFalse(t.media_header("test.pcapng", shb, 40)["header_only_file"])
            for bad in [shb[:-1], shb[:8] + b"AAAA" + shb[12:], shb[:24] + b"AAAA"]:
                with self.subTest(endian=endian, bad=bad.hex()), self.assertRaises(Refused):
                    t.media_header("test.pcapng", bad, 28)

    def test_malformed_stale_or_missing_metadata_not_silently_ignored(self):
        self.use_source("lab13")
        cases = [
            ([{"slots": ["esp"], "name": "missing.pcapng"}], self.stamp),
            ([{"slots": ["esp", "ESP"], "name": "test.png"}], self.stamp),
            ([{"slots": ["esp"], "slot": "esp", "name": "test.png"}], self.stamp),
            ([{"slots": ["esp"], "name": "test.png"}, {"slot": "topology", "name": "test.png"}], self.stamp),
            ([{"slots": ["esp"], "name": "../outside.png"}], self.stamp),
            ([{"slot": "esp", "name": "test.png"}], "0"*64),
        ]
        (self.ev/"test.png").write_bytes(header_png())
        for entries, stamp in cases:
            with self.subTest(entries=entries), self.assertRaises(Refused):
                self.index(entries, stamp)
                self.check("lab13")

    def test_missing_index_is_not_missing_listed_screenshot(self):
        self.use_source("lab13")
        self.ev.rmdir()
        self.assertFalse(self.check("lab13")["manifest_present"])
        self.ev.mkdir()
        self.index([{"slot": "esp", "name": "test.png"}])
        with self.assertRaisesRegex(Refused, "证据文件不存在"):
            self.check("lab13")

    def test_stable_zip_attrs_under_windows_defaults(self):
        expected = t.make_archive("demo", b"net", b"json", {"x": 1})
        with mock.patch.object(t.zipfile.sys, "platform", "win32"):
            self.assertEqual(t.make_archive("demo", b"net", b"json", {"x": 1}), expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
