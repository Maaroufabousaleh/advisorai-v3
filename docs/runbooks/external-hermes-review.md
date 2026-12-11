# External Hermes runtime review

This runbook records the distinction between AdvisorAI's repository Hermes
policy harness and the upstream Hermes Agent package. The upstream runtime is
reviewed only in a disposable environment. It never becomes an AdvisorAI
dependency and receives no broker, order, OMS, execution, withdrawal, or
production-write capability.

## Pinned review

The 2026-08-09 review pinned the upstream tag `v2026.8.3` to commit
`3c27eb6234bf91b8ceee9e9071591b31e9b148cb` and installed package version
`0.20.0` under `/tmp/advisorai-hermes-review.MK7wSX`. The AdvisorAI repository
was not modified by the installation.

The immutable report is:

`artifacts/phase0/external-hermes-review/20260809T162031Z/external-hermes-review.json`

Report SHA-256:

`2fcfe86c151bffe2f4c59af0f7e0e029005a4ad94675c47fc3c18348a151b51c`

The task used one synthetic loopback OpenAI-compatible endpoint, the
`delegation` toolset, a four-turn limit, and one leaf subagent. A dummy key was
used only to satisfy the client interface. No AdvisorAI secret was mounted.
The task exited successfully and measured a maximum resident set size of
126,508 KiB.

## OS namespace result

The task was executed inside WSL2 using:

```text
unshare --user --map-root-user --mount --net --pid --fork --mount-proc
```

The loopback interface was explicitly enabled for the local synthetic endpoint;
a non-loopback connection failed closed with `errno 101`. The probe therefore
demonstrates user, PID, mount, and network namespace behavior for this host.
It does not attest filesystem restriction, seccomp, direct native syscall
containment, or C-extension containment: the mounted `/mnt/c` path remained
writable from the namespace. Formal Phase-8 admission remains closed.

## Reproduction and interpretation

Reproduce only in a new disposable directory, with a synthetic local endpoint
and no credential files. Pin the exact upstream revision, inspect its entry
points and toolsets, bound turns and delegation depth, measure RSS/latency,
and preserve the complete command/output hashes. Destroy or quarantine the
environment after the review.

The report is external-runtime evidence for Phase 0, not real provider-route
evidence and not formal Hermes or Phase-8 admission. A future formal admission
requires the earlier phase gates and a host boundary that attests the required
native/process/filesystem/credential restrictions.

## Local Docker boundary measurement

On 2026-08-10, the host-supported Docker runtime was measured independently of
the pinned Hermes review with:

```text
scripts/probe_phase8_os_sandbox.py --evidence-dir artifacts/phase8/os-sandbox-probe
```

The immutable report is
`artifacts/phase8/os-sandbox-probe/20260810T050947.907604Z/phase8-os-sandbox-probe.json`
with SHA-256
`1671cd03a821a5751ff046d3732c009cb5a727b6b59d8e1bc89dc829196a7b1a`.
The probe used a pre-existing local Alpine image with no pull, the explicit
local Docker socket, no repository or credential mounts, Docker `--network
none`, a root-identity read-only root, a constrained writable tmpfs, all
capabilities dropped, `no-new-privileges`, and CPU/memory/PID ceilings. It
measured zero external network calls, denied root filesystem writes, allowed
only the declared tmpfs write, reported zero effective capabilities, denied
the bounded unshare/mount escape probes, and allowed a bounded child shell.

This is real host-boundary evidence, but not formal Hermes admission. The
report explicitly leaves universal native syscall containment, C-extension containment,
credential isolation, production-tree isolation, and a real Hermes capability
task as `not_attested`; the sandbox remains quarantined until the earlier phase
gates and the remaining admission evidence are complete.

## Native harness host sandbox (bubblewrap)

`HermesIsolationRunner` (the AdvisorAI native harness, not the upstream
Hermes Agent above) has an opt-in bubblewrap backend:
`HermesSandboxPolicy(require_host_sandbox=True)` or
`HermesIsolationRunner(policy, use_host_sandbox=True)`. Bubblewrap is
auto-detected with `shutil.which("bwrap")`; when the host backend is
required but bubblewrap is missing, the run fails closed
(`host_sandbox_unavailable:bwrap_not_found`) instead of silently falling
back to the in-process Python guards. The child runs with all namespaces
unshared (no network), all capabilities dropped, `--die-with-parent`, a
dedicated tmpfs mounts (`/hermes-tmp` as `TMPDIR`, `/hermes-home` as `HOME`;
never tmpfs on `/tmp` or `/home`, which can shadow binds beneath them),
`--clearenv` with only `HOME`, `TMPDIR`, `PATH`,
and a resolved `PYTHONPATH`, read-only binds limited to system libraries,
the interpreter prefix, and the repository/source roots, and a writable
bind of a per-run sandbox directory. The Python-level network,
filesystem, and process guards plus the credential environment scrub
still run inside the child as defense-in-depth; policies with a network
allowlist are rejected under the host backend rather than sharing the
network namespace. Host-backend tasks must be importable module-level
callables (a fresh interpreter cannot inherit closures); pickleable
scalar/container module globals are snapshotted from the parent so the
established fork-global pattern (builder packet path, denial probes)
keeps working.

