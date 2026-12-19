{lib, ...}: {
  perSystem = {
    pkgs,
    system,
    ...
  }: let
    isLinux = lib.hasSuffix "-linux" system;
  in {
    packages = lib.optionalAttrs isLinux {
      vicinae-extensions-pdsls = pkgs.callPackage ../_build-vicinae-extension.nix {
        name = "pdsls";
        sources = builtins.fromJSON (builtins.readFile ./sources.json);
      };
    };
  };
}
