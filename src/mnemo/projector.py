"""Deterministic state projection and rebuildable SQLite FTS5 + embedding cache."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from mnemo.embeddings import Embedder, get_embedder, pack_vector
from mnemo.schema import MemoryState, utc_now_iso
from mnemo.store import RepoPaths, compute_events_hash, read_events, replay_states

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS memories (
    memory_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    category TEXT NOT NULL,
    content TEXT NOT NULL,
    rationale TEXT NOT NULL,
    paths_json TEXT NOT NULL,
    areas_json TEXT NOT NULL,
    source_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_event_id TEXT NOT NULL,
    event_ids_json TEXT NOT NULL,
    supersedes_json TEXT NOT NULL,
    superseded_by TEXT,
    related_json TEXT NOT NULL,
    conflicts_json TEXT NOT NULL,
    open_conflict_count INTEGER NOT NULL,
    terminal_rationale TEXT,
    potentially_stale INTEGER NOT NULL,
    stale_paths_json TEXT NOT NULL
);

CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
    memory_id UNINDEXED,
    content,
    rationale,
    paths,
    areas,
    category,
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TABLE IF NOT EXISTS embeddings (
    cache_key TEXT PRIMARY KEY,
    embedder TEXT NOT NULL,
    vector_blob BLOB NOT NULL
);
"""


def check_stale_paths(repo_root: Path, scope_paths: list[str]) -> list[str]:
    """Return scope paths that no longer exist inside the repository."""
    missing: list[str] = []
    for rel in scope_paths:
        candidate = (repo_root / rel)
        if not candidate.exists():
            missing.append(rel)
    return missing


def _memory_embedding_text(mem: MemoryState) -> str:
    parts = [mem.content]
    if mem.rationale:
        parts.append(mem.rationale)
    if mem.scope.get("areas"):
        parts.append(" ".join(mem.scope["areas"]))
    if mem.scope.get("paths"):
        parts.append(" ".join(mem.scope["paths"]))
    return "\n".join(parts)


def _open_db(db_file: Path) -> sqlite3.Connection:
    db_file.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_file))
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA_SQL)
    return conn


def _get_meta(conn: sqlite3.Connection) -> dict[str, str]:
    rows = conn.execute("SELECT key, value FROM meta").fetchall()
    return {row["key"]: row["value"] for row in rows}


