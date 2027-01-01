"""Fetch cluster kubeconfigs and bootstrap Flux with verified SOPS and SSH keys."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

SCP_SSH_REMOTE = re.compile(r"^([^/@:\s]+@[^/:\s]+):(.+)$")
CLUSTER_NAME_PATTERN = re.compile(r"^[A-Za-z0-9._-]+$")


def normalize_ssh_remote(remote: str) -> str:
    """Normalize an SSH Git remote URL for Flux, rejecting non-SSH remotes."""
    cleaned = remote.strip()
    if cleaned.startswith("ssh://"):
        return cleaned
    if match := SCP_SSH_REMOTE.fullmatch(cleaned):
        host, path = match.groups()
        return f"ssh://{host}/{path.lstrip('/')}"
    raise ValueError(f"Flux bootstrap requires an SSH origin URL, got: {cleaned!r}")


def write_private_file(path: Path, content: bytes) -> None:
    """Create a 0600 file before writing secret material."""
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def atomic_install_private(destination: Path, content: bytes) -> None:
    """Atomically install secret file content with 0600 permissions."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        dir=destination.parent, prefix=f".{destination.name}.", suffix=".tmp"
    )
    temp_path = Path(temporary)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        temp_path.replace(destination)
    finally:
        temp_path.unlink(missing_ok=True)


def run_capture_bytes(command: list[str]) -> bytes:
    """Run command and capture stdout as raw bytes."""
    return subprocess.run(command, check=True, stdout=subprocess.PIPE).stdout


def run_capture_text(command: list[str]) -> str:
    """Run command and capture stripped stdout as text."""
    return subprocess.run(
        command, check=True, stdout=subprocess.PIPE, text=True
    ).stdout.strip()


