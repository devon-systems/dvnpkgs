_: {
  perSystem = {pkgs, ...}: {
    checks.dvn-k8s =
      pkgs.runCommand "dvn-k8s-tests" {
        nativeBuildInputs = [pkgs.python3];
      } ''
        cp ${./.}/*.py .
        python3 test-dvn-k8s.py
        touch "$out"
      '';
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
