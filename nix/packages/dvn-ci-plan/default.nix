_: {
  perSystem = {
    lib,
    pkgs,
    system,
    ...
  }: let
    isLinux = lib.hasSuffix "-linux" system;
  in {
    checks =
      {
        dvn-ci-plan =
          pkgs.runCommand "dvn-ci-plan-tests" {
            nativeBuildInputs = [pkgs.python3];
          } ''
            cp ${./.}/*.py .
            python3 test-dvn-ci-plan.py
            touch "$out"
          '';
      }
      // lib.optionalAttrs isLinux {
        dvn-ci-plan-quality =
          pkgs.runCommand "dvn-ci-plan-quality" {
            nativeBuildInputs = [pkgs.ruff pkgs.ty pkgs.python3];
          } ''
            cp ${./dvn-ci-plan.py} dvn-ci-plan.py
            ruff format --isolated --check --target-version py313 dvn-ci-plan.py
            ruff check --isolated --target-version py313 --select E4,E7,E9,F,I,UP,B dvn-ci-plan.py
            ty check --python-version 3.13 --python ${pkgs.python3}/bin/python dvn-ci-plan.py
            touch "$out"
          '';
      };
    packages.dvn-ci-plan = pkgs.writeShellApplication {
      name = "dvn-ci-plan";
      runtimeInputs = [pkgs.python3];
      text = ''exec python3 ${./dvn-ci-plan.py} "$@"'';
    };
  };
}
