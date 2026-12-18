_: {
  perSystem = {pkgs, ...}: {
    packages.vicinae-extensions-pdsls = pkgs.callPackage ../_build-vicinae-extension.nix {
      name = "pdsls";
      sources = builtins.fromJSON (builtins.readFile ./sources.json);
    };
  };
}
