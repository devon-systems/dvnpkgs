{self, ...}: {
  flake.templates = {
    default = {
      path = ../templates/default;
      description = "Devon Systems Nix flake repository with shared style, treefmt, ast-grep, ty, and CI hygiene";
      welcomeText = ''
        Initialized a Devon Systems flake repository.

        Next steps:

        1. Update `description` in `flake.nix` and `README.md`.
        2. Run `git init && git add -A && nix flake lock`.
        3. Verify with `nix fmt && nix flake check`.
      '';
    };

    deployment = {
      path = ../templates/deployment;
      description = "Devon Systems NixOS deployment repository with module isolation, dedup, key/secret, and CI hygiene";
      welcomeText = ''
        Initialized a Devon Systems NixOS deployment repository.

        Next steps:

        1. Replace `example` in `nix/check-modules.nix`, `nix/modules/*.nix`, and `nix/hosts/nixos/example/`.
        2. Run `git init && git add -A && nix flake lock`.
        3. Verify with `nix fmt && nix flake check`.
      '';
    };
  };

  perSystem = {
    lib,
    pkgs,
    system,
    ...
  }: let
    isLinux = lib.hasSuffix "-linux" system;
    templateSpecs = {
      default = {
        dir = ../templates/default;
        profiles = ["core"];
      };
      deployment = {
        dir = ../templates/deployment;
        profiles = ["core" "secrets" "deployment"];
      };
    };

    mkTemplateChecks = name: spec: let
      astGrepSource = lib.fileset.toSource {
        root = spec.dir;
        fileset = lib.fileset.unions [
          (spec.dir + "/flake.nix")
          (lib.fileset.fileFilter (file: file.hasExt "nix") (spec.dir + "/nix"))
        ];
      };
      scriptsSource = lib.fileset.toSource {
        root = spec.dir;
        fileset = spec.dir + "/scripts";
      };
      ciPolicySource = lib.fileset.toSource {
        root = spec.dir;
        fileset = lib.fileset.unions [
          (spec.dir + "/.github/workflows")
          (spec.dir + "/policy/ci")
        ];
      };
      astGrep = self.lib.hygiene.mkAstGrepCheck {
        inherit lib pkgs;
        src = astGrepSource;
        inherit (spec) profiles;
      };
      scriptsTypecheck = self.lib.hygiene.mkScriptsTypecheck {
        inherit lib pkgs;
        src = scriptsSource;
      };
      substituterHygiene = self.lib.hygiene.mkSubstituterCheck {
        inherit lib pkgs;
        flakeNixPath = spec.dir + "/flake.nix";
      };
    in
      pkgs.runCommand "template-${name}-hygiene" {
        nativeBuildInputs =
          [pkgs.conftest]
          ++ lib.optional isLinux pkgs.zizmor;
        # Force evaluation and build of the shared hygiene sub-checks.
        subChecks = [astGrep scriptsTypecheck substituterHygiene];
      } ''
        cmp -s ${../STYLE.md} ${spec.dir + "/STYLE.md"} || {
          echo "templates/${name}/STYLE.md drifted from STYLE.md" >&2
          exit 1
        }
        cd ${ciPolicySource}
        conftest verify --policy policy/ci
        conftest test --combine --policy policy/ci .github/workflows/*.yml
        ${lib.optionalString isLinux "zizmor --offline .github/workflows"}
        touch "$out"
      '';

    templateChecks = lib.mapAttrs mkTemplateChecks templateSpecs;
  in {
    checks.templates = pkgs.runCommand "templates-hygiene" {
      subChecks = builtins.attrValues templateChecks;
    } ''touch "$out"'';
  };
}
