"""Event schema, normalization, validation, and deterministic state machine."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

SCHEMA_VERSION = 1

VALID_CATEGORIES = (
    "decision",
    "constraint",
    "convention",
    "learning",
    "pending",
)

VALID_OPERATIONS = (
    "create",
    "revise",
    "supersede",
    "invalidate",
    "resolve",
    "flag_conflict",
    "resolve_conflict",
)

VALID_SOURCE_KINDS = (
    "user_statement",
    "investigation",
    "document",
    "code_review",
    "agent_observation",
)

TERMINAL_STATUSES = ("superseded", "invalidated", "resolved")


class MnemoError(Exception):
    """Base error for Mnemo operations."""

    exit_code: int = 1


class ValidationError(MnemoError):
    """Raised when an event violates schema or state-transition rules."""

    exit_code: int = 2


class VersionConflictError(MnemoError):
    """Raised when expected_prev_event does not match current memory head."""

    exit_code: int = 3

    def __init__(self, memory_id: str, expected: str | None, actual: str | None) -> None:
        self.memory_id = memory_id
        self.expected = expected
        self.actual = actual
        super().__init__(
            f"Version conflict on '{memory_id}': expected previous event "
            f"'{expected}', but current head is '{actual}'. Re-read before retrying."
        )


class DuplicateDetectedError(MnemoError):
    """Raised when a create operation matches existing active memories."""

    exit_code: int = 4

    def __init__(self, candidates: list[dict[str, Any]]) -> None:
        self.candidates = candidates
        ids = ", ".join(c["memory_id"] for c in candidates)
        super().__init__(
            f"Similar active memories found ({ids}). "
            "Use 'revise', 'supersede', 'flag-conflict', or pass --force."
        )


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def generate_event_id() -> str:
    """Generate a unique event identifier."""
    return f"evt_{uuid.uuid4().hex[:16]}"


def generate_memory_id(hint: str | None = None) -> str:
    """Generate a stable, readable memory identifier."""
    suffix = uuid.uuid4().hex[:8]
    if hint:
        slug = re.sub(r"[^a-z0-9]+", "_", hint.lower()).strip("_")[:24].strip("_")
        if slug:
            return f"mem_{slug}_{suffix}"
    return f"mem_{suffix}"


def _dedupe_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def normalize_path(path_str: str) -> str:
    """Normalize repo-relative paths to forward slashes without leading './'."""
    p = path_str.strip().replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    return p


def normalize_scope(scope: dict[str, Any] | None) -> dict[str, list[str]]:
    """Normalize scope dictionary into canonical paths and areas."""
    if scope is None:
        return {"paths": [], "areas": []}
    if not isinstance(scope, dict):
        raise ValidationError("'scope' must be an object with optional 'paths' and 'areas'.")

    raw_paths = scope.get("paths", [])
    raw_areas = scope.get("areas", [])
    if not isinstance(raw_paths, list) or not all(isinstance(p, str) for p in raw_paths):
        raise ValidationError("'scope.paths' must be a list of strings.")
    if not isinstance(raw_areas, list) or not all(isinstance(a, str) for a in raw_areas):
        raise ValidationError("'scope.areas' must be a list of strings.")

    paths = _dedupe_preserve_order([normalize_path(p) for p in raw_paths if p.strip()])
    areas = _dedupe_preserve_order([a.strip().lower() for a in raw_areas if a.strip()])
    return {"paths": paths, "areas": areas}


def _validate_source(source: Any) -> dict[str, str]:
    if not isinstance(source, dict):
        raise ValidationError("'source' must be an object with 'kind' and 'reference'.")
    kind = source.get("kind")
    reference = source.get("reference")
    if kind == "hypothesis":
        raise ValidationError(
            "Unapproved hypotheses ('source.kind=hypothesis') cannot be recorded as active memories."
        )
    if kind not in VALID_SOURCE_KINDS:
        raise ValidationError(
            f"Invalid source.kind '{kind}'. Allowed: {', '.join(VALID_SOURCE_KINDS)}."
        )
    if not isinstance(reference, str) or not reference.strip():
        raise ValidationError("'source.reference' must be a non-empty string.")
    return {"kind": kind, "reference": reference.strip()}


def validate_event_structure(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize a single event dictionary."""
    if not isinstance(raw, dict):
        raise ValidationError("Event must be a JSON object.")

    version = raw.get("schema_version", SCHEMA_VERSION)
    if version != SCHEMA_VERSION:
        raise ValidationError(f"Unsupported schema_version '{version}'. Expected {SCHEMA_VERSION}.")

    operation = raw.get("operation")
    if operation not in VALID_OPERATIONS:
        raise ValidationError(
            f"Invalid operation '{operation}'. Allowed: {', '.join(VALID_OPERATIONS)}."
        )

    event_id = raw.get("event_id") or generate_event_id()
    if not isinstance(event_id, str) or not event_id.strip():
        raise ValidationError("'event_id' must be a non-empty string.")

    memory_id = raw.get("memory_id")
    if operation in ("create", "supersede"):
        if not memory_id:
            memory_id = generate_memory_id(raw.get("content") if isinstance(raw.get("content"), str) else None)
    if not isinstance(memory_id, str) or not memory_id.strip():
        raise ValidationError("'memory_id' is required and must be a non-empty string.")

    recorded_at = raw.get("recorded_at") or utc_now_iso()
    if not isinstance(recorded_at, str) or not recorded_at.strip():
        raise ValidationError("'recorded_at' must be an ISO-8601 string.")

    source = _validate_source(raw.get("source"))

    category = raw.get("category")
    if operation in ("create", "supersede"):
        if category not in VALID_CATEGORIES:
            raise ValidationError(
                f"'{operation}' requires a valid category ({', '.join(VALID_CATEGORIES)})."
            )
    elif category is not None and category not in VALID_CATEGORIES:
        raise ValidationError(
            f"Invalid category '{category}'. Allowed: {', '.join(VALID_CATEGORIES)}."
        )

    content = raw.get("content")
    if operation in ("create", "supersede", "flag_conflict"):
        if not isinstance(content, str) or not content.strip():
            raise ValidationError(f"'{operation}' requires non-empty 'content'.")
        content = content.strip()
    elif content is not None:
        if not isinstance(content, str) or not content.strip():
            raise ValidationError("'content', when provided, must be a non-empty string.")
        content = content.strip()

    rationale = raw.get("rationale")
    if operation in ("invalidate", "resolve", "resolve_conflict"):
        if not isinstance(rationale, str) or not rationale.strip():
            raise ValidationError(f"'{operation}' requires a non-empty 'rationale'.")
        rationale = rationale.strip()
    elif rationale is not None:
        if not isinstance(rationale, str):
            raise ValidationError("'rationale' must be a string.")
        rationale = rationale.strip()
    else:
        rationale = ""

    # Scope: None on revise means "preserve original scope"
    raw_scope = raw.get("scope")
    if operation == "revise" and raw_scope is None:
        scope = None
    else:
        scope = normalize_scope(raw_scope)

    expected_prev = raw.get("expected_prev_event")
    if operation in ("revise", "invalidate", "resolve", "flag_conflict", "resolve_conflict"):
        if not isinstance(expected_prev, str) or not expected_prev.strip():
            raise ValidationError(f"'{operation}' requires 'expected_prev_event'.")
    elif expected_prev is not None:
        raise ValidationError(f"'{operation}' must not set 'expected_prev_event'.")

    raw_supersedes = raw.get("supersedes", [])
    if not isinstance(raw_supersedes, list):
        raise ValidationError("'supersedes' must be a list.")
    supersedes: list[dict[str, str]] = []
    if operation == "supersede":
        if not raw_supersedes:
            raise ValidationError("'supersede' requires at least one target in 'supersedes'.")
        for entry in raw_supersedes:
            if not isinstance(entry, dict):
                raise ValidationError(
                    "Each entry in 'supersedes' must be {'memory_id': ..., 'expected_prev_event': ...}."
                )
            t_id = entry.get("memory_id")
            t_prev = entry.get("expected_prev_event")
            if not isinstance(t_id, str) or not t_id.strip():
                raise ValidationError("Each 'supersedes' entry requires a valid 'memory_id'.")
            if not isinstance(t_prev, str) or not t_prev.strip():
                raise ValidationError(
                    f"Superseding '{t_id}' requires its 'expected_prev_event'."
                )
            if t_id == memory_id:
                raise ValidationError("A memory cannot supersede itself.")
            supersedes.append({"memory_id": t_id.strip(), "expected_prev_event": t_prev.strip()})
    elif raw_supersedes:
        raise ValidationError(f"'supersedes' is only allowed for 'supersede' operations.")

    related = raw.get("related_memories", [])
    if not isinstance(related, list) or not all(isinstance(m, str) and m.strip() for m in related):
        raise ValidationError("'related_memories' must be a list of non-empty strings.")
    related_memories = _dedupe_preserve_order([m.strip() for m in related])

    conflict_event_id = raw.get("conflict_event_id")
    if operation == "resolve_conflict":
        if not isinstance(conflict_event_id, str) or not conflict_event_id.strip():
            raise ValidationError("'resolve_conflict' requires 'conflict_event_id'.")
        conflict_event_id = conflict_event_id.strip()
    elif conflict_event_id is not None:
        raise ValidationError("'conflict_event_id' is only allowed for 'resolve_conflict'.")

    if operation == "revise" and content is None and scope is None and category is None and not rationale:
        raise ValidationError("'revise' must change at least one of content, scope, category, or rationale.")

    return {
        "schema_version": SCHEMA_VERSION,
        "event_id": event_id.strip(),
        "memory_id": memory_id.strip(),
        "operation": operation,
        "category": category,
        "content": content,
        "scope": scope,
        "rationale": rationale,
        "source": source,
        "recorded_at": recorded_at.strip(),
        "expected_prev_event": expected_prev.strip() if isinstance(expected_prev, str) else None,
        "supersedes": supersedes,
        "related_memories": related_memories,
        "conflict_event_id": conflict_event_id,
    }


