{
  inputs,
  self,
  ...
}: {
  perSystem = {
    lib,
    pkgs,
    system,
    ...
  }: let
    isLinux = lib.hasSuffix "-linux" system;
  in {
    checks = lib.optionalAttrs isLinux {
      flake-lock-hygiene = self.lib.hygiene.mkFlakeLockCheck {
        inherit inputs lib pkgs;
        flakeLockPath = ../flake.lock;
      };
      substituter-hygiene = self.lib.hygiene.mkSubstituterCheck {
        inherit lib pkgs;
        flakeNixPath = ../flake.nix;
      };
    };
  };
}