def fetch_kubeconfig(
    *, cluster: str, host: str, api_address: str, destination: Path
) -> None:
    """Fetch k3s.yaml over SSH, rewrite context/server, and install with 0600 mode."""
    if not CLUSTER_NAME_PATTERN.fullmatch(cluster):
        raise ValueError(f"Invalid cluster name: {cluster!r}")
    with tempfile.TemporaryDirectory(prefix="dvn-k8s-kubeconfig-") as tmp_dir:
        Path(tmp_dir).chmod(0o700)
        config_path = Path(tmp_dir) / "config"
        raw = run_capture_bytes(
            ["ssh", f"root@{host}", "cat /etc/rancher/k3s/k3s.yaml"]
        )
        write_private_file(config_path, raw)
        subprocess.run(
            [
                "kubectl",
                f"--kubeconfig={config_path}",
                "config",
                "rename-context",
                "default",
                cluster,
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        subprocess.run(
            [
                "kubectl",
                f"--kubeconfig={config_path}",
                "config",
                "set-cluster",
                "default",
                f"--server=https://{api_address}:6443",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        atomic_install_private(destination, config_path.read_bytes())
    print(
        f"Saved context {cluster} to {destination}. "
        "Select it with kubeswitch before using Flux."
    )


def apply_stdin(cluster: str, manifest: bytes) -> None:
    """Apply a generated Kubernetes manifest via kubectl apply -f -."""
    subprocess.run(
        ["kubectl", "--context", cluster, "apply", "-f", "-"],
        input=manifest,
        check=True,
    )


def bootstrap_flux(
    *,
    cluster: str,
    age_key_file: Path,
    ssh_key_file: Path,
    flux_pub_file: Path,
    flux_dir: Path,
) -> None:
    """Bootstrap Flux controllers, SOPS age secret, Git deploy secret, and sync."""
    if not CLUSTER_NAME_PATTERN.fullmatch(cluster):
        raise ValueError(f"Invalid cluster name: {cluster!r}")
    if not age_key_file.is_file():
        raise ValueError(f"Age key file not found: {age_key_file}")
    if not ssh_key_file.is_file() or not os.access(ssh_key_file, os.R_OK):
        raise ValueError(f"SSH private key is not readable: {ssh_key_file}")
    if not flux_pub_file.is_file():
        raise ValueError(f"Flux public age key not found: {flux_pub_file}")

    expected_recipient = flux_pub_file.read_text(encoding="utf-8").strip()
    remote = normalize_ssh_remote(
        run_capture_text(["git", "remote", "get-url", "origin"])
    )

    with tempfile.TemporaryDirectory(prefix="dvn-k8s-flux-") as tmp_dir:
        Path(tmp_dir).chmod(0o700)
        age_path = Path(tmp_dir) / "age.agekey"
        if age_key_file.suffix.lower() in {".yaml", ".yml"}:
            age_secret = run_capture_bytes(
                ["sops", "--decrypt", "--extract", '["AGE_KEY"]', str(age_key_file)]
            )
        else:
            age_secret = age_key_file.read_bytes()
        write_private_file(age_path, age_secret)

        actual_recipient = run_capture_text(["age-keygen", "-y", str(age_path)])
        if actual_recipient != expected_recipient:
            raise ValueError(
                f"Age identity does not match {flux_pub_file}. "
                "Rekey Kubernetes secrets before bootstrapping a new identity."
            )

        subprocess.run(
            [
                "kubectl",
                "--context",
                cluster,
                "apply",
                "--server-side",
                "--field-manager=flux",
                "-f",
                str(flux_dir / "gotk-components.yaml"),
            ],
            check=True,
        )
        subprocess.run(
            [
                "kubectl",
                "--context",
                cluster,
                "wait",
                "--for=condition=Established",
                "--timeout=60s",
                "crd/gitrepositories.source.toolkit.fluxcd.io",
                "crd/kustomizations.kustomize.toolkit.fluxcd.io",
                "crd/helmreleases.helm.toolkit.fluxcd.io",
            ],
            check=True,
        )

        sops_secret_yaml = run_capture_bytes(
            [
                "kubectl",
                "--context",
                cluster,
                "-n",
                "flux-system",
                "create",
                "secret",
                "generic",
                "sops-age",
                f"--from-file=age.agekey={age_path}",
                "--dry-run=client",
                "-o",
                "yaml",
            ]
        )
        apply_stdin(cluster, sops_secret_yaml)

        git_secret_yaml = run_capture_bytes(
            [
                "flux",
                "--context",
                cluster,
                "create",
                "secret",
                "git",
                "flux-system",
                f"--url={remote}",
                f"--private-key-file={ssh_key_file}",
                "--export",
            ]
        )
        apply_stdin(cluster, git_secret_yaml)

        subprocess.run(
            [
                "kubectl",
                "--context",
                cluster,
                "apply",
                "-f",
                str(flux_dir / "gotk-sync.yaml"),
            ],
            check=True,
        )
        subprocess.run(
            [
                "flux",
                "--context",
                cluster,
                "reconcile",
                "kustomization",
                "flux-system",
                "--with-source",
            ],
            check=True,
        )


def main(argv: list[str] | None = None) -> int:
    """Dispatch kubeconfig and flux-bootstrap subcommands."""
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    kube_parser = subparsers.add_parser(
        "kubeconfig", help="Fetch a k3s kubeconfig and save it under ~/.kube/<cluster>"
    )
    kube_parser.add_argument("--cluster", required=True)
    kube_parser.add_argument("--host", required=True)
    kube_parser.add_argument("--api-address", required=True)
    kube_parser.add_argument("--output", type=Path)

    flux_parser = subparsers.add_parser(
        "flux-bootstrap",
        help="Bootstrap Flux controllers, SOPS age secret, and Git deploy key",
    )
    flux_parser.add_argument("--cluster", required=True)
    flux_parser.add_argument("--age-key", type=Path, required=True)
    flux_parser.add_argument("--ssh-key", type=Path, required=True)
    flux_parser.add_argument("--flux-pub", type=Path, default=Path("keys/flux_k8s.pub"))
    flux_parser.add_argument("--flux-dir", type=Path, default=Path("k8s/flux-system"))

    args = parser.parse_args(argv)
    try:
        if args.command == "kubeconfig":
            destination = args.output or (Path.home() / ".kube" / args.cluster)
            fetch_kubeconfig(
                cluster=args.cluster,
                host=args.host,
                api_address=args.api_address,
                destination=destination,
            )
            return 0
        if args.command == "flux-bootstrap":
            bootstrap_flux(
                cluster=args.cluster,
                age_key_file=args.age_key,
                ssh_key_file=args.ssh_key,
                flux_pub_file=args.flux_pub,
                flux_dir=args.flux_dir,
            )
            return 0
    except (OSError, ValueError, subprocess.SubprocessError) as err:
        print(f"dvn-k8s: {err}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
