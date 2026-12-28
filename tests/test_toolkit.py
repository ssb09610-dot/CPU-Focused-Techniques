import os
import errno
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from cpu_toolkit.parallel import cpu_work
from cpu_toolkit.profile import benchmark
from cpu_toolkit import power
from cpu_toolkit import cli
from cpu_toolkit.system import parse_cpu_list, validate_affinity
from cpu_toolkit import state


class CpuListTests(unittest.TestCase):
    def test_parse_cpu_list(self):
        self.assertEqual(parse_cpu_list("0,2-4"), [0, 2, 3, 4])

    def test_parse_cpu_list_rejects_empty(self):
        with self.assertRaises(ValueError):
            parse_cpu_list("")


class ParallelTests(unittest.TestCase):
    def test_cpu_work_is_repeatable(self):
        self.assertEqual(cpu_work(100), cpu_work(100))

    def test_benchmark_shape(self):
        result = benchmark(lambda: 1 + 1, repeat=2)
        self.assertGreater(result["min_seconds"], 0)
        self.assertEqual(result["repeat"], 2.0)

    def test_examples_run_directly_from_source_checkout(self):
        root = Path(__file__).resolve().parents[1]
        result = subprocess.run(
            [sys.executable, "examples/02_power_plan.py"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


class AffinityTests(unittest.TestCase):
    def test_local_affinity_is_nonempty_where_supported(self):
        if not hasattr(os, "sched_getaffinity"):
            self.skipTest("sched_getaffinity unavailable")
        self.assertGreater(len(os.sched_getaffinity(os.getpid())), 0)

    def test_affinity_range_rejects_too_high_cpu(self):
        logical_count = os.cpu_count() or 1
        with self.assertRaises(ValueError):
            validate_affinity([logical_count], os.getpid())

    def test_linux_affinity_validation_allows_widening_from_narrow_mask(self):
        from cpu_toolkit import system

        logical_count = os.cpu_count() or 16
        available_cpu = 0
        wider_cpu = 1 if logical_count > 1 else 0
        with patch.object(system.sys, "platform", "linux"), \
             patch.object(system.os, "sched_getaffinity", return_value={available_cpu}), \
             patch.object(system.os, "cpu_count", return_value=logical_count):
            self.assertEqual(
                system.validate_affinity([available_cpu, wider_cpu], os.getpid()),
                [available_cpu, wider_cpu],
            )

    def test_linux_priority_permission_error_is_specific(self):
        from cpu_toolkit import system

        with patch.object(system.sys, "platform", "linux"), \
             patch.object(system.os, "getpid", return_value=123), \
             patch.object(system.os, "nice", side_effect=PermissionError(errno.EPERM, "Operation not permitted")):
            with self.assertRaises(system.PermissionDeniedError) as raised:
                system.set_priority("above_normal", 123)
        self.assertIn("CAP_SYS_NICE", str(raised.exception))

    def test_windows_validation_uses_system_affinity_mask(self):
        from cpu_toolkit import system

        class FakeKernel32:
            def GetProcessAffinityMask(self, process, process_mask, system_mask):
                process_mask._obj.value = (1 << 16) - 1
                system_mask._obj.value = (1 << 16) - 1
                return True
            def CloseHandle(self, process):
                return True

        fake = FakeKernel32()
        with patch.object(system.sys, "platform", "win32"), \
             patch.object(system, "open_windows_process", return_value=(fake, 123)):
            self.assertEqual(system.validate_affinity([0, 15], 456), [0, 15])

    def test_windows_affinity_uses_native_mask_type(self):
        from cpu_toolkit import system

        class FakeKernel32:
            def SetProcessAffinityMask(self, process, mask):
                self.mask = mask
                return True
            def CloseHandle(self, process):
                return True

        fake = FakeKernel32()
        with patch.object(system.sys, "platform", "win32"), \
             patch.object(system, "validate_affinity", return_value=[40, 41]), \
             patch.object(system, "open_windows_process", return_value=(fake, 123)):
             result = system.set_affinity(
                 [40, 41],
                 456,
                 confirm_other_process=True,
             )
        self.assertEqual(result, [40, 41])
        self.assertEqual(fake.mask, (1 << 40) | (1 << 41))

    def test_realtime_priority_is_rejected(self):
        from cpu_toolkit import system

        with self.assertRaises(ValueError):
            system.set_priority("realtime", os.getpid())
        self.assertNotIn("realtime", system.WINDOWS_PRIORITY_NAMES)

    def test_priority_affinity_and_trim_block_linux_pid_1(self):
        from cpu_toolkit import system

        with patch.object(system.sys, "platform", "linux"):
            with self.assertRaises(system.PermissionDeniedError):
                system.set_priority("normal", 1)
            with self.assertRaises(system.PermissionDeniedError):
                system.set_affinity([0], 1, confirm_other_process=True)
            with self.assertRaises(system.PermissionDeniedError):
                system.trim_memory(1, allow_trim_other=True, confirmation="I_UNDERSTAND_THE_RISK")

    def test_priority_affinity_and_trim_block_pid_zero(self):
        from cpu_toolkit import system

        with patch.object(system.sys, "platform", "linux"):
            with self.assertRaises(system.PermissionDeniedError):
                system.set_priority("normal", 0)
            with self.assertRaises(system.PermissionDeniedError):
                system.set_affinity([0], 0, confirm_other_process=True)
            with self.assertRaises(system.PermissionDeniedError):
                system.trim_memory(0, allow_trim_other=True, confirmation="I_UNDERSTAND_THE_RISK")

    def test_critical_pid_cannot_be_trimmed_without_opt_in(self):
        from cpu_toolkit import system

        with patch.object(system.sys, "platform", "linux"), \
             patch.object(system, "is_system_critical_pid", return_value=True):
            with self.assertRaises(system.PermissionDeniedError):
                system.trim_memory(1)

    def test_cross_process_affinity_requires_confirmation(self):
        from cpu_toolkit import system

        with patch.object(system.sys, "platform", "linux"), \
             patch.object(system, "validate_affinity", return_value=[0]):
            with self.assertRaises(system.PermissionDeniedError):
                system.set_affinity([0], 999)

    def test_cross_process_trim_requires_confirmation(self):
        from cpu_toolkit import system

        with patch.object(system.sys, "platform", "linux"):
            with self.assertRaises(system.PermissionDeniedError):
                system.trim_memory(
                    999,
                    allow_trim_other=True,
                )


class StateTests(unittest.TestCase):
    def test_strict_acl_opt_out_is_rejected(self):
        with self.assertRaises(RuntimeError):
            state.state_path("insecure-test", strict_acl=False)

    def test_strict_acl_rejects_failed_directory_protection(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(state, "_protect_windows_directory", return_value=False), \
                 patch.object(state.os, "name", "nt"):
                with self.assertRaises(RuntimeError):
                    state.state_path("strict-test", strict_acl=True)

    def test_windows_principal_uses_sid(self):
        result = Mock()
        result.returncode = 0
        result.stdout = b'"User","S-1-5-21-123-456-789-1001"\r\n'
        with patch.object(state.subprocess, "run", return_value=result):
            self.assertEqual(
                state._windows_current_principal(),
                "*S-1-5-21-123-456-789-1001",
            )

    def test_windows_principal_timeout_is_reported(self):
        with patch.object(
            state.subprocess,
            "run",
            side_effect=subprocess.TimeoutExpired(["whoami"], 10),
        ):
            with self.assertRaises(state.ToolkitError):
                state._windows_current_principal()

    def test_windows_state_directory_uses_localappdata(self):
        with patch.dict(os.environ, {"LOCALAPPDATA": "/tmp/Test/AppData/Local"}, clear=True), \
             patch.object(state, "Path", lambda value: Path(value)):
            directory = state._state_directory("nt")
        self.assertEqual(
            str(directory),
            "/tmp/Test/AppData/Local/cpu-toolkit",
        )

    def test_save_state_cleans_temporary_file_on_acl_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            with patch.object(state, "state_path", return_value=path), \
                 patch.object(state.os, "name", "nt"), \
                 patch.object(state, "_windows_current_principal", return_value="*S-1-5"), \
                 patch.object(state, "_run_icacls", return_value=False), \
                 patch.object(state, "get_priority", return_value="normal"), \
                 patch.object(state, "get_affinity", return_value=[0]), \
                 patch.object(state, "power_status", return_value={"active_plan": "test"}):
                with self.assertRaises(RuntimeError):
                    state.save_state(os.getpid())
            self.assertFalse(path.with_suffix(".tmp").exists())

    def test_icacls_failure_is_reported(self):
        result = Mock()
        result.returncode = 5
        result.stdout = b""
        result.stderr = "Access denied".encode("utf-8")
        with patch.object(state.subprocess, "run", return_value=result), \
             patch.object(state.logger, "warning") as warning:
            protected = state._run_icacls(
                Path("C:/Users/Test/.cpu-toolkit"),
                "*S-1-5-21-123-456-789-1001",
                "(OI)(CI)(F)",
            )
        self.assertFalse(protected)
        warning.assert_called_once()

    def test_icacls_timeout_is_reported(self):
        with patch.object(
            state.subprocess,
            "run",
            side_effect=subprocess.TimeoutExpired(["icacls"], 10),
        ):
            with self.assertRaises(state.ToolkitError):
                state._run_icacls(
                    Path(r"C:\Users\Test\.cpu-toolkit"),
                    "*S-1-5",
                    "(R,W)",
                )

    def test_state_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(state, "state_path", return_value=Path(directory) / "state.json"):
                with patch.object(state, "get_priority", return_value="normal"), \
                     patch.object(state, "get_affinity", return_value=[0]), \
                     patch.object(state, "power_status", return_value={"active_plan": "test"}):
                    saved = state.save_state(os.getpid())
                    loaded = state.load_state()
                self.assertEqual(saved, loaded)
                state.clear_state()
                self.assertFalse(state.state_path().exists())

    def test_named_state_has_timestamp(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(state, "state_path", return_value=Path(directory) / "lol.json"):
                with patch.object(state, "get_priority", return_value="normal"), \
                     patch.object(state, "get_affinity", return_value=[0]), \
                     patch.object(state, "power_status", return_value={"active_plan": "test"}):
                    saved = state.save_state(os.getpid(), "lol")
            self.assertEqual(saved["name"], "lol")
            self.assertIn("created_at", saved)

    def test_restore_flow(self):
        saved = {
            "pid": os.getpid(),
            "priority": "normal",
            "affinity": [0],
            "power": {"active_plan": "test"},
        }
        with patch.object(cli, "load_state", return_value=saved), \
             patch.object(cli, "get_priority", return_value="high"), \
             patch.object(cli, "get_affinity", return_value=[1]), \
             patch.object(cli, "power_status", return_value={"active_plan": "current"}), \
             patch.object(cli, "set_priority", return_value="normal"), \
             patch.object(cli, "set_affinity", return_value=[0]), \
             patch.object(cli, "clear_state") as clear:
            result = cli.main(["restore", "--name", "lol"])
        self.assertEqual(result, 0)
        clear.assert_called_once_with("lol")

    def test_game_dry_run_never_requests_power_change(self):
        with patch.object(cli.sys, "platform", "win32"), \
             patch.object(cli, "is_system_critical_pid", return_value=False), \
             patch.object(cli, "save_state") as save_state_mock, \
             patch.object(cli, "set_power_plan") as set_power_plan_mock:
            result = cli.main([
                "game",
                "--pid",
                str(os.getpid()),
                "--dry-run",
            ])
        self.assertEqual(result, 0)
        save_state_mock.assert_not_called()
        set_power_plan_mock.assert_not_called()


class PowerPlanTests(unittest.TestCase):
    def test_power_change_requires_explicit_confirmation(self):
        with patch.object(power.sys, "platform", "win32"):
            with self.assertRaises(RuntimeError):
                power.set_power_plan("Balanced")

    def test_powercfg_timeout_is_reported(self):
        with patch.object(
            power.subprocess,
            "run",
            side_effect=subprocess.TimeoutExpired(["powercfg"], 10),
        ):
            with self.assertRaises(power.ToolkitError):
                power._run_powercfg(["/LIST"])

    def test_decode_powercfg_utf16_output(self):
        text = "Power Scheme GUID: 11111111-2222-3333-4444-555555555555  (高效能)"
        encoded = text.encode("utf-16")
        self.assertEqual(power._decode_powercfg_output(encoded), text)

    def test_resolve_common_aliases(self):
        plans = [
            "Power Scheme GUID: 11111111-2222-3333-4444-555555555555  (High performance)",
            "Power Scheme GUID: 66666666-7777-8888-9999-aaaaaaaaaaaa  (Balanced)",
        ]
        with patch.object(power, "list_power_plans", return_value=plans):
            self.assertEqual(
                power.resolve_power_plan("高效能"),
                "11111111-2222-3333-4444-555555555555",
            )
            self.assertEqual(
                power.resolve_power_plan("Balanced"),
                "66666666-7777-8888-9999-aaaaaaaaaaaa",
            )


if __name__ == "__main__":
    unittest.main()
