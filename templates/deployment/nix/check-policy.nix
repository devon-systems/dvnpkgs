{inputs, ...}: {
  perSystem = {
    lib,
    pkgs,
    system,
    ...
  }: let
    isLinux = lib.hasSuffix "-linux" system;
    ciPolicySource = lib.fileset.toSource {
      root = ../.;
      fileset = lib.fileset.unions [
        ../.github/workflows
        ../policy/ci
      ];
    };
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
    checks.ci-policy =
      pkgs.runCommand "ci-policy" {
        nativeBuildInputs =
          [pkgs.conftest]
          ++ lib.optional isLinux pkgs.zizmor;
      } ''
        cd ${ciPolicySource}
        conftest verify --policy policy/ci
        conftest test --combine --policy policy/ci .github/workflows/*.yml
        ${lib.optionalString isLinux "zizmor --offline .github/workflows"}
        touch "$out"
      '';

    checks.ast-grep = inputs.dvnpkgs.lib.hygiene.mkAstGrepCheck {
      inherit lib pkgs;
      src = astGrepSource;
      profiles = ["core" "secrets" "deployment"];
      extraRulesDir = ../policy/ast-grep/rules;
      extraTestsDir = ../policy/ast-grep/tests;
    };

    checks.scripts-typecheck = inputs.dvnpkgs.lib.hygiene.mkScriptsTypecheck {
      inherit lib pkgs;
      src = scriptsSource;
    };
  };
}
