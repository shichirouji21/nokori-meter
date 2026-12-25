# Upgrading from ai-quota

What changed for users of the Python tool `ai-quota` 0.1.0, which `nokori` 1.0.0 replaces.

## Command and output

- The command is `nokori`, the package `nokori-meter`, the version 1.0.0.
- The status line is self-describing (`codex 5h:27% wk:59% | ...`) instead of the positional `|a|b|c|`; scripts and bars that parse it must change.
- JSON is `schema_version` 2: no `raw` provider data, money as exact decimal strings, typed absences instead of missing or zero values, Claude's dollar pool as a `spend` object instead of a `credits` quota, all instants in UTC.
- Exit status 2 now also covers configuration errors, `--provider` on a disabled provider, nothing enabled, and a provider with every metric off.
- Failures show reason codes and nokori's own messages; the last line of `gh`'s error output and Codex's error messages are no longer shown, not even with `--debug`.
- Unlimited quotas are listed only in JSON.

## Values

- A Copilot quota without a reported percentage is computed from its amounts or shown as unknown, never as fully used. A date without a time (Copilot's reset date) is read as 00:00 UTC.
- A Team seat's usage-credit amount is shown as spend, marked as not verified to be personal.

## Files

Configuration lives in `~/.config/nokori-meter/`, the cache in `~/.cache/nokori-meter/`. The old cache in `~/.cache/ai-quota/` is never read or migrated; delete it when you like.

## Behavior

- The `claude -p /usage` fallback (and its terminal capture), the fallback to a usage snapshot in `~/.claude.json`, and `claude --version` are gone; the usage request identifies itself as `nokori-meter` with its version.
- The run has a real deadline of 20 seconds (plus the time to stop programs) instead of the nominal 15 seconds.
- Proxy settings from the environment are no longer used.
- The Nix package no longer puts `gh` on the program's `PATH`; install `gh` yourself, as you do `codex` and `claude`.
