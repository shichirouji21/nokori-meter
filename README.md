<div align="center">

# Nokori Meter

[![Version](https://img.shields.io/badge/version-1.1.0-blue)](CHANGELOG.md)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**See how much of your AI allowance is left.**

`nokori` shows Codex and Claude usage windows, Copilot quotas, Claude spend and OpenRouter account credits. It runs on macOS and Linux.

</div>

## ✨ Why Nokori Meter?

- See how much of each quota you’ve used and when it resets.
- Check your OpenRouter account balance, including any overdraft.
- Find out why a value is missing. Missing data never shows up as zero or unlimited.
- Use a single labelled line in a status bar or versioned JSON in a script.

## ⚙️ Tech Stack

- **Language:** Haskell
- **Toolchain:** GHC · Cabal
- **Build & packaging:** Nix · portable release archives

## 🔗 Dependencies

Install and sign in to the clients you need. They’re separate from Nokori Meter. You can switch off any provider.

- **`codex`** — for the Codex windows.
- **`gh`** — for the Copilot quotas.
- **`claude`** — for Claude windows and usage credits. On macOS, the login comes from the Keychain. Admin billing works without this client.
- **OpenRouter** uses a [Billing Read Only key](docs/providers.md#openrouter) for your account. It needs no separate client.

`nokori` never logs in, refreshes a credential or sends a prompt. The release archives and the Nix package include the remaining dependencies and a trusted certificate bundle. The [provider guide](docs/providers.md) says what `nokori` asks each client for.

## 🖥️ Supported Platforms

- **macOS** — Apple Silicon (ARM64). Built for macOS 12 or later, tested on macOS 15.
- **Linux** — ARM64 and x86-64.

mise installs the release archives from the [releases page](https://github.com/shichirouji21/nokori-meter/releases). The Nix flake covers the same platforms and needs no release. Support for Intel Macs ended with v1.0.0. Its archive remains available.

## 📦 Install

These instructions describe 1.1.0. Check the [releases page](https://github.com/shichirouji21/nokori-meter/releases) for available downloads. The GitHub flake follows `main`.

### Imperative (mise)

```bash
mise use -g github:shichirouji21/nokori-meter
```

By default, mise waits 24 hours before offering a new release to this command. To name a version, or to [install a release archive by hand](docs/installation.md#release-archive-by-hand) and check its checksum, see the [installation guide](docs/installation.md).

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
nokori --provider claude  # only Claude
nokori --provider openrouter  # after enabling OpenRouter
```

A typical status line shows the usage windows and spend.

```text
codex 5h:27% wk:59% | copilot premium:12% | claude 5h:n/a wk:54% fable:12% spend:$41.28/~$100.00
```

By default `nokori` checks Codex, Copilot and Claude. [Enable OpenRouter](docs/configuration.md#api-grants-and-account-credits) to add its account balance. For [OpenAI and Claude API grants](docs/providers.md#subscription-api-grants), `nokori` can tell you where to check the balance. It cannot read the remaining amount.

Most results stay in the cache for 45 seconds. Admin billing stays for 15 minutes. See [the exceptions](docs/cache.md#when-nothing-is-kept) if you poll frequently. The [usage guide](docs/usage.md) has the other options, the exit status and a Waybar example.

**Keep keys out of the config file.** Name an environment variable instead. Other programs you start can read it. Claude admin keys and some OpenRouter keys can authorize writes, even though `nokori` only reads. See [security](docs/security.md).

## 📚 Documentation

- [Installation](docs/installation.md) — mise, release archives, Nix, tested systems.
- [Usage](docs/usage.md) — metrics, options, exit status, status bars.
- [Configuration](docs/configuration.md) — provider switches, modes and billing.
- [Providers](docs/providers.md) — required logins, keys and requests.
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
