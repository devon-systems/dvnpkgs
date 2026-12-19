"""Unit tests for dvn-ci-plan."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

MODULE_PATH = Path(__file__).with_name("dvn-ci-plan.py")
SPEC = importlib.util.spec_from_file_location("dvn_ci_plan", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
dvn_ci_plan = importlib.util.module_from_spec(SPEC)
sys.modules["dvn_ci_plan"] = dvn_ci_plan
SPEC.loader.exec_module(dvn_ci_plan)


class TestDvnCiPlan(unittest.TestCase):
    def test_plan_targets_workflow_probe_prefers_devshell_and_darwin(self) -> None:
        grouped = {
            "devshell": {"devshell": "/nix/store/aaaa-devshell"},
            "nixos": {"alpha": "/nix/store/bbbb-nixos"},
            "darwin": {"mac": "/nix/store/cccc-darwin"},
        }
        with (
            mock.patch.object(dvn_ci_plan, "evaluate_targets", return_value=grouped),
            mock.patch.object(
                dvn_ci_plan, "find_cache", return_value="alyraffauf.cachix.org"
            ),
            mock.patch.object(dvn_ci_plan, "workflow_files_changed", return_value=True),
        ):
            decisions = dvn_ci_plan.plan_targets(
                "all",
                base="abc",
                workflow=".github/workflows/build-nix.yml",
                force=False,
            )

        by_name = {d.name: d for d in decisions}
        self.assertTrue(by_name["devshell"].should_build)
        self.assertEqual(by_name["devshell"].reason, "workflow changed")
        self.assertFalse(by_name["alpha"].should_build)
        self.assertTrue(by_name["mac"].should_build)
        self.assertEqual(by_name["mac"].reason, "workflow changed")

    def test_plan_targets_force_and_outputs(self) -> None:
        grouped = {
            "devshell": {"devshell": "/nix/store/aaaa-devshell"},
            "nixos": {"alpha": "/nix/store/bbbb-nixos"},
        }
        with mock.patch.object(dvn_ci_plan, "evaluate_targets", return_value=grouped):
            decisions = dvn_ci_plan.plan_targets(
                "all", base=None, workflow=None, force=True
            )
        self.assertTrue(all(d.should_build and d.reason == "forced" for d in decisions))

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "github_output"
            summary = Path(tmp) / "summary.md"
            dvn_ci_plan.write_github_outputs(out, decisions)
            dvn_ci_plan.write_summary(summary, decisions)
            self.assertEqual(
                out.read_text(encoding="utf-8"),
                "devshell=true\nalpha=true\n",
            )
            self.assertIn("| `nixos` | `alpha` | build | forced |", summary.read_text())

    def test_find_uncached_rocm_outputs_handles_nested_derivation_show(self) -> None:
        rocm_drv = "/nix/store/11111111111111111111111111111111-aotriton-0.11.drv"
        rocm_out = "/nix/store/22222222222222222222222222222222-aotriton-0.11"
        side_effects = [
            subprocess.CompletedProcess([], 0, stdout="/nix/store/top.drv\n"),
            subprocess.CompletedProcess(
                [], 0, stdout=f"{rocm_drv}\n/nix/store/other.drv\n"
            ),
            subprocess.CompletedProcess(
                [],
                0,
                stdout=json.dumps(
                    {
                        "derivations": {
                            rocm_drv: {"outputs": {"out": {"path": rocm_out}}}
                        }
                    }
                ),
            ),
        ]
        with (
            mock.patch.object(subprocess, "run", side_effect=side_effects),
            mock.patch.object(dvn_ci_plan, "find_cache", return_value=None),
        ):
            missing = dvn_ci_plan.find_uncached_rocm_outputs("vermilion")
        self.assertEqual(missing, [rocm_out])


if __name__ == "__main__":
    unittest.main()
