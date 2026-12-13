# Agent Workspace Service · OpenSandbox and MCP

**Reference only · proposed contract v1 · 2026-12-12.** Build, test, operate and release the gateway and OpenSandbox deployment separately in the proposed agent-workspace-service project. They are outside both the AdvisorAI and AIAT roadmaps. This copy grants no deployment approval, introduces no dependency and records no certification. Keep both copies identical. Reconcile future changes against a reviewed service release and contract tests before changing clients.

## Who owns what

| Component | Responsibility |
| --- | --- |
| Calling system | Authenticate the actor, authorize the task and effects, choose minimum isolation, own budgets, approvals, retries and acceptance of results. |
| Workspace Gateway | Offer a private MCP endpoint, verify grants, map profiles to qualified providers, reserve capacity, fence leases, stage data and emit redacted events. This is proposed service code. |
| [OpenSandbox](https://github.com/opensandbox-group/OpenSandbox) | Supply sandbox lifecycle and execution primitives. Use its supported SDK and pinned server release. Verify each deployment's runtime, filesystem, networking and expiry behavior. |
| Provider inside the sandbox | Execute bounded commands, browser actions or GUI actions. A provider cannot choose its host, identity or privileges. |

Deploy the same bundle independently on each system's VM. Start with Compose supervised by systemd, one gateway writer and a local durable SQLite ledger per installation. Separate issuers or audiences, storage roots, service credentials, network policy and quotas. Do not share writable profiles across installations. A multi-host pool needs transactional shared reservations and fencing before adding schedulers. Keep orchestration and business records in the caller.

## One workspace identity per agent, bounded concurrent compute

Provision a logical namespace for every authorized agent. Only a task needing execution consumes a sandbox. Derive the owner from authenticated installation, project, agent and identity scope. Bind each active lease to a run, task, purpose, policy digest and generation. A delegated child gets its own subject, narrower grants and a share of the parent budget. No ambient access to sibling sessions, cookies, screens or files.

| Smallest qualifying profile | Typical use | State boundary |
| --- | --- | --- |
| No workspace | Planning, retrieval through approved APIs, review | Caller records only |
| CLI | Tests, document conversion, generated experiments | Fresh task root, immutable inputs, declared outputs |
| Browser | Web research and UI tests | Private browser process and profile per lease. Start with Playwright. Evaluate Browser Use or Camofox only when justified. |
| Desktop | Native GUI or human handoff | Private display and input channel. Test the upstream noVNC example first. Qualify GUI input separately. |

A desktop may include its own CLI and browser when policy permits. Count all processes against its limits. Never automatically start three environments. Reuse only the same live authorized task with compatible image, isolation, scope and profile. Serialize conflicting writes and interactive control. A second simultaneous task must acquire a separate lease or queue. Never recycle used writable layers between owners.

Set hard installation, project, agent and profile ceilings for concurrent slots, CPU, RAM, PIDs, disk, output bytes, time and GPU. Reserve the entire resource vector atomically, including warm capacity and pending creates. Default to one active workspace per agent. Require an explicit bounded exception for parallel work. Use fair queues with deadlines and cancellation. For example, with six total slots and two desktop slots, ten desktop requests run at most two at once, even with idle CLI capacity. Start cold. Add clean, identity-free warm capacity only after measuring startup latency and memory.

## MCP interface proposed by the gateway

Use [MCP authorization](https://modelcontextprotocol.io/specification/latest/basic/authorization) for remote HTTP, validate issuer, audience, expiry and scopes per request, and authenticate the calling workload. Resolve an opaque grant against trusted caller policy. Never trust model-supplied ownership fields or forward client tokens to providers. Keep lifecycle credentials and raw runtime endpoints private. Negotiate contract version and capabilities before acquiring.

| Tool | Inputs and behavior |
| --- | --- |
| workspace_profiles | Return authorized profiles, limits, qualified isolation and available actions. Discovery alone grants nothing. |
| workspace_acquire | Grant reference, run/task, purpose, profile, minimum isolation, requested TTL, resource limits, optional state reference and request key. Return queued ticket or lease, generation, effective profile, runtime evidence reference and expiry. |
| workspace_status | Resolve a ticket, request key or lease under its owner. Return phase, remaining time, action outcome and reason code. |
| workspace_renew / workspace_release | Check lease and generation. Revalidate caller authority and hard deadline. Release is idempotent and may cancel a ticket. |
| workspace_exec / browser_action / desktop_action | Require live lease, generation, action key and typed arguments. Enforce capability, time, output and destination limits. Return bounded output or artifact references. |
| artifact_import / artifact_export | Transfer scoped, hashed objects through staging. Validate paths, types, size and ownership. Quarantine outputs pending caller review. |
| state_save | Save allowlisted durable data with owner, schema, image digest, checksum, retention and provenance. Restore through acquire after reauthorization. |

Example sequence for a worker whose test timed out during transport

1. Acquire CLI for task T with key K. A lost reply triggers status by K. Unchanged retries return the same ticket or lease. Changed payload under K returns CONFLICT.
2. Submit the test with action key A. On disconnect, look up A. If execution is uncertain, mark UNKNOWN and reconcile before any repeat. Never replay a non-idempotent effect automatically.
3. Export the test report by digest. Release in a finally path. The consumer separately validates the report and decides whether the work passed.

## Lifecycle, persistence and recovery

1. Persist the request fingerprint and reservation before creation. Attach a correlation label. On ambiguous creation reconcile provider inventory before retry. Mark READY only after runtime and policy checks. Return UNSUPPORTED or DENIED when isolation, identity or egress cannot be enforced.
2. Enforce the shortest caller, grant, host and service deadline. Set provider expiry as a backstop. Disable [renew-on-access](https://open-sandbox.ai/guides/renew-on-access) for these leases. Traffic and polling do not establish progress. Warn before idle expiry. Let a running bounded job report progress under its original deadline.
3. A persistence request needs a purpose, retention limit and approval. Save selected files and resumable application metadata by default. Exclude memory images, credentials, cookies and tokens. For approved login continuity use a separate encrypted identity store and scoped reauthentication. Untrusted jobs remain credential-free. A daily review can flag duplicates and stale state without keeping a desktop alive for a day.
4. On cancellation, revocation, timeout or host loss, fence actions immediately, revoke access, stop processes and destroy compute. Save only previously authorized data while authority remains valid. Report failed saves explicitly. Keep capacity charged until teardown is confirmed. Reconcile orphaned resources at startup and periodically. Restore verified compatible data into fresh compute under a new generation.
5. Write sequenced events and an outbox transactionally. Consumers deduplicate by installation and event ID, reject stale generations and reconcile gaps via status. Use deterministic expiry and cleanup even when models or consumers are offline. Record actor, run, policy, image, actual runtime, timestamps, reason, usage, artifact digests and cleanup outcome. Redact payloads and screen contents.

## Independent implementation and qualification plan

| Service stage | Evidence before proceeding |
| --- | --- |
| 1. CLI vertical slice | Pin SDK, server, image and host configuration. Demonstrate authenticated acquire, bounded command, export and verified teardown. Deny privileged mounts, host sockets, metadata endpoints and undeclared network access. |
| 2. Reliability | Race duplicate requests, exhaust quotas, interrupt create and release, restart the gateway and revoke a live grant. Verify a single reservation per key, zero stale actions and eventual inventory reconciliation. |
| 3. Browser and GUI | Run two agents concurrently. Prove separate input, display, storage and downloads. Exercise idle expiry, failed save, cross-owner restore denial and successful clean restore. |
| 4. Consumer qualification | Test each host, profile and isolation class independently. Record queue and startup p95, peak resources, cleanup delay, residual objects and cost per completed task against the current path. Require zero unauthorized access, silent downgrades and unexplained residue. |

Keep each consumer opt-in. On regression disable new admissions, drain or revoke leases, reconcile artifacts and return eligible future jobs to a previously approved route. Block work if no equivalent route is qualified. Never move an uncertain in-flight effect to another backend.

## Provider selection and duplication review · 2026-12-13

Source review only. The choices below specify the first experiment. No host, isolation class, cost saving or production readiness has been demonstrated. Pin revisions, image digests and notices in the experiment report. Recheck upstream behavior at those revisions.

| Need | Evidence and decision | What to avoid |
| --- | --- | --- |
| Desktop provisioning | Start with the [OpenSandbox desktop example](https://github.com/opensandbox-group/OpenSandbox/blob/main/examples/desktop/main.py). It already brings up a virtual X display and a VNC path with a noVNC URL. Use one desktop inside the existing lease. | A second VM manager, public VNC ports or copying example credentials into links or logs. |
| Live preview and handoff | Use [noVNC](https://github.com/novnc/noVNC) through a private authenticated WebSocket proxy. [OpenMausBot's viewer](https://github.com/milind-soni/OpenMausBot/blob/main/src/lib/desktop-connection.ts) uses the same client plus application-specific relay and platform helpers. Study its UX. | Embedding an entire bot server to display pixels. Its [stdio MCP tools](https://github.com/milind-soni/OpenMausBot/blob/main/docs/mcp-server.md) coordinate bots and explicitly exclude VM lifecycle. Review [licensing boundaries](https://github.com/milind-soni/OpenMausBot/blob/main/LICENSING.md) before any code reuse. |
| GUI input | Test bounded X11 actions with [xdotool](https://github.com/jordansissel/xdotool) on the lease's own display. Evaluate [Cua](https://github.com/trycua/cua) for richer UI inspection if it can target only that display. | Host desktop access, arbitrary shell interpolation or assuming X11 behavior on Wayland. |
| Desktop alternative | Compare [ScreenEnv](https://github.com/huggingface/screenenv/blob/main/src/screenenv/remote_provider/docker/provider.py) only if its action interface saves work. Its Docker provider owns containers. Test [KasmVNC](https://github.com/kasmtech/KasmVNC) as a whole streaming alternative if latency or bandwidth is inadequate. | Running ScreenEnv's Docker provider inside a lease or assuming KasmVNC is a drop-in noVNC endpoint. |
| Browser | Start with [Playwright](https://github.com/microsoft/playwright/blob/main/packages/playwright-core/src/client/browserType.ts) inside the lease. Prefer its native protocol. For an already running Chromium instance, test private CDP attachment. Compare [Browser Use](https://github.com/browser-use/browser-use/blob/main/browser_use/browser/browser.py) only on tasks that need adaptive navigation. | Creating another browser per tool call, relying on unsupported CDP headers, exporting debug endpoints or sending private data to an unapproved model. |

### Ownership and handoff

Use upstream lifecycle primitives before adding code. The gateway stores authorization, reservations and correlation with provider IDs. OpenSandbox manages the actual sandbox. The consumer owns the business task, queue priority and acceptance. Allow one outstanding capacity ticket per attempt. If the provider cannot admit work by the claim deadline, cancel the ticket and let the caller reschedule. Never maintain two independently retrying work queues.

Start viewers read-only with input blocked at the server. An approved takeover pauses the agent, drains pending input and advances an input generation before granting one operator control. Enforce it on every action including clipboard and file transfer, both disabled by default. If the viewer disconnects, revoke control and pause. Resume only after authorization and a fresh screen read. Close sockets on expiry. If the proxy cannot enforce this, ship view-only or disable viewing entirely.

### Experiment and retirement criteria

1. Run the same pinned workload on the current route and candidate separately with synthetic data. Include a CLI build, a browser task, a native GUI edit with takeover and two concurrent agents. Repeat cold and warm runs on the same host. Never dual-run real external effects.
2. Record task success, queue and ready p95, peak memory, CPU seconds, browser process count, streamed bytes, model cost, input latency and teardown time. Count services, dependencies and custom maintenance paths added and removed. Compare idle and peak inventory after repeated acquire/release cycles.
3. Test owner mismatch, stale input, failed renewal, restart, exhausted quotas and loss of the viewer. Require zero unauthorized actions, leaked state, duplicate effects or residual compute after reconciliation. Set performance and budget limits before testing. Reject candidates that add operational complexity without a measured benefit.
4. Enable one qualified profile at a time. Stop new admissions on regression, reconcile active leases, retain audit evidence and restore the previous qualified route for new work only. Remove superseded launchers, dependencies, flags and runbook steps only after a rollback drill and a caller inventory show they are unused. Preserve historical evidence and independent safety probes.
