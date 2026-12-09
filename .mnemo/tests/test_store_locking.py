"""Concurrency and file-locking tests for the JSONL store (MNEMO-03)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from mnemo.schema import VersionConflictError
from mnemo.store import append_event, read_events, replay_states, resolve_repo_paths


def test_concurrent_writes_to_distinct_memories_do_not_corrupt_log(tmp_path: Path) -> None:
    paths = resolve_repo_paths(tmp_path)

    def _create(idx: int) -> str:
        ev, _ = append_event(
            paths,
            {
                "memory_id": f"mem_item_{idx}",
                "operation": "create",
                "category": "learning",
                "content": f"Aprendizado concorrente numero {idx}.",
                "source": {"kind": "investigation", "reference": f"thread-{idx}"},
            },
        )
        return ev["event_id"]

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_create, range(20)))

    assert len(set(results)) == 20
    events = read_events(paths.events_file)
    assert len(events) == 20
    states = replay_states(events)
    assert len(states) == 20


def test_concurrent_revisions_same_memory_only_one_wins(tmp_path: Path) -> None:
    paths = resolve_repo_paths(tmp_path)
    ev0, _ = append_event(
        paths,
        {
            "memory_id": "mem_shared",
            "operation": "create",
            "category": "decision",
            "content": "Versão inicial.",
            "source": {"kind": "user_statement", "reference": "init"},
        },
    )

    def _try_revise(idx: int) -> str:
        try:
            append_event(
                paths,
                {
                    "memory_id": "mem_shared",
                    "operation": "revise",
                    "expected_prev_event": ev0["event_id"],
                    "content": f"Revisão concorrente {idx}.",
                    "source": {"kind": "user_statement", "reference": f"worker-{idx}"},
                },
            )
            return "ok"
        except VersionConflictError:
            return "conflict"

    with ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = list(pool.map(_try_revise, range(6)))

    assert outcomes.count("ok") == 1
    assert outcomes.count("conflict") == 5


def test_resolve_repo_paths_discovers_root_from_subdirs_and_inside_mnemo(
    tmp_path: Path, monkeypatch
) -> None:
    mnemo_dir = tmp_path / ".mnemo"
    nested_app = tmp_path / "app" / "services"
    mnemo_sub = mnemo_dir / "src"
    mnemo_sub.mkdir(parents=True)
    nested_app.mkdir(parents=True)

    monkeypatch.chdir(nested_app)
    assert resolve_repo_paths().root == tmp_path.resolve()

    monkeypatch.chdir(mnemo_sub)
    assert resolve_repo_paths().root == tmp_path.resolve()

