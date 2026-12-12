# Gemini / Gemma direct-route verification (2026-12-11)

Status: **probe complete; live Google verification BLOCKED on a missing
key. No Google call was made, no quota was spent, and no billing was
enabled.** Presence booleans (verified), the docs-derived catalogue
picture (labelled as such), and the free-tier privacy verdict are
complete. Everything that needs a key — the live model catalogue, the
one tiny completion, and every quota number — is explicitly
**UNVERIFIED** below and must not be cited as measured fact.

Probe method: `CredentialResolver` in-process, in the style used by
`docs/plans/owner-configuration-packet-2026-12-11.md` §0 — the master
inventory at `/mnt/c/projects/advisorai-v3/secrets.env` was parsed,
never sourced, and only populated *names* were printed. No secret
value appears in this document, and none was printed by the probe. Docs
were fetched from official Google pages on 2026-12-11. Zero paid
calls; zero purchases.

## 1. Key presence (VERIFIED, by name only)

Code read from source (`src/advisorai/config/secrets.py`):

- `KNOWN_ENV_NAMES` includes both `GEMINI_API_KEY` (line 87) and
  `GOOGLE_API_KEY` (line 88).
- The only credential scope containing either name is `LITELLM`
  (lines 233–252: `GOOGLE_API_KEY` line 241, `GEMINI_API_KEY` line
  242, alongside `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`,
  `OPENROUTER_API_KEY`, etc.). `DIRECT_LLM` contains exactly one name
  (`ADVISORAI_LLM_API_KEY`) and cannot carry a Google key.
- API used: `CredentialResolver.from_env_file(Path(...))` (ctor takes
  the parsed mapping; `from_env_file` loads the safe template),
  `available_names(CredentialScope.LITELLM)` for names-only
  diagnostics, and `get(scope, name)` per name, which fail-closes for
  any name outside the requested scope. One scope per process; there
  is no "all secrets" operation.

Observed result (booleans only; this corroborates the owner packet
§0/§1.1 inventory of the same day):

| Name | Scope that may carry it | Present |
|---|---|---|
| `GOOGLE_API_KEY` | `LITELLM` | **absent** |
| `GEMINI_API_KEY` | `LITELLM` | **absent** |

`available_names(LITELLM)` returned exactly
`LITELLM_MASTER_KEY`, `LITELLM_SALT_KEY`, `OPENROUTER_API_KEY` — the
Google names are not secretly populated under another scope (no other
scope lists them). Consequence: steps 2–3 of the assignment
(live `GET /v1beta/models` catalogue and the one tiny
`gemma-4-31b-it` completion) **could not run**. No HTTP status,
latency, rate-limit/quota header, or `finishReason` exists for this
probe, and none is invented below. §5 gives the exact owner action
that unblocks them.

## 2. Model catalogue

### 2.1 Live catalogue (UNVERIFIED — not obtained)

`GET https://generativelanguage.googleapis.com/v1beta/models` with the
key in the `x-goog-api-key` header was **not executed** (no key).
Therefore `displayName`, `inputTokenLimit`, `outputTokenLimit`, and
`supportedGenerationMethods` from the live catalogue — for
`gemma-4-31b`, `gemma-4-26b`, `gemini-3.5-flash`, `gemini-3.1-flash`,
or any other free-looking Gemini/Gemma id — are **NOT VERIFIED**. Do
not pin a direct-Google allowlist from this document.

### 2.2 Docs-derived picture (official pages fetched 2026-12-11, UNVERIFIED live)

These are what Google's public docs say today; ids, limits, and free
availability must be re-checked against the live catalogue once a key
exists (§5.3).

| Target | Docs evidence | Caveat |
|---|---|---|
| Gemma 4 (incl. 31B, 26B A4B) | Pricing page "Gemma 4" table: Free tier = "Free of charge" for input, output, and context caching; Paid tier = "Not available" (there is no paid Gemini-API Gemma tier). Model card / get-started: 31B and 26B A4B have a 256K context window; Gemma 4 is open-weights (five sizes E2B/E4B/12B/26B A4B/31B). | Exact API ids (e.g. `gemma-4-31b-it` vs the OpenRouter `google/gemma-4-31b-it:free` seen in `openrouter-free-diagnosis-2026-12-11.md`) are **not confirmed** for the direct API. |
| `gemini-3.5-flash` | Dedicated model page exists: input token limit 1,048,576, output token limit 65,536. Free-of-charge tier is shown for the 3.5 Flash-Lite sibling on the pricing page. | Live free-tier availability for the bare non-Lite id is not confirmed without a key. |
| `gemini-3.1-flash` | No dedicated bare-id model page was found in the fetched docs; the listed text siblings are `gemini-3.1-flash-lite` (input 1,048,576, output 65,536, free of charge on pricing page) and `gemini-3.5-flash-lite` (same limits). | Treat bare `gemini-3.1-flash` as a **question for the live catalogue**, not an established direct-API id. |
| Other free-looking candidates | Pricing page structure: several Flash-Lite/Live/Image variants show "Free of charge" input/output. | Each needs individual live confirmation; image/live/TTS variants are not text-council candidates by default. |

