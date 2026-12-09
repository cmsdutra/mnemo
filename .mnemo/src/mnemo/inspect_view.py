"""Memory inspector (history & relations) and repository health doctor."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from mnemo.embeddings import get_embedder
from mnemo.projector import check_stale_paths, ensure_projection
from mnemo.schema import ValidationError
from mnemo.store import RepoPaths, read_events, replay_states


def _parse_iso(ts: str) -> datetime | None:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def inspect_memory(paths: RepoPaths, memory_id: str) -> dict[str, Any]:
    """Return full state, rationale, relations, and chronological event history for a memory."""
    events = read_events(paths.events_file)
    states = replay_states(events)
    mem = states.get(memory_id)
    if mem is None:
        raise ValidationError(f"Memory '{memory_id}' not found.")

    history: list[dict[str, Any]] = []
    for ev in events:
        touches_mem = ev["memory_id"] == memory_id or any(
            s["memory_id"] == memory_id for s in ev.get("supersedes", [])
        )
        if touches_mem:
            history.append(ev)

    stale_paths = (
        check_stale_paths(paths.root, mem.scope.get("paths", []))
        if mem.status == "active"
        else []
    )

    superseded_by_info = None
    if mem.superseded_by and mem.superseded_by in states:
        rep = states[mem.superseded_by]
        superseded_by_info = {
            "memory_id": rep.memory_id,
            "status": rep.status,
            "content": rep.content,
            "last_event_id": rep.last_event_id,
        }

    supersedes_info = []
    for sid in mem.supersedes:
        old = states.get(sid)
        if old:
            supersedes_info.append(
                {
                    "memory_id": old.memory_id,
                    "status": old.status,
                    "content": old.content,
                }
            )

    data = mem.to_dict()
    data["open_conflicts"] = [c.to_dict() for c in mem.open_conflicts]
    data["potentially_stale"] = bool(stale_paths)
    data["stale_paths"] = stale_paths
    data["superseded_by_detail"] = superseded_by_info
    data["supersedes_details"] = supersedes_info
    data["history"] = history
    return data


def run_doctor(paths: RepoPaths, *, stale_pending_days: int = 14) -> dict[str, Any]:
    """Validate event log integrity and report open conflicts, stale paths, and old pendings."""
    events = read_events(paths.events_file)
    states = replay_states(events)
    emb = get_embedder()
    conn, proj_info = ensure_projection(paths, force_rebuild=True, embedder=emb)
    conn.close()

    counts = {
        "events": len(events),
        "total_memories": len(states),
        "active": 0,
        "superseded": 0,
        "invalidated": 0,
        "resolved": 0,
        "open_pendings": 0,
    }
    open_conflicts: list[dict[str, Any]] = []
    stale_memories: list[dict[str, Any]] = []
    aged_pendings: list[dict[str, Any]] = []

    cutoff = datetime.now(timezone.utc) - timedelta(days=stale_pending_days)

    for mem in states.values():
        counts[mem.status] = counts.get(mem.status, 0) + 1
        if mem.status != "active":
            continue

        if mem.category == "pending":
            counts["open_pendings"] += 1
            created = _parse_iso(mem.created_at)
            if created is not None and created < cutoff:
                aged_pendings.append(
                    {
                        "memory_id": mem.memory_id,
                        "content": mem.content,
                        "created_at": mem.created_at,
                    }
                )

        if mem.open_conflicts:
            for c in mem.open_conflicts:
                open_conflicts.append(
                    {
                        "memory_id": mem.memory_id,
                        "conflict_event_id": c.conflict_event_id,
                        "content": c.content,
                        "related_memories": c.related_memories,
                    }
                )

        missing = check_stale_paths(paths.root, mem.scope.get("paths", []))
        if missing:
            stale_memories.append(
                {
                    "memory_id": mem.memory_id,
                    "content": mem.content,
                    "missing_paths": missing,
                }
            )

    return {
        "ok": True,
        "repo_root": str(paths.root),
        "events_file": str(paths.events_file),
        "embedder": emb.name,
        "projection": proj_info,
        "counts": counts,
        "open_conflicts": open_conflicts,
        "stale_memories": stale_memories,
        "aged_pendings": aged_pendings,
    }
