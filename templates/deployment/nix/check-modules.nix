{
  inputs,
  self,
  sharedPackageSets,
  ...
}: {
  perSystem = {
    lib,
    pkgs,
    system,
    ...
  }: {
    checks = inputs.dvnpkgs.lib.hygiene.mkModuleChecks {
      repoPrefix = "example";
      inherit self inputs lib pkgs system sharedPackageSets;
      flakeNixPath = ../flake.nix;
      secretsDir = ../secrets;
      keysDir = ../keys;
      stubHostName = "example";
    };
  };
}
