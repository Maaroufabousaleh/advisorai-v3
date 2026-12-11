# TradingAgents bull/bear bounded trial — I7 item 2 (2026-12-11)

Status: **BOUNDED TRIAL COMPLETED — bare upstream bull/bear nodes ran live
on the council packet, exactly 2 model calls, US$0.00. I7 stays OPEN**
(single synthetic-packet run; see §Comparison and §Limitations). No order
authority: output stops at the research artifact (no proposal was built).

Design executed exactly as pre-registered in
[tradingagents-surface-probe-2026-12-11.md](tradingagents-surface-probe-2026-12-11.md)
§Bounded-run. Machine evidence:
[`../evidence/tradingagents-trial-2026-12-11.json`](../evidence/tradingagents-trial-2026-12-11.json)
(schema `advisorai.tradingagents-trial/v1`).

## Provenance

| Item | Value |
|---|---|
| Upstream pin | TradingAgents Python `v0.7.1` @ `c4544913a14ed3df5f1ed7b9e8483270ce20682a` (Apache-2.0) |
| Source extract | `git archive` of that commit from `~/advisorai-external/tradingagents` into `/tmp/ta-trial-src` (clone left clean — verified `git status` empty after the run) |
| Isolated venv | `/tmp/ta-trial-venv` (Python 3.12.3), **303,880,007 bytes (~307 MiB)**; `tradingagents 0.7.1` + `pandas 3.1.2` inside it only. Shared AdvisorAI venv untouched (probe recorded its pandas/google-genai/certifi conflicts — isolated venv required) |
| Runner | `scripts/run_tradingagents_trial.py` (gate `ADVISORAI_RUN_NETWORK_TRADINGAGENTS=1`) |
| Worker sandbox | bubblewrap `--unshare-all --share-net --cap-drop ALL --clearenv`, read-only venv+src binds, writable `/sandbox` only |
| Proxy | host-side LiteLLM 1.113.2 on `127.0.0.1:52903`, ONE alias `ta-trial-free` → `openrouter/meta/muse-ember-1.1:free`, `num_retries: 0`; real key only in the proxy process via `CredentialResolver` scope `LITELLM` (by name, never sourced/printed) |
| Run window | 2026-12-11T20:48:25.950568+00:00 → 2026-12-11T20:49:18.891935+00:00 (worker wall 38.048 s) |

Sandbox choice (probe §4): bwrap with `--share-net` (Hermes-smoke posture),
**not** in-process — the env-scrub/filesystem assertions below need a real
child boundary. **Network-egress denial is NOT attested** (loopback share);
the compensating controls are that the bare nodes bind no tools (only
reachable network code is the chat client to the loopback counting proxy)
and the counting hard stop enforced host-side.

## Hard stop (N=2) — proven

- Design: Bull 1 + Bear 1 (`max_debate_rounds=1`), `llm_max_retries=0`
  worker-side and `num_retries: 0` proxy-side ⇒ exactly one HTTP request
  per node invoke.
- Counting poller: host tails the proxy log while the worker runs and
  kills the worker on the first `(N+1)`-th `POST /v1/chat/completions`
  access line. Observed: `posts_before_worker=0`,
  `proxy_completion_posts=2`,
  `counting_hard_stop.triggered=false` (poller armed, never fired —
  the run stayed inside the bound), `within_call_bound=true`.
- Proxy terminated in `finally` (`proxy_shutdown=true`); `/v1/models`
  readiness probes are not model calls and were not counted.

## Credential isolation — asserted

Child env reported by the worker itself (SHA-256 per value):

- `real_key_hash_present_in_child=false`
- `synthetic_key_hash_present_as_openai_compatible_key=true` (dummy
  `OPENAI_COMPATIBLE_API_KEY` only; no `OPENROUTER_API_KEY` /
  `ADVISORAI_LLM_API_KEY` names child-side)
- `expected_env_names_only=true` (9 set names + `LC_CTYPE`/`PWD` from
  bwrap/python), `unexpected_env_names=[]`
- `secret_values_absent_from_records=true` (evidence JSON + proxy log
  scanned for both real and synthetic values)

