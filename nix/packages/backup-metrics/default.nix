{lib, ...}: {
  perSystem = {
    pkgs,
    system,
    ...
  }: let
    isLinux = lib.hasSuffix "-linux" system;
  in {
    checks = lib.optionalAttrs isLinux {
      backup-metrics =
        pkgs.runCommand "backup-metrics-tests" {
          nativeBuildInputs = [(pkgs.python3.withPackages (python: [python.pyyaml]))];
        } ''
          cp ${./.}/*.py .
          python3 test-backup-metrics.py
          touch "$out"
        '';
    };
    packages = lib.optionalAttrs isLinux {
      backup-metrics = pkgs.writeShellApplication {
        name = "backup-metrics";
        runtimeInputs = [pkgs.python3 pkgs.systemd pkgs.coreutils];
        text = ''exec python3 ${./backup-metrics.py} "$@"'';
      };
    };
  };
}
