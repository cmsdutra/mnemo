"""Hybrid lexical (FTS5) + semantic search, scope boosting, and write dedupe guardrails."""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from mnemo.embeddings import Embedder, cosine_similarity, get_embedder, unpack_vector
from mnemo.projector import ensure_projection, row_to_memory_dict
from mnemo.schema import normalize_path
from mnemo.store import RepoPaths

NO_RESULTS_MESSAGE = "nenhuma memória relevante localizada"


def _strip_accents(text: str) -> str:
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch)
    )


def _build_fts_query(text: str) -> str:
    """Build a safe SQLite FTS5 OR query from free text."""
    tokens = re.findall(r"[A-Za-z0-9_À-ÿ]{2,}", text)
    if not tokens:
        return ""
    seen: set[str] = set()
    clean: list[str] = []
    for tok in tokens:
        key = _strip_accents(tok.lower())
        if key not in seen:
            seen.add(key)
            # Quote token to prevent FTS5 operator syntax errors (AND, OR, NOT, hyphens)
            safe = tok.replace('"', "")
            clean.append(f'"{safe}"*')
    return " OR ".join(clean[:24])


def _paths_overlap(query_paths: list[str], mem_paths: list[str]) -> bool:
    for qp in query_paths:
        q = normalize_path(qp).rstrip("/")
        if not q:
            continue
        for mp in mem_paths:
            m = normalize_path(mp).rstrip("/")
            if not m:
                continue
            if q == m or q.startswith(m + "/") or m.startswith(q + "/"):
                return True
    return False


def _bm25_to_unit_score(bm25_val: float) -> float:
    """Convert SQLite FTS5 bm25() (negative, lower is better) into (0, 1]."""
    mag = abs(bm25_val)
    if mag <= 0.0:
        return 0.15
    return mag / (mag + 2.5)