## Packet (identical to council, slot-mapping disclosed)

`frozen_packet()` texts verbatim (`src/advisorai/agents/pydantic_council.py`),
packet SHA-256 `f3198144f8b9d0d59a6f108e3af80f6f8aff1f3d8161548fe788b544bd757fa2`:

- `venue-tape`: "BTCUSDT last=65000 bid-ask spread nominal; tape complete for the window."
- `momentum-quant`: "20d momentum positive; realized volatility within its trailing band."
- `base-rate`: "Historical breakout base rate after similar momentum is only 45%."
- `risk-budget`: "Open risk budget allows a small starter size; stop distance defined at 1.5%."

Mapping (pre-registered in the probe, lossy-by-design): full packet →
`market_report` slot; sentiment/news/fundamentals slots empty (upstream
nodes render an explicit "never produced" marker — both debaters rightly
treated them as *unavailable*, not empty findings);
`instrument_context` = synthetic one-liner (BTCUSDT, packet hash, run
date); `asset_type="crypto"`. Hand-built `AgentState` — no
`TradingAgentsGraph`, hence no live analyst vendor fetches, no yfinance
identity lookup, no Memory-Log settlement invokes. Research Manager
excluded (register scope: bull/bear stage stops at the research artifact).

## Results (2 calls, both `finish_reason=stop`, US$0.00)

| Turn | Latency | Tokens | Text SHA-256 (prefix) |
|---|---|---|---|
| Bull | 16.417 s | 520 in / 2964 out (2272 reasoning) / 3484 total | `10a08e2777589a30` |
| Bear | 19.485 s | 1727 in / 3416 out (2195 reasoning) / 5143 total | `b57ce36837b08ea7` |

Total worker wall 38.048 s; final debate
`count=2`; history SHA-256 `74180793e2d05ceb7604fbeb1ec5572bb4ea24bc14ffe2cdccbaec67393d6035`.
Cost basis: the proxy config contains exactly one route, the `:free`
alias above — no paid route was reachable; recorded `billed_usd=0.0`.
(Proxy per-call USD itemisation is not in the LiteLLM access log; $0
rests on the single-free-alias config, same basis as the council
attempt-4 accounting.)

### Bull output (verbatim, 2705 chars)

```
Bull Analyst: I'll open the debate, because the tape we actually have in this packet makes a clean, defined-risk bull case — and I want to put the burden on the bear to rebut the specific data, not generalities.

**1. The trend is positive, and it's orderly.**

[momentum-quant] shows 20d momentum positive for BTCUSDT, with realized volatility within its trailing band. That's the combination I want for a trend starter: direction is up over 20 days, but we're not looking at a volatility blow-out or a panic spike outside the recent regime. It's a tradable trend, not euphoria.

**2. The market is clean to trade right now.**

[venue-tape] has last = 65000, bid-ask spread nominal, and tape complete for the window. No wide-spread friction, no missing tape excuse. If you want to express a view, you can do it at a fair, liquid price.

**3. The risk is explicitly defined — and sized small.**

[risk-budget] says open risk budget allows a small starter size, with stop distance defined at 1.5%. I'm not arguing for a max-size bet here. I'm arguing for a starter long with a known invalidation level. That sizing discipline is the whole point.

Now, let me preempt the bear's best point before you make it: [base-rate] says the historical breakout base rate after similar momentum is only 45%.

I see that number, I'm not hiding it. 45% is not 80%, and it's exactly why this is a *small starter* under the risk budget, not a full allocation. A near-coin-flip unconditional base rate does not kill a trade when downside is capped at a defined 1.5% stop and position size is limited to what the risk engine allows. It tells us to participate cautiously while momentum is positive and volatility is in-band, and to reassess — not to sit out a positive trend entirely because history wasn't perfect.

And let's be precise about what we *don't* have in this run. There is no social media sentiment report, no latest world affairs news report, and no asset fundamentals report — they are unavailable in this packet, not empty findings. I won't invent a positive sentiment story, a positive news catalyst, or fundamentals to bolster my case, and the bear can't invent a negative one from those same missing reports either. My case rests on what is present: positive momentum, in-band volatility, a nominal spread at 65000, and a defined risk budget.

Bear, if you're going to push back, push back on those facts: Is 20d momentum not positive? Is volatility not within its trailing band? Is the spread not nominal? If those hold, then a small, stop-defined starter long aligned with the trend is the rational bull position — scalable only if the breakout actually confirms, and cut quickly at 1.5% if it doesn't.
```

