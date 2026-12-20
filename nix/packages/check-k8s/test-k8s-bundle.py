"""Tests for Flux bundles, Helm charts, and Secret dependencies."""

import hashlib
import importlib.util
import io
import tarfile
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from typing import Any, override
from unittest.mock import patch

import yaml

spec = importlib.util.spec_from_file_location(
    "check_k8s", Path(__file__).with_name("check-k8s.py")
)
if spec is None or spec.loader is None:
    raise ImportError("Could not load check-k8s.py")
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


class FluxBundleTests(unittest.TestCase):
    @override
    def setUp(self) -> None:
        self.original = list(
            yaml.safe_load_all(
                Path(__file__).with_name("gotk-components.yaml").read_text()
            )
        )
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.path = self.root / "k8s/flux-system/gotk-components.yaml"
        self.path.parent.mkdir(parents=True)

    def check(self, documents: list[dict[str, Any]]) -> None:
        self.path.write_text(yaml.safe_dump_all(documents))
        with patch.object(
            checker, "render_flux_release", return_value=deepcopy(self.original)
        ):
            checker.check_flux_bundle(self.root)

    def test_complete_release_accepts_digest_pins(self) -> None:
        published = deepcopy(self.original)
        for document in published:
            if document["kind"] == "Deployment":
                for container in document["spec"]["template"]["spec"]["containers"]:
                    container["image"] = container["image"].split("@", 1)[0]
        actual = self.original
        self.original = published
        self.check(actual)

    def test_image_only_upgrade_is_rejected(self) -> None:
        actual = deepcopy(self.original)
        controller = next(
            document
            for document in actual
            if document["kind"] == "Deployment"
            and document["metadata"]["name"] == "notification-controller"
        )
        controller["spec"]["template"]["spec"]["containers"][0]["image"] = (
            "ghcr.io/fluxcd/notification-controller:v999.0.0"
        )
        with self.assertRaisesRegex(
            ValueError, "Deployment/flux-system/notification-controller"
        ):
            self.check(actual)

    def test_missing_api_definition_is_rejected(self) -> None:
        actual = [
            document
            for document in self.original
            if document["metadata"]["name"] != "alerts.notification.toolkit.fluxcd.io"
        ]
        with self.assertRaisesRegex(
            ValueError, "alerts.notification.toolkit.fluxcd.io"
        ):
            self.check(actual)

    def test_changed_permissions_are_rejected(self) -> None:
        actual = deepcopy(self.original)
        role = next(
            document for document in actual if document["kind"] == "ClusterRole"
        )
        role["rules"] = []
        with self.assertRaisesRegex(ValueError, "ClusterRole/"):
            self.check(actual)


class FluxReleaseTests(unittest.TestCase):
    @override
    def setUp(self) -> None:
        buffer = io.BytesIO()
        with (
            tempfile.TemporaryDirectory() as temporary,
            tarfile.open(fileobj=buffer, mode="w:gz") as archive,
        ):
            flux_binary = Path(temporary) / "flux"
            flux_binary.write_bytes(b"release CLI")
            archive.add(flux_binary, arcname="flux")
        self.archive = buffer.getvalue()
        self.name = "flux_2.10.0_linux_amd64.tar.gz"
        self.checksum = hashlib.sha256(self.archive).hexdigest()

    def render(self, checksum: str) -> None:
        with (
            patch.object(checker.platform, "system", return_value="Linux"),
            patch.object(checker.platform, "machine", return_value="x86_64"),
            patch.object(
                checker,
                "_fetch_https",
                side_effect=[
                    f"{checksum}  {self.name}\n".encode(),
                    self.archive,
                ],
            ) as download,
            patch.object(checker, "render") as render,
        ):

            def check_executable(executable: str, *args: str) -> list[dict[str, Any]]:
                self.assertEqual(Path(executable).read_bytes(), b"release CLI")
                self.assertEqual(args, ("install", "--export"))
                return []

            render.side_effect = check_executable
            checker.render_flux_release("v2.10.0")
            self.assertEqual(
                download.call_args_list[-1].args[0],
                "https://github.com/fluxcd/flux2/releases/download/v2.10.0/"
                + self.name,
            )

    def test_declared_release_is_used_without_system_cli(self) -> None:
        self.render(self.checksum)

    def test_checksum_mismatch_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            self.render("0" * 64)


