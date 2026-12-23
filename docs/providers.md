# Providers

What `nokori` asks each vendor for, and what you have to install and sign in to first.

The vendors' clients are yours: `nokori` does not bundle, install, sign in or update them. It starts them from your `PATH`. This page names every request and message that it sends.

## Codex

The `codex` command on `PATH`, logged in. nokori starts `codex app-server --stdio` and sends exactly three messages: `initialize`, `initialized` and `account/rateLimits/read`. It never starts a thread or a turn. The exchange has 15 seconds.

## GitHub Copilot

The `gh` command on `PATH`, logged in (`gh auth login`). nokori runs `gh api /copilot_internal/user`. That endpoint is not documented by GitHub and may change. An account without Copilot access is shown as `not_applicable` (`no_copilot_access`).

## Claude: windows and usage credits

A Claude Code subscription login (Pro, Max, Ultra, Team or Enterprise seat). It is needed for the windows, and for spend when no admin billing is configured. With every window switched off and spend from admin billing, neither the login nor the `claude` command is used.

On a cache miss nokori asks `claude auth status --json` which login is active, so `claude` must be on `PATH`, except with `mode = "subscription"`. It checks the login against the account in `~/.claude.json`, reads the stored token (on macOS from the Keychain item Claude Code uses, elsewhere from `~/.claude/.credentials.json`) and sends one request, `GET https://api.anthropic.com/api/oauth/usage`.

- The token is never refreshed; an expired one is reported with the advice to open Claude Code.
- macOS may ask once whether `security` may read the Keychain item.
- With `CLAUDE_CONFIG_DIR` (or `CLAUDE_SECURESTORAGE_CONFIG_DIR`) set, nokori reads only the Keychain item that Claude Code derives from that directory, never the default one. The name is derived as the program of Claude Code 2.1.334 does it; it was not observed with a second login. When such a variable is set but empty, no item is read and the credential is reported as unavailable.
- A login by API key or another method makes the windows `not_applicable`.

## Claude: admin billing

For an organization's own spend data, per person:

- **Claude Enterprise:** an Enterprise Admin API key with the `read:spend_limits` scope. nokori reads the member's effective monthly spend limit and spend so far (`GET /v1/organizations/spend_limits/effective`).
- **Claude Console** (API pay-as-you-go): a Console Admin API key (`sk-ant-admin01-`). nokori reads the person's cost this month (`GET /v1/organizations/analytics/cost`, a beta endpoint). The provider sets no personal limit here; the local budget is the comparison.

Every request carries `billing.user_id` as its filter, and every row of the answer must belong to that user, or the result fails as `attribution_mismatch`. Organization totals are never shown as personal spend.

A Console Admin key belongs to the organization and can reach write-capable APIs: nokori only ever sends GET, but the key in your environment is powerful.

The keys and settings are in the [configuration](configuration.md#billing). What was and was not seen with real accounts is in [limits](limits.md).
