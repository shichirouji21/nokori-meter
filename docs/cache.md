# Cache and freshness

The cache keeps results separate by source and account.

## The cache

Results are cached under `$XDG_CACHE_HOME/nokori-meter/` (otherwise `~/.cache/nokori-meter/`). nokori creates the directory with mode 0700, writes each entry to a new 0600 file and renames it into place.

OpenRouter and login-based results stay fresh for 45 seconds. Admin billing results stay fresh for 15 minutes. A run served entirely from the cache sends no request and starts no vendor tool.

## When nothing is kept

These conditions prevent reuse, so a source that can be contacted gets a fresh request on every run.

- The last answer was a failure. The exception is a rate-limited source (HTTP 429), which is not asked again within its period.
- Codex: `OPENAI_API_KEY` or `CODEX_API_KEY` is set, or there is no stored login file.
- Copilot: `GH_TOKEN`, `GITHUB_TOKEN`, `GH_ENTERPRISE_TOKEN` or `GITHUB_ENTERPRISE_TOKEN` is set, or `gh` has no hosts file.
- Claude: its account file or the state of its stored login cannot be read.
- The cache directory cannot be used, or you say `--no-cache`, which neither reads nor writes the cache.

If you poll often in one of these cases, choose a longer interval.

## Whose result it is

To reuse a result, nokori checks the identity of the source that produced it.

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

The whole run has a 20-second deadline. A source that misses it times out. Its late answer cannot update the cache. Stopping and reaping child programs takes up to about two more seconds. Only the overall deadline bounds how long nokori waits for host name resolution, which it cannot interrupt.
