"""End-to-end acceptance test suite covering all 6 required scenarios (MNEMO-12)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from mnemo.cli import main


def _run_cli(repo: Path, argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, dict[str, Any]]:
    code = main(["--repo", str(repo), "--json", *argv])
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    return code, payload


def test_scenario_1_superseded_decision(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Decisão substituída: busca padrão retorna apenas a nova; --include-history mostra ambas."""
    code, created = _run_cli(
        tmp_path,
        [
            "create",
            "--id",
            "mem_db_sqlite",
            "--category",
            "decision",
            "--content",
            "Manter SQLite como banco principal da aplicação.",
            "--rationale",
            "Uso local simples.",
            "--area",
            "persistencia",
            "--source-ref",
            "adr-001",
        ],
        capsys,
    )
    assert code == 0
    old_head = created["event"]["event_id"]

    code, sup = _run_cli(
        tmp_path,
        [
            "supersede",
            "--id",
            "mem_db_postgres",
            "--target",
            f"mem_db_sqlite:{old_head}",
            "--category",
            "decision",
            "--content",
            "Migrar banco principal da aplicação para PostgreSQL.",
            "--rationale",
            "Concorrência multi-instância.",
            "--area",
            "persistencia",
            "--source-ref",
            "adr-002",
        ],
        capsys,
    )
    assert code == 0

    # Default search returns only active memory
    code, res = _run_cli(tmp_path, ["search", "qual o banco principal da aplicação?"], capsys)
    assert code == 0
    ids = [r["memory_id"] for r in res["results"]]
    assert "mem_db_postgres" in ids
    assert "mem_db_sqlite" not in ids

    # History search includes superseded memory
    code, hist = _run_cli(
        tmp_path,
        ["search", "banco principal", "--include-history"],
        capsys,
    )
    assert code == 0
    hist_by_id = {r["memory_id"]: r for r in hist["results"]}
    assert hist_by_id["mem_db_sqlite"]["status"] == "superseded"
    assert hist_by_id["mem_db_sqlite"]["superseded_by"] == "mem_db_postgres"

    # Inspect shows full evolution
    code, insp = _run_cli(tmp_path, ["inspect", "mem_db_postgres"], capsys)
    assert code == 0
    assert insp["supersedes"] == ["mem_db_sqlite"]


