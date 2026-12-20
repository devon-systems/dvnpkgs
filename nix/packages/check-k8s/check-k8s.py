"""Check the local Flux graph, resource ownership, and Kubernetes schemas."""

import argparse
import base64
import hashlib
import io
import platform
import re
import subprocess
import sys
import tarfile
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from pathlib import Path
from typing import Any, TypedDict
from urllib.error import URLError
from urllib.request import urlopen

import yaml

CATALOG_REVISION = "ad3b08c5045129d7bb1eeffd8e61719b2c8dd1e2"
BUILTIN_NAMESPACES = {
    "default",
    "kube-system",
    "kube-public",
    "kube-node-lease",
    "flux-system",
}
CLUSTER_SCOPED = {
    "APIService",
    "ClusterIssuer",
    "ClusterRole",
    "ClusterRoleBinding",
    "CustomResourceDefinition",
    "IngressClass",
    "MutatingWebhookConfiguration",
    "Namespace",
    "PersistentVolume",
    "PriorityClass",
    "StorageClass",
    "ValidatingWebhookConfiguration",
}
# Secrets that CloudNativePG creates for each Cluster.
CNPG_SECRET_SUFFIXES = ("app", "superuser", "ca", "server", "replication")
# ClusterIssuer Secrets live in cert-manager's cluster resource namespace.
CERT_MANAGER_NAMESPACE = "cert-manager"
SOPS_VALUE = re.compile(r"^ENC\[AES256_GCM,data:([^,]*),")

type Document = dict[str, Any]
type Declarations = dict[str, Document]
type Ancestors = dict[str, set[str]]
type SecretKey = tuple[str, str]


class Target(TypedDict):
    path: Path
    documents: list[Document]


type Targets = dict[str, Target]


@dataclass(frozen=True)
class Ownership:
    namespaces: dict[str, str]
    secrets: dict[SecretKey, str]
    # Owners of SOPS Secrets whose name and namespace are encrypted, keyed
    # by their plaintext lengths; several owners can share one key.
    encrypted_secrets: dict[tuple[int, int], set[str]]
    # Plaintext data/stringData keys of SOPS Secrets with visible metadata.
    secret_keys: dict[SecretKey, set[str]] = dataclass_field(default_factory=dict)


@dataclass(frozen=True)
class ChartRenderContext:
    root: Path
    temporary: Path
    kubernetes_version: str
    ancestors: Ancestors
    offline: bool = False


def render(*command: str) -> list[Document]:
    result = subprocess.run(command, check=True, stdout=subprocess.PIPE, text=True)
    return [document for document in yaml.safe_load_all(result.stdout) if document]


def local_path(root: Path, path: str | Path) -> Path:
    """Resolve a repository path without allowing an escape."""
    resolved = (root / path).resolve()
    if not resolved.is_relative_to(root):
        raise ValueError(f"Path leaves repository: {path}")
    return resolved


def resource_name(document: Document) -> str:
    metadata = document["metadata"]
    return "/".join(
        filter(None, [document["kind"], metadata.get("namespace"), metadata["name"]])
    )


def render_flux_release(version: str) -> list[Document]:
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError(f"Invalid Flux release version: {version}")
    system = platform.system().lower()
    machine = platform.machine().lower()
    architecture = {"x86_64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(
        machine
    )
    if system not in {"linux", "darwin"} or not architecture:
        raise ValueError(f"Unsupported Flux CLI platform: {system}/{machine}")
    release = f"https://github.com/fluxcd/flux2/releases/download/{version}"
    name = f"flux_{version[1:]}_{system}_{architecture}.tar.gz"
    with urlopen(f"{release}/flux_{version[1:]}_checksums.txt", timeout=60) as response:
        checksums = {
            filename: checksum
            for checksum, filename in (
                line.split() for line in response.read().decode().splitlines()
            )
        }
    with urlopen(f"{release}/{name}", timeout=60) as response:
        archive = response.read()
    if hashlib.sha256(archive).hexdigest() != checksums.get(name):
        raise ValueError(f"Flux release checksum mismatch: {name}")
    with tempfile.TemporaryDirectory(prefix="check-flux-") as temporary:
        executable = Path(temporary) / "flux"
        with (
            tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as bundle,
            bundle.extractfile("flux") as binary,
        ):
            executable.write_bytes(binary.read())
        executable.chmod(0o700)
        return render(str(executable), "install", "--export")


