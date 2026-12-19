{lib, ...}: {
  perSystem = {
    pkgs,
    system,
    ...
  }: let
    isLinux = lib.hasSuffix "-linux" system;
  in {
    packages = lib.optionalAttrs isLinux {
      vicinae-extensions-herdr = pkgs.callPackage ../_build-vicinae-extension.nix {
        name = "herdr";
        sources = builtins.fromJSON (builtins.readFile ./sources.json);
      };
    };
  };
}
