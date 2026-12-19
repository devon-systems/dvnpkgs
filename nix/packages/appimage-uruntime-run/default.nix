{lib, ...}: {
  perSystem = {
    pkgs,
    system,
    ...
  }: let
    package = pkgs.buildGoModule {
      pname = "appimage-uruntime-run";
      version = "0.1.0";
      src = ./.;
      vendorHash = null;
      ldflags = [
        "-s"
        "-w"
        "-X"
        "main.defaultUpstreamAppimageRun=${lib.getExe pkgs.appimage-run}"
      ];
      meta.mainProgram = "appimage-uruntime-run";
    };
  in {
    packages = lib.optionalAttrs (lib.hasSuffix "-linux" system) {
      appimage-uruntime-run = package;
    };
    checks = lib.optionalAttrs (lib.hasSuffix "-linux" system) {
      appimage-uruntime-run = package;
    };
  };
}