def check_flux_bundle(root: Path) -> None:
    """Compare controllers, CRDs, and RBAC with the declared Flux release."""
    path = root / "k8s/flux-system/gotk-components.yaml"
    documents = list(yaml.safe_load_all(path.read_text()))
    namespace = next(
        document
        for document in documents
        if document["kind"] == "Namespace"
        and document["metadata"]["name"] == "flux-system"
    )
    version = namespace["metadata"]["labels"]["app.kubernetes.io/version"]
    published = render_flux_release(version)

    def resources(bundle: list[Document]) -> dict[str, Document]:
        for document in bundle:
            if document["kind"] == "Deployment":
                for container in document["spec"]["template"]["spec"]["containers"]:
                    container["image"] = container["image"].split("@", 1)[0]
        return {resource_name(document): document for document in bundle}

    actual, expected = resources(documents), resources(published)
    changed = sorted(
        name
        for name in actual.keys() | expected.keys()
        if actual.get(name) != expected.get(name)
    )
    if changed:
        raise ValueError(
            f"Flux bundle differs from release {version}: {', '.join(changed)}. "
            f"Regenerate gotk-components.yaml with the Flux {version} CLI; "
            "keep customizations in kustomization.yaml."
        )
    print(f"Flux controllers, CRDs, and RBAC match release {version}", flush=True)


def discover(root: Path) -> tuple[Targets, Declarations]:
    """Render the local Flux targets and retain their individual ownership."""
    pending: list[tuple[str, Path]] = [("flux-system", root / "k8s/flux-system")]
    targets: Targets = {}
    declarations: Declarations = {}
    while pending:
        name, directory = pending.pop()
        if name in targets:
            if targets[name]["path"] != directory:
                raise ValueError(f"Flux target {name} has conflicting paths")
            continue
        print(f"Rendering {name}: {directory.relative_to(root)}", flush=True)
        documents = render("kustomize", "build", str(directory))
        targets[name] = {"path": directory, "documents": documents}
        for document in documents:
            if not document.get("apiVersion", "").startswith(
                "kustomize.toolkit.fluxcd.io/"
            ):
                continue
            if document.get("kind") != "Kustomization":
                continue
            metadata, spec = document["metadata"], document["spec"]
            child = metadata["name"]
            if child in declarations:
                raise ValueError(f"Duplicate Flux Kustomization: {child}")
            declarations[child] = document
            source = spec["sourceRef"]
            if (
                metadata.get("namespace") != "flux-system"
                or source.get("kind") != "GitRepository"
                or source.get("name") != "flux-system"
                or source.get("namespace", "flux-system") != "flux-system"
            ):
                raise ValueError(
                    f"{child}: only the local flux-system GitRepository is supported"
                )
            transforms = {
                "postBuild",
                "patches",
                "images",
                "targetNamespace",
                "namePrefix",
                "nameSuffix",
                "components",
                "kubeConfig",
            }
            if transforms.intersection(spec):
                raise ValueError(
                    f"{child}: Flux-level rendering transformations are not supported by this check"
                )
            pending.append((child, local_path(root, spec["path"])))
    return targets, declarations


def dependency_order(declarations: Declarations) -> Ancestors:
    """Validate dependencies and return their prerequisite-first order."""
    dependencies: dict[str, set[str]] = {}
    for name, document in declarations.items():
        dependencies[name] = set()
        for dependency in document["spec"].get("dependsOn", []):
            if (
                dependency.get("namespace", "flux-system") != "flux-system"
                or dependency["name"] not in declarations
            ):
                raise ValueError(f"{name}: missing dependency {dependency}")
            dependencies[name].add(dependency["name"])
    ordered: list[str] = []
    remaining = dict(dependencies)
    while remaining:
        ready = sorted(
            name for name, needs in remaining.items() if needs.issubset(ordered)
        )
        if not ready:
            raise ValueError(f"Flux dependency cycle: {', '.join(sorted(remaining))}")
        ordered.extend(ready)
        for name in ready:
            del remaining[name]
    ancestors: Ancestors = {}
    for name in ordered:
        ancestors[name] = set(dependencies[name])
        for dependency in dependencies[name]:
            ancestors[name].update(ancestors[dependency])
        print(f"Dependencies {name}: {', '.join(sorted(dependencies[name])) or 'none'}")
    return ancestors


