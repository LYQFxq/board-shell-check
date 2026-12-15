"""Mock-only CLI lifecycle tests; these do not run EDA or prove native acceptance."""
from pathlib import Path
from types import SimpleNamespace
import json
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from board_shell import eda
from board_shell.core import ValidationError

VERSION = "4.1.126.e878aa07"
BOOTSTRAP = "Failed to spawn the server copy: spawn C:\\WINDOWS\\System32\\wbem\\WMIC.exe ENOENT (start the client manually and retry, or run doctor to diagnose)"


class OwnerRecoveryTests(unittest.TestCase):
    def setUp(self):
        (ROOT / "work").mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "work")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.exe = self.base / "mock-vendor.exe"
        self.exe.write_bytes(b"unit-test placeholder, never executed")
        self.commands = []
        self.opens = 0
        self.owner = Mock()
        self.owner.poll.return_value = None
        self.failure = BOOTSTRAP
        self.failure_code = "SPAWN_OWNER_FAILED"
        self.failed_opens = 1
        self.diagnostic = {"connected": True, "versionMatch": True, "bridgeVersion": VERSION}
        self.help_version = VERSION
        self.invoke_failure = None

    def execute(self, argv, **kwargs):
        args = list(argv[1:])
        self.commands.append(args)
        code = 0
        if args == ["--help"]:
            output = "JLCEDA Pro " + self.help_version
        elif args[0] == "open":
            self.opens += 1
            if self.opens <= self.failed_opens:
                code = 3
                output = {"ok": False, "error": {"code": self.failure_code, "message": self.failure}}
            else:
                output = {"ok": True, "value": {"sessionId": "only-owned-session"}}
        elif args == ["doctor"]:
            output = {"ok": True, "value": self.diagnostic}
        elif args[0] == "invoke":
            if self.invoke_failure:
                code = 3
                output = {"ok": False, "error": {"code": "SPAWN_OWNER_FAILED", "message": self.invoke_failure}}
            else:
                output = {"ok": True, "value": {"pcbs": [{"id": "pcb-one", "name": "PCB1"}]}}
        elif args[:2] == ["session", "close"]:
            output = {"ok": True, "value": {"status": "closed"}}
        else:
            raise AssertionError("unexpected mock CLI command: " + repr(args))
        kwargs["stdout"].write((output if isinstance(output, str) else json.dumps(output)).encode("utf-8"))
        return SimpleNamespace(returncode=code)

    def read(self, popen):
        with patch.object(eda.subprocess, "run", side_effect=self.execute), patch.object(eda.subprocess, "Popen", popen), \
             patch.object(eda, "_snapshot_project", return_value=(self.base / "snapshot.eprj3", "sample.eprj3", "snapshot-hash")), \
             patch.object(eda, "_file_hashes", return_value={"sample.eprj3": "file-hash"}):
            return eda.read_project(self.exe, self.base / "source.eprj3", work_dir=self.base)

    def test_normal_success_does_not_launch_owner_or_change_legacy_result(self):
        self.failed_opens = 0
        popen = Mock()
        result = self.read(popen)
        popen.assert_not_called()
        self.assertEqual([x[0] for x in self.commands], ["--help", "open", "invoke", "session"])
        self.assertEqual(set(result), {"pcbs", "pcb_id", "eda_version", "source_name", "source_sha256", "source_files", "warnings"})

    def test_exact_bootstrap_failure_recovers_once_and_only_closes_owned_session(self):
        popen = Mock(return_value=self.owner)
        result = self.read(popen)
        self.assertEqual(result["eda_version"], VERSION)
        self.assertEqual(self.opens, 2)
        self.assertEqual([x[0] for x in self.commands], ["--help", "open", "doctor", "open", "invoke", "session"])
        self.assertEqual(self.commands[-1], ["session", "close", "--session", "only-owned-session", "--destroy", "true"])
        args, kwargs = popen.call_args
        self.assertEqual(args[0], [str(self.exe), "--owner"])
        self.assertTrue(kwargs["stdout"].closed)
        self.assertTrue(kwargs["stderr"].closed)
        self.assertEqual(Path(kwargs["stdout"].name).parent, kwargs["cwd"])
        self.assertTrue(Path(kwargs["stdout"].name).is_file())
        self.assertEqual(kwargs["creationflags"], getattr(eda.subprocess, "CREATE_NO_WINDOW", 0) if eda.os.name == "nt" else 0)
        self.owner.terminate.assert_not_called()
        self.owner.kill.assert_not_called()
        self.owner.wait.assert_not_called()

    def test_other_errors_never_start_a_resident_process(self):
        cases = [("SPAWN_OWNER_FAILED", BOOTSTRAP.replace("WMIC.exe", "other.exe")),
                 ("SPAWN_OWNER_FAILED", BOOTSTRAP.replace("ENOENT", "EACCES")),
                 ("SPAWN_OWNER_FAILED", BOOTSTRAP.replace("Failed to spawn the server copy", "Other failure")),
                 ("EXECUTION_ERROR", BOOTSTRAP)]
        for code, message in cases:
            with self.subTest(code=code, message=message):
                self.commands.clear(); self.opens = 0
                self.failure_code, self.failure = code, message
                popen = Mock()
                with self.assertRaises(ValidationError):
                    self.read(popen)
                popen.assert_not_called()
                self.assertEqual(self.opens, 1)
                self.assertFalse(any(x[0] in {"doctor", "session"} for x in self.commands))

    def test_flat_error_text_and_non_json_stderr_cannot_enable_recovery(self):
        self.assertFalse(eda._missing_wmic_bootstrap(ValidationError(BOOTSTRAP)))
        cli = eda._CLI(self.exe, self.base)
        def invalid(argv, **kwargs):
            kwargs["stdout"].write(b"not JSON")
            kwargs["stderr"].write(BOOTSTRAP.encode())
            return SimpleNamespace(returncode=3)
        with patch.object(eda.subprocess, "run", side_effect=invalid), patch.object(eda.subprocess, "Popen") as popen:
            with self.assertRaises(ValidationError):
                cli.open_snapshot(self.base / "snapshot.eprj3", VERSION, Mock())
            popen.assert_not_called()

    def test_other_compatible_build_does_not_guess_internal_flag(self):
        self.help_version = "4.1.127.example"
        popen = Mock()
        with self.assertRaises(ValidationError):
            self.read(popen)
        popen.assert_not_called()
        self.assertEqual(self.opens, 1)

    def test_unsupported_help_version_never_opens_or_starts_owner(self):
        self.help_version = "4.2.0.example"
        popen = Mock()
        with self.assertRaises(ValidationError):
            self.read(popen)
        popen.assert_not_called()
        self.assertEqual(self.opens, 0)

    def test_doctor_version_or_boolean_mismatch_cannot_retry_open(self):
        for state in ({"connected": True, "versionMatch": False, "bridgeVersion": VERSION},
                      {"connected": True, "versionMatch": "true", "bridgeVersion": VERSION},
                      {"connected": True, "versionMatch": True, "bridgeVersion": "other"}):
            with self.subTest(state=state):
                self.commands.clear(); self.opens = 0; self.diagnostic = state
                with self.assertRaises(ValidationError):
                    self.read(Mock(return_value=self.owner))
                self.assertEqual(self.opens, 1)
                self.assertFalse(any(x[0] == "session" for x in self.commands))

    def test_resident_start_failure_leaves_logs_and_preserves_initial_cause(self):
        popen = Mock(side_effect=OSError("mock launch failure"))
        with self.assertRaises(ValidationError) as error:
            self.read(popen)
        self.assertIn("WMIC.exe", str(error.exception.__cause__))
        _, kwargs = popen.call_args
        self.assertTrue(kwargs["stdout"].closed)
        self.assertTrue(kwargs["stderr"].closed)
        self.assertTrue(Path(kwargs["stderr"].name).is_file())
        self.assertEqual(self.opens, 1)

    def test_repeated_open_failure_does_not_start_a_second_owner(self):
        self.failed_opens = 2
        popen = Mock(return_value=self.owner)
        with self.assertRaises(ValidationError):
            self.read(popen)
        self.assertEqual(self.opens, 2)
        popen.assert_called_once()
        self.assertFalse(any(x[0] == "session" for x in self.commands))

    def test_resident_nonzero_exit_does_not_retry_or_close_unknown_session(self):
        self.owner.poll.return_value = 3
        popen = Mock(return_value=self.owner)
        with self.assertRaisesRegex(ValidationError, "退出"):
            self.read(popen)
        popen.assert_called_once()
        self.assertEqual(self.opens, 1)
        self.assertFalse(any(x[0] in {"doctor", "session"} for x in self.commands))

    def test_native_resource_failure_includes_a_recovery_path_and_does_not_retry(self):
        for cause,message in [("session render is gone: render-process-gone: oom","内存不足"),
                              ("invoke timed out after 99750ms (budget 100000ms)","读取超时")]:
            self.commands.clear()
            self.failed_opens=0
            self.invoke_failure=cause
            with self.subTest(cause=cause),self.assertRaisesRegex(ValidationError,message):
                self.read(Mock())
            self.assertEqual([x[0] for x in self.commands],["--help","open","invoke","session"])

    def test_later_invoke_failure_only_closes_the_session_it_opened(self):
        self.invoke_failure = BOOTSTRAP
        popen = Mock(return_value=self.owner)
        with self.assertRaises(ValidationError):
            self.read(popen)
        popen.assert_called_once()
        self.assertEqual(self.commands[-1], ["session", "close", "--session", "only-owned-session", "--destroy", "true"])

    def test_readiness_wait_and_each_probe_are_bounded(self):
        cli = eda._CLI(self.exe, self.base)
        clock = SimpleNamespace(now=0.)
        probes, sleeps = [], []
        def doctor(arguments, timeout=50, envelope=True):
            self.assertEqual(arguments, ["doctor"])
            probes.append((clock.now, timeout))
            clock.now += min(.4, timeout)
            return {"connected": "true", "versionMatch": True, "bridgeVersion": VERSION}
        def sleep(seconds):
            sleeps.append(seconds)
            clock.now += seconds
        with patch.object(eda.subprocess, "Popen", return_value=self.owner), \
             patch.object(cli, "run", side_effect=doctor), patch.object(eda.time, "monotonic", side_effect=lambda: clock.now), \
             patch.object(eda.time, "sleep", side_effect=sleep):
            with self.assertRaisesRegex(ValidationError, "超时"):
                cli.start_owner(VERSION, timeout=1.25)
        self.assertLessEqual(clock.now, 1.25)
        self.assertTrue(all(timeout <= 1.25-start for start, timeout in probes))
        self.assertTrue(all(delay <= .5 for delay in sleeps))
        self.owner.terminate.assert_not_called()
        self.owner.kill.assert_not_called()

    def test_doctor_failure_waits_only_until_deadline(self):
        cli = eda._CLI(self.exe, self.base)
        clock = SimpleNamespace(now=0.)
        def failure(arguments, timeout=50, envelope=True):
            clock.now += min(.2, timeout)
            raise ValidationError("mock doctor timed out or not ready")
        def sleep(seconds):
            clock.now += seconds
        with patch.object(eda.subprocess, "Popen", return_value=self.owner), \
             patch.object(cli, "run", side_effect=failure) as doctor, \
             patch.object(eda.time, "monotonic", side_effect=lambda: clock.now), patch.object(eda.time, "sleep", side_effect=sleep):
            with self.assertRaisesRegex(ValidationError, "超时"):
                cli.start_owner(VERSION, timeout=1.)
        self.assertGreater(doctor.call_count, 1)
        self.assertLessEqual(clock.now, 1.)
        self.owner.terminate.assert_not_called()
        self.owner.kill.assert_not_called()


if __name__ == "__main__":
    unittest.main()
