# Cost, cache, rate limits and budgets

## Credits per call

| Call | Credits |
| --- | --- |
| `flowda_account`, `flowda_regions`, `flowda_search_countries`, `flowda_search_languages` | 0 |
| `flowda_templates_list`, `flowda_templates_get` | 0, always (metadata; still written to the call log, at 0 credits) |
| `flowda_extract` | 1 on a cache hit; 1 / 3 / 5 on a miss, by the strategy used (`data.meta.strategy_used`: `X1` / `X2` / `X3`). **+3 when `formats` contains `json`**, so 4 / 6 / 8 |
| `flowda_template` | the template's own price, read from `flowda_templates_get`: `credits` on success, `not_found_credits` when the target does not exist or the result is empty (`outputs: null`), 0 when the run failed (500 / `16000`). `amazon_product_search` with `extract_details: true` adds `item_credits` for every item whose details came back, with no cap. See [Templates](#templates-flowda_template) |
| `flowda_search` | per returned result; 0 when nothing is returned. Inline extraction (`extract_content: true`) is billed as well; `data.credits_used` is the total |
| `flowda_map` | by discovery volume; `data.credits_used` reports the charge and is absent when nothing was billed |
| watch tools | about 1 credit per call; `flowda_watch_run_check` is a real fetch at 1 / 3 / 5, and 0 when the fetch failed |

A **failed** call costs nothing: a platform failure (HTTP 200 with `data.success: false`,
for example `TARGET_NO_CONTENT`) and a rejected or timed-out request carry no
`credits_used` — and should a failed result still carry one, it is not charged either
(this holds for every capability). The exception is a JSON extraction that succeeded
with `outputs.json: null` — that is a success and is billed like any other JSON
extraction — and likewise a template run whose target does not exist or whose result
is empty (`outputs: null`), billed at the template's `not_found_credits`. A failed
template run is not a 200 at all: it answers 500 / `16000` and costs nothing.

