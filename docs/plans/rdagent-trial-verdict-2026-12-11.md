# RD-Agent bounded credentialed trial verdict — I7 item 5 (2026-12-11)

**Verdict: DEFER stands (framework plumbing PASS at $0; discovery did not
beat the manual baseline within ≤5 proposals).** The credentialed loop
that was blocked in the 2026-12-10 spike
([rdagent-spike-verdict-2026-12-10.md](rdagent-spike-verdict-2026-12-10.md)
§4 bounded proposal, tightened here to ≤5 proposals / ≤30 upstream calls /
20-min wall / $0) now runs end to end: hypothesis generation, hypothesis→
experiment conversion, CoSTEER factor coding with local subprocess
execution (no docker, no `qrun`), RD-Agent's own coder evaluators, and
local BGE embeddings behind a LiteLLM proxy. Quality, scored with the
spike's shared evaluator against the preregistered manual grid on the
identical planted-signal synthetic fixture, does **not** clear the bar:
the best RD-Agent proposal exactly ties the manual best (same formula
rediscovered), and two of four proposals have negative IC. This is not a
rejection of RD-Agent discovery in general — n=4 proposals on one
synthetic fixture — but there is no evidence here to promote it.

Runner: `scripts/run_rdagent_trial.py` (launcher) +
`scripts/run_rdagent_trial_child.py` (isolated-venv child) +
`scripts/run_local_embedding_server.py` (loopback embedding server).
Machine evidence: `docs/runbooks/rdagent-trial-2026-12-11.json`.
Tests: `tests/native_delivery/test_rdagent_trial.py` (offline wiring).

## 1. Wiring (all loopback, key only in the proxy process)

