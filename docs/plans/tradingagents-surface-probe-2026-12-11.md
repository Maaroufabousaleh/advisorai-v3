# TradingAgents surface probe — I7 item 2 (2026-12-11, NO model calls)

Status: **SURFACE PROBE ONLY. Zero LLM/provider/data-vendor calls were made.**
Source inspection + dependency dry-run resolution only; nothing was installed
into any venv or `node_modules`. This doc designs the bounded run; it does not
authorize or execute it.

## Admission being probed

- Roadmap I7 item 2 (`native-first-integration-roadmap.md`): "run the actual
  upstream bull/bear analysis on the identical dated evidence packet as the
  existing Equity Council. Count independently verifiable, source-backed
  corrections, latency and API costs; do not give it order authority."
- Decision register (`docs/reference/technology-decision-register.md`):
  TradingAgents is **ADOPTED-IN-PLAN** as the first external qualitative
  equity challenger, scoped to the bull/bear research stage; acceptance =
  same dated packet as the Council, verified corrections/novel objections vs
  cost, late-filing fixture; state **NOT PRESENT; RESEARCH ONLY; Phase 9**.
- Equity integration plan: sole initial external qualitative challenger; run
  the bull/bear stage on selected Council disagreements and stop at the
  research artifact; upstream defaults noted there (Yahoo prices/news, SEC
  EDGAR then Yahoo statements) match the Python `data_vendors` defaults
  below — i.e. the admission was written against the Python graph.

## Upstream pivot found (decisive)

`TauricResearch/TradingAgents` was cloned to
`~/advisorai-external/tradingagents` (absent before; blobless clone,
`git clone --filter=blob:none`). Current `main` is **not** the Python
bull/bear graph the roadmap describes:

| Surface | `main` @ `647ae8b7dde9571767a466cae08fe4290ef58f22` (2026-12-04, tag `v1.0.2`) | Python line, tag `v0.7.1` @ `c4544913a14ed3df5f1ed7b9e8483270ce20682a` (2026-10-27) |
|---|---|---|
| Language / entry | TypeScript (Node ≥22), Ink CLI; `bin` only, package `private:true`, no library export | Python ≥3.11, LangGraph; `TradingAgentsGraph.propagate()` + node factories |
| Bull/bear debate | **None.** One main agent + specialist agents (equity/macro/quant/risk) it briefs; no debate loop, no `max_debate_rounds` | Bull/Bear researcher nodes alternating under `ConditionalLogic`, then Research Manager |
| Data | Live tools (Tauric/Yahoo/…) the agent chooses; cannot be pointed at a fixed packet | Analysts fetch live vendor data in full-graph mode; bull/bear nodes themselves are tool-free |
| Clone size | 18 MiB working tree incl. `.git` 8.9 MiB after lazy blob fetch (234 tracked files; `src/` 3.9 MiB, `assets/` 4.0 MiB) | Extracted tree 5.5 MiB (`tradingagents/` package 684 KiB, `cli/` 144 KiB, `tests/` 804 KiB) |

Branch `0.7.x` continues at `9fa1196fffbcfd9de5146d2dd2869df84ab99838`
(2026-11-04). **Recommendation: pin tag `v0.7.1` (`c454491…`) for the I7.2
trial** — it is the last tagged release carrying the bull/bear surface the
register admitted. Pinning `main` instead would be a different experiment
(custom no-tools TS agent + `--limit` caps), not a bull/bear trial; that
would need its own design note. Maintenance risk of a legacy pin is recorded
as an open item (§Risks).

## (1) LLM provider / base-url surface

### Python `v0.7.1` — YES, loopback OpenAI-compatible proxy is supported

Config is a plain `dict` (`tradingagents/default_config.py`); env overrides
fold in at import via `build_default_config()`:

