# Cache and freshness

How long a result is kept, which login it belongs to, and how long a run can take.

## The cache

Results are cached under `$XDG_CACHE_HOME/nokori-meter/` (otherwise `~/.cache/nokori-meter/`). The directory is created with mode 0700; each entry is written as a new 0600 file and renamed into place.

An entry is used only while it is fresh: 45 seconds for OpenRouter and the login-based sources, 15 minutes for admin billing. A run served entirely from the cache sends no request and starts no vendor tool.

## When nothing is kept

In these cases every run asks the vendor again, however often you run it:

- The last answer was a failure. The exception is a rate-limited source (HTTP 429), which is not asked again within its period.
- Codex: `OPENAI_API_KEY` or `CODEX_API_KEY` is set, or there is no stored login file.
- Copilot: `GH_TOKEN`, `GITHUB_TOKEN`, `GH_ENTERPRISE_TOKEN` or `GITHUB_ENTERPRISE_TOKEN` is set, or `gh` has no hosts file.
- Claude: its account file or the state of its stored login cannot be read.
- The cache directory cannot be used, or you say `--no-cache`, which neither reads nor writes the cache.

If you poll often in one of these cases, choose a longer interval.

## Whose result it is

An entry is used only for the login that produced it:

- **Claude:** the account, organization and plan, the mode, the environment variables that change the login, and the state of the stored credential.
- **Codex and gh:** their stored login file.
- **OpenRouter** — a fingerprint of the key sent with the request. Rotating the key bypasses both a saved answer and a 429 marker. The cache holds the exact USD balance and retrieval time. OpenRouter gives no timestamp for the underlying transactions.
- **Admin billing:** the key, the user and the mode.

The OpenAI and Claude API grant options have no reader or cache entry.

On macOS when a Claude session is needed, a run served from the cache still starts one `security` call, which reads the modification date of Claude Code's Keychain item (not its secret) to tell whether the stored login changed.

A change of login method that leaves no local trace (for example, a key added to Claude Code's own settings file) shows within one cache period (45 seconds).

## Delayed data

Console cost is delayed data: it is labelled with the export's refresh time, usually a few hours behind and sometimes a day. In the first hour of a month it has no data for the new month yet. Enterprise spend may read zero while its reading is unavailable; a zero carries that note.

## The deadline

The whole run has a deadline of 20 seconds. A source that has not answered by then is cut, and every program nokori started is stopped and reaped within about two seconds more. Resolving a host name cannot be interrupted; only this deadline bounds it.
