{
  description = "Benchmark harness and results for the bevyban solver (dev shell)";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs =
    { nixpkgs, ... }:
    let
      systems = [ "x86_64-linux" ];
      forAllSystems = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
    in
    {
      # bench/run.py builds bevyban inside bevyban's own dev shell, so no Rust here.
      devShells = forAllSystems (pkgs: {
        default = pkgs.mkShell {
          packages = [ pkgs.python3 ];
        };
      });

      formatter = forAllSystems (pkgs: pkgs.nixfmt);
    };
}
