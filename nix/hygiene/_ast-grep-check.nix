{
  lib,
  pkgs,
  src,
  profiles ? ["core"],
  extraRulesDir ? null,
  extraTestsDir ? null,
  scanPaths ? ["flake.nix" "nix"],
}: let
  profileDirs = map (profile: ./ast-grep + "/${profile}") profiles;
  copyProfile = dir: ''
    cp -f ${dir}/rules/*.yaml "$configDir/rules/"
    cp -f ${dir}/tests/*.yaml "$configDir/tests/"
  '';
in
  pkgs.runCommand "ast-grep" {
    nativeBuildInputs = [pkgs.ast-grep];
  } ''
    configDir="$TMPDIR/ast-grep"
    mkdir -p "$configDir/rules" "$configDir/tests"
    cat > "$configDir/sgconfig.yml" <<'EOF'
    ruleDirs:
      - rules
    testConfigs:
      - testDir: tests
    EOF

    ${lib.concatMapStrings copyProfile profileDirs}
    ${lib.optionalString (extraRulesDir != null) ''
      shopt -s nullglob
      for file in ${extraRulesDir}/*.yaml; do
        cp -f "$file" "$configDir/rules/"
      done
    ''}
    ${lib.optionalString (extraTestsDir != null) ''
      shopt -s nullglob
      for file in ${extraTestsDir}/*.yaml; do
        cp -f "$file" "$configDir/tests/"
      done
    ''}

    ast-grep test --config "$configDir/sgconfig.yml" --skip-snapshot-tests

    cd ${src}
    ast-grep scan --config "$configDir/sgconfig.yml" ${lib.escapeShellArgs scanPaths}
    touch "$out"
  ''
