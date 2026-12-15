"""Regression tests for sanitized drafts only. No lab, image or packet content."""
import io
import json
import os
from pathlib import Path
import stat
import struct
import tempfile
import unittest
from unittest import mock
import zipfile
import zlib

import bounded
import topology as t

HERE = Path(__file__).absolute().parent


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).absolute()
        self.src = self.root / "templates" / "demo"
        self.src.mkdir(parents=True)
        self.out = self.root / "staged"
        self.out.mkdir()
        self.ev = self.root / "evidence" / "demo"
        self.ev.mkdir(parents=True)
        with bounded.folder(HERE / "example", "templates", "demo") as fixture:
            self.net = fixture.read("demo.net", t.LIMIT)[0]
            self.info = fixture.read("project.json", t.LIMIT)[0]
        (self.src / "demo.net").write_bytes(self.net)
        (self.src / "project.json").write_bytes(self.info)
        self.stamp = t.fingerprint(self.net, self.info)
        self.guard = self.root / "keep.txt"
        self.guard.write_bytes(b"untouched")

    def tearDown(self):
        self.assertEqual(self.guard.read_bytes(), b"untouched")

    def stage(self, **kwargs):
        return t.stage(self.root, "demo", self.stamp, "plan", **kwargs)

    def refuse_net(self, old, new):
        self.assertIn(old, self.net)
        with self.assertRaises(bounded.Refused):
            t.parse(self.net.replace(old, new, 1), self.info)

    def test_clean_templates(self):
        for name, counts in {"demo": (4, 3), "lab12": (5, 4), "lab13": (4, 3)}.items():
            with self.subTest(name=name):
                item = t.inspect(HERE / "example", name)
                self.assertEqual((item["device_count"], item["link_count"]), counts)
                self.assertEqual(sum(n["model"] == "VPCS" for n in item["devices"]), 2)
                self.assertEqual(item["unlinked"], [])
                self.assertTrue(item["reciprocal"])
                self.assertEqual(item["status"], t.STATUS)

    def test_no_hosts(self):
        net = self.net.split(b"[Non-vBox-DATA]")[0]
        net = b"\n".join(line for line in net.splitlines() if b" = PC" not in line)
        net += b"\n[Non-vBox-DATA]\n"
        parsed = t.parse(net, self.info)
        self.assertEqual(len(parsed.nodes), 2)
        self.assertEqual(parsed.edges, [["R1", "GE_0/1", "R2", "GE_0/1"]])

    def test_named_host_in_project_json(self):
        data = json.loads(self.info)
        data["deviceInfoList"].append({"resourceName": "PC1", "resourceModel": "VPCS"})
        graph = t.parse(self.net, t.dump(data))
        _, raw, checked = t.draft(graph, "Draft-Renamed", "horizontal", {"PC1": "主机甲"})
        self.assertIn("主机甲", checked.resources)
        self.assertNotIn(b"PC1", raw)

    def test_hash_and_crlf(self):
        normalized = b"\xef\xbb\xbf" + self.net.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        self.assertEqual(t.parse(normalized, self.info).summary(), t.parse(self.net, self.info).summary())
        self.assertNotEqual(t.fingerprint(normalized, self.info), self.stamp)
        (self.src / "demo.net").write_bytes(normalized)
        with self.assertRaises(bounded.Refused):
            self.stage()
        self.assertEqual(list(self.out.iterdir()), [])

    def test_reciprocity(self):
        for old, new in [(b"GE_0/1 = R2 GE_0/1", b""),
                         (b"= R2 GE_0/1", b"= Missing GE_0/1"),
                         (b"= R2 GE_0/1", b"= R1 GE_0/1"),
                         (b"= R2 GE_0/1", b"= R2 GE_0/0"),
                         (b"GE_0/1 = R2", b"GE_0/0 = R2")]:
            with self.subTest(new=new):
                self.refuse_net(old, new)

    def test_unknown_port_even_if_mirrored(self):
        raw = self.net.replace(b"GE_0/1 = R2", b"GE_0/9 = R2").replace(
            b"= R1 GE_0/1", b"= R1 GE_0/9")
        with self.assertRaises(bounded.Refused):
            t.parse(raw, self.info)

    def test_invalid_device_or_field(self):
        for old, new in [(b"device_id = 2", b"device_id = 1"),
                         (b"MSR36-20 R2", b"MSR36-20 r1"),
                         (b"MSR36-20 R2", b"MSR36-20 ../outside"),
                         (b"VPCS PC1", b"Cloud PC1"),
                         (b"symbol = VPCS", b"config = foreign"),
                         (b"udp = 10000", b"workingdir = C:\\external"),
                         (b"127.0.0.1", b"otherhost"),
                         (b"5.10.3", b"5.10.9"),
                         (b"x = 260.0", b"x = NaN")]:
            with self.subTest(new=new):
                self.refuse_net(old, new)

    def test_json_reference_and_consistency(self):
        for bad in [self.info.replace(b'"configPath": ""', b'"configPath": "a.cfg"', 1),
                    self.info.replace(b'"R2"', b'"missing"'),
                    self.info.replace(b'"R1"', b'"R2"'),
                    self.info.replace(b'"MSR36-20"', b'"F1090"', 1),
                    self.info.replace(b'"name": "demo"', b'"name":"other","name":"demo"'),
                    self.info.replace(b'"name": "demo"', b'"name":"demo","path":"../file"'),
                    self.info.replace(b'"name": "demo"', b'"name":"demo","secret":"test"'),
                    b'\xff', b'{"a": NaN}', b"[0]"]:
            with self.subTest(prefix=bad[:25]), self.assertRaises(bounded.Refused):
                t.parse(self.net, bad)

    def test_names(self):
        for name in ["", ".", "..", "a/b", "a:b", "a.", "c:\\test", "\\\\host\\share",
                     "com8", "cON", "NUL", "LPT2", "x\n", "z" * 49, "a b", "--a"]:
            with self.subTest(name=name), self.assertRaises(bounded.Refused):
                bounded.key(name)

    def test_template_extra_and_oversize(self):
        p = self.src / "other.net"
        p.write_bytes(b"no")
        with self.assertRaises(bounded.Refused):
            self.stage()
        p.unlink()
        (self.src / "demo.net").write_bytes(b"x" * (t.LIMIT + 1))
        with self.assertRaises(bounded.Refused):
            self.stage()
        self.assertEqual(list(self.out.iterdir()), [])

    def test_symlink_file_and_ancestor(self):
        try:
            (self.root / "templates" / "alias").symlink_to(self.src, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("当前系统未允许创建临时符号链接。")
        with self.assertRaises((bounded.Refused, OSError)):
            t.inspect(self.root, "alias")
        (self.src / "demo.net").unlink()
        (self.src / "demo.net").symlink_to(self.guard)
        with self.assertRaises((bounded.Refused, OSError)):
            self.stage()

    def test_output_symlink(self):
        try:
            (self.out / "plan.zip").symlink_to(self.guard)
        except (OSError, NotImplementedError):
            self.skipTest("当前系统未允许创建临时符号链接。")
        with self.assertRaises((bounded.Refused, OSError)):
            self.stage()
        self.assertEqual([p.name for p in self.out.iterdir()], ["plan.zip"])

    def test_hardlink_and_reparse_flag(self):
        try:
            os.link(self.src / "demo.net", self.root / "outside")
        except (OSError, NotImplementedError):
            self.skipTest("当前文件系统不支持硬链接。")
        with self.assertRaises(bounded.Refused):
            self.stage()
        fake = mock.Mock(st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        with self.assertRaises(bounded.Refused):
            bounded.plain(fake, True)

    def test_atomic_on_io_failure(self):
        with mock.patch.object(bounded.os, "fsync", side_effect=OSError("simulated I/O failure")):
            with self.assertRaises(OSError):
                self.stage()
        self.assertFalse(list(self.out.iterdir()))
        self.assertEqual((self.src / "demo.net").read_bytes(), self.net)

    def test_partial_write_rejected(self):
        original = os.fdopen

        class ShortWriter:
            def __init__(self, fd):
                self.stream = original(fd, "wb")

            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.stream.close()

            def write(self, data):
                return self.stream.write(data[:16])

        def fdopen(fd, mode, **kw):
            return ShortWriter(fd) if mode == "wb" else original(fd, mode, **kw)

        with mock.patch.object(bounded.os, "fdopen", side_effect=fdopen):
            with self.assertRaises(bounded.Refused):
                self.stage()
        self.assertFalse(list(self.out.iterdir()))

    def test_deterministic_and_preserve(self):
        g = t.parse(self.net, self.info)
        a, b, output = t.draft(g, "demo", "preserve", {})
        self.assertEqual(output.summary(), g.summary())
        self.assertEqual((a, b), t.draft(output, "demo", "preserve", {})[:2])
        self.assertEqual(t.make_archive("demo", a, b, {}), t.make_archive("demo", a, b, {}))

    def test_roundtrip_no_overwrite(self):
        source = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.src.iterdir()}
        result = self.stage(layout="vertical", rename={"R1": "LAC"})
        target = self.out / "plan.zip"
        raw = target.read_bytes()
        self.assertEqual(result["archive_sha256"], t.digest(raw))
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertEqual(z.namelist(), ["plan.net", "project.json", "manifest.json"])
            self.assertIsNone(z.testzip())
            graph = t.parse(z.read("plan.net"), z.read("project.json"))
            self.assertIn("LAC", graph.resources)
            self.assertTrue(all(n["x"] == 100 for n in graph.nodes.values()))
        with self.assertRaises(bounded.Refused):
            self.stage()
        self.assertEqual(raw, target.read_bytes())
        self.assertEqual(source, {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.src.iterdir()})

    def test_offline_evidence_header(self):
        # A deliberately empty global header, not a packet or an experimental result.
        header = struct.pack("<IHHIIII", 0xa1b2c3d4, 2, 4, 0, 0, 65535, 1)
        (self.ev / "empty.pcap").write_bytes(header)
        index = {"source_sha256": self.stamp, "files": [{"slot": "示例", "name": "empty.pcap"}]}
        (self.ev / "index.json").write_bytes(t.dump(index))
        answer = t.evidence(self.root, "demo")
        self.assertTrue(answer["headers"][0]["header_only_file"])
        self.assertEqual(answer["status"], t.STATUS)
        self.assertNotIn("empty.pcap", json.dumps(answer))

    def test_png_header_only(self):
        # IHDR field unit test in memory. No file, screenshot or pixels are synthesized.
        body = b"IHDR" + struct.pack(">IIBBBBB", 320, 240, 8, 6, 0, 0, 0)
        header = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + body + struct.pack(">I", zlib.crc32(body))
        self.assertEqual(t.media_header("test.png", header, 128)["width"], 320)
        with self.assertRaises(bounded.Refused):
            t.media_header("test.png", header[:-1] + bytes([header[-1] ^ 1]), 128)

    def test_evidence_rejections(self):
        for file in ["../a.png", "x.jpg", "file.pcapng", "x.png:ads.png", "CON.png", "a.pcap"]:
            with self.subTest(file=file):
                (self.ev / "index.json").write_bytes(t.dump(
                    {"source_sha256": self.stamp, "files": [{"slot": "x", "name": file}]}))
                with self.assertRaises((bounded.Refused, OSError)):
                    t.evidence(self.root, "demo")
        (self.ev / "index.json").write_bytes(t.dump(
            {"source_sha256": "0"*64, "files": [{"slot": "x", "name": "x.png"}]}))
        with self.assertRaises(bounded.Refused):
            t.evidence(self.root, "demo")


if __name__ == "__main__":
    unittest.main(verbosity=2)
