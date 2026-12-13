# Future web deployment — AWS Amplify Gen 3

**Status:** DEFERRED; optional post-PAPER-V1 evaluation, not implemented or admitted.
**Evaluation date:** 2026-12-10.
**Owner:** existing operator dashboard/API owners; no new trading authority.

## Motivation and decision

Evaluate [AWS Amplify Gen 3](https://aws.amazon.com/amplify/) as a free-first hosting
option for the existing React/TypeScript dashboard, a public project site and a
private remote monitoring companion. AWS announced the rebuilt service on
2026-11-30. It combines hosting, deployment previews, authentication, serverless
PostgreSQL and a generated data API. Reuse the current dashboard and typed
FastAPI projections; do not create another operator application or require
a frontend framework rewrite. The local/LAN console remains the primary
operator surface and fallback. No change to I1–I9, PAPER-V1 or Phase 10 gates.

## Architecture and permissions

```mermaid
flowchart LR
  L[Local AdvisorAI canonical services] --> P[Approved sanitized read projections]
  P --> S[Bounded outbound publisher]
  S --> A[Amplify optional read model]
  A --> U[Authenticated remote dashboard]
  L --> C[Local operator console]
```

- Start with static hosting and synthetic/public reports. Add authentication
  and cloud read models only if remote access is needed and qualified.
- The optional publisher is outbound-only over TLS, uses a narrowly scoped
  revocable identity, and is isolated from broker credentials and order tools.
  No public inbound access to the local API or direct access to local databases.
- Cloud PostgreSQL, if used, stores disposable, explicitly approved projections
  and non-sensitive UI preferences only; it is not another ledger, research
  memory, market-data warehouse, or source of execution truth. Preserve
  snapshot IDs, as-of timestamps, expiry, provenance, schema version and
  paper/testnet labels; use idempotent upserts and bounded retention.
- Enforce server-side authorization and per-owner isolation, default deny,
  session expiry/revocation, MFA or equivalent verified step-up capability
  where required, CSP, origin/CSRF protections, and secret-free browser builds.
  Do not assume Amplify authentication automatically satisfies the existing
  dashboard security contract.
- Public and private data must be separate. No raw account identifiers, tokens,
  credentials, restricted market/news data, prompts, private research artifacts
  or order details by default. Review data rights, residency, retention and
  disclosure before exporting even derived financial information.
- Initial remote dashboard is **read-only**: no start/stop, halt/resume, order,
  risk change, strategy promotion or live activation endpoints. Any remote
  command capability would need a separate threat model, owner approval and
  the existing typed command/risk controls. The emergency halt stays local
  and must work even if Amplify is unavailable.
- RiskKernel, OMS, NautilusTrader, Portfolio Constructor, Prefect/Hamilton,
  Hermes, Research Brain, DuckDB/Parquet/SQLite, collectors and GPU workloads
  remain on the governed local/dedicated compute plane. Amplify is not a
  24/7 Python/Docker trading host. Cloud failures never block reconciliation
  or alter the trading decision path.

## Free-first cost envelope

AWS's published Gen 3 Basic pricing checked 2026-12-10 (USD, subject to change):
$0/month; up to 25 apps with two environments each, two backends, 100 GB
monthly transfer and one million CDN requests per account; 5 vCPU-hours and
400 GB-hours of hosting compute including builds; 100 BCU-hours per backend
per month. Storage documentation specifies 2 GB-months per account and
1 GB-month per branch, with a 1 GiB hard branch storage limit. The pricing
summary also describes 1 GB-month per backend; verify the actual account
entitlements and use the stricter limit for planning.

Basic has no Amplify overage billing; service limits can pause builds,
the website or backend. The backend sleeps after five minutes of inactivity;
frequent polling/synchronization can consume its compute allowance even with
little traffic. A paused backend may require manual resume after reset.
Do not use continuous tick streaming or keepalive polling. CloudWatch Logs,
Route 53, domains and separate AWS services may charge independently;
the managed firewall on Basic does not include custom web ACL rules.

Target $0 incremental monthly hosting spend, not guaranteed zero total AWS
cost. Verify account eligibility, region support and pricing before admission.
Use event-driven/batched projections with coalescing, an upper rate and size
budget, on-demand reads, static assets and limited builds. Start with usage
warnings at 50% and 80% and disable optional publishing at a conservative
threshold (e.g. 90% of allowance); measure rather than assuming exact cost.
Set billing alerts, log retention/sampling and least-privilege IAM; do not
enable paid plans, overages or additional paid resources without owner approval.
A budget alert is not a hard global spending cap. Pro ($20/month) and Pro Plus
($45/month) are later options only after an explicit cost-benefit review.

## Admission sequence and acceptance

1. After PAPER-V1, review demand, region, data rights, account-level pricing,
   authentication, vendor lock-in and deployment support for the current
   React build. Compare with static hosting (e.g. Cloudflare Pages) or the
   existing private local/LAN console; use only one primary web host.
2. Deploy a synthetic-data preview on Basic with a reviewed GitHub branch,
   pinned build dependencies, narrowly scoped CI credentials and rollback
   to the last known-good build. No real trading data or credentials.
3. Test the read projection contract, authorization/tenant isolation,
   session expiry/revocation, data minimization, stale/offline states,
   duplicate/out-of-order snapshots, retention and audit receipts. Simulate
   quota exhaustion, cloud outage and publisher failure; the local operator
   console and trading safety paths must remain unaffected. Never display
   a stale cloud snapshot as live; if authentication fails, deny access.
4. Measure a representative workload (build time, bytes, CDN requests,
   BCU-hours, storage, latency, associated AWS costs), including reconnect
   and idle wake behavior. Record actual usage and monthly extrapolation,
   security review, fallback drill and an owner decision before real data
   is enabled. If cost, privacy or isolation gates fail, retain local hosting.
5. Keep exports provider-neutral and rebuildable from canonical read models;
   document deletion, credential revocation, rollback and migration. No
   cloud dependency becomes mandatory for PAPER-V1 or live admission.

## References

- [AWS Amplify](https://aws.amazon.com/amplify/)
- [AWS announcement, 2026-11-30](https://www.aboutamazon.com/news/aws/what-is-aws-amplify)
- [AWS Amplify pricing](https://aws.amazon.com/amplify/pricing/)
- [AWS pricing and spend limits](https://docs.aws.amazon.com/amplify/latest/userguide/pricing.html)
- [AWS backend capacity](https://docs.aws.amazon.com/amplify/latest/userguide/backend-capacity.html)
- [Secure operator dashboard](secure-operator-dashboard.md)
- [Technology decision register](../reference/technology-decision-register.md)
