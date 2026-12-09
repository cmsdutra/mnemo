"""Unit tests for schema validation and deterministic state machine (MNEMO-02)."""

from __future__ import annotations

import pytest

from mnemo.schema import (
    ValidationError,
    VersionConflictError,
    apply_event,
    validate_event_structure,
)


def _src(kind: str = "user_statement", ref: str = "chat-1") -> dict[str, str]:
    return {"kind": kind, "reference": ref}


def test_create_and_revise_preserves_scope_by_default() -> None:
    states = {}
    ev1 = validate_event_structure(
        {
            "memory_id": "mem_db",
            "operation": "create",
            "category": "decision",
            "content": "Usar SQLite no cache local.",
            "scope": {"paths": ["./src\\storage/"], "areas": ["Persistencia"]},
            "rationale": "Leve e sem infra.",
            "source": _src(),
        }
    )
    apply_event(states, ev1)
    assert states["mem_db"].scope == {"paths": ["src/storage/"], "areas": ["persistencia"]}

    ev2 = validate_event_structure(
        {
            "memory_id": "mem_db",
            "operation": "revise",
            "expected_prev_event": ev1["event_id"],
            "content": "Usar SQLite FTS5 no cache local.",
            "source": _src(),
        }
    )
    apply_event(states, ev2)
    assert states["mem_db"].content == "Usar SQLite FTS5 no cache local."
    assert states["mem_db"].scope == {"paths": ["src/storage/"], "areas": ["persistencia"]}
    assert states["mem_db"].last_event_id == ev2["event_id"]


def test_rejects_unapproved_hypothesis() -> None:
    with pytest.raises(ValidationError, match="hypothesis"):
        validate_event_structure(
            {
                "operation": "create",
                "category": "decision",
                "content": "Talvez migrar para Redis.",
                "source": _src(kind="hypothesis"),
            }
        )


def test_resolve_only_allowed_for_pending() -> None:
    states = {}
    ev1 = validate_event_structure(
        {
            "memory_id": "mem_dec",
            "operation": "create",
            "category": "decision",
            "content": "Adotar JSONL.",
            "source": _src(),
        }
    )
    apply_event(states, ev1)

    ev_res = validate_event_structure(
        {
            "memory_id": "mem_dec",
            "operation": "resolve",
            "expected_prev_event": ev1["event_id"],
            "rationale": "Tentando resolver decisão.",
            "source": _src(),
        }
    )
    with pytest.raises(ValidationError, match="pending"):
        apply_event(states, ev_res)


def test_version_conflict_on_stale_expected_prev() -> None:
    states = {}
    ev1 = validate_event_structure(
        {
            "memory_id": "mem_x",
            "operation": "create",
            "category": "constraint",
            "content": "Sem dependências externas obrigatórias.",
            "source": _src(),
        }
    )
    apply_event(states, ev1)

    ev2 = validate_event_structure(
        {
            "memory_id": "mem_x",
            "operation": "revise",
            "expected_prev_event": "evt_outdated",
            "content": "Alteração com versão velha.",
            "source": _src(),
        }
    )
    with pytest.raises(VersionConflictError) as exc_info:
        apply_event(states, ev2)
    assert exc_info.value.actual == ev1["event_id"]
    assert exc_info.value.expected == "evt_outdated"


def test_atomic_supersede_and_terminal_protection() -> None:
    states = {}
    ev1 = validate_event_structure(
        {
            "memory_id": "mem_old",
            "operation": "create",
            "category": "decision",
            "content": "Guardar índice em JSON plano.",
            "source": _src(),
        }
    )
    apply_event(states, ev1)

    ev_sup = validate_event_structure(
        {
            "memory_id": "mem_new",
            "operation": "supersede",
            "category": "decision",
            "content": "Guardar índice em SQLite FTS5 no cache local.",
            "rationale": "BM25 nativo e rápido.",
            "source": _src(),
            "supersedes": [{"memory_id": "mem_old", "expected_prev_event": ev1["event_id"]}],
        }
    )
    apply_event(states, ev_sup)

    assert states["mem_old"].status == "superseded"
    assert states["mem_old"].superseded_by == "mem_new"
    assert states["mem_new"].status == "active"
    assert states["mem_new"].supersedes == ["mem_old"]

    # Terminal memory cannot be revised
    ev_bad = validate_event_structure(
        {
            "memory_id": "mem_old",
            "operation": "revise",
            "expected_prev_event": ev_sup["event_id"],
            "content": "Tentando editar substituída.",
            "source": _src(),
        }
    )
    with pytest.raises(ValidationError, match="terminal"):
        apply_event(states, ev_bad)
