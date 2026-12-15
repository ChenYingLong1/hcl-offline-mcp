"""Headless coverage of launch controls; do not start a program or touch a GUI."""
import argparse
from contextlib import contextmanager
import io
import json
from pathlib import Path
from queue import Queue
import threading
import unittest
from unittest import mock
import zipfile

from bounded import Refused
import handoff
import hcl_stdio
from local_hcl import EXE, KNOWN_SHA256, LocalHcl, Windows, add_launch_arguments, configured
from panel import Panel
import test_offline as base
import topology as t


class FakeWindows:
    def __init__(self):
        self.running = set()
        self.windows = set()
        self.other = False
        self.interactive = True
        self.touched = []
        self.proc = mock.Mock(pid=42, poll=mock.Mock(return_value=None))
        self.error = None

    @contextmanager
    def trusted_exe(self, directory, pin):
        if pin != KNOWN_SHA256:
            raise Refused("binary identity mismatch")
        yield directory / EXE

    def app_processes(self, exe):
        self.touched.append(("observe", exe))
        return self.running, self.other

    def visible_processes(self, known):
        return known & self.windows

    def interactive_unprivileged(self):
        return self.interactive

    def run(self, exe):
        self.touched.append(("run", exe))
        if self.error:
            raise self.error
        return self.proc


class Launcher(unittest.TestCase):
    def setUp(self):
        self.home = Path.cwd()
        self.backend = FakeWindows()
        self.age = 15.0
        self.model = LocalHcl(self.home, KNOWN_SHA256, platform="nt", backend=self.backend,
                              clock=lambda: self.age)

    def test_default_disabled_and_nonwindows(self):
        self.assertEqual(LocalHcl(platform="nt").handle(launch=True)["status"], "disabled")
        self.assertEqual(LocalHcl(self.home, KNOWN_SHA256, platform="posix",
                                 backend=self.backend).handle(launch=True)["status"], "unsupported_platform")
        self.assertEqual(self.backend.touched, [])

    def test_opt_in_complete_and_reviewed_pin(self):
        parser = argparse.ArgumentParser()
        add_launch_arguments(parser)
        for args in [["--enable-hcl-launch"], ["--hcl-sha256",KNOWN_SHA256],
                     ["--enable-hcl-launch","--hcl-install",str(self.home),"--hcl-sha256","0"*64]]:
            with self.subTest(args=args), self.assertRaises(Refused):
                configured(parser.parse_args(args))
        conf=configured(parser.parse_args(["--enable-hcl-launch","--hcl-install",str(self.home),
                                           "--hcl-sha256",KNOWN_SHA256.upper()]))
        self.assertEqual(conf.install, self.home)
        self.assertEqual(conf.pin, KNOWN_SHA256)

    def test_bad_path_or_profile_blocks_launch(self):
        self.model.pin = "0"*64
        result = self.model.handle(launch=True)
        self.assertEqual(result["status"], "installation_unverified")
        self.assertEqual(self.backend.touched, [])

    def test_separate_pending_running_window_states_and_no_duplicate(self):
        self.assertEqual(self.model.handle()["status"], "not_running")
        self.assertEqual(self.model.handle(launch=True)["status"], "start_requested")
        self.assertEqual(self.model.handle(launch=True)["status"], "start_requested")
        self.backend.running.add(42)
        self.assertEqual(self.model.handle(launch=True)["status"], "process_running_no_window")
        self.backend.windows.add(840)  # unrelated window
        self.assertEqual(self.model.handle()["status"], "process_running_no_window")
        self.backend.windows.add(42)
        state = self.model.handle(launch=True)
        self.assertEqual(state["status"], "window_visible")
        self.assertEqual(state["process_ids"], [42])
        self.assertEqual([row for row in self.backend.touched if row[0] == "run"], [("run", self.home / EXE)])

    def test_blank_session_and_other_hcl_never_launch(self):
        self.backend.interactive = False
        self.assertEqual(self.model.handle(launch=True)["status"], "manual_launch_required")
        self.backend.interactive = True
        self.backend.other = True
        self.assertEqual(self.model.handle(launch=True)["status"], "unverified_hcl_process")
        self.assertNotIn("run", {row[0] for row in self.backend.touched})

    def test_windows_740_no_alternate_exe_no_elevation(self):
        error = OSError("elevation required")
        error.winerror = 740
        self.backend.error = error
        state = self.model.handle(launch=True)
        self.assertEqual((state["status"], state["windows_error"]), ("manual_launch_required", 740))
        self.assertIn("自行", state["hint"])
        self.assertEqual([row for row in self.backend.touched if row[0] == "run"], [("run", self.home / EXE)])

    def test_exit_does_not_prove_window(self):
        self.model.handle(launch=True)
        self.backend.proc.poll.return_value = 13
        self.assertEqual(self.model.handle()["status"], "launcher_exited")
        self.backend.proc.poll.return_value = 0
        self.age += 30
        self.assertEqual(self.model.handle()["status"], "not_running")

    def test_real_runner_contract_no_extra_arguments(self):
        with mock.patch("local_hcl.subprocess.Popen") as spawn:
            Windows.run(object(), self.home / EXE)
            exe = str(self.home / EXE)
            self.assertEqual(spawn.call_args.args, ([exe],))
            self.assertFalse(spawn.call_args.kwargs["shell"])
            self.assertEqual(spawn.call_args.kwargs["executable"], exe)
            self.assertEqual(spawn.call_args.kwargs["cwd"], str(self.home))
            self.assertNotIn("creationflags", spawn.call_args.kwargs)

    def test_tool_api_cannot_accept_shell_process_filepath(self):
        for tool in ["hcl_launch","hcl_status","hcl_open_project"]:
            with self.subTest(tool=tool), self.assertRaises(Refused):
                hcl_stdio.dispatch(self.home, self.model, tool, {"exe":"test.exe","args":["file.net"]})
        self.assertEqual(self.backend.touched, [])


