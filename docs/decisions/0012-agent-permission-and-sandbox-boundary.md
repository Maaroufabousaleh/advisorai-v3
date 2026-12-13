# ADR 0012: Agent permission classes independent of sandbox backend

**Status:** accepted planning authority. Host-qualified backend selection and
capability admission remain pending.

## Context

Hermes, generated code, browser tasks, research agents, and imported
capabilities have different trust and authority needs. Docker, gVisor, Kata,
and microVMs are implementation backends; none defines AdvisorAI's business
permissions by itself. A backend being installed or a container starting does
not prove that a workload cannot read host secrets or affect trading state.

## Decision

Every job is assigned a trust class and an explicit capability profile before
launch. Permissions default to deny and include filesystem mounts and access
modes, network destinations, secret scopes, process and resource limits, GPU
visibility, timeout, artifact export, cleanup, and audit identity.

| Trust class | Intended workload | Required boundary |
|---|---|---|
| TRUSTED_CORE | Reviewed deterministic application services | Writes only to the stores and paths owned by that service; secret scope is explicit and least-privilege. |
| TRUSTED_OPERATOR_TOOL | Owner-facing local administration and recovery tools | Typed, confirmed, audited operations; no implicit trading or live-mode authority. |
| RESTRICTED_RESEARCH | Reviewed read-only analysis over immutable snapshots | Read-only snapshot mounts; no broker, order, or RiskKernel access; network and GPU use are explicit. |
| UNTRUSTED_RESEARCH | Generated code, imported research tools, and agent-authored experiments | No credentials; no host write mounts; default-deny network; bounded CPU/RAM/time; controlled artifact export only. |
| UNTRUSTED_NATIVE | Unreviewed native binaries or workloads requiring a stronger kernel boundary | Qualified VM-backed isolation is required; fail closed if unavailable; never fall back silently. |

The backend-selection policy is separate from this matrix. Hardened Docker is
a convenience baseline, not a VM-equivalent boundary. gVisor and Kata may be
prototyped after host qualification. Firecracker is deferred until a concrete
workload justifies its operational cost. No backend receives a broker
credential, OMS handle, RiskKernel mutation permission, or live order tool.

## Required qualification evidence

Before any untrusted capability is admitted, record the host/backend identity
and exact image or binary digest; verify default-deny networking, scoped mounts,
absence of implicit host secrets, bounded process/CPU/RAM/time, GPU policy,
explicit artifact-export path, adversarial filesystem/network/process fixtures,
resource-exhaustion behavior, crash cleanup, and sandbox identity in the audit
ledger. Repeat on each materially different host or backend configuration.

If the selected isolation mechanism is absent or fails a required check, the
job does not run under a weaker boundary. Exported artifacts are scanned,
hashed, schema-validated, and independently reviewed before local registration.

## Consequences

**Compatibility note · proposed adapter only.** Apply this decision before [workspace acquisition](../reference/open-sandbox-mcp.md). Translate SandboxMission and SandboxPolicy into a scoped grant. Preserve image and rootfs digests, resolved input scope, output directory, resource limits, provenance and network denials. Reject unknown mappings. Stage immutable copies by digest across hosts. Never send arbitrary client host paths.

RESTRICTED_RESEARCH permits read-only snapshots. UNTRUSTED_RESEARCH needs a qualified boundary with no credentials. UNTRUSTED_NATIVE requires verified VM isolation such as qualified Kata. A gVisor profile cannot satisfy it. Keep trusted core and operator authority outside agent sessions. Require observed backend evidence before dispatch and reject a mismatched runtime even if the requested profile name matches.

Phase 8 owns Hermes capability sandbox evidence. A draft backend PR or local
Docker measurement does not establish Kata runtime qualification or Phase 8
admission. The permission contract survives backend replacement.

### Existing infrastructure and migration decision

Targeted source review at d05b3c0. These are conditional migration decisions. No current route has been retired. The external service remains outside the delivery plan.

| Component | Disposition and verification |
| --- | --- |
| [Mission, policy and selection](../../src/advisorai/capabilities/sandbox.py) | **Keep** trust classification, approved roots, digest checks, egress verification, GPU authorization, provenance and selection evidence. **Adapt** selection to separate the provider from the required isolation class. An OpenSandbox identifier proves no runtime property. |
| Same module, SandboxBackend.prepare and SandboxProcessRunner | **Adapt** before local launch preparation. The local runner explicitly invokes Docker. Introduce an opt-in remote executor consuming the validated mission and returning equivalent SandboxRunResult evidence. Never fabricate a Docker launch spec or send a local Docker command to the gateway. |
| _DockerSandboxBackend, KataSandboxBackend and HardenedDockerSandboxBackend | **Defer retirement.** Both concrete backends share local implementation. Replace direct creation, polling and cleanup only for migrated missions. Retain local support where offline operation, qualification probes or a stronger boundary still require it. Kata remains a possible runtime. |
| [Hermes verification](../../src/advisorai/research/hermes_verify.py) and [OS probe](../../scripts/probe_phase8_os_sandbox.py) | **Keep** builder restrictions, immutable artifact registration and independent testing. The local Docker probe measures its own host. Add equivalent evidence from the actual remote runner before accepting a profile. Neither test substitutes for the other. |

Start disabled. Stage one credential-free, network-denied research mission. Compare exit reason, bounded output, hashes, resource enforcement, negative probes and cleanup. Verify a rejected input never reaches compute. Test VM-required denial separately. On failure revoke the attempt, quarantine exports and reconcile before retry. Restore the prior qualified selector for future missions. Inventory imports, operator scripts and probe dependencies before deleting local paths. Exchange sandboxes, order controls and model lifecycle remain separate.

## References

- [Technology and integration decision register](../reference/technology-decision-register.md)
- [Phase 8 Hermes and Skill Foundry](../plans/phase-08-hermes-skill-foundry.md)
- [Security model](../../SECURITY.md)
- [Runtime dependency boundary](0006-runtime-dependency-boundary.md)
