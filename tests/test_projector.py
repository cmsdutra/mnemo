"""Tests for state projection, incremental embedding cache, and staleness doctor (MNEMO-04, MNEMO-05)."""

from __future__ import annotations

from pathlib import Path

from mnemo.embeddings import LocalHashEmbedder
from mnemo.inspect_view import run_doctor
from mnemo.projector import ensure_projection
from mnemo.store import append_event, resolve_repo_paths


def test_projection_cache_hit_and_incremental_embedding(tmp_path: Path) -> None:
    paths = resolve_repo_paths(tmp_path)
    emb = LocalHashEmbedder()

    append_event(
        paths,
        {
            "memory_id": "mem_a",
            "operation": "create",
            "category": "decision",
            "content": "Usar Python 3.11+ com stdlib.",
            "source": {"kind": "user_statement", "reference": "init"},
        },
    )

    conn, info1 = ensure_projection(paths, embedder=emb)
    conn.close()
    assert info1["rebuilt"] is True
    assert info1["embedded_new"] == 1

    # Second call without changes should be a cache hit
    conn, info2 = ensure_projection(paths, embedder=emb)
    conn.close()
    assert info2["rebuilt"] is False

    # Adding a second memory should only embed the new memory (1 new, not 2)
    append_event(
        paths,
        {
            "memory_id": "mem_b",
            "operation": "create",
            "category": "convention",
            "content": "Caminhos de escopo usam barra normal.",
            "source": {"kind": "user_statement", "reference": "init"},
        },
    )
    conn, info3 = ensure_projection(paths, embedder=emb)
    conn.close()
    assert info3["rebuilt"] is True
    assert info3["embedded_new"] == 1


def test_stale_path_detection_in_doctor(tmp_path: Path) -> None:
    paths = resolve_repo_paths(tmp_path)
    existing_file = tmp_path / "src" / "storage.py"
    existing_file.parent.mkdir(parents=True)
    existing_file.write_text("# storage\n", encoding="utf-8")

    append_event(
        paths,
        {
            "memory_id": "mem_storage",
            "operation": "create",
            "category": "constraint",
            "content": "Manter compatibilidade com formato v1 em storage.py.",
            "scope": {"paths": ["src/storage.py"]},
            "source": {"kind": "user_statement", "reference": "adr-1"},
        },
    )

    report_before = run_doctor(paths)
    assert report_before["stale_memories"] == []

    # Delete the referenced file; doctor must flag it as potentially stale
    existing_file.unlink()
    report_after = run_doctor(paths)
    assert len(report_after["stale_memories"]) == 1
    assert report_after["stale_memories"][0]["memory_id"] == "mem_storage"
    assert report_after["stale_memories"][0]["missing_paths"] == ["src/storage.py"]
