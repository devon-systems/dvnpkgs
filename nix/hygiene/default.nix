_: {
  flake.lib.hygiene = {
    astGrep = ./ast-grep;
    workloadRulesTest = ./workload-rules-test.yaml;
    mkAstGrepCheck = import ./_ast-grep-check.nix;
    mkFlakeLockCheck = import ./_flake-lock-check.nix;
    mkSubstituterCheck = import ./_substituter-check.nix;
    mkScriptsTypecheck = import ./_scripts-typecheck.nix;
    mkMonitoringQueryCheck = import ./_monitoring-query-check.nix;
    mkModuleChecks = import ./_module-checks.nix;
  };
}