| Piece | Route |
|---|---|
| Chat | RD-Agent child `openai/rd-trial-chat` → LiteLLM proxy → `openrouter/meta/muse-ember-1.1:free` (Hermes-smoke pattern; key resolved by name via CredentialResolver LITELLM scope, injected only into the proxy env) |
| Embedding | RD-Agent child `openai/rd-trial-embed` → LiteLLM proxy → local server `openai/bge-small-en-v1.5` at `127.0.0.1/v1` over `LocalEmbeddingProvider` (cached weights, CLS pooling, dim 384) — the shape verified in [local-embedding-evidence-2026-12-11.md](local-embedding-evidence-2026-12-11.md) option A/B |
| RD-Agent settings | `rdagent==1.0.0` + `pandas==2.2.3` in isolated `/tmp/rdagent-trial-venv` (Python 3.11); proxy binary from the separate `/tmp/litellm-proxy-venv` (rdagent's litellm lacks proxy extras — first launch failed `ModuleNotFoundError: orjson`, $0, fixed by pointing at the proxy venv) |
| Execution | `FactorFBWorkspace.execute()` runs generated `factor.py` as a local subprocess against `daily_pv.h5` (synthetic panel in RD-Agent's (datetime, instrument) shape). No docker, no `qrun`, no Qlib runner — per bounds, the run stops at generation + evaluation |
| Knowledge/RAG | `with_knowledge=True` is required by `MultiProcessEvolvingStrategy` (first completed-chain attempt failed on exactly this after 2 calls, recorded below); RAG embeddings route to the local server |

## 2. Results (shared evaluator, identical fixture/costs/windows)

Hypothesis (LLM, verbatim head in evidence JSON): next-day returns
predictable by simple past-price effects — proposed `mom20`, `rev5`,
`ma20`, `lowvol20` (4 proposals, inside the ≤5 bound; no slicing needed).
All four were coded, executed, and judged `final_decision=True` by
RD-Agent's coder evaluators.

| Proposal | Search rank IC | Step rank IC | Step net (compounded) |
|---|---|---|---|
| `ma20` | **0.1147** | **0.1158** | **+45.96%** |
| `mom20` | 0.1075 | 0.1017 | +38.54% |
| `lowvol20` | −0.0113 | −0.0273 | −9.52% |
| `rev5` | −0.0714 | −0.0851 | −34.19% |
| Manual best `px_dev_ma20` (16-candidate grid) | 0.1147 | 0.1158 | +45.96% |
| Planted form `mom10_div_vol20` | 0.1126 | 0.1087 | +39.62% |

Findings, honestly scoped:

- `ma20` is `close/rolling_mean20 − 1` — numerically identical metrics to
  the manual grid's `px_dev_ma20` on both windows. RD-Agent rediscovered
  the manual best; it did not beat it. The preregistered-style success
  bar from the spike memo §4 (beat manual best on the step window net of
  identical costs, then Nautilus replay) is **not met**.
- RD-Agent's `final_decision=True` for all four — including the two
  negative-IC proposals — confirms those evaluators judge implementation
  correctness/format, not predictive quality. AdvisorAI-side scoring
  (the shared evaluator) remains necessary; RD-Agent selection alone
  would have kept losers.
- `mom20` is a genuine positive signal proposal (close to planted-form
  performance) — the loop can propose sane momentum forms unaided. With
  n=4 on a synthetic fixture this evidences basic competence, not an edge
  over a 16-point manual grid that already contains the answer.
- Wall: child 391.7 s (hypothesis 13.6 s, hyp→experiment 8.6 s, CoSTEER
  349.2 s — LLM latency dominates) vs manual loop 6.0 s on the same
  fixture. Credentialed RD-Agent discovery costs ~65× the wall-clock of
  the manual grid here for a tie at best.

## 3. Accounting ($0, calls, bounds)

| Item | Count | Source |
|---|---|---|
| Upstream chat calls (completed run) | **18** | proxy access-log POST count (launcher hard stop at >30; every attempt incl. retries POSTs, so retries could not hide) |
| — expected no-retry count | 18 | 1 hypothesis + 1 hyp→experiment + 4 implement + 4×(output-format + code + final) = 18 → **zero retries consumed** |
| Local embedding calls | 8 | embedding-server request counter via proxy alias (not upstream, $0 by construction) |
| Failed first attempt | 2 upstream | `ValueError: MultiProcessEvolvingStrategy requires queried_knowledge…` after hypothesis + conversion; plus one pre-launch proxy-start failure ($0, no calls) |
| Session upstream total | **20** | both attempts disclosed; the evidence JSON records the completed run |
| Spend | $0 by construction | proxy config contains exactly one upstream chat model, the `:free` alias; no paid route exists in the config to bill |

Errata on retry settings (recorded, not hidden): the completed run set
`LITELLM_MAX_RETRY=1` / `LITELLM_CHAT_STREAM=false`, which feed only the
`LiteLLMSettings` subclass. The retry loop in
`rdagent/oai/backend/base.py` reads the unprefixed `LLM_SETTINGS`, whose
effective values in this run were the defaults (`max_retry=10`,
`chat_stream=True` — see `child_result.rdagent_settings` in the evidence
JSON). The proxy-side hard stop is what bounded spend regardless, and
the exact 18 = expected-no-retry count shows no retry fired. The
launcher now sets both prefixed and unprefixed names, and the child
records both settings objects, so future runs' recorded config will
match the bound as written.

Bound verification: proposals 4 ≤ 5 ✓; upstream calls 18 ≤ 30 ✓ (kill
wired and exercised conceptually by poll loop; not triggered); child
wall 391.7 s ≤ 1200 s ✓; docker/qrun unused ✓; servers shut down by the
launcher in `finally` ✓; `secret_values_absent_from_evidence: true`
(launcher scans evidence + would-be records for the real key, master
key, and embed dummy) ✓.

## 4. Framework value judgment

Keep **DEFER**. What this trial proves: the credentialed RD-Agent loop
is operable inside AdvisorAI bounds at $0 (free chat tier + local
embeddings), with no docker and no second venv mutation, and its
proposals are machine-checkable with our own evaluator. What it does
not prove: any discovery advantage. On the only fixture measured, a
6-second manual grid ties the best LLM proposal and the LLM's own
acceptance signal does not separate winners from losers. Revisit only
if a future proposal set beats the manual best on a step window under
the spike memo §4 protocol (≤20 proposals, withheld final window,
Nautilus replay of a finalist) — budget for that test should be set by
the owner, not assumed. I7 stays OPEN.
