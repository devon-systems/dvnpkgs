{
  pkgs,
  renovateConfig,
}:
pkgs.runCommand "renovate-config" {
  nativeBuildInputs = [pkgs.check-jsonschema];
} ''
  check-jsonschema --builtin-schema vendor.renovate ${renovateConfig}
  touch "$out"
''
