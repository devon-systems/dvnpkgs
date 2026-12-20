{
  lib,
  pkgs,
  src,
  paths ? ["scripts"],
  python ? pkgs.python3,
  pythonVersion ? "3.13",
  tyConfig ? ./python/ty.toml,
}:
pkgs.runCommand "scripts-typecheck" {
  nativeBuildInputs = [pkgs.ty];
} ''
  cd ${src}
  ty check --config-file ${tyConfig} --python-version ${lib.escapeShellArg pythonVersion} --python ${python}/bin/python ${lib.escapeShellArgs paths}
  touch "$out"
''
