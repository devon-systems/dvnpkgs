"""Unit tests for dvn-sops."""

import importlib.util
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

spec = importlib.util.spec_from_file_location(
    "dvn_sops", Path(__file__).with_name("dvn-sops.py")
)
assert spec is not None and spec.loader is not None
dvn_sops = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dvn_sops)

AGE_A = "age1aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
AGE_B = "age1bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
AGE_FLUX = "age1ffffffffffffffffffffffffffffffffffffffffffffffffffffffffff"


class SopsConfigRenderTests(unittest.TestCase):
    def test_render_with_flux_resolves_anchors(self) -> None:
        rendered = dvn_sops.render_sops_config(
            user_keys=[("fortree", AGE_A)],
            host_keys=[("mauville", AGE_B)],
            flux_recipient=AGE_FLUX,
            indent=2,
        )
        parsed = yaml.safe_load(rendered)
        self.assertEqual(parsed["stores"]["yaml"]["indent"], 2)
        rules = parsed["creation_rules"]
        self.assertEqual(len(rules), 2)
        self.assertNotIn("encrypted_regex", rules[0])
        self.assertEqual(rules[0]["key_groups"][0]["age"], [AGE_A, AGE_B])
        self.assertEqual(rules[1]["encrypted_regex"], "^(data|stringData)$")
        self.assertEqual(rules[1]["key_groups"][0]["age"], [AGE_A, AGE_B, AGE_FLUX])

    def test_render_without_flux_omits_k8s_rule(self) -> None:
        rendered = dvn_sops.render_sops_config(
            user_keys=[("fortree", AGE_A)],
            host_keys=[],
            flux_recipient=None,
            indent=2,
        )
        parsed = yaml.safe_load(rendered)
        self.assertEqual(len(parsed["creation_rules"]), 1)
        self.assertEqual(parsed["creation_rules"][0]["key_groups"][0]["age"], [AGE_A])


