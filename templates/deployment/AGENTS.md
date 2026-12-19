# Working in this repository

Follow [STYLE.md](STYLE.md) for repository layout and Nix module conventions.

## Layout

- `flake.nix` auto-imports `nix/` through `import-tree`. Prefix internal Nix helper files with `_`.
- Feature modules live in `nix/modules/`; hosts live flat in `nix/hosts/<platform>/<host>/`.
- Every provider module imported by other modules must set `key = "<repo>.<class>.<name>";`.
- Load single repository files (secrets, SSH keys) via `self.lib.repoFile`.

## Validation

Before committing, run:

```sh
nix fmt
nix flake check
```

Use scoped Conventional Commits.
