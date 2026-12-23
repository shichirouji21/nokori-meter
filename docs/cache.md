# Cache and freshness

How long a result is kept, for which login it counts, and how long a run can take.

## The cache

Results are cached under `$XDG_CACHE_HOME/nokori-meter/` (otherwise `~/.cache/nokori-meter/`). The directory is created with mode 0700; each entry is written as a new 0600 file and renamed into place.

An entry is used only while it is fresh: 45 seconds for the login-based sources, 15 minutes for admin billing. A run served entirely from the cache sends no request and starts no vendor tool.

Failures are not cached, except that a rate-limited source (HTTP 429) is not asked again within its period. `--no-cache` neither reads nor writes the cache.

## Whose result it is

An entry is used only for the login that produced it:

- **Claude:** the account, organization and plan, the mode, the environment variables that change the login, and the state of the stored credential.
- **Codex and gh:** their stored login file.
- **Admin billing:** the key, the user and the mode.

On macOS with Claude enabled, a run served from the cache still starts one `security` call, which reads the modification date of Claude Code's Keychain item (not its secret) to tell whether the stored login changed.

A change of login method that leaves no local trace (for example, a key added to Claude Code's own settings file) shows within one cache period (45 seconds).

## Delayed data

Console cost is delayed data: it is labelled with the export's refresh time, usually a few hours behind and sometimes a day. In the first hour of a month it has no data for the new month yet. Enterprise spend may read zero while its reading is unavailable; a zero carries that note.

## The deadline

The whole run has a deadline of 20 seconds. A source that has not answered by then is cut, and every program nokori started is stopped and reaped within about two seconds more. Resolving a host name cannot be interrupted; only this deadline bounds it.