| Config key | Env override | Default |
|---|---|---|
| `llm_provider` | `TRADINGAGENTS_LLM_PROVIDER` | `openai` |
| `deep_think_llm` / `quick_think_llm` | `TRADINGAGENTS_DEEP_THINK_LLM` / `…_QUICK_THINK_LLM` | `gpt-6-sol` / `gpt-6-luna` (upstream placeholders — must override) |
| `backend_url` | `TRADINGAGENTS_LLM_BACKEND_URL` | `None` (provider default endpoint) |
| `deep_think_provider` / `quick_think_provider` | `TRADINGAGENTS_DEEP_THINK_PROVIDER` / `…_QUICK_THINK_PROVIDER` | `None` → tier uses `llm_provider` |
| `deep_think_backend_url` / `quick_think_backend_url` | `TRADINGAGENTS_DEEP_THINK_BACKEND_URL` / `…_QUICK_THINK_BACKEND_URL` | `None` → tier uses `backend_url` (only when tier provider is `None`; see `llm_clients/factory.py:create_tier_client`) |
| `max_debate_rounds` / `max_risk_discuss_rounds` / `max_tool_rounds` | `TRADINGAGENTS_MAX_DEBATE_ROUNDS` / `…_MAX_RISK_ROUNDS` / `…_MAX_TOOL_ROUNDS` | `1` / `1` / `20` |
| `llm_max_retries` / `max_tokens` / `temperature` | `TRADINGAGENTS_LLM_MAX_RETRIES` / `…_MAX_TOKENS` / `…_TEMPERATURE` | `None` (SDK/provider defaults; retries usually 2) |

Provider routing (`llm_clients/openai_client.py`, `api_key_env.py`):

- Provider name **`openai_compatible`** (underscore) is the generic-endpoint
  path: `require_base_url=True, key_optional=True`, chat class
  `LocalCompatibleChatOpenAI`. It **requires** a base URL and accepts any
  model name (`llm_clients/validators.py`). This is the loopback-proxy path.
- API key comes from env by provider name — for `openai_compatible` that is
  `OPENAI_COMPATIBLE_API_KEY` (`PROVIDER_API_KEY_ENV`). A synthetic dummy key
  suffices locally (key is optional); the real key never enters the worker.
- Base-URL precedence: explicit client `base_url` (from config) > provider
  env override (e.g. `OLLAMA_BASE_URL`, ollama only) > provider-spec default.
- `provider="openai"` with a custom `backend_url` also works (proxy/gateway
  case is explicitly handled) but switches the client from the Responses API
  to Chat Completions when the URL is non-native. Prefer the explicit
  `openai_compatible` provider for a LiteLLM loopback proxy — no ambiguity.
- Named cloud providers each pin their own default endpoint and key env
  (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENROUTER_API_KEY`, …); `chatgpt`
  is pinned to `api.openai.com` and refuses any other endpoint.

So the Hermes-smoke pattern transfers directly: host-side LiteLLM proxy on
`127.0.0.1:<port>` holding exactly one alias, real key in the proxy process
only (`CredentialResolver` scope `LITELLM`), worker config
`llm_provider="openai_compatible"`, `quick/deep_think_llm="<alias>"`,
`backend_url="http://127.0.0.1:<port>/v1"`. Set **both** tier providers and
both tier backend URLs explicitly in the trial config so the tier-fallback
rule above cannot silently mix endpoints.

### TypeScript `main` v1.0.2 (for completeness — not recommended for I7.2)

Env/config surface (`docs/configuration.md`, `src/config/env.ts`):
`TRADINGAGENTS_MODEL` (`provider/id`), `TRADINGAGENTS_BASE_URL`,
`TRADINGAGENTS_MODEL_API_KEY`, plus per-provider keys (`OPENAI_API_KEY`,
`ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `DEEPSEEK_API_KEY`,
`OPENROUTER_API_KEY`, `TAURIC_API_KEY`); or `config.json`
`providers.openai-compatible.baseURL`. Loopback OpenAI-compatible servers are
explicitly supported (`@ai-sdk/openai-compatible`). But there is no bull/bear
graph to bound (§3), sessions default to Tauric sync on, and data tools pull
live network data — see `docs/models.md`/`docs/usage.md` upstream.

## (2) Entrypoint for one bull/bear analysis on a supplied packet

### Python v0.7.1

Full-graph entrypoint (`tradingagents/graph/trading_graph.py`):

```python
ta = TradingAgentsGraph(selected_analysts=("market","social","news","fundamentals"),
                        debug=False, config=config_dict, callbacks=None)
final_state, signal = ta.propagate(company_name, trade_date, asset_type="stock", portfolio=None)
```

- Inputs are **untyped strings** (`company_name`, `trade_date` validated as
  `YYYY-MM-DD`, not future) plus the untyped config `dict`. There is **no
  evidence-packet parameter**: `propagate()` builds state via
  `create_run_state()` and the analysts *fetch* their reports with vendor
  tools (defaults: `data_vendors` = yfinance prices/news/technicals,
  `sec_edgar,yfinance` statements, `fred` macro). `resolve_instrument_context`
  additionally does a fail-open yfinance identity lookup. A full `propagate()`
  therefore cannot guarantee "identical dated packet" — its evidence is
  whatever vendors return at run time for `trade_date`.
