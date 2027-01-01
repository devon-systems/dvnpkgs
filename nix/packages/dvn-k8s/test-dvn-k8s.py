"""Unit tests for dvn-k8s."""

import importlib.util
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "dvn_k8s", Path(__file__).with_name("dvn-k8s.py")
)
assert spec is not None and spec.loader is not None
dvn_k8s = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dvn_k8s)


class RemoteNormalizationTests(unittest.TestCase):
    def test_scp_remote_normalized_to_ssh_url(self) -> None:
        self.assertEqual(
            dvn_k8s.normalize_ssh_remote("git@github.com:devon-systems/hoenn.git"),
            "ssh://git@github.com/devon-systems/hoenn.git",
        )

    def test_ssh_url_preserved(self) -> None:
        self.assertEqual(
            dvn_k8s.normalize_ssh_remote(
                "ssh://git@github.com:22/devon-systems/hoenn.git"
            ),
            "ssh://git@github.com:22/devon-systems/hoenn.git",
        )

    def test_https_remote_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "SSH origin URL"):
            dvn_k8s.normalize_ssh_remote("https://github.com/devon-systems/hoenn.git")


class KubeconfigTests(unittest.TestCase):
    def test_fetch_kubeconfig_installs_private_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            dest = Path(directory) / ".kube/hoenn"
            calls: list[list[str]] = []

            def fake_run(cmd: list[str], **_kwargs: object) -> None:
                calls.append(cmd)

            with (
                patch.object(
                    dvn_k8s, "run_capture_bytes", return_value=b"apiVersion: v1\n"
                ),
                patch.object(dvn_k8s.subprocess, "run", side_effect=fake_run),
            ):
                dvn_k8s.fetch_kubeconfig(
                    cluster="hoenn",
                    host="mauville",
                    api_address="10.254.1.1",
                    destination=dest,
                )

            self.assertEqual(dest.read_bytes(), b"apiVersion: v1\n")
            self.assertEqual(stat.S_IMODE(dest.stat().st_mode), 0o600)
            self.assertEqual(len(calls), 2)
            self.assertIn("rename-context", calls[0])
            self.assertIn("--server=https://10.254.1.1:6443", calls[1])


class FluxBootstrapTests(unittest.TestCase):
    def test_rejects_mismatched_age_recipient(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            age_key = root / "flux.agekey"
            ssh_key = root / "deploy_key"
            flux_pub = root / "flux_k8s.pub"
            age_key.write_text("AGE-SECRET-KEY-1TEST\n")
            ssh_key.write_text("SSH PRIVATE KEY\n")
            flux_pub.write_text("age1expected\n")

            def fake_text(cmd: list[str]) -> str:
                if cmd[0] == "git":
                    return "git@github.com:devon-systems/hoenn.git"
                if cmd[0] == "age-keygen":
                    return "age1wrong"
                raise AssertionError(f"Unexpected command: {cmd}")

            with (
                patch.object(dvn_k8s, "run_capture_text", side_effect=fake_text),
                self.assertRaisesRegex(ValueError, "does not match"),
            ):
                dvn_k8s.bootstrap_flux(
                    cluster="hoenn",
                    age_key_file=age_key,
                    ssh_key_file=ssh_key,
                    flux_pub_file=flux_pub,
                    flux_dir=root,
                )

    def test_decrypts_sops_yaml_and_applies_in_order(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            age_yaml = root / "flux-age.yaml"
            ssh_key = root / "deploy_key"
            flux_pub = root / "flux_k8s.pub"
            age_yaml.write_text("AGE_KEY: ENC[...]\n")
            ssh_key.write_text("SSH PRIVATE KEY\n")
            flux_pub.write_text("age1expected\n")

            run_calls: list[list[str]] = []
            applied: list[bytes] = []

            def fake_text(cmd: list[str]) -> str:
                if cmd[0] == "git":
                    return "git@github.com:devon-systems/hoenn.git"
                if cmd[0] == "age-keygen":
                    return "age1expected"
                raise AssertionError(f"Unexpected text cmd: {cmd}")

            def fake_bytes(cmd: list[str]) -> bytes:
                run_calls.append(cmd)
                if cmd[0] == "sops":
                    return b"AGE-SECRET-KEY-1DECRYPTED\n"
                return b"kind: Secret\n"

            def fake_run(cmd: list[str], **kwargs: object) -> None:
                run_calls.append(cmd)
                manifest = kwargs.get("input")
                if isinstance(manifest, bytes):
                    applied.append(manifest)

            with (
                patch.object(dvn_k8s, "run_capture_text", side_effect=fake_text),
                patch.object(dvn_k8s, "run_capture_bytes", side_effect=fake_bytes),
                patch.object(dvn_k8s.subprocess, "run", side_effect=fake_run),
            ):
                dvn_k8s.bootstrap_flux(
                    cluster="hoenn",
                    age_key_file=age_yaml,
                    ssh_key_file=ssh_key,
                    flux_pub_file=flux_pub,
                    flux_dir=root,
                )

            self.assertEqual(run_calls[0][:3], ["sops", "--decrypt", "--extract"])
            self.assertEqual(len(applied), 2)
            self.assertTrue(
                any(cmd[0] == "flux" and "reconcile" in cmd for cmd in run_calls)
            )


if __name__ == "__main__":
    unittest.main()
