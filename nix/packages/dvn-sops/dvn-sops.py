"""Manage Devon Systems SOPS keys, .sops.yaml rules, and secret rekeying."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import yaml

KEY_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
INFRA_USER_KEY_PATTERN = re.compile(r"^aly_[a-z0-9-]+\.pub$")
AGE_RECIPIENT_PATTERN = re.compile(r"^age1[0-9a-z]+$")


def run_capture(command: list[str]) -> str:
    """Run a subprocess and return stripped stdout."""
    result = subprocess.run(
        command,
        check=True,
        stdout=subprocess.PIPE,
        text=True,
    )
    return result.stdout.strip()


def ssh_pub_to_age(path: Path) -> str:
    """Convert an SSH public key file into an age recipient."""
    recipient = run_capture(["ssh-to-age", "-i", str(path)])
    if not AGE_RECIPIENT_PATTERN.fullmatch(recipient):
        raise ValueError(f"{path}: unexpected age recipient {recipient!r}")
    return recipient


def validate_key_stem(path: Path) -> str:
    """Return the validated stem of a public key file."""
    stem = path.stem
    if not KEY_NAME_PATTERN.fullmatch(stem):
        raise ValueError(f"Unsupported public key filename: {path}")
    return stem


def atomic_write_text(path: Path, content: str, *, mode: int | None = None) -> None:
    """Atomically replace path with content in the same directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    temp_path = Path(temporary)
    try:
        if mode is not None:
            os.fchmod(descriptor, mode)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        temp_path.replace(path)
    finally:
        temp_path.unlink(missing_ok=True)