Evidence (2026-12-11, `tests/native_delivery/test_i6_hermes.py`): the
ctypes `libc.open` write probe that bypasses the Python guards in-process
is denied by the mount namespace under bubblewrap — the task reports
`wrote: False` and the host target verified absent afterwards; without
bubblewrap the probe remains a strict xfail documenting the leak.
Credential-named environment remains absent under the host backend.
Residual: read access to the read-only binds (system and repository
roots) is NOT denied by this backend — only write containment is
attested by the ctypes probe; native read exfiltration remains
unattested and is bounded in-process only by the Python guards.
This closes the demonstrated ctypes-write leak for the native harness
on hosts with bubblewrap; it is not formal Hermes admission, does not
attest universal native syscall containment, and does not change the
upstream-runtime review above. I6 remains OPEN pending a real-model run.

## Real-model smoke via loopback LiteLLM proxy (2026-12-11)

One bounded real-model task of the pinned upstream Hermes Agent ran: a
synthetic PUBLIC packet in, a validated HypothesisCard-like JSON artifact
out (`/sandbox/hypothesis.json`), via a host-side LiteLLM proxy bound to
`127.0.0.1` only. Machine record:
`docs/runbooks/external-hermes-real-smoke-2026-12-11.json`
(runner: `scripts/run_hermes_real_model_smoke.py`, gated by
`ADVISORAI_RUN_HERMES_SMOKE=1`; tests:
`tests/native_delivery/test_hermes_real_model_smoke.py`, live test
skip-guarded).

Environment: clone `v2026.8.3` at commit
`3c27eb6234bf91b8ceee9e9071591b31e9b148cb` (224 MiB), editable install of
`hermes-agent` 0.20.0 into `/tmp/hermes-smoke-venv` (132 MiB), LiteLLM
1.113.2 (`litellm[proxy]`) into `/tmp/litellm-proxy-venv` (794 MiB). Proxy
config holds exactly one alias (`hermes-smoke-free` →
`openrouter/meta/muse-ember-1.1:free`), verified via `/v1/models` returning
only that id; upstream key reached the proxy process by name only through
`CredentialResolver` scope `LITELLM` (never sourced, never printed; proxy
debug off; synthetic in-process master key). Recorded run: 2 model calls
(3711 in / 1140 out tokens, estimated cost US$0.0 with `cost_status`
`unknown`), 10.7 s wall, peak RSS 134.1 MiB, artifact SHA-256
`29467879e76c53baa597fb1a32c78cc2b9f0a6d67243d022287ab85a35568803`.
Bounds: 4 turns (`HERMES_MAX_ITERATIONS=4`), file toolset only,
`api_max_retries: 0`, 600 s wall, ≤15 calls. Development attempts spent
10 Hermes API calls in total (2 rejected by proxy auth before any upstream
completion, 2 in the recorded run, 6 in repeated live-test executions);
the byte content of the artifact differed between runs (semantic fields
stable, wording not deterministic), so "reproducible" here means
schema-valid and source-linked, not byte-identical.

Credential isolation (asserted): child env names were exactly the expected
set plus bwrap-added `LC_CTYPE`/`PWD`; the real key's SHA-256 was absent
from child env values; the synthetic key was present only as
`OPENAI_API_KEY`; real/synthetic values were absent from all recorded
output and the proxy log; the proxy was shut down after the run.

Honest sandbox labels: this runner mirrors the foundry bwrap posture
(cap-drop ALL, `--clearenv`, read-only binds, writable sandbox bind) but
deliberately uses `--unshare-all --share-net` because the foundry host
backend's `--unshare-all` (no shared net) cannot reach the loopback proxy
and its in-process guards block the upstream CLI's subprocess/file writes.
Therefore **network-egress denial is NOT attested by this run** (the child
shares the host network namespace; no terminal/web toolset was enabled, but
native egress is undenied). Filesystem probes: writing into the read-only
venv bind was denied (`OSError`) and both host escape markers were absent
afterwards; a write to the sandbox rootfs succeeded inside the ephemeral
bwrap root only (not a host path). This is upstream-runtime real-model
evidence, not formal Hermes/Phase-8 admission.

**I6 claim boundary:** the roadmap I6 PASS line requires actual upstream
Hermes work to export one reproducible *candidate* with durable
source-linked good and bad outcomes surviving restart. This smoke exported
a HypothesisCard-like JSON only — no code candidate, no registry
persistence/replay, no good/bad pair — so **I6 stays OPEN; no PASS is
claimed.**

`LIVE-CAPITAL DEPLOYMENT IS NOT APPROVED.`
