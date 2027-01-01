{
  pkgs,
  checkK8s,
  k8sDir,
  kubernetesVersion,
  extraPolicyDir ? null,
}: let
  k8sSource = pkgs.lib.fileset.toSource {
    root = builtins.dirOf k8sDir;
    fileset = k8sDir;
  };
in
  pkgs.runCommand "k8s-policy" {
    nativeBuildInputs = [checkK8s pkgs.conftest];
  } ''
    conftest verify --policy ${./policy/k8s}
    ${pkgs.lib.optionalString (extraPolicyDir != null) "conftest verify --policy ${extraPolicyDir}"}

    cd ${k8sSource}
    check-k8s \
      --kubernetes-version ${pkgs.lib.escapeShellArg kubernetesVersion} \
      --render-dir "$TMPDIR/rendered"

    cd "$TMPDIR/rendered"
    conftest test --combine --policy ${./policy/k8s} ${pkgs.lib.optionalString (extraPolicyDir != null) "--policy ${extraPolicyDir}"} *.yaml
    touch "$out"
  ''
