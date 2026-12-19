{
  lib,
  pkgs,
  flakeNixPath,
  slowCaches ? [
    "https://cache.numtide.com"
    "https://install.determinate.systems"
  ],
}: let
  stripCacheUrl = url: lib.removeSuffix "/" (builtins.head (lib.splitString "?" url));
  extractCachePriority = url: let
    match = builtins.match ".*[?&]priority=([0-9]+).*" url;
  in
    if match == null
    then null
    else lib.toInt (builtins.head match);

  flakeExtraSubstituters = ((import flakeNixPath).nixConfig or {}).extra-substituters or [];

  substituterFailures =
    lib.concatMap (url: let
      base = stripCacheUrl url;
      prio = extractCachePriority url;
    in
      lib.optional (builtins.elem base slowCaches && (prio == null || prio < 45))
      "flake.nix nixConfig.extra-substituters: slow cache ${url} must set ?priority=45 or higher")
    flakeExtraSubstituters;
in
  pkgs.runCommand "substituter-hygiene" {} (
    if substituterFailures == []
    then ''touch "$out"''
    else ''
      printf '%s\n' ${lib.escapeShellArgs substituterFailures} >&2
      exit 1
    ''
  )
