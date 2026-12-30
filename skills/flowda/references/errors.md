# Errors: envelope codes, platform codes, and how to word a failure

Two layers can fail, and you must check both:

1. **The flowda envelope** — non-zero `code` with an HTTP status (401/402/403/404/405/
   409/429/500/503). The tool returns `ok: false` with `code`, `message`,
   `request_id`, and `details` for the codes marked below. Read the `code`, not the
   status: 500 covers `10000`, `14000`, `16000`, `16001` and `16009`. flowda itself
   does not answer 502 or 504; one of those comes from a proxy or CDN in front of it.
2. **The fetch platform** — HTTP 200, outer `code: 0`, but `data.success: false` with a
   platform `code` (`TARGET_…`, `UNKNOWN_ERROR`, …). This is a failure, not a
   successful fetch. (Templates never fail this way: a failed run is 500 / `16000`.)

A 2xx capability response **without** `data.success` is also treated as a failure by
the MCP layer: that shape means a proxy, a misrouted base URL or a dropped body.
Only `flowda_account` and the three dictionaries legitimately omit the field.

## Envelope codes (complete)

| Code | HTTP | Meaning | What you must do | Retry? |
| --- | --- | --- | --- | --- |
| `10000` | 500 | Internal error on flowda's side | Report it with the `request_id`; contact flowda if it persists | Transient, but never blind — see the note below |
| `11000` | 400 | Invalid request (our validation) | Fix the fields named in `details`; do not repeat the call unchanged | No |
| `11004` | 404 | Not found | Check the path/id, and that a job or check belongs to this account. For `flowda_templates_get` / `flowda_template` it means the template does not exist or was withdrawn — re-read `flowda_templates_list`. If **every** `/v1` route 404s, the operator has switched the developer surface off — there is nothing to retry | No |
| `11005` | 405 | Method not allowed | Use the documented method (the tools already do) | No |
| `12001` | 401 | Authentication required | No credential was sent: configure an API key in the MCP client | No |
| `12002` | 401 | Invalid or expired session token | Sign in again; for MCP use an API key instead of a session | No |
| `12003` | 403 | Forbidden | Account disabled, or a console write request failed its origin check | No |
| `12014` | 401 | API key invalid, revoked or expired | Check and rotate the key in the console | No |
| `12015` | 403 | API key lacks this endpoint's scope | Add the scope named in `data.required_scope`; the key itself is valid. See [scopes.md](scopes.md) | No — fix the grant |
| `13000` | 429 | Rate limit exceeded — or, for a template run with `extract_details`, the credits it needs are held by your own calls still in flight | Back off for the `Retry-After` time, then retry; reduce concurrency | Yes, after `Retry-After` |
| `13002` | 402 | Daily quota exhausted | Stop for the day; the quota resets at UTC midnight. `details` shows the limit | No — not until the next UTC day |
| `13003` | 402 | Credits exhausted — or, for a template run with `extract_details`, the available credits are below its start threshold | Tell the user; `details` gives the balance and when the period ends (`X-Credits-Period-End`). Below the start threshold, `details` says only this run with `extract_details` was refused: calls without `extract_details` are not affected, so the same run without it may still go through | No — nothing ran |
| `14000` | 500 | Storage unavailable | Report it; contact flowda if it persists | Transient, but never blind |
| `16000` | 500 | The fetch service failed. For a template run it is every data-source failure (also its rate limit or quota), a result that failed the template's check, and a run that reached its `timeout_ms` — with `extract_details`, also lookups still pending at that deadline; no `details`, no `Retry-After`, and not charged | Report it with the `request_id`. A template run can be offered again later as a new billed run (state the cost again); with `extract_details`, a larger `timeout_ms` (up to 120000) or no details makes it likelier to finish | Transient, but never blind |
| `16001` | 500 | The fetch service did not answer in time; no `details`, no `Retry-After`, and not charged | Report it with the `request_id`: nothing was charged, but the fetch may still have run on the data source's side, so offer a new call later as a new billed call (state the cost again) instead of repeating it at once | Transient, but never blind |
| `16002` | 400 | The fetch service rejected the request | Fix what `details` names. For extract: `EXTRACTION_SELECTION_EMPTY` (`exclude_tags` removed all body text) or `EXTRACTION_OUTPUT_TOO_LARGE` (reduce `formats`); for `formats: ["json"]` also `JSON_OPTIONS_MISSING` (`json_options` omitted, or neither `schema` nor `prompt` had content) and `JSON_SCHEMA_INVALID` (the schema was rejected — the message names the position). For templates: the input does not fit the template's `params_schema` — `details` names the field, for example `The request body is invalid(asin).`; the removed `url` and `region` inputs, `type`, an explicit `null` and a duplicate key are rejected the same way | No — fix the request |
| `16003` | 429 | The fetch service is rate limiting (not on template runs: there it is 500 / `16000`) | Reduce concurrency and back off. The fetch may have been attempted, so confirm before retrying a billed call | Transient, but never blind |
| `16004` | 402 | The fetch service has no credits left | Contact flowda to top up; retrying cannot help | No |
| `16005` | 503 | The fetch service is unreachable | Report it with the `request_id` | Transient, but never blind |
| `16006` | 400 | `webhook_url` rejected | Fix the URL: it must be a public host on port 80 or 443 (production requires https); `details` explains. Or omit `webhook_url` and poll instead. See [watch-lifecycle.md](watch-lifecycle.md) | No |
| `16007` | 401 | Webhook signature invalid | Only returned on the platform callback endpoint, not by a tool call: report it to flowda | No |
| `16008` | 409 | Conflicts with the job's current state | `details` names the conflict (for example `JOB_PAUSED`, or a check already running). Resume the job or wait; repeating the same call fails again | No |
| `16009` | 500 | Configuration problem on flowda's side | Contact flowda. Retrying will not help, and it is **not** your API key | No |
| `16010` | 503 | The request gate is temporarily unavailable: flowda could not reach a dependency it checks before running a call — the risk gate or the account-state check (any route, no `Retry-After`), or the start-threshold credit check of a template run with `extract_details` (`Retry-After`, usually 3 seconds) | Not a low balance, not a bad input and not your key: nothing ran and nothing was charged. Retry the same call after `Retry-After` when it is present; without it, wait a few seconds and back off if it repeats | Yes — after `Retry-After`, or a short backoff |

