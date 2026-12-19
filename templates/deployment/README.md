# Deployment Repository

NixOS deployment repository using the shared Devon Systems layout and hygiene checks.

## Bootstrap

1. Replace `example` across `nix/check-modules.nix`, `nix/modules/*.nix`, and `nix/hosts/nixos/example/` with your repository and host names.
2. Run `nix fmt` and `nix flake check`.

See [STYLE.md](STYLE.md) for layout and Nix conventions.
