{inputs, ...}: {
  perSystem = {
    lib,
    pkgs,
    system,
    ...
  }: let
    isLinux = lib.hasSuffix "-linux" system;
    astGrepSource = lib.fileset.toSource {
      root = ../.;
      fileset = lib.fileset.unions [
        ../flake.nix
        (lib.fileset.fileFilter (file: file.hasExt "nix") ./.)
      ];
    };
  in {
    checks = lib.optionalAttrs isLinux {
      ci-policy = inputs.dvnpkgs.lib.hygiene.mkCiPolicyCheck {
        inherit lib pkgs system;
        workflowsDir = ../.github/workflows;
      };

      ast-grep = inputs.dvnpkgs.lib.hygiene.mkAstGrepCheck {
        inherit lib pkgs;
        src = astGrepSource;
        profiles = ["core" "secrets" "deployment"];
        extraRulesDir = ../policy/ast-grep/rules;
        extraTestsDir = ../policy/ast-grep/tests;
      };

      renovate-config = inputs.dvnpkgs.lib.hygiene.mkRenovateCheck {
        inherit pkgs;
        renovateConfig = ../renovate.json;
      };
    };
  };
}
