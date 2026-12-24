<div align="center">

# Nokori Meter

[![Version](https://img.shields.io/badge/version-1.0.1-blue)](CHANGELOG.md)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**See how much of your AI allowance is left.**

`nokori` shows the usage windows of OpenAI Codex, the quotas of GitHub Copilot, and the windows and personal spend of Claude. It runs on macOS and Linux.

</div>

## ✨ Why Nokori Meter?

- **One command for three providers** — percentages, reset times and spend, side by side.
- **Uses the logins you have** — it asks through the vendors' own signed-in tools and never logs in, refreshes a credential or sends a prompt.
- **Honest about gaps** — if a vendor does not report a value, you see that it is missing and why, never 0 %, $0 or unlimited.
- **Made for status bars and scripts** — a labelled one-line output, versioned JSON, and a short cache for repeated runs.

## ⚙️ Tech Stack

- **Language:** Haskell
- **Toolchain:** GHC · Cabal
- **Build & packaging:** Nix · portable release archives

## 🔗 Dependencies

`nokori` reads your own accounts, so it needs the signed-in client of each provider you want to see. These clients are not bundled. You can switch off the providers you do not use.

- **`codex`** — for the Codex windows.
- **`gh`** — for the Copilot quotas.
- **`claude`** — for the Claude windows and the usage credits of your login; on macOS that login is read from the Keychain. Spend that comes from an organization's admin key does not need it.

Everything else that the program needs, including its list of trusted certificates, comes with the release archives and the Nix package. The [provider guide](docs/providers.md) says what `nokori` asks each client for.

## 🖥️ Supported Platforms

- **macOS** — Apple Silicon (ARM64). Built for macOS 12 or later, tested on macOS 15.
- **Linux** — ARM64 and x86-64.

mise installs the release archives from the [releases page](https://github.com/shichirouji21/nokori-meter/releases). The Nix flake covers the same platforms and needs no release. Macs with an Intel processor are no longer supported: v1.0.0 was the last release with an archive for them, and it stays on the releases page.

## 📦 Install

### Imperative (mise)

```bash
mise use -g github:shichirouji21/nokori-meter
```

mise offers a new release to this command a day after its publication. To name a version, or to [install a release archive by hand](docs/installation.md#release-archive-by-hand) and check its checksum, see the [installation guide](docs/installation.md).

### Declarative (Nix)

Add the flake input:

```nix
inputs.nokori-meter.url = "github:shichirouji21/nokori-meter";
```

Then, in a NixOS or nix-darwin module that receives `inputs`:

```nix
environment.systemPackages = [
  inputs.nokori-meter.packages.${pkgs.stdenv.hostPlatform.system}.default
];
```

## 🛠️ Build from Source

```bash
git clone https://github.com/shichirouji21/nokori-meter.git
cd nokori-meter
nix build
./result/bin/nokori --version
```

## ⌨️ Usage

```bash
nokori                    # everything, for people
nokori --compact          # one line for each provider
nokori --statusline       # one labelled line for status bars and scripts
nokori --json             # JSON, schema_version 2
nokori --provider claude  # one provider: codex, copilot or claude
```

A status line looks like this:

```text
codex 5h:27% wk:59% | copilot premium:12% | claude 5h:n/a wk:54% fable:12% spend:$41.28/~$100.00
```

Without a [configuration file](docs/configuration.md) every provider and every metric is on. A good answer is kept for 45 seconds, so a status bar that runs more often than that usually does not ask the vendors again; [the exceptions](docs/cache.md#when-nothing-is-kept) are in the cache guide. The [usage guide](docs/usage.md) has the other options, the exit status and a Waybar example.

**Important:** some spend figures need an organization's admin key. `nokori` only reads with it, but a key in your environment can do more than read. See [security](docs/security.md).

## 📚 Documentation

- [Installation](docs/installation.md) — mise, release archives, Nix, tested systems.
- [Usage](docs/usage.md) — metrics, options, exit status, status bars.
- [Configuration](docs/configuration.md) — the optional file: switches, modes, billing.
- [Providers](docs/providers.md) — what is asked of each vendor, and what it takes.
- [Cache and freshness](docs/cache.md) — how old a value can be, and whose it is.
- [Security](docs/security.md) — credentials, network access, certificates.
- [Limits](docs/limits.md) — undocumented APIs, untested accounts, known gaps.
- [Output contract](docs/output-contract.md) — every format, reason code and exit status.
- [Upgrading from ai-quota](docs/upgrading-from-ai-quota.md) — what changed.
- [Maintainer guide](docs/maintainer.md) — structure, tests, packaging.
- [Releasing](docs/releasing.md) — the release procedure.
- [Changelog](CHANGELOG.md) — what each version brought.

## ⚖️ License

Nokori Meter is released under the MIT License. See [LICENSE](LICENSE).
