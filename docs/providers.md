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

## Subscription API grants

The optional `api_credits` settings show where to check each grant. As of 2026-12-27 we found no documented API or CLI command that identifies the remainder of either subscription grant. Both settings report `unavailable` locally. They never use an API key, contact a provider or infer a balance from a plan.

- **OpenAI** — In the API organization linked to ChatGPT, open **Billing → Credit grants**. [Eligible Pro and Business subscriptions](https://developers.openai.com/api/docs/guides/chatgpt-api-credits) must first claim the benefit. Business seats share a pool. Initial grants can be prorated and annual prepaid workspaces receive a year's allocation at once. Codex usage credits are separate.
- **Claude** — In the linked Claude Console organization, open **Billing → Promotional credits**. [Max, Ultra and Team plans](https://platform.claude.com/docs/en/about-claude/api-credits-for-subscribers) require activation. Covered use across the organization draws from one balance. Team seats share it. Annual plans also receive credits monthly. [Cost analytics](https://platform.claude.com/docs/en/manage-claude/usage-cost-analytics-api) reports costs before credits.

Unused grants expire. Purchased funds or other promotions may remain after the subscription grant runs out. An account total cannot tell you how much of that grant is left.

## OpenRouter

Enable OpenRouter and name the key variable in [configuration](configuration.md#api-grants-and-account-credits). Use an account-level [Custom management key](https://openrouter.ai/docs/guides/overview/auth/fine-grained-management-keys) for **Personal** or **Org** with **Billing → Read Only** and no other grants. This also permits reading key metadata and checking existing purchases. Workspace management keys and non-admin inference keys can receive HTTP 403. OpenRouter also documents keys created by an organization admin or owner. These can carry privileges the meter doesn't need.

On a cache miss, nokori sends one bearer-authenticated [GET https://openrouter.ai/api/v1/credits](https://openrouter.ai/docs/api/api-reference/credits/get-remaining-credits). Per [OpenRouter's limits guide](https://openrouter.ai/docs/api_reference/limits), it subtracts `data.total_usage` from `data.total_credits` in USD. The result belongs to the key's account and can be negative. Per-key caps, budgets and the [separate grant totals](https://openrouter.ai/openapi.json) play no part in this calculation. Grants can expire or restrict which models or providers you can use. The balance alone cannot predict whether a particular request will succeed.

The [API authentication guide](https://openrouter.ai/docs/api_reference/authentication) specifies `sk-or-v1-` followed by 64 lowercase hexadecimal characters for API and management keys. nokori accepts only that format. It rejects JWTs and the alternate prefix mentioned in the [Terraform guide](https://openrouter.ai/docs/guides/overview/terraform). Key syntax cannot establish permissions. nokori makes no separate request to check scope.
