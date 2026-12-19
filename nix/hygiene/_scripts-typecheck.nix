{
  lib,
  pkgs,
  src,
  paths ? ["scripts"],
  python ? pkgs.python3,
  pythonVersion ? "3.13",
}:
pkgs.runCommand "scripts-typecheck" {
  nativeBuildInputs = [pkgs.ty];
} ''
  cd ${src}
  ty check --python-version ${lib.escapeShellArg pythonVersion} --python ${python}/bin/python ${lib.escapeShellArgs paths}
  touch "$out"
''
