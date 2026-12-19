_: {
  perSystem = {pkgs, ...}: {
    devShells.default = pkgs.mkShell {
      packages = [
        pkgs.age
        pkgs.git
        pkgs.jq
        pkgs.just
        pkgs.nixd
        pkgs.python3
        pkgs.ruff
        pkgs.sops
        pkgs.ssh-to-age
        pkgs.ty
      ];
    };
  };
}
