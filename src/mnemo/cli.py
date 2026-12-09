"""Unified CLI for Mnemo with concise agent-friendly output and semantic exit codes."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from mnemo.inspect_view import inspect_memory, run_doctor
from mnemo.projector import ensure_projection
from mnemo.schema import (
    VALID_CATEGORIES,
    VALID_SOURCE_KINDS,
    DuplicateDetectedError,
    MnemoError,
    ValidationError,
    VersionConflictError,
)
from mnemo.search import find_duplicate_candidates, search_memories
from mnemo.store import RepoPaths, append_event, resolve_repo_paths


def _emit_json(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _format_scope(scope: dict[str, list[str]]) -> str:
    parts: list[str] = []
    if scope.get("areas"):
        parts.append("areas=" + ",".join(scope["areas"]))
    if scope.get("paths"):
        parts.append("paths=" + ",".join(scope["paths"]))
    return " | ".join(parts) if parts else "global"


def _cmd_search(paths: RepoPaths, args: argparse.Namespace) -> int:
    res = search_memories(
        paths,
        args.query,
        scope_paths=args.path,
        scope_areas=args.area,
        symbols=args.symbol,
        error_text=args.error,
        category=args.category,
        include_history=args.include_history,
        limit=args.limit,
    )
    if args.json:
        _emit_json(res)
        return 0

    if res["count"] == 0:
        print(res["message"])
        return 0

    for item in res["results"]:
        status_tag = "" if item["status"] == "active" else f" [{item['status'].upper()}]"
        print(f"- {item['memory_id']} ({item['category']}{status_tag}) [head: {item['last_event_id']}]")
        print(f"  Conteúdo: {item['content']}")
        print(f"  Escopo: {_format_scope(item['scope'])}")
        print(f"  Origem: {item['source']['kind']}:{item['source']['reference']}")
        print(f"  Correspondência: {', '.join(item['match_reasons'])} (score={item['score']:.3f})")
        if item["superseded_by"]:
            print(f"  Substituída por: {item['superseded_by']}")
        if item["open_conflicts"]:
            for c in item["open_conflicts"]:
                print(f"  [CONFLITO {c['conflict_event_id']}]: {c['content']}")
        if item["potentially_stale"]:
            print(f"  [STALE] Caminhos ausentes: {', '.join(item['stale_paths'])}")
    return 0


def _cmd_inspect(paths: RepoPaths, args: argparse.Namespace) -> int:
    data = inspect_memory(paths, args.memory_id)
    if args.json:
        _emit_json(data)
        return 0

    print(f"ID: {data['memory_id']} | Status: {data['status']} | Categoria: {data['category']}")
    print(f"Head: {data['last_event_id']} | Atualizado: {data['updated_at']}")
    print(f"Conteúdo: {data['content']}")
    if data["rationale"]:
        print(f"Justificativa: {data['rationale']}")
    print(f"Escopo: {_format_scope(data['scope'])}")
    print(f"Origem: {data['source']['kind']}:{data['source']['reference']}")
    if data["supersedes"]:
        print(f"Substitui: {', '.join(data['supersedes'])}")
    if data["superseded_by"]:
        print(f"Substituída por: {data['superseded_by']}")
    if data["terminal_rationale"]:
        print(f"Motivo de encerramento: {data['terminal_rationale']}")
    if data["potentially_stale"]:
        print(f"[STALE] Caminhos ausentes: {', '.join(data['stale_paths'])}")
    if data["open_conflicts"]:
        print("Conflitos abertos:")
        for c in data["open_conflicts"]:
            print(f"  - {c['conflict_event_id']}: {c['content']}")
    print("Histórico de eventos:")
    for ev in data["history"]:
        print(f"  - {ev['recorded_at']} | {ev['event_id']} | {ev['operation']} (alvo={ev['memory_id']})")
    return 0


def _cmd_create(paths: RepoPaths, args: argparse.Namespace) -> int:
    if not args.force:
        candidates = find_duplicate_candidates(
            paths,
            args.content,
            scope_paths=args.path,
            scope_areas=args.area,
        )
        if candidates:
            raise DuplicateDetectedError(candidates)

    raw = {
        "memory_id": args.id,
        "operation": "create",
        "category": args.category,
        "content": args.content,
        "rationale": args.rationale or "",
        "scope": {"paths": args.path or [], "areas": args.area or []},
        "source": {"kind": args.source_kind, "reference": args.source_ref},
        "related_memories": args.related or [],
    }
    event, _ = append_event(paths, raw, dry_run=args.dry_run)
    if not args.dry_run:
        conn, _ = ensure_projection(paths)
        conn.close()

    if args.json:
        _emit_json({"ok": True, "dry_run": args.dry_run, "event": event})
    else:
        prefix = "[DRY-RUN] " if args.dry_run else ""
        print(f"{prefix}Criada {event['memory_id']} (event={event['event_id']})")
    return 0


def _cmd_revise(paths: RepoPaths, args: argparse.Namespace) -> int:
    scope = None
    if args.path is not None or args.area is not None:
        scope = {"paths": args.path or [], "areas": args.area or []}

    raw = {
        "memory_id": args.memory_id,
        "operation": "revise",
        "expected_prev_event": args.expected_prev,
        "category": args.category,
        "content": args.content,
        "rationale": args.rationale or "",
        "scope": scope,
        "source": {"kind": args.source_kind, "reference": args.source_ref},
        "related_memories": args.related or [],
    }
    event, _ = append_event(paths, raw, dry_run=args.dry_run)
    if not args.dry_run:
        conn, _ = ensure_projection(paths)
        conn.close()

    if args.json:
        _emit_json({"ok": True, "dry_run": args.dry_run, "event": event})
    else:
        prefix = "[DRY-RUN] " if args.dry_run else ""
        print(f"{prefix}Revisada {event['memory_id']} (event={event['event_id']})")
    return 0


def _parse_targets(raw_targets: list[str]) -> list[dict[str, str]]:
    parsed: list[dict[str, str]] = []
    for item in raw_targets:
        if ":" not in item:
            raise ValidationError(
                f"Invalid --target '{item}'. Expected format '<memory_id>:<expected_prev_event>'."
            )
        mid, prev = item.split(":", 1)
        parsed.append({"memory_id": mid.strip(), "expected_prev_event": prev.strip()})
    return parsed


def _cmd_supersede(paths: RepoPaths, args: argparse.Namespace) -> int:
    raw = {
        "memory_id": args.id,
        "operation": "supersede",
        "category": args.category,
        "content": args.content,
        "rationale": args.rationale or "",
        "scope": {"paths": args.path or [], "areas": args.area or []},
        "source": {"kind": args.source_kind, "reference": args.source_ref},
        "supersedes": _parse_targets(args.target),
    }
    event, _ = append_event(paths, raw, dry_run=args.dry_run)
    if not args.dry_run:
        conn, _ = ensure_projection(paths)
        conn.close()

    if args.json:
        _emit_json({"ok": True, "dry_run": args.dry_run, "event": event})
    else:
        prefix = "[DRY-RUN] " if args.dry_run else ""
        old_ids = ", ".join(s["memory_id"] for s in event["supersedes"])
        print(f"{prefix}Substituída(s) [{old_ids}] -> {event['memory_id']} (event={event['event_id']})")
    return 0


def _cmd_terminal(paths: RepoPaths, args: argparse.Namespace, operation: str) -> int:
    raw = {
        "memory_id": args.memory_id,
        "operation": operation,
        "expected_prev_event": args.expected_prev,
        "rationale": args.rationale,
        "source": {"kind": args.source_kind, "reference": args.source_ref},
    }
    event, _ = append_event(paths, raw, dry_run=args.dry_run)
    if not args.dry_run:
        conn, _ = ensure_projection(paths)
        conn.close()

    if args.json:
        _emit_json({"ok": True, "dry_run": args.dry_run, "event": event})
    else:
        prefix = "[DRY-RUN] " if args.dry_run else ""
        print(f"{prefix}{operation} aplicado em {event['memory_id']} (event={event['event_id']})")
    return 0


def _cmd_flag_conflict(paths: RepoPaths, args: argparse.Namespace) -> int:
    raw = {
        "memory_id": args.memory_id,
        "operation": "flag_conflict",
        "expected_prev_event": args.expected_prev,
        "content": args.content,
        "related_memories": args.related or [],
        "source": {"kind": args.source_kind, "reference": args.source_ref},
    }
    event, _ = append_event(paths, raw, dry_run=args.dry_run)
    if not args.dry_run:
        conn, _ = ensure_projection(paths)
        conn.close()

    if args.json:
        _emit_json({"ok": True, "dry_run": args.dry_run, "event": event})
    else:
        prefix = "[DRY-RUN] " if args.dry_run else ""
        print(f"{prefix}Conflito registrado em {event['memory_id']} (conflict_event={event['event_id']})")
    return 0


def _cmd_resolve_conflict(paths: RepoPaths, args: argparse.Namespace) -> int:
    raw = {
        "memory_id": args.memory_id,
        "operation": "resolve_conflict",
        "expected_prev_event": args.expected_prev,
        "conflict_event_id": args.conflict_event,
        "rationale": args.rationale,
        "source": {"kind": args.source_kind, "reference": args.source_ref},
    }
    event, _ = append_event(paths, raw, dry_run=args.dry_run)
    if not args.dry_run:
        conn, _ = ensure_projection(paths)
        conn.close()

    if args.json:
        _emit_json({"ok": True, "dry_run": args.dry_run, "event": event})
    else:
        prefix = "[DRY-RUN] " if args.dry_run else ""
        print(
            f"{prefix}Conflito {args.conflict_event} resolvido em "
            f"{event['memory_id']} (event={event['event_id']})"
        )
    return 0


def _cmd_rebuild(paths: RepoPaths, args: argparse.Namespace) -> int:
    conn, info = ensure_projection(paths, force_rebuild=True)
    conn.close()
    if args.json:
        _emit_json({"ok": True, "projection": info})
    else:
        print(
            f"Projeção reconstruída: {info.get('memory_count', 0)} memórias, "
            f"{info.get('event_count', 0)} eventos, embedder={info['embedder']}"
        )
    return 0


def _cmd_doctor(paths: RepoPaths, args: argparse.Namespace) -> int:
    report = run_doctor(paths, stale_pending_days=args.pending_days)
    if args.json:
        _emit_json(report)
        return 0

    c = report["counts"]
    print(f"Mnemo Doctor ({report['repo_root']})")
    print(f"  Embedder: {report['embedder']}")
    print(
        f"  Eventos: {c['events']} | Memórias: {c['total_memories']} "
        f"(active={c['active']}, superseded={c['superseded']}, "
        f"invalidated={c['invalidated']}, resolved={c['resolved']})"
    )
    print(f"  Pendências abertas: {c['open_pendings']}")
    print(f"  Conflitos abertos: {len(report['open_conflicts'])}")
    for cf in report["open_conflicts"]:
        print(f"    - {cf['memory_id']} [{cf['conflict_event_id']}]: {cf['content']}")
    print(f"  Memórias potencialmente obsoletas (paths ausentes): {len(report['stale_memories'])}")
    for sm in report["stale_memories"]:
        print(f"    - {sm['memory_id']}: {', '.join(sm['missing_paths'])}")
    if report["aged_pendings"]:
        print(f"  Pendências antigas (> {args.pending_days}d): {len(report['aged_pendings'])}")
        for ap in report["aged_pendings"]:
            print(f"    - {ap['memory_id']} ({ap['created_at']}): {ap['content']}")
    return 0


def _add_source_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--source-kind",
        default="user_statement",
        choices=list(VALID_SOURCE_KINDS) + ["hypothesis"],
        help="Tipo da origem da memória.",
    )
    parser.add_argument(
        "--source-ref",
        required=True,
        help="Referência rastreável (ex.: conversa, PR, ADR, commit).",
    )
    parser.add_argument("--dry-run", action="store_true", help="Valida sem gravar no JSONL.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mnemo",
        description="Memória de projeto event-sourced (JSONL + projeção local reconstruível).",
    )
    parser.add_argument("--repo", default=None, help="Diretório raiz do repositório (padrão: cwd).")
    parser.add_argument("--json", action="store_true", help="Saída estruturada em JSON.")

    sub = parser.add_subparsers(dest="command", required=True)

    # search
    p_search = sub.add_parser("search", help="Buscar memórias vigentes (ou histórico).")
    p_search.add_argument("query", help="Pergunta concreta ou termos de busca.")
    p_search.add_argument("--path", action="append", default=[], help="Caminho relevante (repetível).")
    p_search.add_argument("--area", action="append", default=[], help="Área relevante (repetível).")
    p_search.add_argument("--symbol", action="append", default=[], help="Símbolo/função (repetível).")
    p_search.add_argument("--error", default=None, help="Mensagem de erro observada.")
    p_search.add_argument("--category", choices=list(VALID_CATEGORIES), default=None)
    p_search.add_argument("--include-history", action="store_true", help="Incluir substituídas/invalidadas.")
    p_search.add_argument("--limit", type=int, default=5, help="Máximo de resultados (padrão: 5).")

    # inspect
    p_inspect = sub.add_parser("inspect", help="Inspecionar evolução completa de uma memória.")
    p_inspect.add_argument("memory_id", help="Identificador da memória.")

    # create
    p_create = sub.add_parser("create", help="Criar uma nova memória vigente.")
    p_create.add_argument("--id", default=None, help="memory_id opcional (gerado se omitido).")
    p_create.add_argument("--category", required=True, choices=list(VALID_CATEGORIES))
    p_create.add_argument("--content", required=True, help="Enunciado conciso da memória.")
    p_create.add_argument("--rationale", default="", help="Justificativa.")
    p_create.add_argument("--path", action="append", default=[], help="Caminho de escopo (repetível).")
    p_create.add_argument("--area", action="append", default=[], help="Área de escopo (repetível).")
    p_create.add_argument("--related", action="append", default=[], help="memory_id relacionado.")
    p_create.add_argument("--force", action="store_true", help="Ignorar alerta de duplicata.")
    _add_source_args(p_create)

    # revise
    p_revise = sub.add_parser("revise", help="Revisar uma memória vigente mantendo o mesmo ID.")
    p_revise.add_argument("memory_id")
    p_revise.add_argument("--expected-prev", required=True, help="Último event_id conhecido.")
    p_revise.add_argument("--content", default=None)
    p_revise.add_argument("--category", choices=list(VALID_CATEGORIES), default=None)
    p_revise.add_argument("--rationale", default="")
    p_revise.add_argument("--path", action="append", default=None, help="Novo escopo de caminhos (substitui).")
    p_revise.add_argument("--area", action="append", default=None, help="Novo escopo de áreas (substitui).")
    p_revise.add_argument("--related", action="append", default=[])
    _add_source_args(p_revise)

    # supersede
    p_sup = sub.add_parser("supersede", help="Substituir atomicamente uma ou mais memórias vigentes.")
    p_sup.add_argument("--id", default=None, help="memory_id da nova memória (opcional).")
    p_sup.add_argument(
        "--target",
        action="append",
        required=True,
        help="Alvo no formato '<memory_id>:<expected_prev_event>' (repetível).",
    )
    p_sup.add_argument("--category", required=True, choices=list(VALID_CATEGORIES))
    p_sup.add_argument("--content", required=True)
    p_sup.add_argument("--rationale", default="")
    p_sup.add_argument("--path", action="append", default=[])
    p_sup.add_argument("--area", action="append", default=[])
    _add_source_args(p_sup)

    # invalidate
    p_inv = sub.add_parser("invalidate", help="Invalidar uma memória vigente sem substituta.")
    p_inv.add_argument("memory_id")
    p_inv.add_argument("--expected-prev", required=True)
    p_inv.add_argument("--rationale", required=True, help="Motivo da invalidação.")
    _add_source_args(p_inv)

    # resolve
    p_res = sub.add_parser("resolve", help="Encerrar uma pendência vigente.")
    p_res.add_argument("memory_id")
    p_res.add_argument("--expected-prev", required=True)
    p_res.add_argument("--rationale", required=True, help="Resumo da resolução.")
    _add_source_args(p_res)

    # flag-conflict
    p_fc = sub.add_parser("flag-conflict", help="Registrar conflito aberto sem desativar a memória.")
    p_fc.add_argument("memory_id")
    p_fc.add_argument("--expected-prev", required=True)
    p_fc.add_argument("--content", required=True, help="Descrição do conflito.")
    p_fc.add_argument("--related", action="append", default=[])
    _add_source_args(p_fc)

    # resolve-conflict
    p_rc = sub.add_parser("resolve-conflict", help="Encerrar um conflito aberto específico.")
    p_rc.add_argument("memory_id")
    p_rc.add_argument("--expected-prev", required=True)
    p_rc.add_argument("--conflict-event", required=True, help="event_id do flag_conflict.")
    p_rc.add_argument("--rationale", required=True, help="Como o conflito foi resolvido.")
    _add_source_args(p_rc)

    # rebuild
    sub.add_parser("rebuild", help="Reconstruir projeção e índices locais a partir do JSONL.")

    # doctor
    p_doc = sub.add_parser("doctor", help="Verificar integridade, conflitos e caminhos obsoletos.")
    p_doc.add_argument("--pending-days", type=int, default=14)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    paths = resolve_repo_paths(args.repo)

    try:
        cmd = args.command
        if cmd == "search":
            return _cmd_search(paths, args)
        if cmd == "inspect":
            return _cmd_inspect(paths, args)
        if cmd == "create":
            return _cmd_create(paths, args)
        if cmd == "revise":
            return _cmd_revise(paths, args)
        if cmd == "supersede":
            return _cmd_supersede(paths, args)
        if cmd == "invalidate":
            return _cmd_terminal(paths, args, "invalidate")
        if cmd == "resolve":
            return _cmd_terminal(paths, args, "resolve")
        if cmd == "flag-conflict":
            return _cmd_flag_conflict(paths, args)
        if cmd == "resolve-conflict":
            return _cmd_resolve_conflict(paths, args)
        if cmd == "rebuild":
            return _cmd_rebuild(paths, args)
        if cmd == "doctor":
            return _cmd_doctor(paths, args)
        raise ValidationError(f"Unknown command: {cmd}")
    except DuplicateDetectedError as exc:
        if args.json:
            _emit_json(
                {
                    "ok": False,
                    "error": "duplicate_detected",
                    "message": str(exc),
                    "candidates": exc.candidates,
                }
            )
        else:
            print(f"ERRO (duplicata potencial): {exc}", file=sys.stderr)
            for cand in exc.candidates:
                print(
                    f"  - {cand['memory_id']} [head={cand['last_event_id']}]: {cand['content']}",
                    file=sys.stderr,
                )
        return exc.exit_code
    except VersionConflictError as exc:
        if args.json:
            _emit_json(
                {
                    "ok": False,
                    "error": "version_conflict",
                    "memory_id": exc.memory_id,
                    "expected": exc.expected,
                    "actual": exc.actual,
                    "message": str(exc),
                }
            )
        else:
            print(f"ERRO (conflito de versão): {exc}", file=sys.stderr)
        return exc.exit_code
    except MnemoError as exc:
        if args.json:
            _emit_json({"ok": False, "error": type(exc).__name__, "message": str(exc)})
        else:
            print(f"ERRO: {exc}", file=sys.stderr)
        return exc.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
