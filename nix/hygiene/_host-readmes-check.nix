{
  pkgs,
  generateHostReadmes,
  root,
  repoName,
}: let
  hostsSource = pkgs.lib.fileset.toSource {
    inherit root;
    fileset = pkgs.lib.fileset.fileFilter (
      file:
        builtins.elem file.name ["README.md" "facter.json" "system-profiler.json"]
    ) (root + "/nix/hosts");
  };
in
  pkgs.runCommand "host-readmes" {
    nativeBuildInputs = [generateHostReadmes];
  } ''
    cd ${hostsSource}
    generate-host-readmes --check --repo-name ${pkgs.lib.escapeShellArg repoName}
    touch "$out"
  ''
