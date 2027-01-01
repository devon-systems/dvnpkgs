_: {
  perSystem = {pkgs, ...}: {
    checks.dvn-ci-plan =
      pkgs.runCommand "dvn-ci-plan-tests" {
        nativeBuildInputs = [pkgs.python3];
      } ''
        cp ${./.}/*.py .
        python3 test-dvn-ci-plan.py
        touch "$out"
      '';
    packages.dvn-ci-plan = pkgs.writeShellApplication {
      name = "dvn-ci-plan";
      runtimeInputs = [pkgs.python3];
      text = ''exec python3 ${./dvn-ci-plan.py} "$@"'';
    };
  };
}