def check_roots(root: Path, targets: Targets) -> None:
    """Reject Kustomize directories that no Flux target or local base reaches."""
    reached: set[Path] = set()
    pending = [target["path"] for target in targets.values()]
    while pending:
        directory = pending.pop()
        if directory in reached:
            continue
        reached.add(directory)
        config = yaml.safe_load((directory / "kustomization.yaml").read_text())
        for reference in config.get("resources", []) + config.get("components", []):
            path = local_path(root, directory / reference)
            if path.is_dir():
                pending.append(path)
    for path in sorted((root / "k8s").rglob("kustomization.yaml")):
        if not path.is_relative_to(root / "k8s/charts") and path.parent not in reached:
            raise ValueError(f"Unreachable Kustomization: {path.relative_to(root)}")


def check_tailscale_chart(
    resource: Document, repository: Document, temporary: Path
) -> None:
    """Verify public resource settings against the pinned operator chart."""
    spec = resource["spec"]
    values = spec.get("values", {})
    expected = values.get("operatorConfig", {}).get("resources")
    if "resources" in values or not expected:
        raise ValueError(
            f"{resource_name(resource)}: set resources under values.operatorConfig.resources"
        )
    values_path = temporary / "tailscale-values.yaml"
    values_path.write_text(yaml.safe_dump(values))
    chart = spec["chart"]["spec"]
    # Render public values without decrypting credentials.
    documents = render(
        "helm",
        "template",
        spec.get("releaseName", resource["metadata"]["name"]),
        chart["chart"],
        "--repo",
        repository["spec"]["url"],
        "--version",
        chart["version"],
        "--namespace",
        spec["targetNamespace"],
        "--values",
        str(values_path),
        "--show-only",
        "templates/deployment.yaml",
    )
    operators = [
        container
        for document in documents
        if document.get("kind") == "Deployment"
        for container in document["spec"]["template"]["spec"]["containers"]
        if container["name"] == "operator"
    ]
    if len(operators) != 1 or operators[0].get("resources") != expected:
        raise ValueError(
            f"{resource_name(resource)}: pinned chart did not apply operator resources"
        )
    print(f"Verified operator resources: {resource_name(resource)}", flush=True)


