# Policy-routed model gateway

AdvisorAI's model boundary is policy-enforced, provider-neutral, and separate
from the deterministic trading boundary. Use `PolicyGateway` (exported as
`ModelGateway`) for every remote model call. Do not call a provider adapter
directly from portfolio, risk, OMS, reconciliation, or execution code.

## Route policy

| Route class | Typical admission | Purpose |
| --- | --- | --- |
| `CONTRIBUTOR_PUBLIC` | Public only; free/dynamic routes may be non-reproducible | Extraction and low-risk worker volume |
| `PRIVATE_WORKER` | Sanitized internal and limited confidential data; ZDR/no-training | High-volume structured research |
| `PRIVATE_REVIEWER` | Minimal confidential evidence; ZDR/no-training | Portfolio-influencing synthesis and critical review |
| `BLOCKED` | Secrets/execution | Deterministic risk, OMS, reconciliation, and abstention |

The public contributor route is intentionally not required to be ZDR: the
current inventory has no free ZDR text-generation endpoint. A free router must
instead deny provider data collection, enforce a zero price cap, and be marked
`reproducible=False` when its actual model can vary.

`DecisionImpact` is separate from data sensitivity. Public non-critical work
uses `CONTRIBUTOR_PUBLIC`; sanitized research uses `PRIVATE_WORKER`;
portfolio-influencing, conflicting, or low-confidence work uses
`PRIVATE_REVIEWER`; `EXECUTION` is always `BLOCKED`.

The router never uses answer length as a routing signal. A missing tier,
unverified provider terms, unknown actual provider identity, price/parameter
mismatch, or an unapproved tool produces abstention or a policy rejection.

## Provider admission and profiles

Provider terms must be verified outside the code and represented explicitly:

```python
from advisorai.gateway import GatewayPolicyConfig, ProviderTerms, PolicyGateway
from advisorai.ports import GatewayDataClass, GatewayTier

config = GatewayPolicyConfig(
    contributor_terms=ProviderTerms(
        name="contributor/provider-model",
        tier=GatewayTier.CONTRIBUTOR,
        allowed_data_classes=(GatewayDataClass.PUBLIC,),
        retention_policy="documented-provider-retention",
        training_policy="public-only-contract",
        terms_verified=True,
        terms_reference="legal-review:2026-08-01",
    ),
    private_terms=ProviderTerms(
        name="private/provider-model",
        tier=GatewayTier.PRIVATE,
        allowed_data_classes=(
            GatewayDataClass.PUBLIC,
            GatewayDataClass.INTERNAL_SANITIZED,
            GatewayDataClass.CONFIDENTIAL,
        ),
        retention_policy="zero",
        training_policy="no_training_zdr",
        terms_verified=True,
        terms_reference="contract:private-zdr-v1",
    ),
)

gateway = PolicyGateway(
    contributor=contributor_adapter,
    private=private_adapter,
    config=config,
    recorder=gateway_recorder,
)
```

For the four route classes, construct `ProviderRoutePolicy` and
`RouteProfile` objects. The caller supplies task/data/impact metadata, not a
model name. Provider routing uses OpenRouter's documented `only`, `order`,
`allow_fallbacks`, `require_parameters`, `data_collection`, `zdr`, and
`max_price` fields; endpoint/provider identity is validated from the returned
router metadata rather than sent through an undocumented provider field:

```python
from advisorai.gateway import ProviderRoutePolicy, RouteProfile
from advisorai.ports import RouteTier

worker_policy = ProviderRoutePolicy(
    route_tier=RouteTier.PRIVATE_WORKER,
    provider_only=("novita",),
    model_only=("inclusionai/ling-2.6-flash",),
    data_collection="deny",
    zdr=True,
    allow_fallbacks=False,  # no silent provider fallback
    require_parameters=True,
    max_prompt_price=0.1,
    max_completion_price=0.3,
)
worker = RouteProfile(
    "ling-worker",
    RouteTier.PRIVATE_WORKER,
    worker_adapter,
    worker_policy,
    worker_terms,
    fallback_profile_ids=("reviewer",),
)
```

Fallback profile IDs are an explicitly reviewed list. A contributor may fall
back to another public profile and, when configured, a private worker. A
worker may fall back to a reviewed private reviewer. A reviewer never falls
back to a contributor; when reviewed private routes are exhausted, the gateway
returns a deterministic abstention.

The adapters remain ordinary typed direct/LiteLLM/OmniRoute adapters. Route
objects should carry the exact provider, model, gateway, endpoint variant,
retention policy, training policy, terms reference, and `terms_verified=True`
values used for admission. `build_policy_gateway` in
`advisorai.integrations` is the composition helper for application wiring.

## Request contract

Set `GatewayRequest.data_class` explicitly (the default is `UNCLASSIFIED` and
is blocked), along with `decision_impact`, `task_kind`, and `output_kind`,
confidence, and evidence IDs at the call site. Supply `sensitive_values` to
`gateway.complete(...)` only while converting a raw payload into a request;
the values are replaced before the provider call and are never recorded.

Tool-bearing requests must also state `invocation_mode` explicitly. Omission
is rejected rather than silently becoming an optional-tool request:

| Mode | Request/response contract |
| --- | --- |
| `STRUCTURED_OUTPUT` | No tools; strict schema output is required. |
| `TOOL_OPTIONAL` | Reviewed tools are available; either a valid tool call or typed result is accepted. |
| `TOOL_REQUIRED` | Reviewed tools are available and at least one valid tool call is required. |

`GatewayRequest.from_legacy_payload(...)` is the sole migration helper for
pre-mode payloads. A legacy payload with tools must explicitly select either
`TOOL_OPTIONAL` or `TOOL_REQUIRED` there.