`data.credits_used` in the result is the truth for what this call cost — read it back to
the user instead of quoting an estimate. For most billed calls the gateway pre-charges
an estimate of 1 credit to reserve quota; the estimate is not the charge. A template
run has no fixed MCP estimate (its price is only known once it has run): a successful
run is billed its `credits_used` and a failed one nothing. The `/v1` gateway still
counts each run against the key's daily quota (when one is set) and, as its
configuration says, holds balance for it while it runs — a run with `extract_details`
holds the amount of its start threshold (see [Templates](#templates-flowda_template)).
The zero-cost template catalogue reads are not pre-charged.

The extract JSON surcharge is **3 credits, once per call**, added whenever `formats`
contains `json`: 1 + 3 = 4 on a cache hit, and 4 / 6 / 8 when the strategy is `X1` /
`X2` / `X3`. It is charged as soon as the page has been fetched, so a JSON extraction
that produced nothing (`outputs.json: null` with a `data.warning`) costs exactly as
much as a successful one. A cache hit does not avoid the surcharge: the same page
costs 4 credits whether it came from a snapshot or from a fresh fetch at `X1`.

## Templates (`flowda_template`)

There is no flat template price. Each template carries its own prices in the
catalogue — `credits` for a success, `not_found_credits` when the target does not exist
or the result is empty and, on templates with per-item details, `item_credits` — and `flowda_templates_get` is
the place to read them before every run. Prices differ per template and can change;
never quote one from memory. The result's `credits_used` is the charge.

- **Per-item details** (`amazon_product_search` with `extract_details: true`):
  `credits` for the list plus `item_credits` for every item whose details came back
  (`data.meta.details.succeeded`). Items whose details failed, timed out or were
  skipped are free, and so are the data source's own retries. The number of items is
  **not capped**, so the cost has no fixed maximum. One `timeout_ms` (1000–120000,
  default 60000) covers the list and every lookup: a lookup that fails or times out on
  its own before then only leaves that item's `detail` as `null`, but if lookups are
  still pending when the run reaches `timeout_ms`, the whole run fails with 500 /
  `16000` and nothing is charged — say so; a new run is a new billed call, so state
  the cost again (a larger `timeout_ms` or no `extract_details` makes it likelier to finish).
- **Start threshold**: such a call starts only when the available credits — the
  balance minus what your own in-flight calls hold — reach a start threshold that
  flowda derives from its operating configuration. Below it the call is refused with
  402 / `13003` (the balance itself is short; `details` says only this call with
  `extract_details` was refused and calls without it are not affected) or 429 /
  `13000` with `Retry-After` (in-flight calls hold the balance). When flowda cannot
  complete this check — its credit store is briefly unavailable — the call is refused
  with 503 / `16010` and `Retry-After` (usually 3 seconds) instead: not a low balance
  and not a bad input, so retry after that delay. In all three cases nothing reaches
  the data source and nothing is charged. The threshold is not a cap: a call that
  starts is charged its actual `credits_used`, which can exceed it and take the
  balance below zero.
- Calls without `extract_details` only need a positive balance, like extract; the
  threshold and its 402 / 429 / 503 refusals do not apply to them. (Any call, with or
  without `extract_details`, can still get 503 / `16010` from flowda's risk gate or
  account-state check, without `Retry-After` — see [errors.md](errors.md).)
- A failed run (500 / `16000`), a rejected request (400 / 404 — including the removed
  `url` / `region` inputs), a 429 and a 503 cost 0; so would a result with
  `data.success: false`, even if it showed a `credits_used`.

## Free calls

Six calls cost 0 credits: the four read-only tools (`flowda_account`,
`flowda_regions`, `flowda_search_countries`, `flowda_search_languages`) and the two
template-catalogue reads (`flowda_templates_list`, `flowda_templates_get`). The three
dictionaries need no API key at all. These are the only calls that are always safe to
repeat (see [errors.md](errors.md)); they are still recorded in the account's call log.

## Cache behaviour (extract)

- `max_age_ms` defaults to `172800000` (48 hours): a platform snapshot younger than that
  is reused and costs 1 credit (`data.meta.cache_hit: true`).
- `max_age_ms: 0` forces a fresh fetch, so it costs the miss price.
- Sending your own `headers` **never** reads the snapshot cache and leaves the target
  URL marked for 48 hours. Do not send `headers` for private pages the user does not
  want re-fetched, and do not send them just to tweak a request.
- The inline extraction in `flowda_search` follows the same `max_age_ms` rule.

## Rate limits

| Bucket | Limit |
| --- | --- |
| One API key | 5 requests/s, burst 10 |
| One user (shared across that user's keys and IPs) | 20 requests/s, burst 40 |

Over the limit is HTTP 429, code `13000`, with `Retry-After`; the tool result carries
`retry_after`. Back off for that time and reduce concurrency. A fetch-service limit
arrives as 429 code `16003` instead — reduce concurrency, and remember the fetch may
have been attempted, so do not retry a billed call blindly. Templates never get
`16003`: a data source limit on a template run is 500 / `16000`, not charged.

MCP adds no rate limiting of its own: rps, quota and concurrency policy are decided by
`/v1`, and a 429 is passed through unchanged.

## Daily quota

- Code `13002` (HTTP 402) means the key's daily credit quota is exhausted; it resets at
  UTC midnight. `details` shows the limit.
- `flowda_account` reports `daily_credit_quota`; `0` means unlimited.
- Code `13003` (HTTP 402) means the account's credits are exhausted until the period
  in `X-Credits-Period-End` ends; `details` says so. A template run with
  `extract_details` also gets `13003` when the available credits are below its start
  threshold; then `details` says only that run was refused, and calls without
  `extract_details` still go through (see [Templates](#templates-flowda_template)).
- Code `16004` (402) is different: the *fetch service* has no credits left. Topping up
  is a flowda-side action — retrying cannot help.

## Request budgets per route

The gateway allows each route a fixed budget, below. A call that exceeds its budget
surfaces as a timeout; the fetch may already have run, so treat the outcome as unknown
and do not retry. The platform's own `timeout_ms` can be lower than the route budget.

| Budget | Tools |
| --- | --- |
| 10s | `flowda_account`, `flowda_regions`, `flowda_search_countries`, `flowda_search_languages` |
| 30s | `flowda_templates_list`, `flowda_templates_get`, and every watch tool except `flowda_watch_run_check` |
| 60s | `flowda_search` |
| 70s | `flowda_watch_run_check` |
| 130s | `flowda_extract`, `flowda_template`, `flowda_map` |

A platform failure (`data.success: false`) costs 0 credits on every capability —
`flowda_template`, `flowda_watch_run_check`, `flowda_extract`, `flowda_search` and
`flowda_map` alike. A timeout is not a guarantee that nothing ran:
there is no idempotency key.

## MCP-side limits

- **Request size** 256 KB; a larger body is rejected by the transport.
- **Result size** 200 KB. Beyond it the tool truncates the largest string field at a
  UTF-8 boundary and adds an explicit `truncated` marker (`field`, `original_bytes`,
  `limit_bytes`, `note`); if the payload is still too large, `data` is dropped and the
  marker explains why. Never treat a truncated result as the whole content — narrow the
  request.
- **In-flight memory guard**: when the configured in-flight cap is reached, the
  gateway answers 503 with `Retry-After: 1`. That is a local memory guard, **not** a
  quota, and it is not logged by `/v1`; do not report it as a billing limit.
- **No result cache**: a cached result would hide whether the call was billed.
- **No automatic retries on billed operations.** The six zero-cost GETs retry once
  after a transport error — never after a timeout and never after an HTTP response.
  Redirects are not followed (a 3xx is reported as an upstream failure).
- **Long calls**: `flowda_extract`'s `timeout_ms` defaults to 30000 here (platform
  default 60000, maximum 120000) because most clients abort at 60s; raise it
  deliberately for slow sites. When the client sends a progress token, the gateway
  emits progress notifications every 10s. A template run lasts at most its
  `timeout_ms` (default 60000, the value `flowda_templates_get` reports; a run may send
  its own, up to 120000); a client that gives up earlier leaves a run that may still
  finish and be billed — do not run it again.

## Cost discipline for an agent

1. **List before you run.** `flowda_templates_list` and `flowda_templates_get` are free
   and carry each template's price. Read the schema and the price first.
2. **Don't loop over the same URL.** Every extract is billed, even a repeat that hits
   the cache (1 credit). One call, then work with the result.
3. **Prefer the cache.** Leave `max_age_ms` at its default unless the user needs
   freshness, and do not send `headers` unless the target truly needs them.
4. **Don't fan out.** `flowda_map` can return thousands of URLs and each extract costs
   1–5 credits (4–8 with `json`); map, then extract only the URLs the user asked about,
   and tell them the size of the list before fetching many pages.
5. **Budget a search.** `max_results` is an upper bound — keep it small, and add
   `extract_content: true` only when the content of the results is what the user wants.
6. **Check free dictionaries, not the paid endpoint.** A wrong `country`/`language`
   value is caught by a free lookup, not by a rejected paid call.
7. **State the cost before every billed call.** A template run costs the prices
   `flowda_templates_get` reports, and `amazon_product_search` with `extract_details`
   adds a per-item charge with no cap; a watch job bills per check (an hourly interval
   means roughly 24 checks a day, each around 1 credit), so state both the per-check
   cost and the expected daily spend before creating one.
   See [watch-lifecycle.md](watch-lifecycle.md).
8. **Never retry a billed call.** A retry is a second charge; report the `request_id`
   and send the user to the console Logs.
