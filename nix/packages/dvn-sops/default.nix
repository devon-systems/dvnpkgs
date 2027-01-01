_: {
  perSystem = {pkgs, ...}: let
    python = pkgs.python3.withPackages (py: [py.pyyaml]);
  in {
    checks.dvn-sops =
      pkgs.runCommand "dvn-sops-tests" {
        nativeBuildInputs = [python];
      } ''
        cp ${./.}/*.py .
        python3 test-dvn-sops.py
        touch "$out"
      '';
    packages.dvn-sops = pkgs.writeShellApplication {
      name = "dvn-sops";
      runtimeInputs = [python pkgs.age pkgs.sops pkgs.ssh-to-age];
      text = ''exec python3 ${./dvn-sops.py} "$@"'';
    };
  };
}
