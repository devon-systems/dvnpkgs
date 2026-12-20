{self, ...}: {
  perSystem = {
    lib,
    system,
    ...
  }: let
    isLinux = lib.hasSuffix "-linux" system;
  in {
    treefmt.config = {
      settings.formatter = {
        ruff-check.options = ["--config" "${self.lib.hygiene.ruffConfig}"];
        ruff-format.options = ["--config" "${self.lib.hygiene.ruffConfig}"];
        yamllint.excludes = ["nix/packages/check-k8s/gotk-components.yaml"];
      };
      programs = {
        actionlint.enable = true;
        alejandra.enable = true;
        deadnix.enable = true;
        gofmt.enable = true;
        opa.enable = isLinux;
        prettier.enable = true;
        ruff-check.enable = true;
        ruff-format.enable = true;
        shellcheck.enable = true;
        # Newer treefmt-nix leaves these unset, so shfmt falls back to tabs.
        # Pin the previous defaults so both pins format the same way.
        shfmt = {
          enable = true;
          indent_size = 2;
          simplify = true;
        };
        statix.enable = true;
        yamllint = {
          enable = true;
          settings.rules = {
            anchors = {forbid-undeclared-aliases = true;};
            key-duplicates = "enable";
          };
        };
      };
    };
  };
}