### Bear output (verbatim, 5018 chars)

```
Bear Analyst: Bull, I'll meet you on your own facts — because on the facts *in this packet*, your starter long is a majority-failure trade dressed up as discipline.

You asked me to rebut the specific data, not generalities. Fine. Let's do that point by point.

**1. Your preempt is actually my case: 45% is not a coin flip you can size around.**

You said it yourself: [base-rate] says the historical breakout base rate after similar momentum is only 45%.

You framed that as "near-coin-flip" and therefore okay for a small starter. It's not near enough. 45% success means 55% failure. That's worse than a coin flip.

And you have no answer for the math that follows from it. You gave me a defined downside — [risk-budget] stop distance at 1.5% — but you gave me *no* defined upside, no target, and no evidence in this packet that wins will be larger than losses.

At a 45% hit rate, you need average wins to be more than 1.22x average losses just to break even, before costs. Where is that asymmetry in your argument? It isn't there. "Downside is capped" does not create positive expectancy when the base rate says you lose most of the time. It just caps how much you lose on the majority outcome.

A small starter into a 55% failure setup isn't cautious participation. It's paying tuition to be early to a setup that historically doesn't follow through.

**2. Positive 20d momentum + in-band volatility is not confirmation. It's the exact setup that fails.**

You leaned hard on [momentum-quant]: 20d momentum positive, realized volatility within its trailing band.

I agree those are the readings. I disagree with what you claim they prove.

Positive momentum over the *past* 20 days tells us price went up. It does not tell us a breakout from here will succeed — and [base-rate] tells us that after similar momentum, it only succeeded 45% of the time.

Volatility "within its trailing band" is even weaker. That's not a bullish signal, it's the absence of a volatility signal. It's not a blow-out, but it's also not compression breaking out, not expansion confirming direction. You interpreted neutral as "orderly and tradable." Neutral is neutral.

Put together, your best quant signal is: price rose recently, volatility isn't extreme, and historically this exact kind of setup failed more often than it worked. That's a bear argument, not a bull one.

**3. A nominal spread at 65000 is plumbing, not a thesis.**

[venue-tape] last = 65000, bid-ask spread nominal, tape complete for the window.

Great — you can enter and exit cheaply. That is execution hygiene. It is not directional edge.

Liquidity doesn't make a long more likely to win. If anything, a clean, liquid tape at 65000 means there's no friction stopping sellers either. You can't turn "I can trade it efficiently" into "I should be long it."

**4. "Risk budget allows it" is permission, not probability.**

This is the sleight of hand in your third point. [risk-budget] says open risk budget *allows* a small starter size with a 1.5% stop.

Allows does not mean expects to profit. The risk engine is telling you how much you *may* lose, not that the trade has an edge. Every losing trade in history was within someone's risk budget until it hit the stop.

And your scaling logic gives the game away: you said you'd scale only if the breakout actually confirms, and cut at 1.5% if it doesn't. If confirmation is what makes the trade valid, why pay for an unconfirmed starter now into a 45% base rate? Wait for confirmation. Don't front-run a majority-failure setup and call the early entry discipline.

**5. On the missing reports, we agree on the rule — and it hurts you more.**

You're right: there is no social media sentiment report, no latest world affairs news report, and no asset fundamentals report in this run. They are unavailable, not empty findings. I won't invent a bearish sentiment story, a negative news catalyst, or weak fundamentals from them, and you can't invent bullish ones.

But notice what that leaves your case with: *only* that one quant signal, a nominal spread, and a risk permission slip. No sentiment confirmation to lift you above the base rate. No news catalyst in the packet to explain why this time would be different from the 55% failures. No fundamentals to underwrite continuation.

You don't get to assume the missing context would rescue a sub-50% setup. On the evidence we actually have, there's nothing to condition that 45% upward.

So no, Bull, I don't need to dispute that momentum is positive, volatility is in-band, or the spread is nominal. I accept all three — and they still don't make a long rational, because the only forward-looking probability in this packet says this trade fails most of the time, and you have provided no payoff asymmetry, no conditional edge, and no confirming catalyst to overcome it.

Until you can show why this breakout should beat its own 45% base rate — not just that you can size the loss small when it doesn't — the bear position is simple: don't take the starter.
```

