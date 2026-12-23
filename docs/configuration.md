# Configuration

The optional configuration file: where it is, what it can switch, and how billing is set up.

The file is `$XDG_CONFIG_HOME/nokori-meter/config.toml` when `XDG_CONFIG_HOME` is an absolute path, otherwise `~/.config/nokori-meter/config.toml`. Without it every provider and every metric is on, and Claude's `mode` is `auto`.

<!-- example: config -->
```toml
[providers.codex]
enabled = true
five_hour = false
weekly = true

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

[providers.claude.billing]
admin_key_env = "NOKORI_ANTHROPIC_ADMIN_KEY"
user_id = "user_01ExampleUser"
monthly_budget_usd = "100.00"
```

## Providers and metrics

A disabled provider is not contacted at all: no process, no file read, no request. A disabled metric is left out of every format.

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

Unknown tables and keys, wrong types and invalid values are errors with the file, the position and the key. `--provider` naming a disabled provider, nothing enabled, or a provider with every metric off are errors too. They exit with status 2, and nothing is contacted.
