_: {
  flake.nixosModules.networkmanager = {
    key = "example.nixosModules.networkmanager";
    networking.networkmanager.enable = true;
  };
}
