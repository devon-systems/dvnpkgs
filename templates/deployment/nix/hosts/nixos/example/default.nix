{
  inputs,
  self,
  ...
}: {
  flake.nixosModules.example = {
    boot.loader.grub.device = "nodev";
    fileSystems."/" = {
      device = "/dev/null";
      fsType = "ext4";
    };
    networking.hostName = "example";
    system.stateVersion = "26.05";
  };

  flake.nixosConfigurations.example = inputs.nixpkgs.lib.nixosSystem {
    system = "x86_64-linux";

    modules = with self.nixosModules; [
      nixpkgs
      nix
      sops
      sshd
      networkmanager
      example
    ];
  };
}