@dataclass
class ConflictRecord:
    conflict_event_id: str
    content: str
    related_memories: list[str]
    source: dict[str, str]
    recorded_at: str
    resolved: bool = False
    resolved_event_id: str | None = None
    resolved_at: str | None = None
    resolution_rationale: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "conflict_event_id": self.conflict_event_id,
            "content": self.content,
            "related_memories": list(self.related_memories),
            "source": dict(self.source),
            "recorded_at": self.recorded_at,
            "resolved": self.resolved,
            "resolved_event_id": self.resolved_event_id,
            "resolved_at": self.resolved_at,
            "resolution_rationale": self.resolution_rationale,
        }


@dataclass
class MemoryState:
    memory_id: str
    status: str  # active | superseded | invalidated | resolved
    category: str
    content: str
    scope: dict[str, list[str]]
    rationale: str
    source: dict[str, str]
    created_at: str
    updated_at: str
    last_event_id: str
    event_ids: list[str] = field(default_factory=list)
    supersedes: list[str] = field(default_factory=list)
    superseded_by: str | None = None
    related_memories: list[str] = field(default_factory=list)
    conflicts: list[ConflictRecord] = field(default_factory=list)
    terminal_rationale: str | None = None

    @property
    def open_conflicts(self) -> list[ConflictRecord]:
        return [c for c in self.conflicts if not c.resolved]

    def to_dict(self) -> dict[str, Any]:
        return {
            "memory_id": self.memory_id,
            "status": self.status,
            "category": self.category,
            "content": self.content,
            "scope": {
                "paths": list(self.scope.get("paths", [])),
                "areas": list(self.scope.get("areas", [])),
            },
            "rationale": self.rationale,
            "source": dict(self.source),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "last_event_id": self.last_event_id,
            "event_ids": list(self.event_ids),
            "supersedes": list(self.supersedes),
            "superseded_by": self.superseded_by,
            "related_memories": list(self.related_memories),
            "conflicts": [c.to_dict() for c in self.conflicts],
            "terminal_rationale": self.terminal_rationale,
        }


