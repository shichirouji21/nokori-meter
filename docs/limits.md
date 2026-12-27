# Limits

What `nokori` cannot do, what was never tried with a real account, and what may change without notice.

## Never seen with a real account

- Admin billing (Enterprise spend limits and Console cost) is built and tested against the documented request and response shapes only; no admin request was made against a real organization. It needs `billing.user_id`: nokori does not match the login to a billing user by itself.
- Claude's answer was observed live for one Ultra login only. The shapes for Pro, Max, Team and Enterprise logins come from earlier samples; anything unrecognized is shown as `unknown`, never guessed. Whether an Ultra account is verified cannot be read; "no five-hour limit" is shown only when the answer lists the login's limits and none of them is a five-hour one.
- Copilot quota data could not be checked live: the account available had no Copilot access. The quota shape rests on samples from September 2026, and GitHub's move to billing by AI credits may have changed the names used. GitHub's documented billing endpoints are not a substitute: they cover only plans bought by the user, report usage without allowance or reset, and likely need a token that `gh auth login` does not give.
- The program was run against the real vendors on macOS (Apple silicon) only. On the other platforms it is tested with stand-ins for the vendors' clients; [installation](installation.md#tested-systems) lists the systems.

## API credit balances

The [OpenRouter read](providers.md#openrouter) was tested with synthetic data and local servers. We made no live OpenRouter requests. The time shown is when nokori retrieved the answer. OpenRouter gives no timestamp here for the latest transaction.

Both account totals must be nonnegative JSON numbers. nokori accepts numeric literals up to 128 bytes, with up to 40 coefficient digits after leading zeroes and an effective decimal exponent from −30 through 30. For example, `1.2e-29` has coefficient 12 and exponent −30. These defensive bounds apply to every number in the response. A missing total, a duplicate field in the envelope or its `data` object, or inconsistent currency or units gives `protocol_error`.

For [OpenAI and Claude subscription grants](providers.md#subscription-api-grants), nokori has no supported way to retrieve a balance. It cannot tell whether you qualify, claimed the benefit or spent it.

## Vendor interfaces

- The Copilot endpoint and Claude's usage endpoint are not documented by their vendors and may change.
- `claude auth status` is a run of Claude Code; reading its program suggests that it may be counted in Claude Code's own usage statistics. This is a reading of the program, not a measurement.
- Claude windows need an unexpired stored login. nokori never refreshes it: after a long idle time, open Claude Code once.

## Spend

- Converted currencies for Enterprise spend: USD, EUR, GBP, CAD, AUD, NZD, CHF, SEK, NOK, DKK, SGD, HKD, CNY, INR (two decimals) and JPY, KRW (none). Spend in any other currency is shown as `unknown` (`unsupported_currency`). Console cost is in US dollars only. The local budget is in US dollars.
- Console cost counts usage attributed to the person: their personal keys and their Claude Code sign-ins. Usage through a legacy workspace key, which is not linked to a person, is not counted as anyone's personal spend.
- The Admin API is not available to organizations on the claude.ai Team plan; an individual Console account must first set up an organization to create an Admin key; Console cost is not available under HIPAA readiness; the Enterprise spend limits answer that a Console organization is not supported (nokori then advises `mode = "console"`).

## Processes

When nokori itself is killed, it cannot stop the programs it started; a program that leaves its process group is not stopped either.

For how old a value can be, and how soon a changed login shows, see [cache and freshness](cache.md).