`details` is present only for `11000`, `13002`, `13003`, `16002`, `16004`, `16006`
and `16008`. For `12015` the missing scope arrives in `data.required_scope` instead — that
is the only failure that carries `data`.

### Retryability, precisely

The API's own advice is "retry later" for `10000`, `14000`, `16000`, `16001`,
`16005` and `16010`, "reduce concurrency and retry" for `16003`, and "back off using
`Retry-After`" for `13000`. A failed call is not charged — the API documents `16000`
and `16001` as not billed — but there is no idempotency key, and a `16xxx` code
(except `16010`, flowda's own gate refusing before anything ran) comes from the fetch
service, which may already have run the fetch: a repeat is a new call, billed again
when it succeeds. A timeout **without** an envelope is different: the tool call or the
connection gave up before flowda answered, so that call may still finish and be
billed. So:

- **Never retry a billed call in the same turn.** Report the code and the
  `request_id`, say that an error envelope (such as `16001`) means nothing was charged
  while a timeout without one leaves it unknown, and tell the user to check the
  console Logs.
- **Safe to repeat:** `flowda_account`, `flowda_regions`, `flowda_search_countries`,
  `flowda_search_languages`, `flowda_templates_list`, `flowda_templates_get`.
- **Safe to retry after fixing the cause:** a scope refusal (`12015`, nothing ran), a
  request the fetch service rejected (`16002`, nothing ran), and a `429` (`13000`, the
  limiter refused the request) once `Retry-After` has passed, and a `503` `16010`
  (flowda's own gate refused it before anything ran) after `Retry-After` or, without
  that header, a short backoff.

## Platform codes (`data.code`)

The lists below are what each endpoint can currently produce; anything else is handled
like `UNKNOWN_ERROR`. Treat them all as failures and never present one as a fetch.

**extract**: `TARGET_TIMEOUT`, `TARGET_DNS_ERROR` (the host, or a redirect target,
could not be resolved), `TARGET_SSL_ERROR`, `TARGET_SITE_ERROR` (unreachable, redirect
loop, invalid redirect, non-routable address), `TARGET_ALL_ENGINES_FAILED` (every
retrieval engine failed, or the page has no readable content — a JavaScript-only page
also lands here: the documented remedy is to retry with `advanced_mode`),
`TARGET_NO_CONTENT` (the page was fetched but had nothing extractable — an empty shell, often a
client-rendered page whose text never appeared: try `advanced_mode`, `wait_for_ms`, or another URL),
`TARGET_UNSUPPORTED_FILE_TYPE` (a file type flowda does not deliver), `UNKNOWN_ERROR`.

A platform failure is **not billed**: the body carries no `credits_used` — and if one ever
shows up on a `data.success: false` result it is still not charged — so a failed call costs
nothing and there is nothing to check in the console. Do not tell the user to look for a charge.

A `json` extraction is the one place where "extracted nothing" is **not** an error: the
call is HTTP 200 with `data.success: true`, `data.outputs.json: null` and a
`data.warning` — `json_extraction_failed`, `json_missing_required_fields: <path>`,
`json_unverified_fields: <path>`, `json_list_may_be_incomplete` or
`json_input_truncated`. It is still billed, so report it as a partial result, quote the
warning, and never present it as a failed fetch or retry it as one. The two real
`json` rejections are the `16002` codes listed above; sending `json_options` without
`json` in `formats` is rejected the same way — `16002`, with
`The request body is invalid(body.json_options)` in `details`, and nothing is fetched or billed.

**template**: none. A template run never answers HTTP 200 with `data.success: false`:
a failure of the data source (including its rate limit or daily quota), a result that
fails the template's check before delivery, and a run that reaches its `timeout_ms`
all answer 500 / `16000` without `details`, and none of them is billed. A target that
does not exist, or a result with nothing in it, is **not** a failure: it is a success
with `outputs: null`, billed at the template's `not_found_credits`. With
`extract_details`, an item whose lookup failed or timed out on its own before the run's
deadline does not fail the run either: its `detail` is `null` and
`data.meta.details.failed[]` names a code per item (`INTERNAL_ERROR`,
`TARGET_NOT_FOUND`, `TARGET_TIMEOUT`, `ITEM_KEY_MISSING` or `ATTACH_CONFLICT`) — report
those as missing details, not as errors. But if lookups are still pending when the run
reaches its `timeout_ms`, the whole run fails with 500 / `16000`, uncharged.

**map**: `INVALID_REQUEST`, `INVALID_API_KEY`, `INSUFFICIENT_CREDITS`,
`RATE_LIMITED`, `INTERNAL_ERROR`, `TARGET_ALL_ENGINES_FAILED`, `TARGET_TIMEOUT`,
`UNKNOWN_ERROR`. `INSUFFICIENT_CREDITS` and `RATE_LIMITED` here are billing and rate
conditions, not a bad URL.

**search**: no per-call platform-code list is documented. A per-result extraction
failure is reported inside `data.outputs[].extract` (`success: false` with its own
`code`/`message`) and does not fail the call; a platform-level failure uses the same
`data` shape as every other capability.

**watch**: a past check carries its own failure code in `data.data.check.code` (for
example `TARGET_SITE_ERROR`, `INTERNAL_ERROR`) and its `message`; `flowda_watch_run_check`
reports a platform failure in the usual `data` shape. A non-empty check `error` field
means no baseline or diff was produced for that run — it does not by itself mean the
call failed.

## Two request identifiers

- The envelope `request_id` (`req_…`) is flowda's. Every result quotes it.
- `data.request_id` is the fetch platform's and matches the `X-Upstream-Request-Id`
  response header. The MCP result exposes it as `upstream_request_id`.
- For `flowda_map` the value inside `data` may be the fetch network's own identifier;
  `upstream_request_id` is the one to quote when tracing a single call.

Quote both in a support request; never invent one, and never rewrite one.

## How to word a failure to the user

- Name the **platform code** when the fetch service produced it, and the envelope code
  when flowda rejected the call. Do not translate either into a guess.
- Always include the `request_id` (and the `upstream_request_id` when present).
- Never claim success, never say the page was fetched, and never fill the gap with
  content you assume is on the page.
- Say what is safe next: check the console Logs, fix the scope/key, fix the request, or
  wait for the next UTC day.

Examples:

> Could not retrieve `https://example.com/pricing`: the fetch service reported
> `TARGET_DNS_ERROR` ("The target host could not be resolved."). This is a failure on
> the target side, not your key. `request_id` `req_a1b2…`. Retrying would be a new
> billed call, so check the console Logs first.

> Your API key is valid but does not carry the `map` scope (`12015`,
> `request_id` `req_…`). Add the `map` scope in the console and the call can be
> retried — the refused call did not run.

> The request was rejected before running (`16002`): "The request body is
> invalid(url)." — `walmart_product_details` no longer takes a link: send the digits at
> the end of the `/ip/…` URL as `product_id` (a string) and the ZIP code as `zipcode`.
> Nothing ran and nothing was charged, so fix the input and call again.

> The JSON extraction of `https://example.com/products/widget` found nothing
> (`json_extraction_failed`). The API reports that as a success: the page was fetched,
> the call was billed, `request_id` `req_…`. So this is not a failure to retry blindly —
> if the data matters, narrow the schema or the prompt first, and say that the next
> call is billed again.
