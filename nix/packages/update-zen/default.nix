{
  inputs,
  lib,
  self,
  ...
}: {
  perSystem = {
    config,
    pkgs,
    system,
    ...
  }: let
    isLinux = lib.hasSuffix "-linux" system;
    workspace = inputs.uv2nix.lib.workspace.loadWorkspace {workspaceRoot = ./.;};
    pythonSet =
      (pkgs.callPackage inputs.pyproject-nix.build.packages {python = pkgs.python3;}).overrideScope
      (lib.composeManyExtensions [
        inputs.pyproject-build-systems.overlays.wheel
        (workspace.mkPyprojectOverlay {sourcePreference = "wheel";})
      ]);
  in {
    packages.update-zen = pythonSet.mkVirtualEnv "update-zen" workspace.deps.default;

    apps.update-zen = {
      type = "app";
      program = "${config.packages.update-zen}/bin/update-zen";
    };

    checks = lib.optionalAttrs isLinux {
      update-zen =
        pkgs.runCommand "update-zen-check" {
          nativeBuildInputs = [pkgs.ruff pkgs.ty pkgs.python3Packages.vulture];
        } ''
          cd ${./.}
          ruff format --no-cache --check --config ${self.lib.hygiene.ruffConfig} src
          ruff check --no-cache --config ${self.lib.hygiene.ruffConfig} src
          ty check --config-file ${self.lib.hygiene.tyConfig} --project . --python ${config.packages.update-zen}/bin/python
          # `main` is the pyproject script entrypoint; `model_config` and `url` are Pydantic schema attributes.
          vulture --min-confidence 60 --ignore-decorators "@override" --ignore-names "main,model_config,url" src
          touch "$out"
        '';
    };
  };
}
