# Changelog

## Unreleased

## 1.1.0

### Added

- OpenRouter account credits in USD, opt-in through `providers.openrouter`.
  Use an account-level management key with Billing Read Only access.
  The balance can be negative. JSON schema 2 preserves the exact amount.
- Separate `api_credits` switches for Codex and Claude. They show where
  to check the linked organization's subscription grant. The remaining
  amounts are unavailable through the supported interfaces we found.
  Neither switch reads credentials or contacts a provider on its own.

### Fixed

- A source that finished after the deadline could still supply a result
  and update the cache while nokori collected earlier jobs. Late results
  now time out and leave the cache alone.
- Portable archives now credit FARSH for the table in xxHash and include
  the notices from files GHC copies into its runtime. Linux archives also
  include file-specific notices for libffi, musl and GCC. The release
  checks verify these against the upstream sources.

## 1.0.1

The program itself did not change. This version corrects the licence notices
in the release archives, and has no archive for Intel Macs any more.

### Fixed

- The archives of 1.0.0 had the licence of the compiler GHC in the place of
  the licences of 24 libraries that come with GHC, among them `bytestring`,
  `containers`, `filepath` and `transformers`. Each library now has its own
  licence and copyright notices, read in GHC's source, and is listed with the
  licence that it declares itself.
- The archives of 1.0.0 did not say that the package `http-client` contains
  Mozilla's Public Suffix List (Mozilla Public License 2.0) and the code of
  `publicsuffixlist` (BSD) that reads it. Both are now listed with their
  licences, and each archive brings the list itself, which is the source of
  the table in the program.
- A second search through the sources found more works of others whose texts
  were missing, among them Decaf, Bjoern Hoehrmann's UTF-8 decoder and the
  time zone database. `licenses/COMPONENTS.tsv` lists them all.
- The archives now name routines that follow an origin which states no
  licence for them or another one: three in every archive, in `crypton`, in
  `bytestring` and in GHC's runtime system; one more in the archive for macOS,
  in `hourglass`; and two more in the one for Linux on x86-64, in `crypton`
  and in `text`. `licenses/NOTICE.md` says what is known.

### Changed

- For maintainers: every build compares the notices of the finished archives
  with the upstream sources, which it fetches and checks itself.
- For maintainers: a published release can be verified later, wherever `main`
  is by then and whichever release is the latest.

### Removed

- The release archive for Macs with an Intel processor. The one of 1.0.0
  stays on the releases page and is not supported.

## 1.0.0

Nokori Meter replaces ai-quota 0.1.0: the same three providers, rewritten
as a native Haskell program, `nokori`. It installs with mise, from a release
archive or with Nix. If you come from `ai-quota`, read
[what changed](https://github.com/shichirouji21/nokori-meter/blob/v1.0.0/docs/upgrading-from-ai-quota.md) first.

### Added

- Release archives for macOS (Apple Silicon and Intel) and Linux (ARM64 and
  x86-64) that need nothing else installed besides the vendors' own clients.
  Each brings its certificates, licences and sources, and `SHA256SUMS`
  covers all four.

- An optional configuration file, `~/.config/nokori-meter/config.toml`
  (or under `$XDG_CONFIG_HOME`), that switches each provider and each metric
  on or off; a disabled provider is never contacted.
- Claude: the weekly window, the Fable weekly window (shown as a limit inside
  the weekly allowance), other scoped weekly windows, and "not applicable"
  for the five-hour window of an Ultra login that has none.
- Claude: one person's spend with its limit: from the login's usage credits,
  from Claude Enterprise spend limits, or from Claude Console cost, the last
  two through an organization's admin key named by an environment variable;
  an optional local monthly budget, informational only.
- Typed absences (`not_applicable`, `unknown`, `unavailable`) with reason
  codes, and the output contract in `docs/output-contract.md`, whose examples
  the tests check byte for byte.
- A cache identity per login, so that a switch of account, organization or
  plan is never answered from another login's entry; a separate 15-minute
  period for admin billing.
- A real deadline for the whole run, after which every started program is
  stopped and reaped.

### Changed

- The command is `nokori` and the package `nokori-meter`.
- The status line names every provider and metric instead of positional
  cells; JSON is `schema_version` 2 (no raw provider data, money as decimal
  strings, instants in UTC, a `spend` object).
- Failures show reason codes and nokori's own messages, never a vendor's
  text, also with `--debug`.
- Configuration errors and impossible selections exit with status 2.
- Cache and configuration live under `nokori-meter`; the old cache is not
  read.
- Proxy settings from the environment are not used; trusted certificates come
  from `SSL_CERT_FILE`, `NOKORI_CA_BUNDLE` or the system bundle.
- The Nix package no longer bundles `gh`.

### Removed

- The Python package, its tests and its packaging.
- The `claude -p /usage` fallback and the fallback to a local usage snapshot.