def test_scenario_2_local_exception_preserves_global_rule(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Exceção local não sobrescreve regra geral; busca por path prioriza local sem excluir global."""
    (tmp_path / "src" / "legacy").mkdir(parents=True)
    (tmp_path / "src" / "legacy" / "adapter.py").write_text("", encoding="utf-8")

    code, _ = _run_cli(
        tmp_path,
        [
            "create",
            "--id",
            "mem_global_http",
            "--category",
            "convention",
            "--content",
            "Todas as integrações HTTP devem usar timeout máximo de 5 segundos.",
            "--area",
            "rede",
            "--source-ref",
            "conv-1",
        ],
        capsys,
    )
    assert code == 0

    code, _ = _run_cli(
        tmp_path,
        [
            "create",
            "--id",
            "mem_local_legacy_http",
            "--category",
            "constraint",
            "--content",
            "Exceção no adaptador legado: timeout HTTP de 30 segundos devido à API externa lenta.",
            "--path",
            "src/legacy/adapter.py",
            "--area",
            "rede",
            "--source-ref",
            "inc-42",
            "--force",
        ],
        capsys,
    )
    assert code == 0

    code, res = _run_cli(
        tmp_path,
        ["search", "qual o timeout HTTP permitido?", "--path", "src/legacy/adapter.py"],
        capsys,
    )
    assert code == 0
    ids = [r["memory_id"] for r in res["results"]]
    assert ids[0] == "mem_local_legacy_http"
    assert "mem_global_http" in ids


def test_scenario_3_unapproved_hypothesis_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Hipótese não aprovada não entra como memória vigente."""
    code, err = _run_cli(
        tmp_path,
        [
            "create",
            "--category",
            "decision",
            "--content",
            "Hipótese: talvez trocar JSONL por YAML.",
            "--source-kind",
            "hypothesis",
            "--source-ref",
            "brainstorm",
        ],
        capsys,
    )
    assert code == 2
    assert err["ok"] is False

    code, res = _run_cli(tmp_path, ["search", "YAML"], capsys)
    assert code == 0
    assert res["count"] == 0
    assert res["message"] == "nenhuma memória relevante localizada"


def test_scenario_4_duplicate_blocked_on_create(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Duplicata é barrada automaticamente na gravação com sugestão dos IDs existentes."""
    code, _ = _run_cli(
        tmp_path,
        [
            "create",
            "--id",
            "mem_no_deps",
            "--category",
            "constraint",
            "--content",
            "O núcleo do Mnemo deve rodar apenas com a biblioteca padrão do Python.",
            "--source-ref",
            "setup",
        ],
        capsys,
    )
    assert code == 0

    # Near-duplicate create is blocked with exit code 4
    code, dup = _run_cli(
        tmp_path,
        [
            "create",
            "--category",
            "constraint",
            "--content",
            "O núcleo do Mnemo deve rodar apenas com a biblioteca padrão do Python.",
            "--source-ref",
            "setup-2",
        ],
        capsys,
    )
    assert code == 4
    assert dup["error"] == "duplicate_detected"
    assert dup["candidates"][0]["memory_id"] == "mem_no_deps"


def test_scenario_5_open_conflict_surfaces_without_deactivating(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Conflito aberto aparece na busca sem desativar silenciosamente a memória vigente."""
    code, created = _run_cli(
        tmp_path,
        [
            "create",
            "--id",
            "mem_auth_jwt",
            "--category",
            "decision",
            "--content",
            "Autenticação da API usa tokens JWT stateless.",
            "--source-ref",
            "adr-007",
        ],
        capsys,
    )
    assert code == 0
    head = created["event"]["event_id"]

    code, cf = _run_cli(
        tmp_path,
        [
            "flag-conflict",
            "mem_auth_jwt",
            "--expected-prev",
            head,
            "--content",
            "Código atual em auth.py usa sessões em cookie; confirmar se ADR-007 ainda vale.",
            "--source-kind",
            "agent_observation",
            "--source-ref",
            "review-1",
        ],
        capsys,
    )
    assert code == 0
    conflict_evt = cf["event"]["event_id"]

    code, res = _run_cli(tmp_path, ["search", "autenticação JWT"], capsys)
    assert code == 0
    item = res["results"][0]
    assert item["memory_id"] == "mem_auth_jwt"
    assert item["status"] == "active"
    assert len(item["open_conflicts"]) == 1
    assert item["open_conflicts"][0]["conflict_event_id"] == conflict_evt

    # Resolving the conflict clears it from active alerts
    code, _ = _run_cli(
        tmp_path,
        [
            "resolve-conflict",
            "mem_auth_jwt",
            "--expected-prev",
            conflict_evt,
            "--conflict-event",
            conflict_evt,
            "--rationale",
            "Usuário confirmou que JWT segue vigente; auth.py será migrado.",
            "--source-ref",
            "chat-confirmacao",
        ],
        capsys,
    )
    assert code == 0

    code, res_after = _run_cli(tmp_path, ["search", "autenticação JWT"], capsys)
    assert code == 0
    assert res_after["results"][0]["open_conflicts"] == []


def test_scenario_6_full_rebuild_and_optimistic_concurrency(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Apagar cache e reconstruir produz estado idêntico; expected_prev defasado retorna exit code 3."""
    code, created = _run_cli(
        tmp_path,
        [
            "create",
            "--id",
            "mem_pending_ci",
            "--category",
            "pending",
            "--content",
            "Configurar pipeline de CI para rodar pytest automaticamente.",
            "--source-ref",
            "todo-1",
        ],
        capsys,
    )
    assert code == 0
    head1 = created["event"]["event_id"]

    code, rev = _run_cli(
        tmp_path,
        [
            "revise",
            "mem_pending_ci",
            "--expected-prev",
            head1,
            "--content",
            "Configurar GitHub Actions para rodar uv run pytest.",
            "--source-ref",
            "todo-2",
        ],
        capsys,
    )
    assert code == 0
    head2 = rev["event"]["event_id"]

    # Stale expected-prev must fail with exit code 3
    code, err = _run_cli(
        tmp_path,
        [
            "resolve",
            "mem_pending_ci",
            "--expected-prev",
            head1,
            "--rationale",
            "Tentando resolver com head antigo.",
            "--source-ref",
            "todo-3",
        ],
        capsys,
    )
    assert code == 3
    assert err["error"] == "version_conflict"
    assert err["actual"] == head2

    # Snapshot search before deleting cache
    code, before = _run_cli(tmp_path, ["search", "GitHub Actions pytest"], capsys)
    assert code == 0

    # Wipe entire .mnemo/cache directory
    cache_dir = tmp_path / ".mnemo" / "cache"
    assert cache_dir.exists()
    shutil.rmtree(cache_dir)
    assert not cache_dir.exists()

    # Rebuild and verify identical search result
    code, reb = _run_cli(tmp_path, ["rebuild"], capsys)
    assert code == 0
    assert reb["projection"]["rebuilt"] is True

    code, after = _run_cli(tmp_path, ["search", "GitHub Actions pytest"], capsys)
    assert code == 0
    assert after["results"] == before["results"]
