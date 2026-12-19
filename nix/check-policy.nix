{self, ...}: {
  perSystem = {
    lib,
    pkgs,
    system,
    ...
  }: let
    astGrepSource = lib.fileset.toSource {
      root = ../.;
      fileset = lib.fileset.unions [
        ../flake.nix
        (lib.fileset.fileFilter (file: file.hasExt "nix") ./.)
      ];
    };
    scriptsSource = lib.fileset.toSource {
      root = ../.;
      fileset = ../scripts;
    };
  in {
    checks.ci-policy = self.lib.hygiene.mkCiPolicyCheck {
      inherit lib pkgs system;
      workflowsDir = ../.github/workflows;
    };

    checks.ast-grep = self.lib.hygiene.mkAstGrepCheck {
      inherit lib pkgs;
      src = astGrepSource;
      profiles = ["core"];
    };

    checks.scripts-typecheck = self.lib.hygiene.mkScriptsTypecheck {
      inherit lib pkgs;
      src = scriptsSource;
    };
  };
}