Independent existing evidence (different route, not direct Google):
the OpenRouter free catalogue on 2026-12-11 listed
`google/gemma-4-31b-it:free` and `google/gemma-4-26b-a4b-it:free`
(262,144 context, tools yes, no structured outputs) — see
`docs/plans/openrouter-free-diagnosis-2026-12-11.md` §2. That proves
those ids exist *through OpenRouter's free pool*, under OpenRouter /
upstream-provider terms. It does not prove direct-API ids, limits, or
terms.

## 3. Quotas: verified vs claimed

| Claim | Source | Status |
|---|---|---|
| 14,400 requests/day for gemma-31b | Owner-reported allowance (assignment brief) | **UNVERIFIED.** No key, no response headers, and no matching figure was found in the fetched rate-limits/pricing docs. (Arithmetic note only: 14,400/day ≡ 10 RPM sustained — shape plausibility is not evidence.) |
| 16,000 TPM (tokens/min) | Owner-reported allowance (assignment brief) | **UNVERIFIED.** Same basis as above; no header or docs table corroborates it. |
| Live quota from `x-ratelimit-*` / quota headers on a tiny completion | Would require the §5 key + one completion | **NOT OBTAINED.** No completion was sent; no status/latency/`finishReason` exists. |
| Rate limits are per project (not per key), measured as RPM / TPM / RPD, RPD resets at midnight Pacific, vary by model and usage tier, are "not guaranteed", and the authoritative per-project numbers are shown in Google AI Studio (`aistudio.google.com/rate-limit`) | Official rate-limits doc, fetched 2026-12-11 | **VERIFIED as docs.** This is the correct verification surface once a key exists — read the dashboard (or headers on a live call), do not probe limits by burning quota. |
| Gemma 4 via the Gemini API is free-of-charge with no paid tier | Official pricing doc, fetched 2026-12-11 | **VERIFIED as docs.** |

Rule carried forward (same as the OpenRouter diagnosis §4/§6): when
the tiny completion is eventually run, record only whitelisted
numeric rate-limit/quota headers, HTTP status, latency, and
`finishReason` — never prompt text or credentials — and do **not**
burn quota probing where the ceiling is. If Google returns no
rate-limit headers on success/429, record that absence explicitly;
the AI Studio dashboard remains the quota source of truth.

## 4. Privacy verdict (VERIFIED from official terms)

Source: Gemini API Additional Terms of Service,
<https://ai.google.dev/gemini-api/terms> (effective March 23, 2026;
the page serves the AI Studio terms text).

- **Unpaid Services** (free AI Studio interaction and unpaid Gemini
  API quota): "Google uses the content you submit to the Services
  and any generated responses to provide, improve, and develop
  Google products and services and machine learning technologies,"
  and "**human reviewers may read, annotate, and process your API
  input and output**" (disconnected from account/key/project before
  review). Explicit instruction: "**Do not submit sensitive,
  confidential, or personal information to the Unpaid Services.**"
- The pricing page says the same thing in one line: Free tier =
  "Content used to improve our products"; Paid tier = "Content
  **not** used to improve our products."
- **Paid Services** (key in a Cloud project with an active billing
  account): Google does not use prompts/responses to improve its
  products, the Data Processing Addendum applies, and prompts are
  logged only for a limited period to detect prohibited-use
  violations and for legal disclosures.
- Regional exception in the terms: in the EEA, Switzerland, and the
  UK the paid-services data terms apply even to free AI Studio /
  unpaid quota. The owner should confirm which case applies to the
  project before relying on either reading; this probe makes no
  assumption about the owner's region.

**Verdict: confidential/proprietary material must NEVER go to a free
Gemini/Gemma route.** A free direct-Google route is admissible only
as `CONTRIBUTOR_PUBLIC` with `data_class=PUBLIC` — public-only,
zero price cap, no silent fallback, `reproducible=False` whenever
the actual model can vary (`docs/runbooks/model-gateway-policy.md`
route table and request contract; the same admission rule already
applied there to Muse Spark). `INTERNAL_SANITIZED`, `CONFIDENTIAL`,
`UNCLASSIFIED`, and anything portfolio/risk/strategy/broker/
execution-shaped stay off the free route regardless of quota. A paid
Google route would be a *separate* admission decision (verified
no-training/DPA terms, billing enabled by the owner) and is not
granted or recommended by this probe; no billing was enabled here.

One distinction worth keeping: **self-hosted Gemma weights are not
the Gemini API.** Gemma 4's open weights, run locally, send prompts
nowhere; the "used to improve our products" term above governs the
hosted Unpaid Services, not local inference. A local Gemma route
would still need its own gateway admission evidence (checkpoint,
host budget, licence) before any non-public data class — noted as a
possible future route, not approved by this document.

## 5. Owner action (key absent — exact config packet)

The coding agent adds no keys and enables no billing. The owner, in
one sitting:

