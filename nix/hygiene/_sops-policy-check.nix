{
  lib,
  pkgs,
  dvnSops,
  root,
  self ? null,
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

  extractSecretEntries = scope: recipientKey: cfg:
    if cfg ? sops && cfg.sops ? secrets
    then
      lib.mapAttrsToList (name: secret: {
        inherit scope recipientKey name;
        key = secret.key or name;
        format = secret.format or "yaml";
        sopsFile = secret.sopsFile or "";
      })
      cfg.sops.secrets
    else [];

  extractHostEntries = kind: hostName: host: let
    cfg = host.config;
    hostEntries = extractSecretEntries "${kind}.${hostName}" "root_${hostName}" cfg;
    homeEntries =
      if cfg ? home-manager && cfg.home-manager ? users
      then
        lib.concatLists (lib.mapAttrsToList (
            userName: userCfg:
              extractSecretEntries
              "${kind}.${hostName}.home-manager.users.${userName}"
              "${userName}_${hostName}"
              userCfg
          )
          cfg.home-manager.users)
      else [];
  in
    hostEntries ++ homeEntries;

  extractStandaloneHomeEntries = homeKey: home: let
    parts = lib.splitString "@" homeKey;
    recipientKey =
      if builtins.length parts == 2
      then "${builtins.elemAt parts 0}_${builtins.elemAt parts 1}"
      else homeKey;
  in
    extractSecretEntries "homeConfigurations.${homeKey}" recipientKey home.config;

  hostSecretManifest =
    if self == null
    then null
    else
      lib.concatLists (
        lib.mapAttrsToList (extractHostEntries "nixosConfigurations") (self.nixosConfigurations or {})
        ++ lib.mapAttrsToList (extractHostEntries "darwinConfigurations") (self.darwinConfigurations or {})
        ++ lib.mapAttrsToList extractStandaloneHomeEntries (self.homeConfigurations or {})
      );
in
  pkgs.runCommand "sops-recipients" ({
      nativeBuildInputs = [dvnSops pkgs.conftest pkgs.jq];
    }
    // lib.optionalAttrs flux {
      activeHosts = builtins.toJSON activeHosts;
      passAsFile = ["activeHosts"];
    }
    // lib.optionalAttrs (hostSecretManifest != null) {
      hostSecrets = builtins.toJSON hostSecretManifest;
      passAsFile = (lib.optional flux "activeHosts") ++ ["hostSecrets"];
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

    ${lib.optionalString (hostSecretManifest != null) ''
      dvn-sops verify-host-secrets --keys-dir keys --manifest "$hostSecretsPath"
    ''}
    touch "$out"
  ''