class RekeyTests(unittest.TestCase):
    def test_rekey_rotates_only_when_recipient_removed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            keys_dir = root / "keys"
            secrets_dir = root / "secrets"
            k8s_secrets_dir = root / "k8s/secrets"
            keys_dir.mkdir()
            secrets_dir.mkdir()
            k8s_secrets_dir.mkdir(parents=True)

            (keys_dir / "aly_fortree.pub").write_text(
                "ssh-ed25519 AAAA\n", encoding="utf-8"
            )
            (keys_dir / "root_mauville.pub").write_text(
                "ssh-ed25519 BBBB\n", encoding="utf-8"
            )
            (keys_dir / "flux_k8s.pub").write_text(AGE_FLUX + "\n", encoding="utf-8")

            removed_secret = secrets_dir / "removed.yaml"
            removed_secret.write_text(
                yaml.safe_dump(
                    {"sops": {"age": [{"recipient": AGE_A}, {"recipient": AGE_B}]}}
                ),
                encoding="utf-8",
            )
            unchanged_secret = secrets_dir / "unchanged.yaml"
            unchanged_secret.write_text(
                yaml.safe_dump({"sops": {"age": [{"recipient": AGE_A}]}}),
                encoding="utf-8",
            )
            plain_file = k8s_secrets_dir / "kustomization.yaml"
            plain_file.write_text("resources: []\n", encoding="utf-8")

            calls: list[list[str]] = []

            def fake_run_capture(cmd: list[str]) -> str:
                if cmd[0] == "ssh-to-age":
                    return AGE_A if "aly_fortree" in cmd[-1] else AGE_B
                if cmd[:2] == ["sops", "filestatus"]:
                    encrypted = not cmd[-1].endswith("kustomization.yaml")
                    return json.dumps({"encrypted": encrypted})
                raise AssertionError(f"Unexpected capture command: {cmd}")

            def fake_run(cmd: list[str], **_kwargs: object) -> None:
                calls.append(cmd)
                if (
                    cmd[:3] == ["sops", "updatekeys", "-y"]
                    and ".removed." in Path(cmd[-1]).name
                ):
                    # Simulate recipient AGE_B removal on the staged copy.
                    Path(cmd[-1]).write_text(
                        yaml.safe_dump({"sops": {"age": [{"recipient": AGE_A}]}}),
                        encoding="utf-8",
                    )

            with (
                patch.object(dvn_sops, "run_capture", side_effect=fake_run_capture),
                patch.object(dvn_sops.subprocess, "run", side_effect=fake_run),
            ):
                dvn_sops.rekey_repository(
                    keys_dir=keys_dir,
                    sops_config=root / ".sops.yaml",
                    secrets_dirs=[secrets_dir, k8s_secrets_dir],
                    with_flux=True,
                    indent=2,
                    dry_run=False,
                )

            updated = [
                Path(cmd[-1]).name
                for cmd in calls
                if cmd[:3] == ["sops", "updatekeys", "-y"]
            ]
            rotated = [
                Path(cmd[-1]).name
                for cmd in calls
                if cmd[:3] == ["sops", "rotate", "-i"]
            ]
            self.assertTrue(any(".removed." in name for name in updated))
            self.assertTrue(any(".removed." in name for name in rotated))
            self.assertTrue(any(".unchanged." in name for name in updated))
            self.assertFalse(any(".unchanged." in name for name in rotated))
            self.assertEqual(dvn_sops.secret_age_recipients(removed_secret), {AGE_A})

    def test_rekey_leaves_original_untouched_when_rotate_fails(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            secret = Path(directory) / "secret.yaml"
            secret.write_text(
                yaml.safe_dump(
                    {"sops": {"age": [{"recipient": AGE_A}, {"recipient": AGE_B}]}}
                ),
                encoding="utf-8",
            )

            def fake_run(cmd: list[str], **_kwargs: object) -> None:
                if cmd[:3] == ["sops", "updatekeys", "-y"]:
                    Path(cmd[-1]).write_text(
                        yaml.safe_dump({"sops": {"age": [{"recipient": AGE_A}]}}),
                        encoding="utf-8",
                    )
                    return
                if cmd[:3] == ["sops", "rotate", "-i"]:
                    raise RuntimeError("rotate failed")

            with (
                patch.object(dvn_sops.subprocess, "run", side_effect=fake_run),
                self.assertRaisesRegex(RuntimeError, "rotate failed"),
            ):
                dvn_sops.rekey_secret_file(secret)

            self.assertEqual(dvn_sops.secret_age_recipients(secret), {AGE_A, AGE_B})
            self.assertEqual(list(Path(directory).iterdir()), [secret])


class BootstrapTests(unittest.TestCase):
    def test_bootstrap_sets_0600_and_creates_macos_symlink(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            ssh_key = home / ".ssh/id_ed25519"
            ssh_key.parent.mkdir(parents=True)
            ssh_key.write_text("PRIVATE\n", encoding="utf-8")
            key_file = home / ".config/sops/age/keys.txt"

            def fake_run_capture(cmd: list[str]) -> str:
                if cmd[0] == "ssh-to-age":
                    return "AGE-SECRET-KEY-1TEST"
                if cmd[0] == "age-keygen":
                    return AGE_A
                raise AssertionError(f"Unexpected command: {cmd}")

            with patch.object(dvn_sops, "run_capture", side_effect=fake_run_capture):
                recipient = dvn_sops.bootstrap_age_key(
                    ssh_key=ssh_key,
                    key_file=key_file,
                    platform="darwin",
                    home=home,
                )

            self.assertEqual(recipient, AGE_A)
            self.assertEqual(stat.S_IMODE(key_file.stat().st_mode), 0o600)
            link_path = home / "Library/Application Support/sops/age/keys.txt"
            self.assertTrue(link_path.is_symlink())
            self.assertEqual(link_path.resolve(), key_file.resolve())


class RecipientsDataTests(unittest.TestCase):
    def test_recipients_data_with_and_without_flux(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old_cwd = Path.cwd()
            os.chdir(root)
            try:
                Path("keys").mkdir()
                Path("secrets").mkdir()
                Path("k8s/secrets").mkdir(parents=True)
                Path("keys/aly_fortree.pub").write_text(
                    "ssh-ed25519 A\n", encoding="utf-8"
                )
                Path("keys/root_mauville.pub").write_text(
                    "ssh-ed25519 B\n", encoding="utf-8"
                )
                Path("keys/flux_k8s.pub").write_text(AGE_FLUX + "\n", encoding="utf-8")
                Path("secrets/app.yaml").write_text("k: v\n", encoding="utf-8")
                Path("k8s/secrets/ns.yaml").write_text("k: v\n", encoding="utf-8")
                active = Path("active.json")
                active.write_text(json.dumps(["fortree", "mauville"]), encoding="utf-8")

                with patch.object(
                    dvn_sops,
                    "ssh_pub_to_age",
                    side_effect=lambda p: AGE_A if "aly_" in p.name else AGE_B,
                ):
                    flux_data = dvn_sops.build_recipients_data(
                        keys_dir=Path("keys"),
                        secrets_dirs=[Path("secrets"), Path("k8s/secrets")],
                        with_flux=True,
                        active_hosts_file=active,
                    )
                    infra_data = dvn_sops.build_recipients_data(
                        keys_dir=Path("keys"),
                        secrets_dirs=[Path("secrets")],
                        with_flux=False,
                        active_hosts_file=None,
                    )

                self.assertEqual(flux_data["sops"]["host_recipients"], [AGE_A, AGE_B])
                self.assertEqual(flux_data["sops"]["flux_recipient"], AGE_FLUX)
                self.assertEqual(
                    flux_data["sops"]["secret_files"],
                    ["k8s/secrets/ns.yaml", "secrets/app.yaml"],
                )
                self.assertEqual(infra_data["sops"]["recipients"], [AGE_A])
                self.assertEqual(
                    infra_data["sops"]["secret_files"], ["secrets/app.yaml"]
                )
            finally:
                os.chdir(old_cwd)


class VerifyHostSecretsTests(unittest.TestCase):
    def test_valid_flat_and_nested_keys_with_matching_recipient_pass(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            keys_dir = root / "keys"
            keys_dir.mkdir()
            (keys_dir / "root_canalave.pub").write_text(
                "ssh-ed25519 HOST\n", encoding="utf-8"
            )
            secret = root / "app.yaml"
            secret.write_text(
                yaml.safe_dump(
                    {
                        "TOKEN": "ENC[AES256_GCM,...]",
                        "nested": {"api_key": "ENC[AES256_GCM,...]"},
                        "sops": {"age": [{"recipient": AGE_B}]},
                    }
                ),
                encoding="utf-8",
            )
            manifest = root / "manifest.json"
            manifest.write_text(
                json.dumps(
                    [
                        {
                            "scope": "nixosConfigurations.canalave",
                            "recipientKey": "root_canalave",
                            "name": "token",
                            "key": "TOKEN",
                            "format": "yaml",
                            "sopsFile": str(secret),
                        },
                        {
                            "scope": "nixosConfigurations.canalave",
                            "recipientKey": "root_canalave",
                            "name": "nested-key",
                            "key": "nested/api_key",
                            "format": "yaml",
                            "sopsFile": str(secret),
                        },
                        {
                            "scope": "nixosConfigurations.canalave",
                            "recipientKey": "root_canalave",
                            "name": "raw-blob",
                            "key": "",
                            "format": "binary",
                            "sopsFile": str(secret),
                        },
                    ]
                ),
                encoding="utf-8",
            )
            with patch.object(dvn_sops, "ssh_pub_to_age", return_value=AGE_B):
                errors = dvn_sops.verify_host_secrets(
                    keys_dir=keys_dir, manifest_path=manifest
                )
            self.assertEqual(errors, [])

    def test_missing_yaml_key_and_missing_recipient_are_reported(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            keys_dir = root / "keys"
            keys_dir.mkdir()
            (keys_dir / "root_oldale.pub").write_text(
                "ssh-ed25519 OLDALE\n", encoding="utf-8"
            )
            secret = root / "app.yaml"
            secret.write_text(
                yaml.safe_dump(
                    {
                        "REAL_KEY": "ENC[AES256_GCM,...]",
                        "sops": {"age": [{"recipient": AGE_A}]},
                    }
                ),
                encoding="utf-8",
            )
            manifest = root / "manifest.json"
            manifest.write_text(
                json.dumps(
                    [
                        {
                            "scope": "nixosConfigurations.oldale",
                            "recipientKey": "root_oldale",
                            "name": "typo-secret",
                            "key": "TYPO_KEY",
                            "format": "yaml",
                            "sopsFile": str(secret),
                        }
                    ]
                ),
                encoding="utf-8",
            )
            with patch.object(dvn_sops, "ssh_pub_to_age", return_value=AGE_B):
                errors = dvn_sops.verify_host_secrets(
                    keys_dir=keys_dir, manifest_path=manifest
                )
            self.assertEqual(len(errors), 2)
            self.assertTrue(
                any("not encrypted for keys/root_oldale.pub" in e for e in errors)
            )
            self.assertTrue(any("key 'TYPO_KEY' not found" in e for e in errors))


if __name__ == "__main__":
    unittest.main()
