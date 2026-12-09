# Mnemo

Template de memória de projeto **event-sourced** para agentes de código:

- **Fonte de verdade (versionada no git):** `.mnemo/events.jsonl` (append-only, texto puro).
- **Projeção e índices locais (`.gitignore`):** `.mnemo/cache/index.sqlite` (SQLite FTS5 + cache incremental de embeddings por `event_id`), reconstruído automaticamente quando o JSONL muda.
- **Protocolo operacional:** [AGENTS.md](AGENTS.md).
- **Especificação do schema:** [docs/schema.md](docs/schema.md).

## Uso rápido

```bash
# Ambiente (zero dependências externas obrigatórias; usa stdlib + SQLite FTS5)
uv sync --extra dev

# Opcional: ativar embeddings neurais locais via ONNX (fastembed, sem PyTorch)
uv sync --extra dev --extra semantic

# Buscar memórias vigentes
uv run mnemo search "qual o formato de armazenamento?"

# Criar memória
uv run mnemo create \
  --category decision \
  --content "Manter JSONL como fonte de verdade e SQLite apenas no cache local." \
  --rationale "Diff limpo no git com busca rápida local." \
  --area persistencia \
  --source-kind user_statement \
  --source-ref "setup-inicial"

# Inspecionar histórico e justificativa
uv run mnemo inspect <memory_id>

# Diagnóstico de integridade, conflitos e caminhos obsoletos
uv run mnemo doctor
```

## Testes

```bash
uv run pytest -v
```
