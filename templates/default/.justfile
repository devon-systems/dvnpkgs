_default:
    @just --list

# Update selected inputs, or every input when none are specified
[group('flake')]
update *inputs:
    nix flake update {{ inputs }} --commit-lock-file

[group('flake')]
update-nixpkgs: (update "nixpkgs")

[group('checks')]
fmt:
    nix fmt

[group('checks')]
check:
    nix flake check
