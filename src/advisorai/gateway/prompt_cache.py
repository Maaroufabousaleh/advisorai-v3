"""Opt-in prompt compilation, exact-response caching, and cache telemetry.

Everything in this module is off by default: it is only consulted when a
``RouteProfile`` sets ``prompt_compile_enabled`` / ``exact_cache_enabled``.

Safety invariants (enforced here, not by callers):

* Compilation is *structural only* — stable section ordering, exact-duplicate
  block removal, and priority-based evidence trimming.  Block text is never
  semantically rewritten, summarized, or paraphrased.
* Instructions, schema blocks, source references, cutoffs, negative-evidence
  markers, explicitly protected blocks, and the task itself are never dropped
  by trimming, even when the result stays over budget.
* The exact-response cache never stores restricted privacy classes or
  confidential/secret data classes, and only stores responses that are valid:
  a schema-validated structured payload, or plain text with ``finish=stop``.
* Token numbers produced here are ``ESTIMATE``s (chars/4).  Provider-reported
  usage, when present, is recorded post-hoc as metadata and never silently
  substituted for the estimate.
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from typing import Literal

from advisorai.ports import (
    GatewayDataClass,
    GatewayInvocationMode,
    GatewayMessage,
    GatewayRequest,
    GatewayResponse,
    GatewayRoute,
    ToolExecutionStatus,
    validate_gateway_output,
)

PromptBlockKind = Literal[
    "instruction",
    "schema",
    "evidence",
    "history",
    "task",
    "source_ref",
    "cutoff",
    "negative_evidence",
]

#: Block kinds that trimming must never drop.
PROTECTED_KINDS: frozenset[str] = frozenset(
    {"instruction", "schema", "source_ref", "cutoff", "negative_evidence", "task"}
)

#: Privacy classes that must never enter the exact-response cache.
RESTRICTED_PRIVACY_CLASSES: frozenset[str] = frozenset({"restricted", "secret", "credential"})

#: Data classes that must never enter the exact-response cache.
RESTRICTED_DATA_CLASSES: frozenset[GatewayDataClass] = frozenset(
    {GatewayDataClass.CONFIDENTIAL, GatewayDataClass.SECRET_EXECUTION}
)

ESTIMATE_BASIS = "char_div_4_estimate"

#: Bumped whenever compilation semantics change; part of the cache key so a
#: new compiler can never serve a hit produced under different semantics.
COMPILER_VERSION = "prompt-compiler-v1"

_TAG_RE = re.compile(
    r"^\[(evidence|instruction|schema|history|task|source_ref|cutoff|negative_evidence)"
    r"(?:\s+([^\]]*))?\]\s*",
    re.IGNORECASE,
)
_PRIORITY_RE = re.compile(r"priority\s*=\s*(-?\d+)", re.IGNORECASE)


def estimate_tokens(text: str) -> int:
    """Rough token ESTIMATE: ``ceil(len(text) / 4)``.  Never a provider count."""
    return (len(text) + 3) // 4 if text else 0


@dataclass(frozen=True, slots=True)
class PromptBlock:
    """One explicitly classified prompt block.

    ``priority`` only orders *evidence* trimming (higher is kept longer).
    Blocks are protected by default: only a block explicitly marked
    ``droppable`` (a trusted ``[evidence priority=N]`` tag at block start)
    may ever be trimmed.  ``protected`` blocks are never dropped.
    """

    kind: PromptBlockKind
    content: str
    priority: int = 0
    protected: bool = False
    source_index: int = 0
    droppable: bool = False

    @property
    def is_protected(self) -> bool:
        return self.protected or self.kind in PROTECTED_KINDS or not self.droppable

    @property
    def sha256(self) -> str:
        return sha256(self.content.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class CompiledPrompt:
    """Result of compilation: assembled text plus auditable metadata."""

    text: str
    system_text: str
    estimated_tokens: int
    budget_tokens: int | None
    over_budget: bool
    kept_block_count: int
    dropped_block_shas: tuple[str, ...] = ()
    deduplicated_block_shas: tuple[str, ...] = ()
    provider_input_tokens: int | None = None
    # False for structured/tool modes: the full compiled assembly (incl.
    # evidence trim) is NOT what is dispatched — only system text is.
    applied_to_payload: bool = True

    @property
    def sha256(self) -> str:
        return sha256(self.text.encode("utf-8")).hexdigest()

    @property
    def char_count(self) -> int:
        return len(self.text)

    def metadata(self) -> dict[str, object]:
        """Whitelist metadata safe to attach to a gateway response record."""
        meta: dict[str, object] = {
            "prompt_token_estimate": self.estimated_tokens,
            "prompt_token_estimate_basis": ESTIMATE_BASIS,
            "compiled_prompt_chars": self.char_count,
            "compiled_prompt_sha256": self.sha256,
            "compiled_blocks_kept": self.kept_block_count,
            # Never report a trim that was not applied to the dispatched
            # payload (structured modes dispatch system text only).
            "compiled_blocks_dropped": len(self.dropped_block_shas)
            if self.applied_to_payload
            else 0,
            "compiled_blocks_deduplicated": len(self.deduplicated_block_shas),
            "prompt_over_budget": self.over_budget if self.applied_to_payload else False,
            "prompt_compile_applied_to_payload": self.applied_to_payload,
            "prompt_compiler_version": COMPILER_VERSION,
        }
        if self.budget_tokens is not None:
            meta["prompt_context_budget_tokens"] = self.budget_tokens
        if self.provider_input_tokens is not None:
            meta["provider_input_tokens"] = self.provider_input_tokens
        return meta


def _parse_tagged(content: str) -> tuple[str | None, str, int, bool]:
    """Parse an explicit ``[kind priority=N protected]`` prefix, if present.

    This reads caller-supplied tags only; untagged content is returned
    unchanged for role-based classification.
    """
    match = _TAG_RE.match(content)
    if match is None:
        return None, content, 0, False
    kind = match.group(1).lower()
    params = match.group(2) or ""
    priority_match = _PRIORITY_RE.search(params)
    priority = int(priority_match.group(1)) if priority_match else 0
    protected = "protected" in params.lower()
    return kind, content[match.end() :], priority, protected


def blocks_from_request(request: GatewayRequest) -> tuple[PromptBlock, ...]:
    """Classify request messages into blocks without altering their text.

    Trust model: only a tag at the very start of a non-tool message is
    honored, and only an explicitly tagged ``[evidence priority=N]`` block
    is droppable.  Untagged messages are protected by default (never
    trimmed).  Tool-result content is untrusted: any leading tag token is
    stripped before classification and the block is protected evidence —
    tool content can never make itself droppable or reclassify itself.
    Tags elsewhere in a message (not at block start) are inert text.
    """
    user_positions = [
        index for index, message in enumerate(request.messages) if message.role.lower() == "user"
    ]
    last_user = user_positions[-1] if user_positions else -1
    blocks: list[PromptBlock] = []
    for index, message in enumerate(request.messages):
        role = message.role.strip().lower()
        if role == "tool":
            _kind, content, _prio, _prot = _parse_tagged(message.content)
            blocks.append(
                PromptBlock(kind="evidence", content=content, protected=True, source_index=index)
            )
            continue
        tag_kind, content, priority, protected = _parse_tagged(message.content)
        droppable = False
        if tag_kind is not None:
            kind = tag_kind  # type: ignore[assignment]
            droppable = kind == "evidence" and not protected
        elif role in {"system", "developer"}:
            kind = "instruction"
            protected = True
        elif role == "assistant":
            kind = "history"
            protected = True
        elif role == "user" and index == last_user:
            kind = "task"
            protected = True
        else:
            kind = "evidence"
            protected = True  # untagged user evidence: protected by default
        if kind in PROTECTED_KINDS:
            protected = True
            droppable = False
        blocks.append(
            PromptBlock(
                kind=kind,  # type: ignore[arg-type]
                content=content,
                priority=priority,
                protected=protected,
                source_index=index,
                droppable=droppable,
            )
        )
    return tuple(blocks)


_SECTION_ORDER: tuple[tuple[str, str], ...] = (
    ("instruction", "instructions"),
    ("schema", "schema"),
    ("source_ref", "source_refs"),
    ("cutoff", "cutoffs"),
    ("negative_evidence", "negative_evidence"),
    ("evidence", "evidence"),
    ("history", "history"),
    ("task", "task"),
)
_SYSTEM_KINDS = frozenset({"instruction", "schema", "source_ref", "cutoff", "negative_evidence"})


def _assemble(blocks: Sequence[PromptBlock]) -> str:
    sections: list[str] = []
    for kind, header in _SECTION_ORDER:
        contents = [block.content for block in blocks if block.kind == kind]
        if contents:
            sections.append(f"[{header}]\n" + "\n\n".join(contents))
    return "\n\n".join(sections)


@dataclass(frozen=True, slots=True)
class PromptCompiler:
    """Deterministic, structure-only prompt compiler.

    Ordering is always instructions + schema (+ protected markers) before
    evidence before history before task.  Exact-duplicate blocks (identical
    content) keep only their first occurrence in canonical order.  When the
    assembled ESTIMATE exceeds ``context_budget_tokens``, lowest-priority
    evidence blocks are dropped (ties: larger blocks first, then later
    source positions first) until within budget or only protected blocks
    remain; the result then reports ``over_budget=True`` instead of dropping
    protected content.
    """

    context_budget_tokens: int | None = None

    def __post_init__(self) -> None:
        if self.context_budget_tokens is not None and self.context_budget_tokens < 1:
            raise ValueError("prompt context budget must be positive")

    def compile_blocks(
        self,
        blocks: Sequence[PromptBlock],
        *,
        budget_tokens: int | None = None,
        applied_to_payload: bool = True,
    ) -> CompiledPrompt:
        budget = budget_tokens if budget_tokens is not None else self.context_budget_tokens
        if budget is not None and budget < 1:
            raise ValueError("prompt context budget must be positive")
        # Canonical order first, then exact-duplicate removal keeping the
        # first occurrence in that order.
        ordered = sorted(
            blocks,
            key=lambda block: (
                next((i for i, (kind, _) in enumerate(_SECTION_ORDER) if kind == block.kind), 99),
                block.source_index,
            ),
        )
        # Dedup is scoped WITHIN kind: identical content in a different kind
        # (e.g. an instruction repeated as the task) never drops the later kind.
        seen: set[tuple[str, str]] = set()
        kept: list[PromptBlock] = []
        deduplicated: list[str] = []
        for block in ordered:
            key = (block.kind, block.content)
            if key in seen:
                deduplicated.append(block.sha256)
                continue
            seen.add(key)
            kept.append(block)
        dropped: list[str] = []
        text = _assemble(kept)
        if budget is not None:
            while estimate_tokens(text) > budget:
                # Only explicitly droppable (trusted tagged) evidence trims.
                droppable = [
                    block
                    for block in kept
                    if block.kind == "evidence" and block.droppable and not block.protected
                ]
                if not droppable:
                    break
                victim = min(
                    droppable,
                    key=lambda block: (block.priority, -len(block.content), -block.source_index),
                )
                kept.remove(victim)
                dropped.append(victim.sha256)
                text = _assemble(kept)
        system_text = _assemble([block for block in kept if block.kind in _SYSTEM_KINDS])
        return CompiledPrompt(
            text=text,
            system_text=system_text,
            estimated_tokens=estimate_tokens(text),
            budget_tokens=budget,
            over_budget=budget is not None and estimate_tokens(text) > budget,
            kept_block_count=len(kept),
            dropped_block_shas=tuple(dropped),
            deduplicated_block_shas=tuple(deduplicated),
            applied_to_payload=applied_to_payload,
        )

    def compile_request(
        self, request: GatewayRequest, *, budget_tokens: int | None = None
    ) -> CompiledPrompt:
        return self.compile_blocks(
            blocks_from_request(request),
            budget_tokens=budget_tokens,
            # Full assembly (incl. trim) is dispatched only in TEXT mode;
            # structured modes dispatch system text only.
            applied_to_payload=request.invocation_mode is GatewayInvocationMode.TEXT,
        )

    def system_text_for(self, request: GatewayRequest) -> str:
        """Compiled instructions/schema/protected-marker text for structured mode."""
        return self.compile_request(request).system_text

    def apply_to_request(self, request: GatewayRequest, compiled: CompiledPrompt) -> GatewayRequest:
        """Return the request shape providers accept for this compiled prompt.

        TEXT mode: messages are replaced by the single compiled text.
        Structured/tool modes: structured payloads pass through untouched
        except that system/developer messages are replaced by the compiled
        system text (or one is prepended when none exists).
        """
        if request.invocation_mode is GatewayInvocationMode.TEXT:
            role = (
                "system"
                if any(m.role.strip().lower() in {"system", "developer"} for m in request.messages)
                else "user"
            )
            return request.model_copy(
                update={"messages": (GatewayMessage(role=role, content=compiled.text),)}
            )
        if not compiled.system_text:
            return request
        messages: list[GatewayMessage] = []
        replaced = False
        for message in request.messages:
            if message.role.strip().lower() in {"system", "developer"}:
                if not replaced:
                    messages.append(GatewayMessage(role="system", content=compiled.system_text))
                    replaced = True
                continue
            messages.append(message)
        if not replaced:
            messages.insert(0, GatewayMessage(role="system", content=compiled.system_text))
        return request.model_copy(update={"messages": tuple(messages)})

    def cache_prompt_sha(self, request: GatewayRequest, compiled: CompiledPrompt | None) -> str:
        """Prompt component of the exact-cache key, hashed AS DISPATCHED.

        ``compiled is None`` means compilation is off: the raw dispatched
        prompt (all messages verbatim) is hashed, so two requests differing
        only in duplicates miss.  With compilation on, TEXT hashes the full
        compiled text and structured modes hash compiled system text plus
        canonical pass-through messages.
        """
        if compiled is None:
            return raw_prompt_sha(request)
        if request.invocation_mode is GatewayInvocationMode.TEXT:
            return compiled.sha256
        others = [
            message.model_dump(mode="json")
            for message in request.messages
            if message.role.strip().lower() not in {"system", "developer"}
        ]
        payload = {
            "system_text": compiled.system_text,
            "messages": others,
            "invocation_mode": request.invocation_mode.value,
        }
        return sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def raw_prompt_sha(request: GatewayRequest) -> str:
    """Digest of the prompt exactly as dispatched when compilation is off."""
    payload = {
        "messages": [message.model_dump(mode="json") for message in request.messages],
        "invocation_mode": request.invocation_mode.value,
    }
    return sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def _canonical(value: object) -> object:
    if isinstance(value, Mapping):
        return {str(key): _canonical(value[key]) for key in sorted(value, key=lambda k: str(k))}
    if isinstance(value, (list, tuple)):
        return [_canonical(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return repr(value)


def _canonical_json(value: object) -> str:
    return json.dumps(_canonical(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


_KNOWN_SECRET_FIELDS: frozenset[str] = frozenset(
    {
        "api_key",
        "apikey",
        "access_token",
        "refresh_token",
        "auth_token",
        "authorization",
        "password",
        "passphrase",
        "secret",
        "client_secret",
        "api_secret",
        "credential",
        "credentials",
        "private_key",
        "cookie",
        "token",
    }
)


def _sanitize(value: object) -> object:
    """Drop only known secret fields recursively; legit keys are untouched.

    Substring matching is deliberately NOT used: keys such as
    ``secret_sauce`` or ``token_count`` are legitimate payload data and
    must survive verbatim.
    """
    if isinstance(value, Mapping):
        cleaned: dict[str, object] = {}
        for key, child in value.items():
            name = str(key)
            normalized = name.strip().lower().replace("-", "_")
            if normalized in _KNOWN_SECRET_FIELDS:
                continue
            cleaned[name] = _sanitize(child)
        return cleaned
    if isinstance(value, (list, tuple)):
        return [_sanitize(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return repr(value)


def request_is_cacheable(request: GatewayRequest) -> bool:
    """Restricted/confidential requests are never cached or shared."""
    if request.privacy_class.strip().lower() in RESTRICTED_PRIVACY_CLASSES:
        return False
    return request.data_class not in RESTRICTED_DATA_CLASSES


def response_is_valid_for_cache(request: GatewayRequest, response: GatewayResponse) -> bool:
    """Only validated structured payloads or ``finish=stop`` text may be stored."""
    if response.tool_calls:
        return False
    if request.invocation_mode is GatewayInvocationMode.TEXT:
        return bool(response.content.strip()) and response.finish_reason == "stop"
    if request.invocation_mode is GatewayInvocationMode.TOOL_REQUIRED:
        return False
    if response.typed_payload is None:
        return False
    try:
        validate_gateway_output(request.output_kind, dict(response.typed_payload))
    except Exception:
        return False
    return True


def exact_cache_key(
    *,
    request: GatewayRequest,
    compiled_prompt_sha: str,
    provider: str,
    model_id: str,
    data_snapshot_id: str | None = None,
    as_of_cutoff: str | None = None,
    compiler_version: str | None = None,
    prompt_dispatch: str = "compiled",
) -> str:
    """Content-addressed exact-cache key over the full determinism inputs.

    ``compiled_prompt_sha`` must hash the prompt AS DISPATCHED (raw digest
    when compilation is off, compiled digest + ``compiler_version`` when
    on).  ``data_class`` and ``privacy_class`` are keyed so a record can
    never be served across classification boundaries.
    """
    options = request.provider_options
    if data_snapshot_id is None:
        candidate = options.get("data_snapshot_id")
        data_snapshot_id = candidate if isinstance(candidate, str) else None
    if as_of_cutoff is None:
        candidate = options.get("as_of_cutoff")
        as_of_cutoff = candidate if isinstance(candidate, str) else None
    payload = {
        "task_class": request.task_kind,
        "model_id": model_id,
        "provider": provider,
        "prompt_version": request.prompt_version,
        "schema_version": f"{request.output_kind.value}:{request.route.schema_mode}",
        "compiled_prompt_sha": compiled_prompt_sha,
        "tools": [tool.model_dump(mode="json") for tool in request.tools],
        "sampling": {
            "generation_budget": request.generation_budget.model_dump(mode="json"),
            "provider_options": _sanitize(dict(options)),
        },
        "data_snapshot_id": data_snapshot_id,
        "as_of_cutoff": as_of_cutoff,
        "privacy_class": request.privacy_class,
        "compiler_version": compiler_version,
        "prompt_dispatch": prompt_dispatch,
        "data_class": request.data_class.value,
    }
    return sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def _cached_tokens_from(mapping: Mapping[str, object]) -> int | None:
    details = mapping.get("prompt_tokens_details")
    candidates: list[object] = [
        mapping.get("cached_tokens"),
        mapping.get("cachedContentTokenCount"),  # Gemini usageMetadata shape
        mapping.get("cached_content_token_count"),
        details.get("cached_tokens") if isinstance(details, Mapping) else None,
        details.get("cachedContentTokenCount") if isinstance(details, Mapping) else None,
    ]
    for value in candidates:
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            continue
        return value
    return None


def extract_cached_tokens(source: object) -> int | None:
    """Whitelist extraction of provider-reported cached prompt tokens.

    Covers the OpenAI/OpenRouter shape (``usage.prompt_tokens_details.
    cached_tokens`` / ``usage.cached_tokens``) and the Gemini shape
    (``cachedContentTokenCount``).  Telemetry only — never used for routing,
    admission, or cost decisions.
    """
    if not isinstance(source, Mapping):
        return None
    direct = _cached_tokens_from(source)
    if direct is not None:
        return direct
    for container_key in ("usage", "usageMetadata", "cost_metadata"):
        container = source.get(container_key)
        if isinstance(container, Mapping):
            found = _cached_tokens_from(container)
            if found is not None:
                return found
            nested = extract_cached_tokens(container) if container_key == "cost_metadata" else None
            if nested is not None:
                return nested
    return None


def provider_cache_telemetry(source: object) -> dict[str, object]:
    """Record-only provider cache telemetry (``{}`` when not reported)."""
    cached = extract_cached_tokens(source)
    if cached is None:
        return {}
    return {"cached_tokens": cached, "provider_cached_tokens_source": "provider_usage"}


@dataclass
class ExactResponseCache:
    """File-backed exact-response cache: append-only JSONL + rebuilt index.

    Size is capped by ``max_bytes`` with FIFO eviction via file rotation
    (the file is rewritten keeping the newest records that fit).  Corrupt
    or expired lines are skipped on rebuild / lookup.
    """

    path: Path | str
    ttl_seconds: float = 3600.0
    max_bytes: int = 10_000_000
    _clock: object = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if self.ttl_seconds <= 0:
            raise ValueError("exact cache TTL must be positive")
        if self.max_bytes < 1:
            raise ValueError("exact cache size cap must be positive")
        self._path = Path(self.path)
        self._lock = threading.Lock()
        self._index: dict[str, dict[str, object]] = {}
        self._hits = 0
        self._misses = 0
        self._rebuild()

    # -- internals ---------------------------------------------------------
    def _now(self, now: float | None) -> float:
        if now is not None:
            return now
        clock = self._clock
        return float(clock()) if callable(clock) else time.time()

    def _rebuild(self) -> None:
        self._index = {}
        if not self._path.exists():
            return
        for line in self._path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except (TypeError, ValueError):
                continue
            if isinstance(record, Mapping) and isinstance(record.get("key"), str):
                self._index[record["key"]] = dict(record)

    def _enforce_cap(self) -> None:
        try:
            size = self._path.stat().st_size
        except OSError:
            return
        if size <= self.max_bytes:
            return
        lines = [
            line for line in self._path.read_text(encoding="utf-8").splitlines() if line.strip()
        ]
        kept: list[str] = []
        total = 0
        for line in reversed(lines):  # newest first; FIFO drops the oldest
            encoded = len(line.encode("utf-8")) + 1
            if kept and total + encoded > self.max_bytes:
                continue
            kept.append(line)
            total += encoded
        kept.reverse()
        tmp = self._path.with_suffix(self._path.suffix + ".tmp")
        tmp.write_text("".join(f"{line}\n" for line in kept), encoding="utf-8")
        tmp.replace(self._path)
        self._rebuild()

    # -- public API --------------------------------------------------------
    def __len__(self) -> int:
        return len(self._index)

    def stats(self) -> dict[str, int]:
        return {"hits": self._hits, "misses": self._misses, "entries": len(self._index)}

    def get(
        self,
        key: str,
        *,
        privacy_class: str | None = None,
        data_class: GatewayDataClass | str | None = None,
        now: float | None = None,
    ) -> dict[str, object] | None:
        """Return the stored response dict, or ``None`` on miss/expiry.

        When ``privacy_class``/``data_class`` are supplied, a record stored
        under a different class is a miss (never served across boundaries).
        """
        with self._lock:
            record = self._index.get(key)
            if record is None:
                self._misses += 1
                return None
            expires_at = record.get("expires_at")
            if not isinstance(expires_at, (int, float)) or self._now(now) >= float(expires_at):
                self._index.pop(key, None)
                self._misses += 1
                return None
            if privacy_class is not None and record.get("privacy_class") != privacy_class:
                self._misses += 1
                return None
            if data_class is not None:
                wanted = (
                    data_class.value
                    if isinstance(data_class, GatewayDataClass)
                    else str(data_class)
                )
                if record.get("data_class") != wanted:
                    self._misses += 1
                    return None
            response = record.get("response")
            if not isinstance(response, Mapping):
                self._index.pop(key, None)
                self._misses += 1
                return None
            self._hits += 1
            return dict(response)

    def put(
        self,
        key: str,
        *,
        request: GatewayRequest,
        response: GatewayResponse,
        now: float | None = None,
    ) -> bool:
        """Store a sanitized record.  Returns ``False`` when not cacheable/valid."""
        if not request_is_cacheable(request) or not response_is_valid_for_cache(request, response):
            return False
        stored_at = self._now(now)
        cached_tokens = extract_cached_tokens(
            {"cost_metadata": response.cost_metadata, "routing_metadata": response.routing_metadata}
        )
        record_response: dict[str, object] = {
            "content": response.content,
            "typed_payload": _sanitize(dict(response.typed_payload))
            if isinstance(response.typed_payload, Mapping)
            else None,
            "finish_reason": response.finish_reason,
            "actual_provider": response.actual_provider,
            "actual_model": response.actual_model,
            "actual_gateway": response.actual_gateway,
            "resolved_model": response.resolved_model or response.resolved_endpoint_model,
            "provider_request_id": response.provider_request_id,
            "input_tokens": response.input_tokens,
            "output_tokens": response.output_tokens,
            "reasoning_tokens": response.reasoning_tokens,
            "estimated_cost_usd": response.estimated_cost_usd,
            "cached_tokens": cached_tokens,
            "route": response.route.model_dump(mode="json"),
            "input_price_per_million": response.input_price_per_million,
            "output_price_per_million": response.output_price_per_million,
            "request_price_usd": response.request_price_usd,
            "billed_cost_usd": response.billed_cost_usd,
        }
        record = {
            "key": key,
            "stored_at": stored_at,
            "expires_at": stored_at + self.ttl_seconds,
            "privacy_class": request.privacy_class,
            "data_class": request.data_class.value,
            "prompt_version": request.prompt_version,
            "response": _sanitize(record_response),
        }
        line = json.dumps(record, sort_keys=True, ensure_ascii=False)
        with self._lock:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
            self._index[key] = record
            self._enforce_cap()
        return True

    def synthetic_response(
        self,
        stored: Mapping[str, object],
        *,
        request: GatewayRequest,
        route: GatewayRoute,
        cache_key: str,
    ) -> GatewayResponse:
        """Rebuild a response from a stored record without counting a fresh call."""
        routing_metadata: dict[str, object] = {
            "cache_hit": True,
            "cache_key": cache_key,
            "original_input_tokens": stored.get("input_tokens"),
            "original_output_tokens": stored.get("output_tokens"),
            "original_estimated_cost_usd": stored.get("estimated_cost_usd"),
            "original_actual_model": stored.get("actual_model") or stored.get("resolved_model"),
            "original_provider_request_id": stored.get("provider_request_id"),
        }
        if isinstance(stored.get("cached_tokens"), int):
            routing_metadata["cached_tokens"] = stored["cached_tokens"]
        typed_payload = stored.get("typed_payload")
        # Restore the stored actual route/prices so a hit can pass through
        # the same provider + policy response validation as a fresh miss.
        stored_route = route
        raw_route = stored.get("route")
        if isinstance(raw_route, Mapping):
            try:
                stored_route = GatewayRoute.model_validate(raw_route)
            except Exception:
                stored_route = route

        def _price(field: str) -> float | None:
            value = stored.get(field)
            return (
                float(value)
                if isinstance(value, (int, float)) and not isinstance(value, bool)
                else None
            )

        return GatewayResponse(
            request_id=request.request_id,
            route=stored_route,
            requested_route=route,
            content=str(stored.get("content") or ""),
            typed_payload=dict(typed_payload) if isinstance(typed_payload, Mapping) else None,
            invocation_mode=request.invocation_mode,
            tool_used=False,
            tool_called=False,
            tool_execution_status=ToolExecutionStatus.NOT_EXECUTED,
            latency_ms=0,
            input_tokens=0,
            output_tokens=0,
            estimated_cost_usd=0.0,
            finish_reason=stored.get("finish_reason")
            if isinstance(stored.get("finish_reason"), str)
            else None,
            provider_request_id=stored.get("provider_request_id")
            if isinstance(stored.get("provider_request_id"), str)
            else None,
            actual_provider=stored.get("actual_provider")
            if isinstance(stored.get("actual_provider"), str)
            else route.provider,
            actual_model=stored.get("actual_model")
            if isinstance(stored.get("actual_model"), str)
            else route.model,
            actual_gateway=stored.get("actual_gateway")
            if isinstance(stored.get("actual_gateway"), str)
            else route.gateway,
            output_kind=request.output_kind,
            routing_metadata=routing_metadata,
            input_price_per_million=_price("input_price_per_million"),
            output_price_per_million=_price("output_price_per_million"),
            request_price_usd=_price("request_price_usd"),
            billed_cost_usd=_price("billed_cost_usd"),
            endpoint_variant=stored_route.endpoint_variant,
            actual_endpoint_variant=stored_route.endpoint_variant,
            authoritative=False,
        )