def bootstrap_age_key(
    *,
    ssh_key: Path,
    key_file: Path,
    platform: str = sys.platform,
    home: Path | None = None,
) -> str | None:
    """Derive a local age identity from an SSH key and link macOS's SOPS path."""
    recipient: str | None = None
    if not key_file.exists() or key_file.stat().st_size == 0:
        if not ssh_key.is_file():
            raise ValueError(f"SSH private key not found: {ssh_key}")
        key_file.parent.mkdir(parents=True, exist_ok=True)
        key_file.parent.chmod(0o700)
        private_key = run_capture(["ssh-to-age", "-private-key", "-i", str(ssh_key)])
        descriptor, temporary = tempfile.mkstemp(
            dir=key_file.parent, prefix=f".{key_file.name}.", suffix=".tmp"
        )
        temp_path = Path(temporary)
        try:
            os.fchmod(descriptor, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                handle.write(private_key + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            recipient = run_capture(["age-keygen", "-y", str(temp_path)])
            temp_path.replace(key_file)
        finally:
            temp_path.unlink(missing_ok=True)
        print(f"wrote {key_file}")
        print("this machine's age recipient (must be in .sops.yaml):")
        print(recipient)
    else:
        print(f"{key_file} already exists; skipping key generation.")

    # The macOS SOPS CLI looks in Application Support by default.
    if platform == "darwin":
        user_home = home or Path.home()
        age_dir = user_home / "Library/Application Support/sops/age"
        age_dir.mkdir(parents=True, exist_ok=True)
        link_path = age_dir / "keys.txt"
        if not link_path.exists() and not link_path.is_symlink():
            link_path.symlink_to(key_file)
            print(f"linked {link_path} -> {key_file}")

    return recipient


def _render_creation_rules(
    *,
    user_keys: list[tuple[str, str]],
    host_keys: list[tuple[str, str]],
    include_flux_rule: bool,
) -> list[str]:
    lines = ["", "creation_rules:"]
    rules: list[tuple[str, bool]] = [(r"^secrets/.*\.ya?ml$", False)]
    if include_flux_rule:
        rules.append((r"^k8s/secrets/.*\.ya?ml$", True))

    for path_regex, include_flux in rules:
        lines.append(f"  - path_regex: {path_regex}")
        if include_flux:
            lines.append("    encrypted_regex: ^(data|stringData)$")
        lines.extend(
            [
                "    key_groups:",
                "      - age:",
                *(f"          - *user_aly_{host}" for host, _ in user_keys),
                *(f"          - *host_{host}" for host, _ in host_keys),
            ]
        )
        if include_flux:
            lines.append("          - *flux_k8s")
    return lines


def render_sops_config(
    *,
    user_keys: list[tuple[str, str]],
    host_keys: list[tuple[str, str]],
    flux_recipient: str | None,
    indent: int,
) -> str:
    """Render .sops.yaml with YAML anchors and verify it parses cleanly."""
    lines: list[str] = [
        "# Auto-generated by `dvn-sops rekey` from keys/*.pub.",
    ]
    if flux_recipient is not None:
        lines.extend(
            [
                "# Host secrets use user and host recipients. Kubernetes secrets also",
                "# include the Flux age recipient in keys/flux_k8s.pub.",
            ]
        )
    else:
        lines.extend(
            [
                (
                    "# Every recipient can decrypt every secret. "
                    "To add or remove a machine,"
                ),
                "# add or remove its .pub file and re-run `just sops-rekey`.",
            ]
        )

    lines.extend(
        [
            "stores:",
            "  yaml:",
            f"    indent: {indent}",
            "",
            "keys:",
            "  # === user keys (aly@<host>) ===",
            *(f"  - &user_aly_{host} {recipient}" for host, recipient in user_keys),
        ]
    )
    if host_keys or flux_recipient is not None:
        lines.append("  # === host keys (root@<host>) ===")
        lines.extend(f"  - &host_{host} {recipient}" for host, recipient in host_keys)
    if flux_recipient is not None:
        lines.append(f"  - &flux_k8s {flux_recipient}")

    lines.extend(
        _render_creation_rules(
            user_keys=user_keys,
            host_keys=host_keys,
            include_flux_rule=flux_recipient is not None,
        )
    )

    rendered = "\n".join(lines) + "\n"
    parsed = yaml.safe_load(rendered)
    if not isinstance(parsed, dict) or "creation_rules" not in parsed:
        raise ValueError("Generated .sops.yaml failed YAML validation")
    return rendered


def _age_recipients_from_data(data: object) -> set[str]:
    if not isinstance(data, dict):
        return set()
    sops_meta = data.get("sops")
    if not isinstance(sops_meta, dict):
        return set()
    age_entries = sops_meta.get("age")
    if not isinstance(age_entries, list):
        return set()
    return {
        entry["recipient"]
        for entry in age_entries
        if isinstance(entry, dict) and isinstance(entry.get("recipient"), str)
    }


def secret_age_recipients(path: Path) -> set[str]:
    """Extract age recipients structurally from a SOPS-encrypted YAML file."""
    return _age_recipients_from_data(yaml.safe_load(path.read_text(encoding="utf-8")))


def is_sops_encrypted(path: Path) -> bool:
    """Return whether sops filestatus reports path as encrypted."""
    status = json.loads(run_capture(["sops", "filestatus", str(path)]))
    return bool(isinstance(status, dict) and status.get("encrypted") is True)


def collect_secret_yaml_files(directories: list[Path]) -> list[Path]:
    """Return sorted YAML files under every existing secret directory."""
    files: list[Path] = []
    for directory in directories:
        if not directory.is_dir():
            continue
        files.extend(
            candidate
            for candidate in sorted(directory.rglob("*"))
            if candidate.is_file() and candidate.suffix in {".yaml", ".yml"}
        )
    return sorted(set(files))


def _load_flux_recipient(keys_dir: Path) -> str:
    flux_pub = keys_dir / "flux_k8s.pub"
    if not flux_pub.is_file() or flux_pub.stat().st_size == 0:
        raise ValueError(
            "Create a cluster-specific Flux age identity and save its "
            f"recipient in {flux_pub}."
        )
    flux_recipient = flux_pub.read_text(encoding="utf-8").strip()
    if not AGE_RECIPIENT_PATTERN.fullmatch(flux_recipient):
        raise ValueError(
            f"{flux_pub}: unexpected Flux age recipient {flux_recipient!r}"
        )
    return flux_recipient


def _apply_rekey_and_rotate(secret_file: Path, staged: Path, before: set[str]) -> None:
    shutil.copy2(secret_file, staged)
    subprocess.run(["sops", "updatekeys", "-y", str(staged)], check=True)
    after = secret_age_recipients(staged)
    if before - after:
        print(f"rotating data key for {secret_file} (a recipient was removed)")
        subprocess.run(["sops", "rotate", "-i", str(staged)], check=True)
    staged.replace(secret_file)


def rekey_secret_file(secret_file: Path) -> None:
    """Rekey a secret atomically, rotating the data key if a recipient was removed."""
    before = secret_age_recipients(secret_file)
    descriptor, tmp_name = tempfile.mkstemp(
        dir=secret_file.parent,
        prefix=f".{secret_file.stem}.",
        suffix=secret_file.suffix,
    )
    os.close(descriptor)
    staged = Path(tmp_name)
    try:
        _apply_rekey_and_rotate(secret_file, staged, before)
    except BaseException:
        staged.unlink(missing_ok=True)
        raise


def _rekey_secret_files(secrets_dirs: list[Path], *, dry_run: bool) -> None:
    for secret_file in collect_secret_yaml_files(secrets_dirs):
        if not is_sops_encrypted(secret_file):
            continue
        if dry_run:
            print(f"would rekey {secret_file}")
            continue
        print(f"rekeying {secret_file}")
        rekey_secret_file(secret_file)


def rekey_repository(
    *,
    keys_dir: Path,
    sops_config: Path,
    secrets_dirs: list[Path],
    with_flux: bool,
    indent: int,
    dry_run: bool,
) -> None:
    """Regenerate .sops.yaml from keys/*.pub and re-encrypt/rotate secrets."""
    user_pubs = sorted(keys_dir.glob("aly_*.pub"))
    host_pubs = sorted(keys_dir.glob("root_*.pub"))
    if not user_pubs:
        raise ValueError(
            f"Add an administrator public key to {keys_dir}/ "
            "before generating SOPS rules."
        )

    flux_recipient = _load_flux_recipient(keys_dir) if with_flux else None

    user_keys = [
        (validate_key_stem(path).removeprefix("aly_"), ssh_pub_to_age(path))
        for path in user_pubs
    ]
    host_keys = [
        (validate_key_stem(path).removeprefix("root_"), ssh_pub_to_age(path))
        for path in host_pubs
    ]

    rendered = render_sops_config(
        user_keys=user_keys,
        host_keys=host_keys,
        flux_recipient=flux_recipient,
        indent=indent,
    )

    if dry_run:
        print(rendered, end="")
    else:
        atomic_write_text(sops_config, rendered)
        print(f"regenerated {sops_config}")

    _rekey_secret_files(secrets_dirs, dry_run=dry_run)


def build_recipients_data(
    *,
    keys_dir: Path,
    secrets_dirs: list[Path],
    with_flux: bool,
    active_hosts_file: Path | None,
) -> dict[str, Any]:
    """Assemble the Conftest policy data payload for checks.sops-recipients."""
    key_files = sorted(entry.name for entry in keys_dir.iterdir() if entry.is_file())
    secret_files = sorted(
        str(path)
        for directory in secrets_dirs
        if directory.is_dir()
        for path in directory.rglob("*")
        if path.is_file()
    )

    if with_flux:
        if active_hosts_file is None:
            raise ValueError("--active-hosts-file is required with --flux")
        active_hosts = json.loads(active_hosts_file.read_text(encoding="utf-8"))
        host_pubs = sorted([*keys_dir.glob("aly_*.pub"), *keys_dir.glob("root_*.pub")])
        host_recipients = [ssh_pub_to_age(path) for path in host_pubs]
        flux_recipient = (keys_dir / "flux_k8s.pub").read_text(encoding="utf-8").strip()
        return {
            "sops": {
                "host_recipients": host_recipients,
                "flux_recipient": flux_recipient,
                "active_hosts": active_hosts,
                "key_files": key_files,
                "secret_files": secret_files,
            }
        }

    recipients = [
        ssh_pub_to_age(path)
        for path in sorted(keys_dir.glob("*.pub"))
        if INFRA_USER_KEY_PATTERN.fullmatch(path.name)
    ]
    return {
        "sops": {
            "recipients": recipients,
            "key_files": key_files,
            "secret_files": secret_files,
        }
    }


def sops_yaml_key_exists(data: dict[str, Any], key: str) -> bool:
    """Return whether a sops-nix key (top-level or '/'-nested) exists in YAML."""
    if key in data and key != "sops":
        return True
    current: Any = data
    for segment in key.split("/"):
        if not isinstance(current, dict) or segment not in current or segment == "sops":
            return False
        current = current[segment]
    return True


def _cached_age_for_key(
    keys_dir: Path, key_name: str, cache: dict[str, str | None]
) -> str | None:
    if key_name not in cache:
        key_path = keys_dir / f"{key_name}.pub"
        cache[key_name] = ssh_pub_to_age(key_path) if key_path.is_file() else None
    return cache[key_name]


def _load_cached_sops_yaml(
    path: Path, cache: dict[Path, dict[str, Any] | None]
) -> dict[str, Any] | None:
    if path not in cache:
        if not path.is_file():
            cache[path] = None
        else:
            parsed = yaml.safe_load(path.read_text(encoding="utf-8"))
            cache[path] = parsed if isinstance(parsed, dict) else None
    return cache[path]


def _verify_secret_entry(
    entry: dict[str, Any],
    *,
    keys_dir: Path,
    key_age_cache: dict[str, str | None],
    yaml_cache: dict[Path, dict[str, Any] | None],
) -> list[str]:
    scope = str(entry["scope"])
    expected_key_name = str(entry["recipientKey"])
    secret_name = str(entry["name"])
    key = str(entry.get("key") or "")
    fmt = str(entry.get("format") or "yaml")
    sops_file = Path(str(entry["sopsFile"]))
    label = f"{scope} sops.secrets.{secret_name}"

    data = _load_cached_sops_yaml(sops_file, yaml_cache)
    if data is None or not isinstance(data.get("sops"), dict):
        return [
            f"{label}: {sops_file.name} is missing or not a SOPS-encrypted YAML file"
        ]

    errors: list[str] = []
    expected_recipient = _cached_age_for_key(keys_dir, expected_key_name, key_age_cache)
    if expected_recipient is None:
        errors.append(
            f"{label}: expected key file keys/{expected_key_name}.pub does not exist"
        )
    elif expected_recipient not in _age_recipients_from_data(data):
        errors.append(
            f"{label}: {sops_file.name} is not encrypted for "
            f"keys/{expected_key_name}.pub"
        )

    if fmt == "yaml" and key and not sops_yaml_key_exists(data, key):
        errors.append(f"{label}: key {key!r} not found in {sops_file.name}")

    return errors


def verify_host_secrets(*, keys_dir: Path, manifest_path: Path) -> list[str]:
    """Verify evaluated host/HM sops.secrets keys and per-host age recipients."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, list):
        raise TypeError(f"{manifest_path}: expected JSON list of secret references")

    key_age_cache: dict[str, str | None] = {}
    yaml_cache: dict[Path, dict[str, Any] | None] = {}
    errors: list[str] = []
    for entry in manifest:
        errors.extend(
            _verify_secret_entry(
                entry,
                keys_dir=keys_dir,
                key_age_cache=key_age_cache,
                yaml_cache=yaml_cache,
            )
        )
    return errors


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    bootstrap_parser = subparsers.add_parser(
        "bootstrap", help="Derive a local age identity from ~/.ssh/id_ed25519"
    )
    bootstrap_parser.add_argument(
        "--ssh-key",
        type=Path,
        default=Path.home() / ".ssh/id_ed25519",
    )
    bootstrap_parser.add_argument(
        "--key-file",
        type=Path,
        default=Path.home() / ".config/sops/age/keys.txt",
    )

    rekey_parser = subparsers.add_parser(
        "rekey", help="Regenerate .sops.yaml and rekey/rotate secrets"
    )
    rekey_parser.add_argument(
        "--flux",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Include keys/flux_k8s.pub and k8s/secrets/ rules",
    )
    rekey_parser.add_argument("--keys-dir", type=Path, default=Path("keys"))
    rekey_parser.add_argument("--sops-config", type=Path, default=Path(".sops.yaml"))
    rekey_parser.add_argument(
        "--secrets-dir",
        type=Path,
        action="append",
        help=(
            "Secret directory to rekey (repeatable; defaults to "
            "secrets/ and k8s/secrets/ with --flux)"
        ),
    )
    rekey_parser.add_argument("--indent", type=int, default=2)
    rekey_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print generated .sops.yaml and target files without modifying disk",
    )

    data_parser = subparsers.add_parser(
        "recipients-data",
        help="Emit Conftest JSON data for checks.sops-recipients",
    )
    data_parser.add_argument(
        "--flux",
        action=argparse.BooleanOptionalAction,
        default=True,
    )
    data_parser.add_argument("--keys-dir", type=Path, default=Path("keys"))
    data_parser.add_argument(
        "--secrets-dir",
        type=Path,
        action="append",
    )
    data_parser.add_argument("--active-hosts-file", type=Path)
    data_parser.add_argument("--output", type=Path)

    verify_parser = subparsers.add_parser(
        "verify-host-secrets",
        help="Verify evaluated sops.secrets YAML keys and per-host age recipients",
    )
    verify_parser.add_argument("--keys-dir", type=Path, default=Path("keys"))
    verify_parser.add_argument("--manifest", type=Path, required=True)
    return parser


def _default_secrets_dirs(args: argparse.Namespace) -> list[Path]:
    return args.secrets_dir or (
        [Path("secrets"), Path("k8s/secrets")] if args.flux else [Path("secrets")]
    )


def _dispatch_command(args: argparse.Namespace) -> int:
    if args.command == "bootstrap":
        bootstrap_age_key(ssh_key=args.ssh_key, key_file=args.key_file)
        return 0
    if args.command == "rekey":
        rekey_repository(
            keys_dir=args.keys_dir,
            sops_config=args.sops_config,
            secrets_dirs=_default_secrets_dirs(args),
            with_flux=args.flux,
            indent=args.indent,
            dry_run=args.dry_run,
        )
        return 0
    if args.command == "recipients-data":
        payload = build_recipients_data(
            keys_dir=args.keys_dir,
            secrets_dirs=_default_secrets_dirs(args),
            with_flux=args.flux,
            active_hosts_file=args.active_hosts_file,
        )
        encoded = json.dumps(payload, indent=2) + "\n"
        if args.output is not None:
            atomic_write_text(args.output, encoded)
        else:
            sys.stdout.write(encoded)
        return 0
    if args.command == "verify-host-secrets":
        failures = verify_host_secrets(
            keys_dir=args.keys_dir, manifest_path=args.manifest
        )
        for failure in failures:
            print(f"dvn-sops: {failure}", file=sys.stderr)
        return 1 if failures else 0
    return 1


def main(argv: list[str] | None = None) -> int:
    """Dispatch bootstrap, rekey, and recipients-data subcommands."""
    args = _build_parser().parse_args(argv)
    try:
        return _dispatch_command(args)
    except (
        OSError,
        TypeError,
        ValueError,
        json.JSONDecodeError,
        subprocess.SubprocessError,
    ) as err:
        print(f"dvn-sops: {err}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
