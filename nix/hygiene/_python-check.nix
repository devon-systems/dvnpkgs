{
  lib,
  pkgs,
  src,
  paths ? ["scripts"],
  python ? pkgs.python3,
  pythonVersion ? "3.13",
  extraSearchPaths ? [],
  vulture ? true,
  vulturePaths ? null,
  vultureMinConfidence ? 60,
  vultureIgnoreNames ? [],
  vultureIgnoreDecorators ? ["@override"],
  ruffConfig ? ./python/ruff.toml,
  tyConfig ? ./python/ty.toml,
}: let
  effectiveVulturePaths =
    if vulturePaths != null
    then vulturePaths
    else paths;
  extraSearchPathFlags =
    lib.concatMapStringsSep " "
    (p: "--extra-search-path ${lib.escapeShellArg p}")
    extraSearchPaths;
  vultureIgnoreNamesFlag =
    lib.optionalString (vultureIgnoreNames != [])
    "--ignore-names ${lib.escapeShellArg (lib.concatStringsSep "," vultureIgnoreNames)}";
  vultureIgnoreDecoratorsFlag =
    lib.optionalString (vultureIgnoreDecorators != [])
    "--ignore-decorators ${lib.escapeShellArg (lib.concatStringsSep "," vultureIgnoreDecorators)}";
in
  pkgs.runCommand "python-quality" {
    nativeBuildInputs =
      [
        pkgs.ruff
        pkgs.ty
      ]
      ++ lib.optional vulture pkgs.python3Packages.vulture;
  } ''
    cd ${src}
    ruff format --no-cache --check --config ${ruffConfig} ${lib.escapeShellArgs paths}
    ruff check --no-cache --config ${ruffConfig} ${lib.escapeShellArgs paths}
    ty check --config-file ${tyConfig} --python-version ${lib.escapeShellArg pythonVersion} --python ${python}/bin/python ${extraSearchPathFlags} ${lib.escapeShellArgs paths}
    ${lib.optionalString vulture ''
      vulture --min-confidence ${toString vultureMinConfidence} ${vultureIgnoreDecoratorsFlag} ${vultureIgnoreNamesFlag} ${lib.escapeShellArgs effectiveVulturePaths}
    ''}
    touch "$out"
  ''
