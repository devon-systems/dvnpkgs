{
  lib,
  pkgs,
  prometheusConfig,
  testFiles ? [],
  includeWorkloadRulesTest ? true,
}: let
  ruleFiles =
    prometheusConfig.ruleFiles
    ++ map (pkgs.writeText "prometheus-rules.yaml") prometheusConfig.rules;
  allTests =
    lib.optional includeWorkloadRulesTest {
      name = "workload-rules.yaml";
      path = ./workload-rules-test.yaml;
    }
    ++ testFiles;
in
  pkgs.runCommand "monitoring-query-tests" {
    nativeBuildInputs = [pkgs.prometheus.cli pkgs.yq-go];
  } ''
    yq eval-all '. as $item ireduce ({}; .groups += $item.groups)' \
      ${lib.escapeShellArgs (map toString ruleFiles)} > workload-rules.json
    ${lib.concatMapStringsSep "\n" (test: "cp ${test.path} ${lib.escapeShellArg test.name}") allTests}
    promtool check rules workload-rules.json
    promtool test rules ${lib.escapeShellArgs (map (test: test.name) allTests)}
    touch "$out"
  ''
