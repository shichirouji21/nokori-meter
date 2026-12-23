# Maintainer guide

How the program is built up, tested and packaged, for people who change it.

## Development

```bash
nix develop -c cabal build all --offline
nix develop -c cabal test all --offline --test-show-details=direct
nix flake check -L
```

The development shell provides GHC and cabal-install from the flake's pinned nixpkgs; the Haskell dependencies come from the same package set, so the build needs no package index (`--offline`).

`nix flake check` builds the package, which runs the whole test suite, and then runs the executable-level tests once more against the installed program. A second check of an unchanged commit runs nothing; its log is in `nix log`.

## Structure

The source is split into pure modules (configuration, selection, money, time, normalization of each vendor's answer, rendering) and three seams that touch the outside: processes, HTTP and files. A test reads the source and fails when another module reaches a process or the network, or when any HTTP method but GET is named.

The version is declared in `nokori-meter.cabal` and nowhere else in the code. The JSON format has a version of its own, `schema_version`.

## Tests

The tests are offline and hermetic: vendor programs are replaced by stub programs, HTTP by loopback servers with test certificates, and nothing reads your real logins, Keychain, configuration or cache.

- On macOS `security` is started by its absolute path, so an empty `PATH` does not keep it out. The tests that start `nokori` itself set `CLAUDE_SECURESTORAGE_CONFIG_DIR` to the empty value, with which it reads no Keychain item. Keep that when you start the program by hand in an experiment.
- `NOKORI_EXE` names the program that the executable-level tests start. Without it they use the one that cabal built.
- Never test against a real account without its owner's agreement, and never with a request that costs something.

## Documents that the tests read

- `docs/output-contract.md` is normative: the tests print every example in it and compare byte for byte, and check that every reason code is documented. Change it only together with the program.
- The example in `docs/configuration.md` is parsed as it stands.
- The version, the badge and the installation commands in `README.md` and `docs/installation.md` are checked before a release is built, and the commands are run as written after it is published.

## Packaging

Two ways of building exist side by side:

- **Nix** (`flake.nix`, `nix/package.nix`) builds with the pinned nixpkgs and wraps the program with its certificates.
- **Release archives** (`.github/workflows/release-binaries.yml`, `.github/scripts/release/`) are built with the official GHC distributions from a locked set of Hackage sources, at the versions of the pinned nixpkgs, for macOS and Linux on both CPUs. How and why is in [the packaging notes](../.github/scripts/release/README.md).

When you update `flake.lock`, update the lock of the release archives as well, so that both build from the same versions. The packaging notes say how.

Releases follow [the release procedure](releasing.md).