def search_memories(
    paths: RepoPaths,
    query: str,
    *,
    scope_paths: list[str] | None = None,
    scope_areas: list[str] | None = None,
    symbols: list[str] | None = None,
    error_text: str | None = None,
    category: str | None = None,
    include_history: bool = False,
    limit: int = 5,
    min_semantic: float = 0.12,
    embedder: Embedder | None = None,
) -> dict[str, Any]:
    """Run hybrid lexical + semantic retrieval over the projected memory state."""
    emb = embedder or get_embedder()
    conn, proj_info = ensure_projection(paths, embedder=emb)
    try:
        where_clauses: list[str] = []
        params: list[Any] = []
        if not include_history:
            where_clauses.append("status = 'active'")
        if category:
            where_clauses.append("category = ?")
            params.append(category)

        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
        rows = conn.execute(f"SELECT * FROM memories {where_sql}", params).fetchall()
        eligible: dict[str, dict[str, Any]] = {
            row["memory_id"]: row_to_memory_dict(row) for row in rows
        }

        if not eligible:
            return {
                "query": query,
                "include_history": include_history,
                "embedder": emb.name,
                "projection": proj_info,
                "count": 0,
                "message": NO_RESULTS_MESSAGE,
                "results": [],
            }

        combined_query_parts = [query]
        if symbols:
            combined_query_parts.extend(symbols)
        if error_text:
            combined_query_parts.append(error_text)
        full_query_text = " ".join(p for p in combined_query_parts if p and p.strip()).strip()

        # 1. Lexical search (FTS5)
        lexical_scores: dict[str, float] = {}
        fts_q = _build_fts_query(full_query_text)
        if fts_q:
            fts_rows = conn.execute(
                """
                SELECT memory_id, bm25(memories_fts, 3.0, 1.5, 2.0, 1.5, 1.0) AS rank
                FROM memories_fts
                WHERE memories_fts MATCH ?
                ORDER BY rank
                LIMIT 50
                """,
                (fts_q,),
            ).fetchall()
            for r in fts_rows:
                mid = r["memory_id"]
                if mid in eligible:
                    lexical_scores[mid] = _bm25_to_unit_score(float(r["rank"]))

        # 2. Semantic search (cached embeddings)
        semantic_scores: dict[str, float] = {}
        if full_query_text:
            q_vec = emb.embed([full_query_text])[0]
            cache_keys = {
                f"{mid}:{mem['last_event_id']}:{emb.name}": mid
                for mid, mem in eligible.items()
            }
            placeholders = ",".join("?" for _ in cache_keys)
            vec_rows = conn.execute(
                f"SELECT cache_key, vector_blob FROM embeddings WHERE cache_key IN ({placeholders})",
                list(cache_keys.keys()),
            ).fetchall()
            for r in vec_rows:
                mid = cache_keys[r["cache_key"]]
                sim = cosine_similarity(q_vec, unpack_vector(r["vector_blob"]))
                if sim > 0.0:
                    semantic_scores[mid] = sim

        # 3. Union, deduplicate by memory_id, apply scope boost
        norm_q_paths = [normalize_path(p) for p in (scope_paths or []) if p.strip()]
        norm_q_areas = {a.strip().lower() for a in (scope_areas or []) if a.strip()}

        scored: list[tuple[float, dict[str, Any]]] = []
        for mid, mem in eligible.items():
            lex = lexical_scores.get(mid, 0.0)
            sem = semantic_scores.get(mid, 0.0)
            if lex == 0.0 and sem < min_semantic:
                continue

            reasons: list[str] = []
            if lex > 0.0:
                reasons.append("lexical")
            if sem >= min_semantic:
                reasons.append("semantic")

            base_score = 0.55 * lex + 0.45 * sem
            scope_boost = 0.0
            damping = 1.0

            mem_paths = mem["scope"]["paths"]
            mem_areas = set(mem["scope"]["areas"])

            if norm_q_paths:
                if mem_paths and _paths_overlap(norm_q_paths, mem_paths):
                    scope_boost += 0.25
                    reasons.append("path_match")
                elif not mem_paths:
                    # Global decision remains eligible without penalty
                    reasons.append("global_scope")
                else:
                    # Scoped to a different path: damp slightly so it doesn't crowd out local/global
                    damping = 0.72

            if norm_q_areas and (norm_q_areas & mem_areas):
                scope_boost += 0.12
                reasons.append("area_match")

            final_score = round((base_score * damping) + scope_boost, 4)

            scored.append(
                (
                    final_score,
                    {
                        "memory_id": mid,
                        "status": mem["status"],
                        "category": mem["category"],
                        "content": mem["content"],
                        "scope": mem["scope"],
                        "source": mem["source"],
                        "match_reasons": reasons,
                        "score": final_score,
                        "lexical_score": round(lex, 4),
                        "semantic_score": round(sem, 4),
                        "open_conflicts": mem["open_conflicts"],
                        "potentially_stale": mem["potentially_stale"],
                        "stale_paths": mem["stale_paths"],
                        "last_event_id": mem["last_event_id"],
                        "superseded_by": mem["superseded_by"],
                        "updated_at": mem["updated_at"],
                    },
                )
            )

        scored.sort(key=lambda item: (item[0], item[1]["updated_at"]), reverse=True)
        top_results = [item[1] for item in scored[:limit]]

        return {
            "query": query,
            "include_history": include_history,
            "embedder": emb.name,
            "projection": proj_info,
            "count": len(top_results),
            "message": NO_RESULTS_MESSAGE if not top_results else None,
            "results": top_results,
        }
    finally:
        conn.close()


def _normalize_text_for_exact(text: str) -> str:
    return re.sub(r"\s+", " ", _strip_accents(text.lower())).strip()


def find_duplicate_candidates(
    paths: RepoPaths,
    content: str,
    *,
    scope_paths: list[str] | None = None,
    scope_areas: list[str] | None = None,
    semantic_threshold: float = 0.58,
    embedder: Embedder | None = None,
) -> list[dict[str, Any]]:
    """Find active memories that appear equivalent or closely overlapping before a create."""
    res = search_memories(
        paths,
        content,
        scope_paths=scope_paths,
        scope_areas=scope_areas,
        include_history=False,
        limit=5,
        min_semantic=0.25,
        embedder=embedder,
    )
    norm_new = _normalize_text_for_exact(content)
    candidates: list[dict[str, Any]] = []
    for item in res["results"]:
        norm_existing = _normalize_text_for_exact(item["content"])
        is_exact = norm_new == norm_existing
        is_near_dup = item["semantic_score"] >= semantic_threshold or (
            item["lexical_score"] >= 0.45 and item["semantic_score"] >= 0.40
        )
        if is_exact or is_near_dup:
            candidates.append(
                {
                    "memory_id": item["memory_id"],
                    "last_event_id": item["last_event_id"],
                    "category": item["category"],
                    "content": item["content"],
                    "scope": item["scope"],
                    "semantic_score": item["semantic_score"],
                    "lexical_score": item["lexical_score"],
                    "exact_match": is_exact,
                }
            )
    return candidates
