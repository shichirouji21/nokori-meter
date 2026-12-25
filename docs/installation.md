# Installation

How to install `nokori` with mise, from a release archive or with Nix, and what each of them includes.

However you install it, `nokori` asks the vendors through your own signed-in `codex`, `gh` and `claude`. Install and sign in to the ones you want to see; [providers](providers.md) says what each is used for. They hold your logins, so no install method includes them.

## Install

The archives are on the [releases page](https://github.com/shichirouji21/nokori-meter/releases). The commands for mise and for installing by hand work once the version is listed there. Nix does not need a release.

There are archives for Macs with Apple silicon and for Linux on ARM64 and x86-64. Macs with an Intel processor are no longer supported. v1.0.0 was the last release with an archive for them; it stays on the releases page as it is and gets no corrections.

### mise

```bash
mise use -g github:shichirouji21/nokori-meter
```

mise picks the archive for your machine and checks the download against the checksum that the release gives for it. `nokori` is then on the `PATH` of every shell in which mise is [activated](https://mise.jdx.dev/getting-started.html); in another shell, `mise exec -- nokori` runs it.

mise documents that by default it offers a release to a command without a version only 24 hours after its publication. With mise 2026.12.16 a release was not offered on its first day, and was offered after it. On the first day of a release this command can therefore install the one before it, without saying so. To get the new one at once, or to stay on it, name the version.

On a Mac with an Intel processor, mise finds no archive in v1.0.1 and later. Once it offers such a release, the command above ends with `No matching asset found for platform macos-x64` and installs nothing. The command with `@1.0.1` ends the same way. With `@1.0.0` mise installs that release, which gets no corrections. This was seen with mise 2026.12.16.

### mise, a fixed version

```bash
mise use -g github:shichirouji21/nokori-meter@1.0.1
```

### Release archive (by hand)

Download the archive for your machine and the checksums of the release, and compare them:

```bash
version=1.0.1
os=$(uname -s | sed 's/Darwin/macos/;s/Linux/linux/')
arch=$(uname -m | sed 's/aarch64/arm64/;s/x86_64/x64/')
archive=nokori-meter-v$version-$os-$arch.tar.gz
release=https://github.com/shichirouji21/nokori-meter/releases/download/v$version
directory=$HOME/.local/opt/nokori-meter-$version
sha256() { if command -v sha256sum > /dev/null; then sha256sum "$@"; else shasum -a 256 "$@"; fi; }
curl -fLO "$release/$archive" && curl -fLO "$release/SHA256SUMS" &&
  grep " $archive\$" SHA256SUMS | sha256 -c -
```

Go on only when the last line is the name of the archive and `OK`. On a Mac with an Intel processor these commands ask for an archive that the release does not have, so `curl` ends with the error 404 and nothing is installed.

Then unpack it into a new directory. The command stops if the directory exists already:

```bash
mkdir -p "$HOME/.local/opt" && mkdir "$directory" && tar -xzf "$archive" -C "$directory"
```

`nokori` is now installed, but your shell cannot find it yet. Link it into a directory that is on your `PATH`, for example:

```bash
mkdir -p "$HOME/.local/bin" && ln -s "$directory/bin/nokori" "$HOME/.local/bin/nokori"
```

`ln` replaces nothing. If it says that the file exists, look at what is there. To switch to a new version, remove the link of the old one first.

Try it:

```bash
"$HOME/.local/bin/nokori" --version
```

Keep the unpacked files together. `bin/nokori` starts the program in `libexec/` and gives it the certificates in `share/`, so a copy of `bin/nokori` alone does not work. You can move the whole directory, and links to `bin/nokori` work from anywhere.

To remove it, delete the link and the directory.

### Nix

Run it once, or install it into your profile:

```bash
nix run github:shichirouji21/nokori-meter -- --version
nix profile install github:shichirouji21/nokori-meter
```

For NixOS, nix-darwin or Home Manager, add the flake input:

```nix
inputs.nokori-meter.url = "github:shichirouji21/nokori-meter";
```

Then, in a NixOS or nix-darwin module that receives `inputs`:

```nix
environment.systemPackages = [
  inputs.nokori-meter.packages.${pkgs.stdenv.hostPlatform.system}.default
];
```

Home Manager uses `home.packages` with the same package.

The flake exports `packages.default`, `apps.default`, `devShells.default` and `checks.default` for `aarch64-darwin`, `x86_64-linux` and `aarch64-linux`. It does not export `x86_64-darwin`, which its pinned nixpkgs no longer supports.

### From source

```bash
git clone https://github.com/shichirouji21/nokori-meter.git
cd nokori-meter
nix build
./result/bin/nokori --version
```

The [maintainer guide](maintainer.md) describes the development shell and the tests.

## What a release archive holds

| Path | What it is |
| --- | --- |
| `bin/nokori` | the command: a small launcher |
| `libexec/nokori-meter/nokori` | the program |
| `share/nokori-meter/ca-bundle.crt` | Mozilla's root certificates, as extracted by curl |
| `licenses/` | licences and notices, sources, and how to relink the program with another GMP |

The launcher sets `NOKORI_CA_BUNDLE` to the certificates of the archive when that variable is unset or empty, and then becomes the program. It changes nothing else. The order in which `nokori` looks for certificates is in [security](security.md#certificates).

Besides the vendors' clients, nothing else has to be installed. The program uses these parts of the system:

- **macOS:** system libraries that every macOS has.
- **Linux:** the kernel with `/proc` mounted, `/etc/resolv.conf` for resolving names, and the time zone in `/etc/localtime` when `TZ` is not set. The executables are static and do not use the C library of the distribution.

## Tested systems

| Platform | Each release is tested on | Declared, not tested |
| --- | --- | --- |
| macOS, Apple silicon | macOS 15 | macOS 12 to 14, and later ones: the executables are built for 12 or later |
| Linux, ARM64 and x86-64 | Alpine 3.23, Debian 10 and Ubuntu 16.04, in containers on Ubuntu 24.04 | other distributions |

These tests use stand-ins for the vendors' clients and no real account. [Limits](limits.md) says what was seen with real ones.

The macOS executables are signed ad hoc and not notarized. Downloads with `curl` and with mise, as above, are tested. A browser marks its downloads as quarantined, and macOS may then refuse to run them; downloading with a browser is not tested.