- Outputs: `final_state` is an `AgentState` `TypedDict` (message list +
  report strings + debate-state dicts); `signal` is a 5-tier string
  (`Buy/Overweight/Hold/Underweight/Sell`) or `"REVIEW"`. Manager/Trader
  nodes bind Pydantic schemas (`ResearchPlan` etc. in `agents/schemas.py`)
  but fall back to free text on any structured-output failure, so the final
  artifacts are typed only opportunistically.

Bull/bear-only entrypoint (the bounded design in §Bounded run uses this):

```python
from tradingagents.agents import create_bull_researcher, create_bear_researcher
from tradingagents.llm_clients import create_tier_client
llm = create_tier_client(config, "quick").get_llm()
bull = create_bull_researcher(llm)   # Callable[[AgentState], dict]
bear = create_bear_researcher(llm)
```

Each node reads `investment_debate_state` + the four report slots
(`market_report`, `sentiment_report`, `news_report`, `fundamentals_report`)
+ `instrument_context` from state, makes **one** plain `llm.invoke(prompt_str)`
(no tools bound, no structured output), and returns
`{"investment_debate_state": {..., "count": n+1}}` with `current_response`
prefixed `"Bull Analyst:"` / `"Bear Analyst:"`. The caller threads state and
alternates Bull→Bear exactly as `ConditionalLogic.should_continue_debate`
does. Optional next node: `create_research_manager(deep_llm)` → structured
`ResearchPlan` (recommendation/rationale/strategic actions) rendered to text.

### TypeScript main v1.0.2

No programmatic library entrypoint (bin-only CLI). Headless surface is
`tradingagents -p "<question>" [--json] [--model …] [--limit …]` emitting
JSONL events (`turn.completed` carries the final answer + sources). The main
agent chooses tools/sub-agents itself; there is no function that accepts a
fixed evidence packet and returns a bull/bear pair.

## (3) Call-graph size — how many LLM calls per analysis

Python `v0.7.1`, per `propagate()` run. Let `A` = selected analysts
(default 4), `T` = `max_tool_rounds` (default 20), `D` = `max_debate_rounds`
(default 1), `R` = `max_risk_discuss_rounds` (default 1):

| Stage | LLM invocations | Notes |
|---|---|---|
| Analysts | `1 … T+1` each → `A … A·(T+1)` total | 1 if the model answers without tools; else one invoke per tool round plus the wrap-up invoke (`graph/setup.py:_analyst_graph`, `agents/analysts/turn.py`). Guard: construction fails unless `2T+2 < max_recur_limit` (default 100). |
| Memory Log (parallel) | `0 … P` | Settles each due past decision with one Reflector invoke (`memory/reflection.py`) + price fetches. `P` = pending decisions in the log — **not bounded by any config knob**. Fresh/empty log ⇒ 0. |
| Bull/Bear debate | `2D` | 1 invoke per node call; alternation stops at `count ≥ 2D` (`graph/conditional_logic.py`). |
| Research Manager | `1–2` | Structured invoke; +1 free-text invoke iff structured fails (`agents/structured.py:invoke_structured_or_freetext`). |
| Trader | `1–2` | Same structured-or-freetext pattern. |
| Risk debate (3 debators) | `3R` | 1 plain invoke each. |
| Portfolio Manager | `1–2` | Structured invoke, manual free-text fallback on failure. |

Default full-graph total (empty memory log): **expected 12, worst-case
invocations `4·21 + 2 + 2 + 2 + 3 + 2 = 95`**, before SDK retries. HTTP
requests multiply by `(1 + llm_max_retries)` per invoke (upstream default
`None` ≈ 2 retries ⇒ up to ×3). A full-graph run is therefore **not
hard-bounded by config alone** — analyst tool behaviour and memory-log
contents decide the count. This is the quantitative reason the bounded trial
must not use `propagate()`.

**Bare bull/bear mode** (design below): `N = 2D` invocations, exactly 1 HTTP
request each with `llm_max_retries=0`; optional Research Manager adds
`+1` expected / `+2` worst. `D=1`: 2 calls (3–4 with Research Manager).

