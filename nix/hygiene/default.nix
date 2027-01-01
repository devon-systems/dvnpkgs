_: {
  flake.lib.hygiene = {
    astGrep = ./ast-grep;
    policy = ./policy;
    python = ./python;
    ruffConfig = ./python/ruff.toml;
    tyConfig = ./python/ty.toml;
    workloadRulesTest = ./workload-rules-test.yaml;
    mkAstGrepCheck = import ./_ast-grep-check.nix;
    mkCiPolicyCheck = import ./_ci-policy-check.nix;
    mkFlakeLockCheck = import ./_flake-lock-check.nix;
    mkFluxRefreshCheck = import ./_flux-refresh-check.nix;
    mkHostReadmesCheck = import ./_host-readmes-check.nix;
    mkK8sPolicyCheck = import ./_k8s-policy-check.nix;
    mkModuleChecks = import ./_module-checks.nix;
    mkMonitoringChecks = import ./_monitoring-checks.nix;
    mkMonitoringQueryCheck = import ./_monitoring-query-check.nix;
    mkPythonCheck = import ./_python-check.nix;
    mkRenovateCheck = import ./_renovate-check.nix;
    mkScriptsTypecheck = import ./_scripts-typecheck.nix;
    mkSopsPolicyCheck = import ./_sops-policy-check.nix;
    mkSubstituterCheck = import ./_substituter-check.nix;
  };
}
