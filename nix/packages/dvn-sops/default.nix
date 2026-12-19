_: {
  perSystem = {
    lib,
    pkgs,
    system,
    ...
  }: let
    isLinux = lib.hasSuffix "-linux" system;
    python = pkgs.python3.withPackages (py: [py.pyyaml]);
  in {
    checks =
      {
        dvn-sops =
          pkgs.runCommand "dvn-sops-tests" {
            nativeBuildInputs = [python];
          } ''
            cp ${./.}/*.py .
            python3 test-dvn-sops.py
            touch "$out"
          '';
      }
      // lib.optionalAttrs isLinux {
        dvn-sops-quality =
          pkgs.runCommand "dvn-sops-quality" {
            nativeBuildInputs = [pkgs.ruff pkgs.ty python];
          } ''
            cp ${./dvn-sops.py} dvn-sops.py
            ruff format --isolated --check --target-version py313 dvn-sops.py
            ruff check --isolated --target-version py313 --select E4,E7,E9,F,I,UP,B dvn-sops.py
            ty check --python-version 3.13 --python ${python}/bin/python dvn-sops.py
            touch "$out"
          '';
      };
    packages.dvn-sops = pkgs.writeShellApplication {
      name = "dvn-sops";
      runtimeInputs = [python pkgs.age pkgs.sops pkgs.ssh-to-age];
      text = ''exec python3 ${./dvn-sops.py} "$@"'';
    };
  };
}