def chart_version_exists(
    repository: Document, chart: str, version: object
) -> tuple[bool, list[str]]:
    url = repository["spec"]["url"]
    if repository["spec"].get("type") == "oci" or url.startswith("oci://"):
        command = ["helm", "show", "chart", f"{url.rstrip('/')}/{chart}"]
    else:
        command = ["helm", "show", "chart", chart, "--repo", url]
    result = subprocess.run(
        command + ["--version", str(version)],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    return result.returncode == 0, result.stderr.strip().splitlines()[-1:]


def render_charts(context: ChartRenderContext, targets: Targets) -> None:
    """Render local charts and check the pinned Tailscale operator's public values."""
    root, temporary = context.root, context.temporary
    version, ancestors = context.kubernetes_version, context.ancestors
    repositories: dict[tuple[str, str], Document] = {}
    sources: dict[tuple[str, str, str], str] = {}
    for owner, target in targets.items():
        for document in target["documents"]:
            if document.get("kind") in {"HelmRepository", "OCIRepository"}:
                key = (
                    document["kind"],
                    document["metadata"].get("namespace", "default"),
                    document["metadata"]["name"],
                )
                sources[key] = owner
                if document["kind"] == "HelmRepository":
                    repositories[key[1:]] = document
    for owner, target in targets.items():
        for resource in list(target["documents"]):
            if resource.get("kind") != "HelmRelease":
                continue
            spec = resource["spec"]
            chart = spec.get("chart", {}).get("spec", {})
            source = chart.get("sourceRef", spec.get("chartRef", {}))
            if source.get("kind") in {"HelmRepository", "OCIRepository"}:
                key = (
                    source["kind"],
                    source.get("namespace", resource["metadata"]["namespace"]),
                    source["name"],
                )
                producer = sources.get(key)
                if producer is None:
                    raise ValueError(
                        f"{owner}: {resource_name(resource)} uses missing {'/'.join(key)}"
                    )
                if producer != owner and producer not in ancestors[owner]:
                    raise ValueError(
                        f"{owner}: {'/'.join(key)} requires dependency {producer}"
                    )
                if source["kind"] == "HelmRepository" and not context.offline:
                    found, error = chart_version_exists(
                        repositories[key[1:]], chart["chart"], chart["version"]
                    )
                    if not found:
                        raise ValueError(
                            f"{owner}: {resource_name(resource)} chart "
                            f"{chart['chart']} {chart['version']} not found: {' '.join(error)}"
                        )
            if source.get("kind") != "GitRepository":
                if (
                    not context.offline
                    and source.get("kind") == "HelmRepository"
                    and chart.get("chart") == "tailscale-operator"
                ):
                    repository_key = (
                        source.get("namespace", resource["metadata"]["namespace"]),
                        source["name"],
                    )
                    if repository_key not in repositories:
                        raise ValueError(
                            f"{owner}: missing Tailscale HelmRepository {repository_key}"
                        )
                    check_tailscale_chart(
                        resource, repositories[repository_key], temporary
                    )
                    continue
                print(f"Not rendered: upstream {resource_name(resource)}")
                continue
            if (
                source.get("name") != "flux-system"
                or source.get("namespace", resource["metadata"]["namespace"])
                != "flux-system"
            ):
                raise ValueError(
                    f"{owner}: local chart must use the flux-system GitRepository"
                )
            if spec.get("valuesFrom"):
                raise ValueError(
                    f"{owner}: local Helm valuesFrom rendering is unsupported"
                )
            name = spec.get("releaseName", resource["metadata"]["name"])
            namespace = (
                spec.get("targetNamespace")
                or resource["metadata"].get("namespace")
                or "default"
            )
            values = temporary / "values.yaml"
            values.write_text(yaml.safe_dump(spec.get("values", {})))
            chart_path = local_path(root, chart["chart"])
            print(f"Rendering local Helm release {namespace}/{name}", flush=True)
            subprocess.run(
                ["helm", "lint", str(chart_path), "--values", str(values)],
                check=True,
            )
            rendered = render(
                "helm",
                "template",
                name,
                str(chart_path),
                "--namespace",
                namespace,
                "--values",
                str(values),
                "--kube-version",
                version,
            )
            for document in rendered:
                # Helm applies the release namespace when the template omits it.
                if document.get("kind") not in CLUSTER_SCOPED:
                    document.setdefault("metadata", {}).setdefault(
                        "namespace", namespace
                    )
            target["documents"].extend(rendered)


def check_ownership(targets: Targets) -> Ownership:
    """Require one visible owner for each resource and namespace."""
    owners: dict[tuple[str, str, str, str], str] = {}
    namespaces: dict[str, str] = {}
    secrets: dict[SecretKey, str] = {}
    secret_keys: dict[SecretKey, set[str]] = {}
    encrypted_secrets: dict[tuple[int, int], set[str]] = {}
    for owner, target in targets.items():
        visible = 0
        for document in target["documents"]:
            if "sops" in document:
                metadata = document.get("metadata", {})
                fields = [
                    document.get("kind"),
                    metadata.get("namespace", "default"),
                    metadata.get("name"),
                ]
                if not any(map(encrypted_length, fields)):
                    if fields[0] == "Secret":
                        key = (fields[1], fields[2])
                        if key in secrets:
                            raise ValueError(
                                f"Secret {'/'.join(key)}: duplicate owners {secrets[key]} and {owner}"
                            )
                        secrets[key] = owner
                        data_keys: set[str] = set()
                        for section in ("data", "stringData"):
                            mapping = document.get(section)
                            if isinstance(mapping, dict):
                                data_keys.update(str(k) for k in mapping)
                        secret_keys[key] = data_keys
                elif encrypted_length(fields[0]) in {None, len("Secret")}:
                    # AES-GCM preserves the plaintext length of encrypted metadata.
                    lengths = (
                        encrypted_length(fields[1]) or len(fields[1]),
                        encrypted_length(fields[2]) or len(fields[2]),
                    )
                    encrypted_secrets.setdefault(lengths, set()).add(owner)
                continue
            metadata = document["metadata"]
            identity = (
                document["apiVersion"].split("/")[0]
                if "/" in document["apiVersion"]
                else "",
                document["kind"],
                metadata.get("namespace", ""),
                metadata["name"],
            )
            if identity in owners:
                raise ValueError(
                    f"{resource_name(document)}: duplicate owners {owners[identity]} and {owner}"
                )
            owners[identity] = owner
            if document["kind"] == "Namespace":
                namespaces[metadata["name"]] = owner
                if metadata["name"] not in BUILTIN_NAMESPACES and owner != "namespaces":
                    raise ValueError(
                        f"{resource_name(document)}: must belong to the namespaces target"
                    )
            if document["kind"] == "Secret":
                raise ValueError(f"{owner}: unencrypted {resource_name(document)}")
            visible += 1
        print(f"Ownership {owner}: {visible} visible resources")
    return Ownership(
        namespaces=namespaces,
        secrets=secrets,
        encrypted_secrets=encrypted_secrets,
        secret_keys=secret_keys,
    )


def encrypted_length(value: object) -> int | None:
    """Return the plaintext length of a SOPS value, or None if unencrypted."""
    match = SOPS_VALUE.match(value) if isinstance(value, str) else None
    return len(base64.b64decode(match.group(1))) if match else None


def generated_secrets(targets: Targets) -> set[SecretKey]:
    """Return Secrets that controllers create from visible resources."""
    generated: set[SecretKey] = set()
    for target in targets.values():
        for document in target["documents"]:
            if "sops" in document:
                continue
            kind, metadata = document.get("kind"), document["metadata"]
            namespace = metadata.get("namespace", "default")
            if kind == "Certificate":
                generated.add((namespace, document["spec"]["secretName"]))
            if kind == "Cluster" and document["apiVersion"].startswith(
                "postgresql.cnpg.io/"
            ):
                generated.update(
                    (namespace, f"{metadata['name']}-{suffix}")
                    for suffix in CNPG_SECRET_SUFFIXES
                )
    return generated


def find_referenced_names(value: object, keys: set[str]) -> Iterator[str]:
    """Find name fields under the given reference keys in arbitrary values."""
    if isinstance(value, dict):
        for key, child in value.items():
            if key in keys and isinstance(child, dict) and "name" in child:
                yield child["name"]
            yield from find_referenced_names(child, keys)
    elif isinstance(value, list):
        for child in value:
            yield from find_referenced_names(child, keys)


def find_referenced_key_pairs(
    value: object, keys: set[str]
) -> Iterator[tuple[str, str]]:
    """Find (name, key) pairs under the given reference keys in arbitrary values."""
    if isinstance(value, dict):
        for key, child in value.items():
            if (
                key in keys
                and isinstance(child, dict)
                and isinstance(child.get("name"), str)
                and isinstance(child.get("key"), str)
            ):
                yield (child["name"], child["key"])
            yield from find_referenced_key_pairs(child, keys)
    elif isinstance(value, list):
        for child in value:
            yield from find_referenced_key_pairs(child, keys)


def secret_key_references(document: Document) -> set[tuple[str, str, str]]:
    """Find explicit Secret (namespace, name, data_key) references."""
    namespace = document["metadata"].get("namespace", "default")
    kind, spec = document.get("kind"), document.get("spec", {})
    references: set[tuple[str, str, str]] = set()
    if kind == "HelmRelease":
        target = spec.get("targetNamespace", namespace)
        references.update(
            (target, name, data_key)
            for name, data_key in find_referenced_key_pairs(
                spec.get("values", {}), {"secretKeyRef"}
            )
        )
        for reference in spec.get("valuesFrom", []):
            if reference.get("kind", "Secret") == "Secret" and isinstance(
                reference.get("name"), str
            ):
                values_key = reference.get("valuesKey", "values.yaml")
                if isinstance(values_key, str):
                    references.add((namespace, reference["name"], values_key))
    if kind == "ObjectStore" and document["apiVersion"].startswith(
        "barmancloud.cnpg.io/"
    ):
        credentials = spec.get("configuration", {}).get("s3Credentials", {})
        references.update(
            (namespace, name, data_key)
            for name, data_key in find_referenced_key_pairs(
                credentials,
                {"accessKeyId", "secretAccessKey", "region", "sessionToken"},
            )
        )
    if kind in {"ClusterIssuer", "Issuer"}:
        issuer = CERT_MANAGER_NAMESPACE if kind == "ClusterIssuer" else namespace
        references.update(
            (issuer, name, data_key)
            for name, data_key in find_referenced_key_pairs(
                spec.get("acme", {}).get("solvers", []),
                {"apiTokenSecretRef", "apiKeySecretRef", "secretAccessKeySecretRef"},
            )
        )
    template = pod_template(document)
    if template:
        pod_spec = template["spec"]
        for container in pod_spec.get("containers", []) + pod_spec.get(
            "initContainers", []
        ):
            for env in container.get("env", []):
                secret_ref = env.get("valueFrom", {}).get("secretKeyRef")
                if (
                    isinstance(secret_ref, dict)
                    and isinstance(secret_ref.get("name"), str)
                    and isinstance(secret_ref.get("key"), str)
                ):
                    references.add((namespace, secret_ref["name"], secret_ref["key"]))
        for volume in pod_spec.get("volumes", []):
            secret_vol = volume.get("secret")
            if isinstance(secret_vol, dict) and isinstance(
                secret_vol.get("secretName"), str
            ):
                for item in secret_vol.get("items", []):
                    if isinstance(item, dict) and isinstance(item.get("key"), str):
                        references.add(
                            (namespace, secret_vol["secretName"], item["key"])
                        )
            for source in volume.get("projected", {}).get("sources", []):
                proj_secret = source.get("secret")
                if isinstance(proj_secret, dict) and isinstance(
                    proj_secret.get("name"), str
                ):
                    for item in proj_secret.get("items", []):
                        if isinstance(item, dict) and isinstance(item.get("key"), str):
                            references.add(
                                (namespace, proj_secret["name"], item["key"])
                            )
    return references


def pod_template(document: Document) -> Document | None:
    kind = document.get("kind")
    if kind == "Pod":
        return document
    if kind in {"Deployment", "StatefulSet", "DaemonSet", "Job", "ReplicaSet"}:
        return document["spec"]["template"]
    if kind == "CronJob":
        return document["spec"]["jobTemplate"]["spec"]["template"]
    return None


def secret_references(document: Document) -> set[SecretKey]:
    """Find the supported explicit Secret references as (namespace, name)."""
    namespace = document["metadata"].get("namespace", "default")
    kind, spec = document.get("kind"), document.get("spec", {})
    references: set[SecretKey] = set()
    if kind == "HelmRelease":
        # Rendered pods run in the target namespace.
        target = spec.get("targetNamespace", namespace)
        references.update(
            (target, name)
            for name in find_referenced_names(
                spec.get("values", {}), {"secretKeyRef", "secretRef"}
            )
        )
    if kind == "Cluster" and document["apiVersion"].startswith("postgresql.cnpg.io/"):
        names: list[str] = [
            role["passwordSecret"]["name"]
            for role in spec.get("managed", {}).get("roles", [])
            if "passwordSecret" in role
        ]
        names += find_referenced_names(spec.get("bootstrap", {}), {"secret"})
        names += find_referenced_names(spec, {"superuserSecret"})
        references.update((namespace, name) for name in names)
    if kind == "ObjectStore" and document["apiVersion"].startswith(
        "barmancloud.cnpg.io/"
    ):
        credentials = spec.get("configuration", {}).get("s3Credentials", {})
        references.update(
            (namespace, name)
            for name in find_referenced_names(
                credentials,
                {"accessKeyId", "secretAccessKey", "region", "sessionToken"},
            )
        )
    if kind in {"ClusterIssuer", "Issuer"}:
        issuer = CERT_MANAGER_NAMESPACE if kind == "ClusterIssuer" else namespace
        references.update(
            (issuer, name)
            for name in find_referenced_names(
                spec.get("acme", {}).get("solvers", []),
                {"apiTokenSecretRef", "apiKeySecretRef", "secretAccessKeySecretRef"},
            )
        )
    return references | {
        (namespace, name) for name in local_secret_references(document)
    }


def local_secret_references(document: Document) -> set[str]:
    """Find Secret names that resolve in the document's own namespace."""
    names: set[str] = set()
    if document.get("kind") == "HelmRelease":
        names.update(
            reference["name"]
            for reference in document["spec"].get("valuesFrom", [])
            if reference.get("kind", "Secret") == "Secret"
        )
    template = pod_template(document)
    if template:
        spec = template["spec"]
        names.update(
            reference["name"] for reference in spec.get("imagePullSecrets", [])
        )
        for container in spec.get("containers", []) + spec.get("initContainers", []):
            names.update(
                reference["secretRef"]["name"]
                for reference in container.get("envFrom", [])
                if "secretRef" in reference
            )
            names.update(
                env["valueFrom"]["secretKeyRef"]["name"]
                for env in container.get("env", [])
                if "secretKeyRef" in env.get("valueFrom", {})
            )
        for volume in spec.get("volumes", []):
            if "secret" in volume:
                names.add(volume["secret"]["secretName"])
            names.update(
                source["secret"]["name"]
                for source in volume.get("projected", {}).get("sources", [])
                if "secret" in source
            )
    return names


def check_prerequisites(
    targets: Targets, ancestors: Ancestors, ownership: Ownership
) -> None:
    """Check ordering for visible namespaces and known encrypted Secrets."""
    namespaces, secrets = ownership.namespaces, ownership.secrets
    encrypted_secrets = ownership.encrypted_secrets
    generated = generated_secrets(targets)
    issuers = {
        document["metadata"]["name"]: owner
        for owner, target in targets.items()
        for document in target["documents"]
        if document.get("kind") == "ClusterIssuer"
    }
    for owner, target in targets.items():
        for document in target["documents"]:
            if "sops" in document:
                continue
            metadata = document["metadata"]
            namespace = metadata.get("namespace")
            required = {namespace} if namespace else set()
            if document["kind"] == "HelmRelease":
                required.add(document["spec"].get("targetNamespace", namespace))
            for name in required - BUILTIN_NAMESPACES - {None}:
                producer = namespaces.get(name)
                if producer is None:
                    raise ValueError(f"{owner}: namespace {name} is not declared")
                if producer != owner and producer not in ancestors[owner]:
                    raise ValueError(
                        f"{owner}: namespace {name} requires dependency {producer}"
                    )
            issuer = document.get("spec", {}).get("issuerRef", {})
            if (
                document["kind"] == "Certificate"
                and issuer.get("kind") == "ClusterIssuer"
            ):
                producer = issuers.get(issuer["name"])
                if producer is None:
                    raise ValueError(
                        f"{owner}: ClusterIssuer {issuer['name']} is not declared"
                    )
                if producer != owner and producer not in ancestors[owner]:
                    raise ValueError(
                        f"{owner}: ClusterIssuer {issuer['name']} requires dependency {producer}"
                    )
            for key in secret_references(document):
                producer = secrets.get(key)
                if producer is None:
                    if key in generated:
                        continue
                    # Fall back to SOPS Secrets whose name and namespace are encrypted.
                    encrypted_owners = encrypted_secrets.get((len(key[0]), len(key[1])))
                    if encrypted_owners is None:
                        raise ValueError(
                            f"{owner}: Secret {'/'.join(key)} is not declared or generated"
                        )
                    if owner in encrypted_owners or encrypted_owners & ancestors[owner]:
                        continue
                    producer = ", ".join(sorted(encrypted_owners))
                if producer != owner and producer not in ancestors[owner]:
                    raise ValueError(
                        f"{owner}: Secret {'/'.join(key)} requires dependency {producer}"
                    )
            for ns, secret_name, data_key in secret_key_references(document):
                available_keys = ownership.secret_keys.get((ns, secret_name))
                if available_keys is not None and data_key not in available_keys:
                    raise ValueError(
                        f"{owner}: Secret {ns}/{secret_name} does not define key {data_key!r}"
                    )


def check_security(targets: Targets) -> None:
    """Require explicit pod defaults or a setting-specific exception reason."""
    prefix = "security.aly.codes/exception-"
    rules = {
        "api-token",
        "service-links",
        "seccomp",
        "privilege-escalation",
        "net-raw",
        "host-network",
        "host-pid",
        "host-ipc",
        "host-port",
        "privileged",
        "host-path",
        "added-capabilities",
    }
    for owner, target in targets.items():
        if owner == "flux-system":
            continue
        for document in target["documents"]:
            if "sops" in document or not (template := pod_template(document)):
                continue
            spec = template["spec"]
            deviations = set()
            if spec.get("automountServiceAccountToken") is not False:
                deviations.add("api-token")
            if spec.get("enableServiceLinks") is not False:
                deviations.add("service-links")
            for field, rule in [
                ("hostNetwork", "host-network"),
                ("hostPID", "host-pid"),
                ("hostIPC", "host-ipc"),
            ]:
                if spec.get(field):
                    deviations.add(rule)
            if any("hostPath" in volume for volume in spec.get("volumes", [])):
                deviations.add("host-path")
            for container in spec.get("containers", []) + spec.get(
                "initContainers", []
            ):
                context = container.get("securityContext", {})
                seccomp = context.get(
                    "seccompProfile",
                    spec.get("securityContext", {}).get("seccompProfile", {}),
                )
                if seccomp.get("type") != "RuntimeDefault":
                    deviations.add("seccomp")
                if context.get("allowPrivilegeEscalation") is not False:
                    deviations.add("privilege-escalation")
                capabilities = context.get("capabilities", {})
                if "NET_RAW" in capabilities.get("add", []) or not {
                    "NET_RAW",
                    "ALL",
                }.intersection(capabilities.get("drop", [])):
                    deviations.add("net-raw")
                if capabilities.get("add"):
                    deviations.add("added-capabilities")
                if context.get("privileged"):
                    deviations.add("privileged")
                if any(port.get("hostPort") for port in container.get("ports", [])):
                    deviations.add("host-port")
            exceptions = {
                key.removeprefix(prefix): reason
                for key, reason in template.get("metadata", {})
                .get("annotations", {})
                .items()
                if key.startswith(prefix)
            }
            name = f"{owner}: {resource_name(document)}"
            for rule, reason in exceptions.items():
                if (
                    rule not in rules
                    or not isinstance(reason, str)
                    or not reason.strip()
                ):
                    raise ValueError(f"{name}: invalid exception {rule}")
            if unused := exceptions.keys() - deviations:
                raise ValueError(
                    f"{name}: unused exceptions {', '.join(sorted(unused))}"
                )
            if missing := deviations - exceptions.keys():
                raise ValueError(
                    f"{name}: unexplained security exceptions {', '.join(sorted(missing))}"
                )


def validate_schemas(targets: Targets, temporary: Path, version: str) -> None:
    """Validate visible documents with pinned CRD schemas and strict failures."""
    documents = [
        document for target in targets.values() for document in target["documents"]
    ]
    encrypted = sum("sops" in document for document in documents)
    print(
        f"Excluded {encrypted} encrypted documents; Secret contents are not checked",
        flush=True,
    )
    manifests = temporary / "resources.yaml"
    manifests.write_text(
        yaml.safe_dump_all(document for document in documents if "sops" not in document)
    )
    subprocess.run(
        [
            "kubeconform",
            "-strict",
            "-summary",
            "-skip",
            "CustomResourceDefinition",
            "-kubernetes-version",
            version,
            "-schema-location",
            "default",
            "-schema-location",
            "https://raw.githubusercontent.com/datreeio/CRDs-catalog/"
            + CATALOG_REVISION
            + "/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json",
            str(manifests),
        ],
        check=True,
    )


def write_rendered_targets(targets: Targets, output_dir: Path) -> None:
    """Write one combined YAML file per Flux target for downstream policy checks."""
    output_dir.mkdir(parents=True, exist_ok=True)
    for name in sorted(targets):
        destination = output_dir / f"{name}.yaml"
        destination.write_text(
            yaml.safe_dump_all(targets[name]["documents"], sort_keys=False),
            encoding="utf-8",
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kubernetes-version", required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--flux-bundle-only",
        action="store_true",
        help="Only compare the Flux installation with its declared release",
    )
    mode.add_argument(
        "--render-dir",
        type=Path,
        help="Render Flux targets and local Helm charts offline into a directory",
    )
    args = parser.parse_args()
    root = Path.cwd().resolve()
    if args.render_dir is not None:
        targets, declarations = discover(root)
        ancestors = dependency_order(declarations)
        with tempfile.TemporaryDirectory(prefix="check-k8s-") as temporary_directory:
            render_charts(
                ChartRenderContext(
                    root=root,
                    temporary=Path(temporary_directory),
                    kubernetes_version=args.kubernetes_version,
                    ancestors=ancestors,
                    offline=True,
                ),
                targets,
            )
        write_rendered_targets(targets, args.render_dir)
        return
    check_flux_bundle(root)
    if args.flux_bundle_only:
        return
    targets, declarations = discover(root)
    ancestors = dependency_order(declarations)
    check_roots(root, targets)
    with tempfile.TemporaryDirectory(prefix="check-k8s-") as temporary_directory:
        temporary = Path(temporary_directory)
        render_charts(
            ChartRenderContext(
                root=root,
                temporary=temporary,
                kubernetes_version=args.kubernetes_version,
                ancestors=ancestors,
            ),
            targets,
        )
        check_prerequisites(targets, ancestors, check_ownership(targets))
        check_security(targets)
        validate_schemas(targets, temporary, args.kubernetes_version)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, subprocess.CalledProcessError, URLError) as error:
        print(f"check-k8s: {error}", file=sys.stderr)
        sys.exit(1)
