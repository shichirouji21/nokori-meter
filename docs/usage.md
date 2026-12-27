# Usage

What `nokori` reports, its options, its exit status, and how to use it in a status bar or script.

## What it reports

| Provider | Metrics |
| --- | --- |
| Codex | the five-hour (or daily) window and the weekly (or monthly) window, as used percentages with their reset times; a reached limit when Codex reports one |
| GitHub Copilot | premium requests and other metered quotas, as used and remaining amounts with the reset date; unlimited quotas are listed in JSON |
| Claude | the five-hour window (or "not applicable" when the login has none), the weekly window, the Fable weekly window (a limit inside the weekly allowance, never in addition to it), other scoped weekly windows, and one person's spend with its limit |
| OpenRouter (opt-in) | remaining account credits in USD, including a negative balance if overdrawn |

Codex and Claude also have independent [API grant switches](configuration.md#api-grants-and-account-credits). These report `unavailable` and direct you to the linked organization's billing page.

A value is shown only when the vendor reported it. Otherwise the metric is `not_applicable` (known not to exist for this login), `unknown` (the source answered without it) or `unavailable` (the source failed or cannot be contacted), with a reason code. Missing data is never shown as 0 %, $0 or unlimited.

## Options

```bash
nokori                    # human output
nokori --compact          # one line per provider
nokori --statusline       # one self-describing line for status bars and scripts
nokori --json             # JSON, schema_version 2
nokori --provider claude  # only Claude
nokori --provider openrouter  # after enabling OpenRouter
nokori --no-cache         # neither read nor write the cache
nokori --debug            # per-source status, reason codes, cache use and timing on stderr
nokori --version
nokori --help
```

## Exit status

| Status | Meaning |
| --- | --- |
| 0 | at least one requested provider answered |
| 1 | none did |
| 2 | invalid arguments or configuration; nothing was contacted |

## Status bars and scripts

`--statusline` prints one line of printable ASCII whose cells and values are labelled:

```text
codex 5h:27% wk:59% | copilot premium:12% | claude 5h:n/a wk:54% fable:12% spend:$41.28/~$100.00
```

Each cell names its provider and each value names its metric, so switching a provider or a metric off never shifts the meaning of what remains. `--json` prints a versioned document (`schema_version` 2). Both are specified in the [output contract](output-contract.md), with examples that the test suite checks byte for byte.

Any bar, widget or script can poll them. A good answer is kept for 45 seconds (15 minutes for admin billing), so with a run every 15 seconds most runs do not ask the vendors. That does not hold for failures and for some logins: [cache and freshness](cache.md#when-nothing-is-kept) says when every run asks.

For example, a Waybar custom module:

```jsonc
"custom/nokori": {
  "exec": "nokori --statusline",
  "interval": 15
}
```

A bar may start programs with a shorter `PATH` than your shell has. `nokori` finds `codex`, `gh` and `claude` on the `PATH` it is started with.