class TailscaleChartTests(unittest.TestCase):
    @override
    def setUp(self) -> None:
        self.resources: dict[str, Any] = {
            "requests": {"cpu": "25m", "memory": "64Mi"},
            "limits": {"memory": "128Mi"},
        }
        self.release: dict[str, Any] = {
            "kind": "HelmRelease",
            "metadata": {"name": "tailscale-operator", "namespace": "flux-system"},
            "spec": {
                "chart": {
                    "spec": {"chart": "tailscale-operator", "version": "1.104.2"}
                },
                "targetNamespace": "tailscale",
                "values": {"operatorConfig": {"resources": self.resources}},
            },
        }
        self.repository: dict[str, Any] = {
            "spec": {"url": "https://pkgs.tailscale.com/helmcharts"}
        }

    def check(self, resources: dict[str, Any]) -> None:
        rendered = [
            {
                "kind": "Deployment",
                "spec": {
                    "template": {
                        "spec": {
                            "containers": [{"name": "operator", "resources": resources}]
                        }
                    }
                },
            }
        ]
        with (
            tempfile.TemporaryDirectory() as temporary,
            patch.object(checker, "render", return_value=rendered),
        ):
            checker.check_tailscale_chart(
                self.release, self.repository, Path(temporary)
            )

    def test_operator_resources_are_applied(self) -> None:
        self.check(self.resources)

    def test_misplaced_resources_are_rejected(self) -> None:
        self.release["spec"]["values"] = {"resources": self.resources}
        with self.assertRaisesRegex(ValueError, "values.operatorConfig.resources"):
            self.check({})

    def test_chart_ignoring_resources_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "did not apply operator resources"):
            self.check({})