class Handoff(unittest.TestCase):
    setUp = base.Fixture.setUp
    tearDown = base.Fixture.tearDown

    def archive(self):
        return t.stage(self.root, "demo", self.stamp, "plan")

    def test_handoff_contains_exact_files_and_reuses_unchanged(self):
        stage = self.archive()
        checked = handoff.open_project(self.root, "plan", stage["archive_sha256"])
        self.assertEqual(checked["status"], "manual_open_required")
        self.assertEqual(checked["draft_sha256"], stage["draft_sha256"])
        recorded = {}
        with zipfile.ZipFile(self.out / "plan.zip") as zip:
            for name in zip.namelist():
                target = self.out / "plan" / name
                self.assertEqual(zip.read(name), target.read_bytes())
                recorded[target] = target.stat().st_mtime_ns
        self.assertEqual(handoff.open_project(self.root, "plan", stage["archive_sha256"]), checked)
        self.assertEqual({p: p.stat().st_mtime_ns for p in recorded}, recorded)
        self.assertEqual(set(p.name for p in self.out.iterdir()), {"plan", "plan.zip"})
        self.assertEqual(self.net, (self.src / "demo.net").read_bytes())

    def test_reject_forged_bundle_extra_file_or_bad_pin(self):
        good = self.archive()
        target = self.out / "plan.zip"
        with self.assertRaises(Refused):
            handoff.open_project(self.root, "plan", "0"*64)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("../unrelated", b"forged")
        raw=buf.getvalue()
        target.write_bytes(raw)
        with self.assertRaises(Refused):
            handoff.open_project(self.root, "plan", t.digest(raw))
        self.assertEqual(set(p.name for p in self.out.iterdir()), {"plan.zip"})
        self.assertNotEqual(t.digest(raw), good["archive_sha256"])

    def test_forged_same_shape_cannot_carry_unapproved_metadata(self):
        self.archive()
        target = self.out / "plan.zip"
        with zipfile.ZipFile(target) as z:
            net, info, payload = [z.read(name) for name in z.namelist()]
        approved = json.loads(payload)
        unmanaged = net.replace(b"        device_id = 1", b"        device_id = 1\r\n        bridge_mac = 02-00-00-00-00-01")
        self.assertNotEqual(unmanaged, net)
        for changed, doc in [
            (net, dict(approved, unapproved="unrelated text")),
            (unmanaged, dict(approved, draft_sha256=t.fingerprint(unmanaged, info),
                             files={"plan.net": t.digest(unmanaged), "project.json": t.digest(info)})),
        ]:
            with self.subTest(changed=changed != net):
                raw = t.make_archive("plan", changed, info, doc)
                target.write_bytes(raw)
                with self.assertRaises(Refused):
                    handoff.open_project(self.root, "plan", t.digest(raw))
                self.assertEqual(set(p.name for p in self.out.iterdir()), {"plan.zip"})

    def test_existing_handoff_modified_or_empty_never_overwritten(self):
        stage = self.archive()
        project = self.out / "plan"
        project.mkdir()
        with self.assertRaises(Refused):
            handoff.open_project(self.root,"plan",stage["archive_sha256"])
        self.assertEqual(list(project.iterdir()), [])
        (project/"plan.net").write_bytes(b"belongs to user")
        with self.assertRaises(Refused):
            handoff.open_project(self.root,"plan",stage["archive_sha256"])
        self.assertEqual((project/"plan.net").read_bytes(), b"belongs to user")
        self.assertEqual(set(p.name for p in self.out.iterdir()), {"plan.zip","plan"})

    def test_publish_failure_rolls_back_private_temp_only(self):
        stage=self.archive()
        with mock.patch.object(handoff, "publish_directory", side_effect=OSError("cannot rename")):
            with self.assertRaises(OSError):
                handoff.open_project(self.root,"plan",stage["archive_sha256"])
        self.assertEqual(set(p.name for p in self.out.iterdir()), {"plan.zip"})

    def test_concurrent_handoff_same_verified_project_reuses(self):
        stage=self.archive()
        out=Queue()
        def worker():
            try:
                out.put(handoff.open_project(self.root,"plan",stage["archive_sha256"]))
            except (OSError, Refused) as error:
                out.put(error)
        threads=[threading.Thread(target=worker) for _ in range(3)]
        for th in threads:
            th.start()
        for th in threads:
            th.join(timeout=4)
        self.assertTrue(all(not th.is_alive() for th in threads))
        self.assertEqual(out.qsize(), 3)
        results=[out.get() for _ in threads]
        self.assertTrue(all(isinstance(value, dict) for value in results), repr(results))
        self.assertTrue(all(value == results[0] for value in results))
        self.assertEqual(set(p.name for p in self.out.iterdir()), {"plan.zip","plan"})

    def test_panel_wires_real_project_workflow(self):
        panel=Panel(self.root, LocalHcl(platform="posix"))
        self.assertEqual(panel.execute("inspect")["device_count"], 4)
        with self.assertRaises(Refused):
            panel.execute("open", project="plan")
        panel.execute("stage", project="plan")
        manual=panel.execute("open", project="plan")
        self.assertTrue(Path(manual["project_file"]).exists())
        self.assertEqual(manual["status"], "manual_open_required")
        self.assertEqual(panel.execute("status")["status"], "unsupported_platform")
