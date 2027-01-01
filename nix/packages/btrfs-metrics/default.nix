{lib, ...}: {
  perSystem = {
    pkgs,
    system,
    ...
  }: let
    isLinux = lib.hasSuffix "-linux" system;
  in {
    packages = lib.optionalAttrs isLinux {
      btrfs-metrics = pkgs.writeShellApplication {
        name = "btrfs-metrics";
        runtimeInputs = [pkgs.python3];
        text = ''exec python3 ${./btrfs-metrics.py} "$@"'';
      };
    };
  };
}
