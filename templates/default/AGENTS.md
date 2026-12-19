# Working in this repository

Follow [STYLE.md](STYLE.md) for repository layout and Nix architecture conventions.

## Layout

`flake.nix` auto-imports `nix/` through `import-tree`. Prefix internal Nix helper files with `_` so `import-tree` skips them.

## Validation

Before committing, run:

```sh
nix fmt
nix flake check
```

Use scoped Conventional Commits.
