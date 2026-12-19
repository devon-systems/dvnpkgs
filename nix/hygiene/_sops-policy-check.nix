{
  lib,
  pkgs,
  dvnSops,
  root,
  activeHosts ? [],
  flux ? false,
  strictAlyKeys ? false,
}: let
  sopsSource = lib.fileset.toSource {
    inherit root;
    fileset = lib.fileset.unions (
      [
        (root + "/.sops.yaml")
        (root + "/keys")
        (root + "/secrets")
      ]
      ++ lib.optional flux (root + "/k8s/secrets")
    );
  };
in
  pkgs.runCommand "sops-recipients" ({
      nativeBuildInputs = [dvnSops pkgs.conftest pkgs.jq];
    }
    // lib.optionalAttrs flux {
      activeHosts = builtins.toJSON activeHosts;
      passAsFile = ["activeHosts"];
    }) ''
    conftest verify --policy ${./policy/sops}

    cd ${sopsSource}
    ${
      if flux
      then ''
        dvn-sops recipients-data --flux --active-hosts-file "$activeHostsPath" --output "$TMPDIR/keys.json"
        ${lib.optionalString strictAlyKeys ''
          jq '.sops.strict_aly_keys = true' "$TMPDIR/keys.json" > "$TMPDIR/keys-strict.json"
          mv "$TMPDIR/keys-strict.json" "$TMPDIR/keys.json"
        ''}
      ''
      else ''
        dvn-sops recipients-data --no-flux --output "$TMPDIR/keys.json"
      ''
    }

    shopt -s globstar nullglob
    conftest test --combine --policy ${./policy/sops} --data "$TMPDIR/keys.json" \
      .sops.yaml secrets/**/*.{yaml,yml} ${lib.optionalString flux "k8s/secrets/**/*.{yaml,yml}"}
    touch "$out"
  ''
