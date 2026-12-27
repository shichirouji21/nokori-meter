# Configuration

Use the optional configuration file to choose providers, metrics and billing sources.

The file is `$XDG_CONFIG_HOME/nokori-meter/config.toml` when `XDG_CONFIG_HOME` is an absolute path, otherwise `~/.config/nokori-meter/config.toml`. Without it, the Codex, Copilot and Claude metrics from 1.0.1 are on and Claude's `mode` is `auto`. The two API grants and OpenRouter are off.

<!-- example: config -->
```toml
[providers.codex]
enabled = true
five_hour = false
weekly = true
api_credits = false

[providers.copilot]
enabled = true
premium_requests = true
other_quotas = true

[providers.claude]
enabled = true
mode = "auto"
five_hour = false
weekly = true
fable_weekly = true
other_weekly = true
spend = true
api_credits = false

[providers.claude.billing]
admin_key_env = "NOKORI_ANTHROPIC_ADMIN_KEY"
user_id = "user_01ExampleUser"
monthly_budget_usd = "100.00"

[providers.openrouter]
enabled = false
available_credits = true
key_env = "NOKORI_OPENROUTER_KEY"
```

## Providers and metrics

For a disabled provider, nokori starts no process, reads no login file and sends no request. A disabled metric disappears from every format.

### API grants and account credits

Each `api_credits` switch is independent and defaults to `false`. Set it to `true` for guidance on checking the linked organization's grant. Both grants show as `unavailable`. Neither option starts a program, reads credentials or makes a request. See [providers](providers.md#subscription-api-grants).

To read [OpenRouter account credits](providers.md#openrouter), set `providers.openrouter.enabled = true`. Its only metric, `available_credits`, defaults to `true`. To stop checking the balance, disable the provider.

Set `key_env` to the **name** of a dedicated variable holding the key. Use `NOKORI_OPENROUTER_` followed by one or more ASCII letters, digits or underscores, at most 128 characters in total. The name must differ from Claude's `billing.admin_key_env` even if either provider is off. Missing settings or an empty variable make only this source unavailable. Keep the key itself out of the file and command arguments.

## Claude's mode

`mode` is one of `auto`, `subscription`, `enterprise`, `console`:

- `subscription`: the stored Claude Code subscription login, without asking `claude auth status`; spend comes from that login's usage credits.
- `enterprise` or `console`: spend comes from admin billing of that kind (below); the windows still come from the login.
- `auto`: admin billing when `billing.admin_key_env` is set, its kind told by the key (`sk-ant-admin01-` Console, `sk-ant-api01-` Enterprise); otherwise the login's usage credits.

## Billing

- `billing.admin_key_env` names an environment variable that holds the admin key. The key itself is never written in the file; a value that looks like a key is rejected.
- `billing.user_id` is the person whose spend is read (`user_...`). It is required for admin billing; nokori does not guess it from the login.
- `billing.monthly_budget_usd` is a local, informational budget in US dollars, as a decimal string. It is compared with spend only when the provider reports no enforced limit, the spend is in USD and covers the calendar month. It is never sent anywhere and never enforced.

[Providers](providers.md#claude-admin-billing) says which key each kind of billing needs. Read [security](security.md) before you put one in your environment.

## Errors

nokori reports unknown tables and keys, wrong types and invalid values with the file, key and position when known. It also rejects a disabled provider named by `--provider`, a configuration with no providers enabled, or an enabled provider with every metric off. In each case it exits with status 2 before contacting any provider.
