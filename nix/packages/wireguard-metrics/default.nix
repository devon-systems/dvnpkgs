{lib, ...}: {
  perSystem = {
    pkgs,
    system,
    ...
  }: let
    package = pkgs.buildGoModule {
      pname = "wireguard-metrics";
      version = "0.1.0";
      src = ./.;
      vendorHash = null;
      ldflags = [
        "-s"
        "-w"
        "-X"
        "main.defaultWGBin=${lib.getExe' pkgs.wireguard-tools "wg"}"
      ];
      meta.mainProgram = "wireguard-metrics";
    };
  in {
    packages = lib.optionalAttrs (lib.hasSuffix "-linux" system) {
      wireguard-metrics = package;
    };
    checks = lib.optionalAttrs (lib.hasSuffix "-linux" system) {
      wireguard-metrics = package;
    };
  };
}