Contributor requests have no tools. Private requests may use only the
configured read-only evidence allowlist. Neither tier can receive secrets,
broker/account/order data, or execution tools. Model outputs are typed,
validated, and always non-authoritative; deterministic validation must decide
whether an output becomes evidence.

Every recorded call includes request/prompt/evidence hashes, selected route
tier and decision impact, requested and actual provider/model/gateway
identities, endpoint variant, retention/training terms, route-policy and
redaction-policy hashes, escalation reason, provider request ID, latency,
tokens, price parameters, and cost. Prompt text and credentials are never
stored in the gateway-call ledger.

At the model boundary, `tool_called` means only that the provider returned a
reviewed tool-call request. `tool_execution_status` is always `not_executed`
there; a tool result may be recorded only by the separate deterministic
execution/evidence boundary. The older `tool_used` field is retained solely as
a compatibility alias for `tool_called` and must never be read as execution
success.

Muse Spark or any other contributor is admitted by the same policy: unless its
current written terms are verified for the intended data class, it is
`PUBLIC`-only and cannot receive internal, confidential, portfolio, risk,
strategy, broker, or execution material.

Google direct free route (2026-12-11): a free-tier Gemini/Gemma route
through the Gemini API is `CONTRIBUTOR_PUBLIC` and `PUBLIC`-only. Under
the Gemini API Additional Terms of Service
(<https://ai.google.dev/gemini-api/terms>), Unpaid Services content —
prompts and generated responses — may be used to improve Google
products and may be read by human reviewers; the terms say not to submit
sensitive, confidential, or personal information to Unpaid Services.
Confidential, internal, portfolio, risk, strategy, broker, or execution
material must never be sent to a free Google route. See
`docs/plans/gemini-gemma-verification-2026-12-11.md` (key-presence
booleans, verified-vs-claimed quotas, and the owner config packet).

## Hybrid tiers, aliases, quotas, and lifecycle (2026-12-11 addendum)

This dated addendum supersedes conflicting earlier routing assignments;
the policy above is preserved. Labels: **verified/implemented** = on
`main`; **qualified** = bounded benchmark only; **owner-reported** =
unverified claim; **planned/adopted-design** = decided, not built;
**draft** = branch-only.

### Logical tiers L0-L6 (`TierLevel` capability classes; implemented on `main`, #306 merged)

Implemented on `main` via merged #306 (TierRouter, Gemini adapter, quota
scheduler) with fake-transport tests only — **no live network
qualification**; quota numbers are owner-reported CONFIG (see below).
Disambiguation: "L1 base model" in older free-first wording is
fallback-chain position (primary/base route), not the TierLevel L1 class;
muse is a TierLevel **L2** delegate occupying the primary/base-route
chain position.

| Tier | Meaning | State |
|---|---|---|
| L0 | Local deterministic callable registry; fail-closed if none, never an LLM | Implemented on `main` (#306); fake-transport tests only |
| L1 | Short-context free model (Gemma-class; request-size estimate gates admission) | Implemented on `main` (#306); free models themselves qualified per #291; no live qualification of routing |
| L2 | Free frontier/chat by quota (Gemma-31B/muse choice) | Implemented on `main` (#306); fake-transport tests only |
| L3 | Free delegate chain (e.g. Flash free route) | Implemented on `main` (#306); Google keys verified absent (#305) |
| L4 | Free chain with risk floor (reviewer-class tasks) | Implemented on `main` (#306); fake-transport tests only |
| L5/L6 | Paid only with explicit paid delegate **and** budget approval; no paid catalogue built by default | Implemented on `main` (#306), fail-closed default; fake-transport tests only |

Privacy gate (implemented on `main`, #306): restricted/unclassified/confidential requests
are never dispatched to public delegates. Routing modes are `fixed`,
`session`, `role`, and `adaptive` (tier selection); only hand-run
`fixed`/`session` practice is verified today (free-first route, #287/#290).

### Logical aliases (implemented in part, verified #287/#290/#291)

Callers request a logical alias/tier, never a concrete provider snapshot.
The gateway resolves the dated snapshot, verifies zero price, records
`actual_model`, and rotates only across the reviewed zero-price list.
Alias resolution never relaxes the fail-closed rules above.

### Quota scheduling (partly implemented; numbers owner-reported)

Implemented on `main`: concurrency-1 free route, file-backed daily
budget, per-model circuit breakers, Retry-After/backoff (#287/#290).
Merged #306 adds on `main` RPM/TPM token buckets + shared file-backed
RPD and a Gemini adapter (fake-transport tests only, no network calls,
no live qualification). Its quota
numbers (e.g. Gemma/Flash/OpenRouter daily figures) are **CONFIG values
from owner reports — unverified live**; Gemini keys are verified absent
in the `LITELLM` scope (#305), so no live Google quota is verified.
Provider failures never escalate into paid tiers.

### Prompt levels and cache (adopted-design; draft #307)

P0 minimal (default for external agents) < P1 standard < P2 detailed <
P3 full evidence < P4 maximum/debug. Prompt compilation and exact-response
caching in #307 are opt-in, default off, draft-only, and never rewrite
semantics; restricted classes are never cached. Not enabled on any profile.

### Lifecycle manager (adopted-design, planned)

One lifecycle manager will own lazy load, single-GPU-family lease,
unload, quota/breaker state, and fail-closed shutdown for local and
remote routes. Primitives on `main`: `GpuModelLease`, breakers, daily
budget. The manager service and the planned canonical local endpoint are
**not implemented**; the #303 loopback relay is Hermes isolation only.
GPU-first figures are draft benchmark evidence (#308, single synthetic
window, no promotion). OpenCode is evaluating/owner-reported only.