class OfflineRenderTests(unittest.TestCase):
    def test_offline_render_skips_network_and_defaults_namespaces(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            chart_dir = root / "k8s/charts/demo"
            chart_dir.mkdir(parents=True)
            targets = {
                "flux-system": {
                    "path": root / "k8s/flux-system",
                    "documents": [
                        {
                            "kind": "HelmRepository",
                            "metadata": {
                                "name": "upstream",
                                "namespace": "flux-system",
                            },
                            "spec": {"url": "https://example.invalid/charts"},
                        }
                    ],
                },
                "demo": {
                    "path": root / "k8s/demo",
                    "documents": [
                        {
                            "kind": "HelmRelease",
                            "metadata": {"name": "upstream-app", "namespace": "demo"},
                            "spec": {
                                "targetNamespace": "demo",
                                "chart": {
                                    "spec": {
                                        "chart": "tailscale-operator",
                                        "version": "1.0.0",
                                        "sourceRef": {
                                            "kind": "HelmRepository",
                                            "name": "upstream",
                                            "namespace": "flux-system",
                                        },
                                    }
                                },
                            },
                        },
                        {
                            "kind": "HelmRelease",
                            "metadata": {
                                "name": "local-app",
                                "namespace": "flux-system",
                            },
                            "spec": {
                                "targetNamespace": "demo",
                                "chart": {
                                    "spec": {
                                        "chart": "k8s/charts/demo",
                                        "sourceRef": {
                                            "kind": "GitRepository",
                                            "name": "flux-system",
                                            "namespace": "flux-system",
                                        },
                                    }
                                },
                            },
                        },
                    ],
                },
            }
            rendered_docs = [
                {"kind": "Deployment", "metadata": {"name": "web"}},
                {"kind": "ClusterRole", "metadata": {"name": "demo-role"}},
            ]
            output_dir = root / "rendered"
            with (
                patch.object(
                    checker,
                    "chart_version_exists",
                    side_effect=AssertionError("unexpected network check"),
                ),
                patch.object(
                    checker,
                    "check_tailscale_chart",
                    side_effect=AssertionError("unexpected tailscale fetch"),
                ),
                patch.object(checker.subprocess, "run") as run_mock,
                patch.object(checker, "render", return_value=rendered_docs),
            ):
                checker.render_charts(
                    checker.ChartRenderContext(
                        root=root,
                        temporary=root,
                        kubernetes_version="1.33.0",
                        ancestors={"flux-system": set(), "demo": {"flux-system"}},
                        offline=True,
                    ),
                    targets,
                )
            run_mock.assert_called_once()
            self.assertEqual(run_mock.call_args.args[0][:2], ["helm", "lint"])
            checker.write_rendered_targets(targets, output_dir)
            written = list(yaml.safe_load_all((output_dir / "demo.yaml").read_text()))
            deployment = next(d for d in written if d["kind"] == "Deployment")
            cluster_role = next(d for d in written if d["kind"] == "ClusterRole")
            self.assertEqual(deployment["metadata"]["namespace"], "demo")
            self.assertNotIn("namespace", cluster_role["metadata"])


class SecretDataKeyTests(unittest.TestCase):
    def _targets(
        self, secret_doc: dict[str, Any], workload_doc: dict[str, Any]
    ) -> dict[str, dict[str, Any]]:
        return {
            "namespaces": {
                "path": Path("k8s/namespaces"),
                "documents": [
                    {
                        "apiVersion": "v1",
                        "kind": "Namespace",
                        "metadata": {"name": "app"},
                    }
                ],
            },
            "secrets": {
                "path": Path("k8s/secrets"),
                "documents": [secret_doc],
            },
            "app": {
                "path": Path("k8s/app"),
                "documents": [workload_doc],
            },
        }

    def test_matching_secret_key_ref_and_values_from_pass(self) -> None:
        secret = {
            "apiVersion": "v1",
            "kind": "Secret",
            "metadata": {"name": "creds", "namespace": "app"},
            "stringData": {"api-token": "ENC[AES256_GCM,data:aaaa]"},
            "sops": {"version": "3.9.0"},
        }
        deployment = {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": {"name": "web", "namespace": "app"},
            "spec": {
                "template": {
                    "spec": {
                        "containers": [
                            {
                                "name": "web",
                                "env": [
                                    {
                                        "name": "API_TOKEN",
                                        "valueFrom": {
                                            "secretKeyRef": {
                                                "name": "creds",
                                                "key": "api-token",
                                            }
                                        },
                                    }
                                ],
                            }
                        ]
                    }
                }
            },
        }
        targets = self._targets(secret, deployment)
        ownership = checker.check_ownership(targets)
        checker.check_prerequisites(
            targets,
            {
                "namespaces": set(),
                "secrets": {"namespaces"},
                "app": {"namespaces", "secrets"},
            },
            ownership,
        )

    def test_missing_secret_key_ref_fails(self) -> None:
        secret = {
            "apiVersion": "v1",
            "kind": "Secret",
            "metadata": {"name": "creds", "namespace": "app"},
            "stringData": {"api-token": "ENC[AES256_GCM,data:aaaa]"},
            "sops": {"version": "3.9.0"},
        }
        deployment = {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": {"name": "web", "namespace": "app"},
            "spec": {
                "template": {
                    "spec": {
                        "containers": [
                            {
                                "name": "web",
                                "env": [
                                    {
                                        "name": "API_TOKEN",
                                        "valueFrom": {
                                            "secretKeyRef": {
                                                "name": "creds",
                                                "key": "typo-key",
                                            }
                                        },
                                    }
                                ],
                            }
                        ]
                    }
                }
            },
        }
        targets = self._targets(secret, deployment)
        ownership = checker.check_ownership(targets)
        with self.assertRaisesRegex(
            ValueError, "Secret app/creds does not define key 'typo-key'"
        ):
            checker.check_prerequisites(
                targets,
                {
                    "namespaces": set(),
                    "secrets": {"namespaces"},
                    "app": {"namespaces", "secrets"},
                },
                ownership,
            )


if __name__ == "__main__":
    unittest.main()
