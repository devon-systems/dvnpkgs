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
        dvn-k8s =
          pkgs.runCommand "dvn-k8s-tests" {
            nativeBuildInputs = [pkgs.python3];
          } ''
            cp ${./.}/*.py .
            python3 test-dvn-k8s.py
            touch "$out"
          '';
      }
      // lib.optionalAttrs isLinux {
        dvn-k8s-quality =
          pkgs.runCommand "dvn-k8s-quality" {
            nativeBuildInputs = [pkgs.ruff pkgs.ty];
          } ''
            cp ${./dvn-k8s.py} dvn-k8s.py
            ruff format --isolated --check --target-version py313 dvn-k8s.py
            ruff check --isolated --target-version py313 --select E4,E7,E9,F,I,UP,B dvn-k8s.py
            ty check --python-version 3.13 dvn-k8s.py
            touch "$out"
          '';
      };
    packages.dvn-k8s = pkgs.writeShellApplication {
      name = "dvn-k8s";
      runtimeInputs = [
        pkgs.age
        pkgs.fluxcd
        pkgs.git
        pkgs.kubectl
        pkgs.openssh
        pkgs.python3
        pkgs.sops
      ];
      text = ''exec python3 ${./dvn-k8s.py} "$@"'';
    };
  };
}
