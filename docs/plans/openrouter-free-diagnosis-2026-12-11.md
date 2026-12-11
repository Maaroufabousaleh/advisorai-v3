# OpenRouter free-tier 429 diagnosis (2026-12-11)

Status: **diagnosis complete; no model inference was spent by this probe.**
Account daily quota and our-side concurrency are excluded as the cause of
the recorded 429s. The leading cause is free-pool / upstream-provider
admission (per-model capacity), not this account. The one piece of
evidence that would make the sub-cause exact — the `X-RateLimit-*`
response headers and provider-error fields on the 429s — was never
recorded by our gateway path (see §4), so that distinction is stated
with confidence levels rather than asserted.

Probe method: read-only `GET`s only, credentials resolved in-process via
`CredentialResolver` scope `DIRECT_LLM` (`ADVISORAI_LLM_API_KEY`, name
only), `secrets.env` parsed never sourced, no secret values in this
document, no purchases, no chat completions. Probe time
`2026-12-11T19:02Z`.

## 1. Account allowance (numbers only, from `GET /api/v1/auth/key`)

| Field | Value | Meaning |
|---|---|---|
| `is_free_tier` | `false` | Account has purchased credits before |
| `free_model_daily_requests.limit` | **1000/day** | Free-model tier for credited accounts (≥10 credits purchased, per [limits docs](https://openrouter.ai/docs/api_reference/limits)) |
| `free_model_daily_requests.used` | 7 | Free requests recorded so far today (UTC) at probe time |
| `free_model_daily_requests.remaining` | **993** | Free requests left today |
| `limit` / `limit_reset` | $1 / monthly | **Per-key** credit cap on this key (balance protection, see §5) |
| `limit_remaining` | $1 | Per-key cap remaining; this is the key cap, **not** the account balance |
| `usage` (all time) | $0.0028 | All-time billed on this key |
| `usage_daily` / `usage_weekly` / `usage_monthly` | $0 / $0 / $0 | Current windows |
| `effective_budget` | $1 monthly key limit, $0 spent, resets 2027-01-01Z | The budget that would block first |
| Deprecated `rate_limit` | requests −1, interval 10s, "safe to ignore" | Not an enforced limit |

Owner-reported account fact (not exposed by `/auth/key`, which does not
return account balance): ~$10 of credits purchased last year, ~$8
remaining. `[INFERENCE]` The API-confirmed 1000/day tier corroborates a
credited account at or above the ≥9–10 credit threshold in the docs
table; the exact remaining balance is owner-reported only.

Configured route (non-secret names, presence only): provider
`openrouter`, model **`openrouter/free`** (the Free Models Router), base
host `openrouter.ai`. So our gateway was not pinned to one model: the
router selects a free model/provider per request, which is why the two
successful calls resolved to different dated Nvidia `:free` snapshots.

## 2. Free catalogue (`GET /api/v1/models?output=modality=text`, pricing prompt = completion = 0)

435 text models returned; **14 priced at exactly zero** at probe time.
`permaslug` was `null`/absent for every entry in this response shape.
All rows below are $0/$0 prompt/completion.

| # | Model id | Context | Tools | Structured outputs | Notes |
|---|---|---|---|---|---|
| 1 | `openrouter/free` (router) | 200,000 | yes | yes | Configured route; falls back **only to other free models** |
| 2 | `meta/muse-ember-1.1:free` | 1,048,576 | yes | yes | Largest context; multimodal inputs |
| 3 | `nvidia/nemotron-3.5-super-vl:free` | 1,000,000 | yes | yes | Undated successor of the dated snapshot that served smoke attempt 5 |
| 4 | `liquid/lfm-3-1.7b:free` | 262,144 | yes | yes | Text-only; small/fast class |
| 5 | `scaledown/toolcall:free` | 1,000,000 | yes | no (no `response_format`) | Tools-only parameter set |
| 6 | `nvidia/nemotron-3.5-lightning:free` | 1,000,000 | yes | no | Reasoning-capable |
| 7 | `nvidia/nemotron-3-ultra-550b-a55b:free` | 1,000,000 | yes | no | Undated successor of the dated snapshot that served council attempt 2; reasoning model (the `blank_content`/`length` failures came from this family, see council evidence) |
| 8 | `~recursive/flint-latest:free` | 262,144 | yes | no (`response_format` yes) | Alias-style slug |
| 9 | `recursive/flint-v1.1:free` | 262,144 | yes | no (`response_format` yes) | |
| 10 | `google/gemma-4-26b-a4b-it:free` | 262,144 | yes | no (`response_format` yes) | |
| 11 | `google/gemma-4-31b-it:free` | 262,144 | yes | no (`response_format` yes) | |
| 12 | `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` | 256,000 | yes | no | Multimodal-input reasoning model |
| 13 | `google/lyria-3-pro-preview` | 1,048,576 | no | no | **Exclude for council text use:** output modality is text+audio, no tools |
| 14 | `google/lyria-3-clip-preview` | 1,048,576 | no | no | **Exclude:** as above |

For structured-output council roles the usable free set today is rows
1–4 only (`structured_outputs` in `supported_parameters`). Rows 5–12
support tools but not `structured_outputs`; the TEXT-mode + caller-side
JSON extraction path (PR #279, smoke attempts 4–5) is what makes them
usable at all.

Catalogue churn note: the two dated snapshots that actually served our
successful calls (`nvidia/nemotron-3.5-super-vl-20261015:free`,
`nvidia/nemotron-3-ultra-550b-a55b-20260604:free`) are **not** in the
current catalogue — the router rotates snapshots. Any pinned allowlist
must be revalidated against `/models` at preflight, not assumed stable.

## 3. Cause assessment for the recorded 429s

Recorded failures (from `i2-real-model-smoke-evidence-2026-12-11.md`
attempt 4 and `i2-real-council-evidence-2026-12-11.md` attempts 1–2):
fast `http_429` at 545/351/333 ms (council 1), 481 ms (smoke 4), 426/365 ms
(council 2); successes interleaved (smoke 5 after a 490 s backoff;
council call 3 in attempt 2 after spaced calls, a different role each
run). All through the configured `openrouter/free` router, $0.00 billed.

| Candidate cause | Verdict | Evidence |
|---|---|---|
| Account daily free quota (1000/day) | **Excluded — high confidence** | `free_model_daily_requests` = 7 used / 993 remaining at probe; failure days made <10 calls total. 429s occurred with ~99% of daily quota unused. |
| Account per-minute free limit (20/min) | **Excluded — high confidence** | Council attempt 2 spaced calls ≥90 s apart (assignment record: 180 s spacing) and still got 426/365 ms 429s; ≤4 calls per run cannot reach 20/min. |
| Credit / per-key budget exhaustion | **Excluded — high confidence** | Failures were HTTP 429, not the docs' 402 (credits) or 403 (budgets); billed $0.00; per-key $1 budget shows $0 spent this month. |
| Our-side concurrency | **Excluded as primary cause — high confidence** | Smoke attempt 4 was a single call and still 429'd in 481 ms; council runs are sequential with spacing, not parallel bursts. |
| Free-pool / per-model provider capacity admission | **Leading cause — moderate-high confidence** | Fast-fail latency (≤545 ms, before response parsing) is an admission/pre-check rejection, not generation timeout; success arrived only after long backoff (490 s smoke; spaced call 3 council) with the *same* config; docs state capacity is governed globally per model ("different rate limits for different models… share the load that way") and that 429 also comes from the upstream provider at capacity, with fallback rotation changing the outcome. Interleaved success on a later call with a different resolved model fits per-model/provider load, not an account counter. |
| OpenRouter platform free-tier 429 (vs provider-side 429) | **Unresolved sub-cause** | Docs: platform-generated 429s carry `X-RateLimit-Limit/Remaining/Reset`; provider 429s carry `error.metadata.provider_code`. Our recorded evidence captured neither (see §4), so we cannot split platform vs provider from existing records. This does not change the routing fix. |

## 4. Our gateway code path (`src/advisorai/integrations/llm.py`)

What it does today:

- Retries only HTTP 429/503, at most `min(budget.maximum_attempts, 3)`
  attempts total (`llm.py:139`, `:212`); `no_cross_provider_fallback=True`
  on the failure path.
- `_retry_delay` (`llm.py:1305-1312`): honors `Retry-After` but **caps it
  at 60 s** (`_retry_after_seconds`, `llm.py:1286-1303`, also caps HTTP-date
  form at 60 s); otherwise exponential base 0.25 s × 2^(n−1) capped at 8 s
  plus ≤25% jitter. In-gateway retries therefore fire within seconds —
  far inside the 180–490 s recovery window the evidence shows free-pool
  admission actually needs.
- `_failure_metadata` (`llm.py:1156-1262`) *does* whitelist
  `provider_code`, `provider_name`, `resolved_model`, `limit_source`,
  `is_byok`, `attempted_endpoints`, and `retry_after_seconds` from the
  error body — but the smoke/council evidence summaries recorded only
  `http_429`/status/latency, so none of those fields survive into the
  durable record.
- **No `X-RateLimit-*` handling anywhere in `src/`** (grep: zero hits).
  The headers OpenRouter puts on platform 429s are never read or
  recorded — the exact gap that leaves §3's sub-cause unresolved.
- Only `Retry-After` is read from response headers; nothing else
  rate-limit-shaped is captured.

## 5. Balance protection (must never touch priced models)

Three independent guards already hold, and the routing fix must keep
all of them:

1. Configured model is the `openrouter/free` router, which per docs
   "falls back only to other free models" — a free-model 429 cannot
   cascade into a paid model through this route.
2. Per-key credit cap is **$1/month** (`limit_remaining` $1): even a
   hypothetical paid route on this key would stop at $1 for the month,
   well under the ~$8 owner-reported account balance.
3. Gateway budgets in both evidence scripts capped billed cost at
   $0.10/call and recorded $0.00 actual.

Rules for any implementer change: never list a priced model in a
`models` fallback array (docs warn fallbacks from a `:free` entry to a
paid entry are billed); any fallback/rotation list must contain
pricing-zero ids only, verified against `/models` at preflight;
keep `allow_fallbacks` scoped to that free list.

## 6. Recommended routing parameters (for the implementer)

| Parameter | Recommended value | Rationale |
|---|---|---|
| Concurrency | **1** in-flight free-model call (unchanged) | Sequential evidence base; removes self-burst entirely |
| Inter-call spacing | **≥180 s** between network-attempt starts on the free pool | Council attempt 2 succeeded on call 3 under spacing; 90 s alone did not cure admission |
| 429 backoff (per specialist) | Honor `Retry-After` **uncapped up to the call deadline** (raise the 60 s cap in `_retry_after_seconds`/`_retry_delay`, recording the raw value); absent the header use **60 s → 180 s → 490 s** (≈×3), max 3 attempts | Matches observed recoveries (490 s smoke success); current ≤8 s exponential is ~60× too fast for this failure mode |
| Rotation on repeated 429 | Rotate within the pricing-zero, tools-capable set: `openrouter/free` → `meta/muse-ember-1.1:free` → `nvidia/nemotron-3.5-super-vl:free` → `liquid/lfm-3-1.7b:free` (structured-capable four), then tools-only rows if TEXT-mode extraction is in use | Per-model capacity is the bottleneck (docs: share load across models); rotation changes the saturated pool instead of re-hitting it |
| Preflight (before any council run) | `GET /auth/key`: require `free_model_daily_requests.remaining` ≥ planned calls; `GET /models`: verify every allowlisted id still exists with pricing prompt = completion = 0 | Snapshot churn observed (§2); daily quota is account-wide across models |
| 429 telemetry (code change) | Record whitelisted `X-RateLimit-Limit/Remaining/Reset` (numeric), `provider_code`, `provider_name`, `limit_source`, raw `Retry-After` into attempt metadata on every 429 | Closes the §3 unresolved sub-cause on the next occurrence; metadata only, no bodies/headers wholesale |
| Deadline interplay | Per-call budget must exceed worst-case backoff (60+180+490 ≈ 730 s) *or* return a typed partial quickly and let the caller schedule the next specialist ≥180 s later | Current 90 s generation budget cannot contain an honest 490 s backoff; pick one deliberately, do not let `delay >= remaining` silently convert 429 into deadline_exhausted |

Expected effect: a 4-role council on the free pool becomes a
~15–40 minute spaced run with typed partials still possible, instead
of four fast 429s. If the owner wants council latency back, that is
the paid-route decision (owner packet), not a retry-tuning outcome.

## 7. What this probe did not do

No chat completions (zero inference spend; the optional single tiny
header-inspection completion was unnecessary — `/auth/key` and
`/models` answered the allowance and catalogue questions, and the docs
answer the header-shape question). No purchases, no key changes, no
`src/` changes. Trading authority untouched.

Sources: OpenRouter docs — limits (`/docs/api_reference/limits`), free
variant `/docs/guides/routing/model-variants/free`; live
`GET /api/v1/auth/key` and `GET /api/v1/models?output=modality=text`
(2026-12-11T19:02Z); `docs/plans/i2-real-model-smoke-evidence-2026-12-11.md`;
`docs/plans/i2-real-council-evidence-2026-12-11.md`;
`src/advisorai/integrations/llm.py`; `src/advisorai/config/secrets.py`
(`DIRECT_LLM` scope).
