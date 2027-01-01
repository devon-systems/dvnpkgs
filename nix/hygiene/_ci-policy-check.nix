{
  lib,
  pkgs,
  workflowsDir,
  ciHosts ? null,
  ...
}: let
  workflowsSource = lib.fileset.toSource {
    root = builtins.dirOf (builtins.dirOf workflowsDir);
    fileset = workflowsDir;
  };
in
  pkgs.runCommand "ci-policy" ({
      nativeBuildInputs = [pkgs.conftest pkgs.zizmor];
    }
    // lib.optionalAttrs (ciHosts != null) {
      ciData = builtins.toJSON {ci = ciHosts;};
      passAsFile = ["ciData"];
    }) ''
    conftest verify --policy ${./policy/ci}

    cd ${workflowsSource}
    shopt -s nullglob
    ${lib.optionalString (ciHosts != null) ''
      cp "$ciDataPath" "$TMPDIR/ci.json"
    ''}
    conftest test --combine --policy ${./policy/ci} \
      ${lib.optionalString (ciHosts != null) ''--data "$TMPDIR/ci.json"''} \
      .github/workflows/*.{yml,yaml}
    zizmor --offline .github/workflows
    touch "$out"
  ''
