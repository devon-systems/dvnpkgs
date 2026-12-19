{
  lib,
  pkgs,
  root,
  releases ? [
    "k8s/alloy/release.yaml"
    "k8s/tailscale/operator.yaml"
  ],
}: let
  releaseDirs = lib.unique (map (release: root + "/${builtins.dirOf release}") releases);
  fluxSource = lib.fileset.toSource {
    inherit root;
    fileset = lib.fileset.unions releaseDirs;
  };
in
  pkgs.runCommand "flux-chart-refresh" {
    nativeBuildInputs = [pkgs.conftest pkgs.kustomize pkgs.yq-go];
  } ''
    cp -r ${fluxSource}/k8s k8s
    chmod -R u+w k8s
    for release in ${lib.escapeShellArgs releases}; do
      target=$(dirname "$release")
      kustomize build "$target" > rendered.yaml
      conftest test --combine --policy ${./policy/flux/flux.rego} rendered.yaml

      # A literal annotation may match the current pin. Exercise the next bump.
      yq -i '(select(.kind == "HelmRelease").spec.chart.spec.version) += "-policy-probe"' "$release"
      kustomize build "$target" > rendered.yaml
      conftest test --combine --policy ${./policy/flux/flux.rego} rendered.yaml
    done
    touch "$out"
  ''