1. **Create a free API key**: in Google AI Studio
   (<https://aistudio.google.com/apikey>) create a key in a
   **Free-tier project**. Do not enable Cloud Billing for this probe
   path — billing changes the data terms (§4) and is a separate
   owner decision; $0 is the budget here.
2. **Add exactly one name** to the master inventory
   `/mnt/c/projects/advisorai-v3/secrets.env` (the same file
   `CredentialResolver.from_env_file` parses; never `source` it):

   ```text
   GOOGLE_API_KEY=<the new key>
   ```

   `GOOGLE_API_KEY` is preferred. `GEMINI_API_KEY` is the only other
   name the `LITELLM` scope will carry (registry lines 241–242) —
   add the value under **one** of the two names only, never duplicate
   it into both. No other file, shell export, or `.env` copy.
3. **Verify presence (names only, prints no values):**

   ```bash
   PYTHONPATH=src .venv/bin/python -c "
   from pathlib import Path
   from advisorai.config import CredentialResolver, CredentialScope
   r = CredentialResolver.from_env_file(Path('/mnt/c/projects/advisorai-v3/secrets.env'))
   print(r.available_names(CredentialScope.LITELLM))"
   ```

   Expected: the tuple now also lists `GOOGLE_API_KEY`. If it does
   not, the assignment line lost its exact uppercase name or the file
   was not saved — fix the name line, do not work around it with
   exports.
4. **Re-run the live probe** (owner-run or owner-authorized agent run,
   key held only in-process in the `x-goog-api-key` header):
   `GET https://generativelanguage.googleapis.com/v1beta/models`;
   record ids matching `gemma-4-31b`, `gemma-4-26b`,
   `gemini-3.5-flash`, `gemini-3.1-flash` (plus any other
   free-looking Gemini/Gemma text model) with `displayName`,
   `inputTokenLimit`, `outputTokenLimit`,
   `supportedGenerationMethods`. Then exactly **one** tiny completion
   against `gemma-4-31b-it` *if listed* (prompt < 100 tokens,
   `maxOutputTokens=16`, temperature 0), recording only HTTP status,
   latency, whitelisted rate-limit/quota headers if present, and
   `finishReason`. Append the results to this document as a dated addendum separating verified from claimed — do not rewrite §2/§3 history.
5. **Read the quota of record in AI Studio**
   (<https://aistudio.google.com/rate-limit>) for the project/model
   and compare against the claimed 14,400/day and 16,000 TPM. Update
   §3's table with the dashboard values; keep the claims marked
   UNVERIFIED until then.

## 6. Routing implications

- **Today: no direct Google route exists.** Both Google names are
  absent from the only scope that could carry them (`LITELLM`), so
  no gateway profile may claim a direct Gemini/Gemma admission, and
  I2/I4 live-call evidence cannot come from Google until §5 is done.
- **If the free key is added:** the consumer process must request the
  single `LITELLM` scope (one scope per process, fail-closed) and
  the route must be configured `CONTRIBUTOR_PUBLIC` / `PUBLIC`-only
  per §4, with the actual model pinned, a zero price cap, and
  `allow_fallbacks` confined to reviewed public profiles. The
  existing OpenRouter free Gemma ids remain a *separate* route with
  their own terms/admission — direct-Google terms in §4 do not
  transfer to OpenRouter or vice versa.
- **Gemma structured-output caveat carries over:** the OpenRouter
  free Gemma rows reported tools but no `structured_outputs`; the
  TEXT-mode + caller-side JSON extraction path remains the fallback
  assumption until the live direct catalogue says otherwise.
- **No quota-based planning yet:** council sizing, spacing, or
  rotation parameters must not be derived from the unverified
  14,400/day / 16,000 TPM claims. Use the AI Studio dashboard numbers
  after §5.4–5.5.

## 7. Gateway-doc and roadmap notes

- `docs/runbooks/model-gateway-policy.md`: added a dated note (§
  "Google direct free route") recording the PUBLIC-only admission
  for free Gemini/Gemma and the terms URL, next to the existing
  contributor-admission rule.
- `docs/plans/native-first-integration-roadmap.md`: added a dated
  evidence note under "Dependencies and starting move" cross-linking
  this verification; no roadmap tick, status, or PASS claim changes.
- This probe changes no `src/` code, arms nothing, and grants no
  trading/paper authority.

Sources: `src/advisorai/config/secrets.py` (registry + resolver);
`docs/plans/owner-configuration-packet-2026-12-11.md` §0–§1;
`docs/plans/openrouter-free-diagnosis-2026-12-11.md` §2;
`docs/runbooks/model-gateway-policy.md`; Google official docs fetched
2026-12-11 — Gemini API Additional Terms of Service
(<https://ai.google.dev/gemini-api/terms>), pricing
(<https://ai.google.dev/gemini-api/docs/pricing>), rate limits
(<https://ai.google.dev/gemini-api/docs/rate-limits>), models
(<https://ai.google.dev/gemini-api/docs/models>), Gemma 4 model card
(<https://ai.google.dev/gemma/docs/core/model_card_4>).
