{self, ...}: {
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
    pythonSource = lib.fileset.toSource {
      root = ../.;
      fileset = lib.fileset.unions [
        (lib.fileset.fileFilter (file: file.hasExt "py") ../scripts)
        (lib.fileset.fileFilter (file: file.hasExt "py") ./packages/backup-metrics)
        (lib.fileset.fileFilter (file: file.hasExt "py") ./packages/btrfs-metrics)
        (lib.fileset.fileFilter (file: file.hasExt "py") ./packages/check-k8s)
        (lib.fileset.fileFilter (file: file.hasExt "py") ./packages/dvn-ci-plan)
        (lib.fileset.fileFilter (file: file.hasExt "py") ./packages/dvn-k8s)
        (lib.fileset.fileFilter (file: file.hasExt "py") ./packages/dvn-sops)
      ];
    };
  in {
    checks = lib.optionalAttrs isLinux {
      ci-policy = self.lib.hygiene.mkCiPolicyCheck {
        inherit lib pkgs system;
        workflowsDir = ../.github/workflows;
      };

      ast-grep = self.lib.hygiene.mkAstGrepCheck {
        inherit lib pkgs;
        src = astGrepSource;
        profiles = ["core"];
      };

      python-quality = self.lib.hygiene.mkPythonCheck {
        inherit lib pkgs;
        src = pythonSource;
        paths = [
          "scripts"
          "nix/packages/backup-metrics"
          "nix/packages/btrfs-metrics"
          "nix/packages/check-k8s"
          "nix/packages/dvn-ci-plan"
          "nix/packages/dvn-k8s"
          "nix/packages/dvn-sops"
        ];
        python = pkgs.python3.withPackages (py: [py.pyyaml]);
        # tarfile.TarInfo.size is set on a test archive member in test-k8s-bundle.py.
        vultureIgnoreNames = ["size"];
      };

      renovate-config = self.lib.hygiene.mkRenovateCheck {
        inherit pkgs;
        renovateConfig = ../renovate.json;
      };
    };
  };
}