def ensure_projection(
    paths: RepoPaths,
    *,
    force_rebuild: bool = False,
    embedder: Embedder | None = None,
) -> tuple[sqlite3.Connection, dict[str, Any]]:
    """Ensure SQLite projection matches events.jsonl; rebuild deterministically if stale."""
    emb = embedder or get_embedder()
    current_hash = compute_events_hash(paths.events_file)
    conn = _open_db(paths.db_file)
    meta = _get_meta(conn)

    if (
        not force_rebuild
        and meta.get("events_hash") == current_hash
        and meta.get("embedder_name") == emb.name
    ):
        return conn, {
            "rebuilt": False,
            "events_hash": current_hash,
            "embedder": emb.name,
            "event_count": int(meta.get("event_count", "0")),
            "rebuilt_at": meta.get("rebuilt_at"),
        }

    events = read_events(paths.events_file)
    states = replay_states(events)

    # Determine which memories need fresh embeddings (incremental by memory_id + last_event_id + embedder)
    existing_keys = {
        row["cache_key"]
        for row in conn.execute(
            "SELECT cache_key FROM embeddings WHERE embedder = ?", (emb.name,)
        ).fetchall()
    }
    to_embed: list[tuple[str, str]] = []
    for mem in states.values():
        ck = f"{mem.memory_id}:{mem.last_event_id}:{emb.name}"
        if ck not in existing_keys:
            to_embed.append((ck, _memory_embedding_text(mem)))

    new_vectors: list[tuple[str, str, bytes]] = []
    if to_embed:
        vectors = emb.embed([text for _, text in to_embed])
        for (ck, _), vec in zip(to_embed, vectors):
            new_vectors.append((ck, emb.name, pack_vector(vec)))

    rebuilt_at = utc_now_iso()
    with conn:
        conn.execute("DELETE FROM memories")
        conn.execute("DELETE FROM memories_fts")

        for mem in states.values():
            stale_paths = (
                check_stale_paths(paths.root, mem.scope.get("paths", []))
                if mem.status == "active"
                else []
            )
            open_conflicts = mem.open_conflicts
            conn.execute(
                """
                INSERT INTO memories (
                    memory_id, status, category, content, rationale,
                    paths_json, areas_json, source_json,
                    created_at, updated_at, last_event_id, event_ids_json,
                    supersedes_json, superseded_by, related_json,
                    conflicts_json, open_conflict_count, terminal_rationale,
                    potentially_stale, stale_paths_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mem.memory_id,
                    mem.status,
                    mem.category,
                    mem.content,
                    mem.rationale,
                    json.dumps(mem.scope.get("paths", []), ensure_ascii=False),
                    json.dumps(mem.scope.get("areas", []), ensure_ascii=False),
                    json.dumps(mem.source, ensure_ascii=False),
                    mem.created_at,
                    mem.updated_at,
                    mem.last_event_id,
                    json.dumps(mem.event_ids, ensure_ascii=False),
                    json.dumps(mem.supersedes, ensure_ascii=False),
                    mem.superseded_by,
                    json.dumps(mem.related_memories, ensure_ascii=False),
                    json.dumps([c.to_dict() for c in mem.conflicts], ensure_ascii=False),
                    len(open_conflicts),
                    mem.terminal_rationale,
                    1 if stale_paths else 0,
                    json.dumps(stale_paths, ensure_ascii=False),
                ),
            )
            conn.execute(
                """
                INSERT INTO memories_fts (memory_id, content, rationale, paths, areas, category)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    mem.memory_id,
                    mem.content,
                    mem.rationale,
                    " ".join(mem.scope.get("paths", [])),
                    " ".join(mem.scope.get("areas", [])),
                    mem.category,
                ),
            )

        if new_vectors:
            conn.executemany(
                "INSERT OR REPLACE INTO embeddings (cache_key, embedder, vector_blob) VALUES (?, ?, ?)",
                new_vectors,
            )

        meta_items = [
            ("events_hash", current_hash),
            ("embedder_name", emb.name),
            ("event_count", str(len(events))),
            ("rebuilt_at", rebuilt_at),
        ]
        conn.executemany("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", meta_items)

    return conn, {
        "rebuilt": True,
        "events_hash": current_hash,
        "embedder": emb.name,
        "event_count": len(events),
        "memory_count": len(states),
        "embedded_new": len(new_vectors),
        "rebuilt_at": rebuilt_at,
    }


def row_to_memory_dict(row: sqlite3.Row) -> dict[str, Any]:
    """Convert a SQLite memories row into a structured dictionary."""
    conflicts = json.loads(row["conflicts_json"])
    return {
        "memory_id": row["memory_id"],
        "status": row["status"],
        "category": row["category"],
        "content": row["content"],
        "rationale": row["rationale"],
        "scope": {
            "paths": json.loads(row["paths_json"]),
            "areas": json.loads(row["areas_json"]),
        },
        "source": json.loads(row["source_json"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "last_event_id": row["last_event_id"],
        "event_ids": json.loads(row["event_ids_json"]),
        "supersedes": json.loads(row["supersedes_json"]),
        "superseded_by": row["superseded_by"],
        "related_memories": json.loads(row["related_json"]),
        "conflicts": conflicts,
        "open_conflicts": [c for c in conflicts if not c.get("resolved")],
        "terminal_rationale": row["terminal_rationale"],
        "potentially_stale": bool(row["potentially_stale"]),
        "stale_paths": json.loads(row["stale_paths_json"]),
    }
