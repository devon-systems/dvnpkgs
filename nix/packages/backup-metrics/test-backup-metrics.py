"""Regression tests for persistent backup outcome reporting."""

import importlib.util
import math
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import override
from unittest.mock import patch

MODULE_PATH = Path(__file__).with_name("backup-metrics.py")
spec = importlib.util.spec_from_file_location("backup_metrics", MODULE_PATH)
assert spec is not None and spec.loader is not None
metrics = importlib.util.module_from_spec(spec)
spec.loader.exec_module(metrics)


class BackupReportingTests(unittest.TestCase):
    @override
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)

    def report(
        self,
        completion: tuple[float, bool] | None = None,
        *,
        seed: bool = False,
    ) -> None:
        backup = metrics.Backup("example", self.directory)
        action = "seed" if seed else "complete"
        if completion is None:
            metrics.report(backup, action)
        else:
            with patch.object(metrics, "completed_result", return_value=completion):
                metrics.report(backup, action)

    def values(self) -> dict[str, float]:
        return {
            line.split("{", 1)[0].removeprefix(metrics.PREFIX): float(
                line.rsplit(" ", 1)[1]
            )
            for line in (self.directory / "example.prom")
            .read_text(encoding="utf-8")
            .splitlines()
            if not line.startswith("#")
        }

    def test_never_run_is_unknown(self) -> None:
        with patch.object(metrics, "completed_result", return_value=None):
            self.report(seed=True)
        self.assertEqual(self.values()["job_info"], 1)
        self.assertTrue(math.isnan(self.values()["last_run_success"]))
        self.assertTrue(math.isnan(self.values()["last_success_timestamp_seconds"]))

    def test_failure_preserves_success_across_process_restart(self) -> None:
        self.report((100, True))
        self.report((200, False))
        subprocess.run(
            [
                "python3",
                str(MODULE_PATH),
                "--directory",
                str(self.directory),
                "--seed",
                "example",
            ],
            check=True,
        )
        self.assertEqual(self.values()["last_run_success"], 0)
        self.assertEqual(self.values()["last_success_timestamp_seconds"], 100)
        self.assertGreater(self.values()["last_completion_timestamp_seconds"], 100)
        with patch.object(
            metrics,
            "completed_result",
            side_effect=AssertionError("must not reseed persisted state"),
        ):
            self.report(seed=True)

    def test_interrupted_run_is_failed_on_seed(self) -> None:
        self.report((100, True))
        backup = metrics.Backup("example", self.directory)
        metrics.report(backup, "start")
        with patch.object(
            metrics,
            "properties",
            return_value={
                "ActiveState": "inactive",
                "ExecMainExitTimestampMonotonic": "0",
            },
        ):
            metrics.report(backup, "seed")
        self.assertEqual(self.values()["last_run_success"], 0)
        self.assertEqual(self.values()["last_success_timestamp_seconds"], 100)

    def test_seed_completed_success_and_failure(self) -> None:
        for success in (True, False):
            (self.directory / "example.prom").unlink(missing_ok=True)
            with patch.object(metrics, "completed_result", return_value=(123, success)):
                self.report(seed=True)
            self.assertEqual(self.values()["last_run_success"], int(success))
            self.assertEqual(self.values()["last_completion_timestamp_seconds"], 123)
            if success:
                self.assertEqual(self.values()["last_success_timestamp_seconds"], 123)
            else:
                self.assertTrue(
                    math.isnan(self.values()["last_success_timestamp_seconds"])
                )

    def test_unavailable_systemd_still_exports_inventory(self) -> None:
        with patch.object(
            metrics,
            "completed_result",
            side_effect=subprocess.CalledProcessError(1, "systemctl"),
        ):
            self.report(seed=True)
        self.assertEqual(self.values()["job_info"], 1)

    def test_atomic_failure_leaves_previous_metrics(self) -> None:
        self.report((100, True))
        before = (self.directory / "example.prom").read_bytes()
        with (
            patch.object(metrics.os, "replace", side_effect=OSError("write failure")),
            self.assertRaises(OSError),
        ):
            self.report((200, False))
        self.assertEqual((self.directory / "example.prom").read_bytes(), before)
        self.assertFalse(list(self.directory.glob("*.tmp")))


if __name__ == "__main__":
    unittest.main()