TypeScript main: `question.steps` default **30** steps
(`src/contracts/limits.ts:DEFAULT_LIMITS`), per-agent `steps` in agent files
(default 15), `--limit question.steps=…` / `agents.<name>.steps=…` flags;
steps are not 1:1 with HTTP requests (parallel sub-agents, ≤4 tool calls per
step, up to 2 stall retries per step) — again, config alone does not
hard-bound request count; a counting proxy would be mandatory there too.

## (4) License

Apache-2.0 on both surfaces: `LICENSE` file at repo root (Python tag and
`main` identical header), `package.json` `"license": "Apache-2.0"` on main.
(The TS repo also carries OFL texts under `licenses/` for bundled fonts —
not a code restriction.) No license blocker for a local research trial;
any future redistribution would need the usual NOTICE review.

## (5) Install footprint (dry-run resolution only — nothing installed)

Python `v0.7.1` (`pyproject.toml`, 19 direct dependencies: langchain-core/
anthropic/google-genai/openai, langgraph + sqlite checkpoint, pandas ≥3.0.6,
yfinance, stockstats, rich/typer/questionary, …; optional `[bedrock]` extra
not needed):

- `uv pip compile` (Python 3.12): **84 pinned packages**.
- `uv pip install --dry-run` against the shared AdvisorAI venv
  (`.venv`, Python 3.12.3): resolves 85 (incl. the root package); would
  install 30, download 16, and **replace 3 pinned packages** —
  `pandas 3.0.5 → 3.1.2`, `google-genai 2.16.0 → 3.9.0`,
  `certifi 2026.7.22 → 2026.11.20`. The pandas bump conflicts with the
  recorded RD-Agent constraint (pandas 3.1.2 breaks RD-Agent imports; the
  spike pinned pandas 2.2.3). **Do not mutate the shared venv**: the trial
  needs its own isolated venv, as with Qlib/RD-Agent.

TypeScript main: 29 direct production dependencies (`package.json`);
`npm ci --dry-run --ignore-scripts` in a scratch copy resolves **203
packages added** including devDependencies (lockfile: 240 `node_modules`
entries). Requires Node ≥22. No `node_modules` was created in the clone.

## Bounded-run design (proposed, not executed)

Python pin `v0.7.1` (`c454491…`), bare bull/bear nodes, Hermes-smoke proxy
posture (`scripts/run_hermes_real_model_smoke.py`):

1. **Isolated venv** (e.g. `/tmp/ta-probe-venv`, Python 3.12) from the
   `uv pip compile` pins; shared venv untouched. Fresh empty `results_dir`/
   `data_cache_dir`/`memory_log_path` inside the sandbox workdir;
   `checkpoint_enabled=False`.
2. **Loopback LiteLLM proxy** (host-side, `127.0.0.1` only, one free alias —
   same pattern as the Hermes smoke: `openrouter/meta/muse-ember-1.1:free`
   behind a local alias name). Real key resolved only in the proxy process
   via `CredentialResolver` scope `LITELLM`; `secrets.env` never sourced.
   The proxy **counts** `POST /v1/chat/completions` and is the hard stop:
   after `N` chat requests it refuses further ones (the worker then records
   a typed failure and stops). `/v1/models` probes are not model calls and
   are not counted.
