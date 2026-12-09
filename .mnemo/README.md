# Mnemo (Memória Autocontida do Projeto)

Módulo autocontido de memória **event-sourced** para agentes de código. Tudo o que pertence à memória vive em `.mnemo/` (sem colidir com `pyproject.toml`, `src/`, `tests/` ou stack do repositório hospedeiro).

- **Fonte de verdade (versionada no git):** `.mnemo/events.jsonl`
- **Cache descartável (ignorado no git):** `.mnemo/cache/index.sqlite` (SQLite FTS5 + cache incremental de embeddings)
- **Especificação do schema:** [docs/schema.md](docs/schema.md)
- **Protocolo always-on:** [../AGENTS.md](../AGENTS.md)
- **Skill sob demanda:** [../.agents/skills/mnemo-memory/SKILL.md](../.agents/skills/mnemo-memory/SKILL.md)

## Comandos (a partir da raiz do repositório)

```bash
# Preparar ambiente isolado em .mnemo/.venv
uv sync --project .mnemo --extra dev

# Opcional: ativar embeddings neurais locais via ONNX (fastembed, sem PyTorch)
uv sync --project .mnemo --extra dev --extra semantic

# Buscar memórias vigentes
uv run --project .mnemo mnemo search "qual o formato de armazenamento?"

# Criar memória
uv run --project .mnemo mnemo create \
  --category decision \
  --content "Manter JSONL como fonte de verdade e SQLite apenas no cache local." \
  --rationale "Diff limpo no git com busca rápida local." \
  --area persistencia \
  --source-kind user_statement \
  --source-ref "setup-inicial"

# Inspecionar histórico e justificativa
uv run --project .mnemo mnemo inspect <memory_id>

# Diagnóstico de integridade, conflitos e caminhos obsoletos
uv run --project .mnemo mnemo doctor

# Rodar testes do Mnemo
uv run --directory .mnemo pytest -v
```