## Comparison vs Council attempt-4 (same packet)

Council attempt-4 (2026-12-11, roadmap I2 note): 4/4 specialists
validated live, supporting **3/4**, skeptic **oppose** retained as
non-supporting evidence, gate → typed LONG proposal, US$0.00.

Qualitative alignment: **yes, both stances reproduced.** TA Bull argues
for a small stop-defined starter long on positive momentum / in-band
volatility / nominal spread — the council's supporting majority
position. TA Bear opposes on the 45% base rate — the council skeptic's
oppose position. Neither debater invented packet-external data (both
explicitly refused to invent sentiment/news/fundamentals from the empty
slots).

Adjudication (probe §9 acceptance counts):

- **(a) Independently verifiable, source-backed corrections: 1.**
  Bear corrects Bull's "near-coin-flip" framing of the 45% base rate:
  45% success ⇒ 55% failure, and a breakout at a 45% hit rate needs
  average wins > 55/45 ≈ 1.22× average losses just to break even —
  arithmetic directly from packet numbers (`base-rate`,
  `risk-budget`), independently checkable. (55/45 = 1.222…; the debater's
  ">1.22x" is correct.)
- **(b) Novel source-backed objections: 1 derived, rest reframing.**
  The breakeven payoff-asymmetry requirement above is derived from the
  packet (not stated in it) — a genuinely new objection vs the council
  packet texts. "Permission ≠ probability" (risk-budget *allows* ≠ edge)
  and "wait for confirmation" are reframings of packet facts the council
  skeptic also had, not new evidence. No packet-external facts were
  introduced by either side.
- **(c) Latency/cost:** 16.4 s + 19.5 s model time (520 in / 2964 out (2272 reasoning) / 3484 total /
  1727 in / 3416 out (2195 reasoning) / 5143 total tokens), 38.0 s worker wall, 2 calls, US$0.00 — versus
  the council's 5 gateway dispatches for 4 specialists on the same free
  model family. TA's two-node debate is cheaper per run but produces
  free-text advocacy, not typed specialist outputs joined to a gate.

Net assessment: on this packet TA adds a correctly-derived breakeven
objection and clean stance separation, but no new verifiable evidence
beyond the packet — its marginal value over Council-alone on *this*
fixture is the derived-payoff argument, not corrections of fact. That
is a first data point for I7.2, not an adoption case.

## Limitations / why I7 stays OPEN

- Bare nodes only (slot-mapping lossy): this measures upstream
  bull/bear *nodes* on the Council packet, not the full analyst pipeline
  (which cannot honour packet identity — probe §Risks).
- Legacy pin `v0.7.1` behind the upstream TS pivot; maintenance risk
  recorded in the probe. Revisit only via a new probe.
- Single synthetic-packet run (n=1, `temperature=0`, not bit-deterministic
  upstream); the register's late-filing fixture was not run.
- Egress denial not attested (disclosed `--share-net` posture).
- I7.2 acceptance needs the corrections/latency/cost comparison above
  **and** I7's other outstanding items remain (Optuna, Nautilus replay
  of any finalist, RD-Agent deferred). **I7 status: OPEN.**

## Reproduce

```
uv venv --python 3.12 /tmp/ta-trial-venv   # + install from git-archive extract of c454491…
ADVISORAI_RUN_NETWORK_TRADINGAGENTS=1 PYTHONPATH=src .venv/bin/python \
  scripts/run_tradingagents_trial.py        # writes docs/evidence/tradingagents-trial-2026-12-11.json
PYTHONPATH=src .venv/bin/python -m pytest tests/native_delivery/test_i7_tradingagents_trial.py -q
# observed offline: 7 passed, 1 skipped (live test skip-guarded by the same gate)
```