3. **Worker config** (dict, both tiers pinned explicitly):
   `llm_provider="openai_compatible"`, `quick_think_provider`/
   `deep_think_provider="openai_compatible"`,
   `quick_think_llm`/`deep_think_llm="<proxy alias>"`,
   `backend_url` + both tier backend URLs `= "http://127.0.0.1:<port>/v1"`,
   `llm_max_retries=0`, `max_tokens=4096` (council attempt-4 lesson: the
   muse reasoning model consumed a 1024 cap blank), `temperature=0`
   optional, `max_debate_rounds=1`. Worker env carries only a synthetic
   dummy `OPENAI_COMPATIBLE_API_KEY` + `TRADINGAGENTS_NO_UPDATE_CHECK=1`.
   Explicit network gate env (new, mirroring the council runner's), e.g.
   `ADVISORAI_RUN_NETWORK_TRADINGAGENTS=1`; absent ⇒ no client is built.
4. **Sandbox**: bubblewrap `--unshare-all --share-net` like the Hermes smoke
   (loopback to the proxy works; network-egress denial is therefore **not**
   attested — disclosed, same as Hermes). The stronger guarantee here is the
   static code path: bare bull/bear nodes bind no tools and invoke only
   `llm.invoke`, so the only network code reachable is the chat client to
   the configured base URL, where the counting proxy sits. No
   `TradingAgentsGraph` construction — hence no analyst vendor fetches, no
   yfinance identity lookup, no Memory-Log settlement invokes.
5. **Packet** — identical to the council smoke packet
   (`frozen_packet()` in `src/advisorai/agents/pydantic_council.py`), all
   four synthetic PUBLIC texts verbatim with source headers + labels, hash
   recorded:
   - `venue-tape`: "BTCUSDT last=65000 bid-ask spread nominal; tape complete for the window."
   - `momentum-quant`: "20d momentum positive; realized volatility within its trailing band."
   - `base-rate`: "Historical breakout base rate after similar momentum is only 45%."
   - `risk-budget`: "Open risk budget allows a small starter size; stop distance defined at 1.5%."

   Mapping (pre-registered here, lossy-by-design and disclosed): the full
   verbatim packet goes in the `market_report` slot; the other three report
   slots stay empty (nodes render an explicit "never produced" marker for
   empty slots); `instrument_context` = synthetic one-liner (BTCUSDT,
   synthetic PUBLIC packet, run date, packet SHA-256); `asset_type="crypto"`
   so prompts say "asset" not "stock". This asymmetry vs a full-graph run is
   a stated limitation: the trial measures upstream bull/bear *nodes* on the
   Council packet, not the full analyst pipeline.
6. **Alternation**: Bull → Bear (`D=1`), threading returned
   `investment_debate_state`; stop at `count = 2·D`. Research Manager is
   **excluded** from the first bounded run (register scope: bull/bear stage,
   stop at the research artifact).
7. **Hard stop table** (proxy-enforced chat-completion count):

   | Variant | Expected calls | Hard stop `N` |
   |---|---|---|
   | Bare bull/bear, `D=1` | 2 | 2 |
   | Bare bull/bear, `D=2` (only if owner approves) | 4 | 4 |
   | Bare + Research Manager (future variant) | 3 | 4 (structured-fallback headroom) |

   Any failure stops the run and is recorded (no retry beyond config);
   90 s/call wall bound like the council runner.
8. **Cost/accounting**: free alias ⇒ US$0.00 expected; record per-call
   latency + usage tokens from proxy responses, total billed from the
   gateway/proxy logs; if a paid alias is ever substituted, the council
   US$0.10 cumulative cap applies. Evidence JSON records: pin
   (`c454491…`), proxy alias + upstream model id, packet hash, per-turn
   texts/hashes, call count vs `N`, wall time, cost status — no secret
   values anywhere.
9. **Comparison vs Council alone** (the I7.2 acceptance): from the archived
   council attempt-4 run on this same packet, count (a) independently
   verifiable source-backed corrections, (b) novel source-backed objections,
   (c) latency and calls/cost — adjudicated and recorded in the run evidence.
   Output stops at the research artifact; no proposal/order authority.

## Risks / open items

- **Legacy pin maintenance**: `v0.7.1` is behind the TS `main` pivot; the
  pin is exact (`c454491…`) but upstream Python fixes will not land on it.
  Revisit only via a new probe if the owner wants `main`.
- **Full-graph mode cannot honour packet identity** (live Yahoo/SEC/FRED
  fetches, unbounded Memory-Log settlement invokes, analyst tool rounds to
  `T+1` each). Any future full-graph trial needs date-cutoff regression
  evidence (the register's late-filing fixture) plus the proxy hard stop.
- **Sandbox egress not attested** (loopback-share posture, as Hermes smoke);
  the bare-node-only code path + counting proxy are the compensating controls.
- Upstream default model names (`gpt-6-sol`/`gpt-6-luna`) are placeholders;
  the trial config must always override both tiers explicitly.

## Probe provenance

- Clone: `~/advisorai-external/tradingagents` @ `main`=`647ae8b…` (v1.0.2,
  2026-12-04); Python surface read from tag `v0.7.1`=`c454491…` extracted
  read-only to `/tmp/ta071`. No files in the clone were modified
  (`git status` clean).
- Dry-runs only: `uv pip compile` → 84 pins; `uv pip install --dry-run`
  vs shared venv (no install); `npm ci --dry-run --ignore-scripts` in a
  scratch copy (no `node_modules` created anywhere).
- **Model/provider/data-vendor calls: 0.** Network use was limited to
  `git clone/fetch` and package-index resolution metadata.