def _require_active(states: dict[str, MemoryState], memory_id: str, expected_prev: str) -> MemoryState:
    mem = states.get(memory_id)
    if mem is None:
        raise ValidationError(f"Memory '{memory_id}' does not exist.")
    if mem.status in TERMINAL_STATUSES:
        raise ValidationError(
            f"Memory '{memory_id}' is in terminal status '{mem.status}' and cannot be mutated."
        )
    if mem.last_event_id != expected_prev:
        raise VersionConflictError(memory_id, expected_prev, mem.last_event_id)
    return mem


def apply_event(states: dict[str, MemoryState], event: dict[str, Any]) -> None:
    """Apply a validated event to the in-memory state map."""
    op = event["operation"]
    mem_id = event["memory_id"]
    evt_id = event["event_id"]
    ts = event["recorded_at"]

    if op == "create":
        if mem_id in states:
            raise ValidationError(f"Memory '{mem_id}' already exists.")
        states[mem_id] = MemoryState(
            memory_id=mem_id,
            status="active",
            category=event["category"],
            content=event["content"],
            scope=event["scope"] or {"paths": [], "areas": []},
            rationale=event["rationale"],
            source=dict(event["source"]),
            created_at=ts,
            updated_at=ts,
            last_event_id=evt_id,
            event_ids=[evt_id],
            related_memories=list(event["related_memories"]),
        )
        return

    if op == "supersede":
        if mem_id in states:
            raise ValidationError(f"New memory '{mem_id}' already exists.")
        # Validate all targets before mutating any state (atomic transition)
        targets: list[MemoryState] = []
        for target_spec in event["supersedes"]:
            t_mem = _require_active(
                states,
                target_spec["memory_id"],
                target_spec["expected_prev_event"],
            )
            targets.append(t_mem)

        superseded_ids = [t.memory_id for t in targets]
        for t in targets:
            t.status = "superseded"
            t.superseded_by = mem_id
            t.updated_at = ts
            t.last_event_id = evt_id
            t.event_ids.append(evt_id)
            t.terminal_rationale = event["rationale"] or f"Superseded by {mem_id}"

        states[mem_id] = MemoryState(
            memory_id=mem_id,
            status="active",
            category=event["category"],
            content=event["content"],
            scope=event["scope"] or {"paths": [], "areas": []},
            rationale=event["rationale"],
            source=dict(event["source"]),
            created_at=ts,
            updated_at=ts,
            last_event_id=evt_id,
            event_ids=[evt_id],
            supersedes=superseded_ids,
            related_memories=list(event["related_memories"]),
        )
        return

    if op == "revise":
        mem = _require_active(states, mem_id, event["expected_prev_event"])
        if event["content"] is not None:
            mem.content = event["content"]
        if event["category"] is not None:
            mem.category = event["category"]
        if event["scope"] is not None:
            mem.scope = event["scope"]
        if event["rationale"]:
            mem.rationale = event["rationale"]
        if event["related_memories"]:
            mem.related_memories = _dedupe_preserve_order(
                mem.related_memories + event["related_memories"]
            )
        mem.source = dict(event["source"])
        mem.updated_at = ts
        mem.last_event_id = evt_id
        mem.event_ids.append(evt_id)
        return

    if op == "invalidate":
        mem = _require_active(states, mem_id, event["expected_prev_event"])
        mem.status = "invalidated"
        mem.terminal_rationale = event["rationale"]
        mem.updated_at = ts
        mem.last_event_id = evt_id
        mem.event_ids.append(evt_id)
        return

    if op == "resolve":
        mem = _require_active(states, mem_id, event["expected_prev_event"])
        if mem.category != "pending":
            raise ValidationError(
                f"Only 'pending' memories can be resolved; '{mem_id}' has category '{mem.category}'."
            )
        mem.status = "resolved"
        mem.terminal_rationale = event["rationale"]
        mem.updated_at = ts
        mem.last_event_id = evt_id
        mem.event_ids.append(evt_id)
        return

    if op == "flag_conflict":
        mem = _require_active(states, mem_id, event["expected_prev_event"])
        mem.conflicts.append(
            ConflictRecord(
                conflict_event_id=evt_id,
                content=event["content"],
                related_memories=list(event["related_memories"]),
                source=dict(event["source"]),
                recorded_at=ts,
            )
        )
        mem.updated_at = ts
        mem.last_event_id = evt_id
        mem.event_ids.append(evt_id)
        return

    if op == "resolve_conflict":
        mem = _require_active(states, mem_id, event["expected_prev_event"])
        target_cid = event["conflict_event_id"]
        matched = next((c for c in mem.conflicts if c.conflict_event_id == target_cid), None)
        if matched is None:
            raise ValidationError(
                f"Conflict '{target_cid}' not found on memory '{mem_id}'."
            )
        if matched.resolved:
            raise ValidationError(
                f"Conflict '{target_cid}' on memory '{mem_id}' is already resolved."
            )
        matched.resolved = True
        matched.resolved_event_id = evt_id
        matched.resolved_at = ts
        matched.resolution_rationale = event["rationale"]
        mem.updated_at = ts
        mem.last_event_id = evt_id
        mem.event_ids.append(evt_id)
        return

    raise ValidationError(f"Unhandled operation '{op}'.")
