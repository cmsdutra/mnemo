"""Cross-platform locked append-only JSONL event store."""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from mnemo.schema import (
    MemoryState,
    MnemoError,
    ValidationError,
    apply_event,
    validate_event_structure,
)

if os.name == "nt":
    import msvcrt
else:
    import fcntl


@dataclass(frozen=True)
class RepoPaths:
    root: Path
    mnemo_dir: Path
    events_file: Path
    cache_dir: Path
    db_file: Path
    lock_file: Path


def _discover_repo_root(start: Path) -> Path:
    """Walk upwards from start to find the repository root owning a .mnemo directory."""
    current = start.resolve()
    # If invoked from inside .mnemo or any of its subdirectories, return its parent
    for candidate in (current, *current.parents):
        if candidate.name == ".mnemo":
            return candidate.parent
    # Otherwise, find the nearest ancestor containing a .mnemo directory
    for candidate in (current, *current.parents):
        if (candidate / ".mnemo").is_dir():
            return candidate
    return current


def resolve_repo_paths(root: Path | str | None = None) -> RepoPaths:
    """Resolve .mnemo paths for a repository root (auto-discovered if root is None)."""
    base = Path(root).resolve() if root is not None else _discover_repo_root(Path.cwd())
    mnemo_dir = base / ".mnemo"
    cache_dir = mnemo_dir / "cache"
    return RepoPaths(
        root=base,
        mnemo_dir=mnemo_dir,
        events_file=mnemo_dir / "events.jsonl",
        cache_dir=cache_dir,
        db_file=cache_dir / "index.sqlite",
        lock_file=cache_dir / "events.lock",
    )


class FileLock:
    """Exclusive cross-platform advisory file lock with timeout."""

    def __init__(self, lock_path: Path, timeout: float = 10.0, poll_interval: float = 0.01) -> None:
        self.lock_path = lock_path
        self.timeout = timeout
        self.poll_interval = poll_interval
        self._fp: Any = None

    def __enter__(self) -> FileLock:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        self._fp = open(self.lock_path, "a+b")
        # Ensure at least 1 byte exists for Windows msvcrt byte-range locking
        self._fp.seek(0, os.SEEK_END)
        if self._fp.tell() == 0:
            self._fp.write(b"\0")
            self._fp.flush()

        deadline = time.monotonic() + self.timeout
        while True:
            try:
                if os.name == "nt":
                    self._fp.seek(0)
                    msvcrt.locking(self._fp.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(self._fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError:
                if time.monotonic() >= deadline:
                    self._fp.close()
                    self._fp = None
                    raise MnemoError(
                        f"Timed out waiting for write lock on '{self.lock_path}'."
                    )
                time.sleep(self.poll_interval)

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self._fp is None:
            return
        try:
            if os.name == "nt":
                self._fp.seek(0)
                msvcrt.locking(self._fp.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(self._fp.fileno(), fcntl.LOCK_UN)
        finally:
            self._fp.close()
            self._fp = None


def compute_events_hash(events_file: Path) -> str:
    """Return SHA-256 hex digest of the events JSONL file (empty string hash if missing)."""
    h = hashlib.sha256()
    if events_file.exists():
        with open(events_file, "rb") as fp:
            for chunk in iter(lambda: fp.read(65536), b""):
                h.update(chunk)
    return h.hexdigest()


def read_events(events_file: Path) -> list[dict[str, Any]]:
    """Read and parse all events from the JSONL file."""
    if not events_file.exists():
        return []
    events: list[dict[str, Any]] = []
    with open(events_file, "r", encoding="utf-8") as fp:
        for line_no, raw_line in enumerate(fp, start=1):
            line = raw_line.strip()
            if not line:
                continue
            try:
                parsed = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValidationError(
                    f"Corrupted JSON on line {line_no} of '{events_file}': {exc}"
                ) from exc
            events.append(validate_event_structure(parsed))
    return events


def replay_states(events: list[dict[str, Any]]) -> dict[str, MemoryState]:
    """Deterministically reconstruct memory states from a sequence of events."""
    states: dict[str, MemoryState] = {}
    seen_event_ids: set[str] = set()
    for event in events:
        eid = event["event_id"]
        if eid in seen_event_ids:
            raise ValidationError(f"Duplicate event_id '{eid}' found in event log.")
        seen_event_ids.add(eid)
        apply_event(states, event)
    return states


def append_event(
    paths: RepoPaths,
    raw_event: dict[str, Any],
    *,
    dry_run: bool = False,
) -> tuple[dict[str, Any], dict[str, MemoryState]]:
    """Validate and atomically append a single event to events.jsonl under an exclusive lock."""
    event = validate_event_structure(raw_event)
    paths.mnemo_dir.mkdir(parents=True, exist_ok=True)

    with FileLock(paths.lock_file):
        existing = read_events(paths.events_file)
        states = replay_states(existing)
        if any(e["event_id"] == event["event_id"] for e in existing):
            raise ValidationError(f"Duplicate event_id '{event['event_id']}'.")
        apply_event(states, event)

        if not dry_run:
            serialized = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
            with open(paths.events_file, "a", encoding="utf-8", newline="\n") as fp:
                fp.write(serialized + "\n")
                fp.flush()
                os.fsync(fp.fileno())

    return event, states
