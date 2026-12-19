_: {
  perSystem = {pkgs, ...}: {
    devShells.default = pkgs.mkShell {
      packages = [
        pkgs.git
        pkgs.jq
        pkgs.just
        pkgs.nixd
        pkgs.python3
        pkgs.ruff
        pkgs.ty
      ];
    };
  };
}
