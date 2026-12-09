# Template de Repositório com Memória (Mnemo)

Repositório template de uso geral com sistema de memória **autocontido** em [.mnemo/](.mnemo/README.md).

## Estrutura

```text
.
├── .mnemo/                            # Feature de memória 100% autocontida
│   ├── events.jsonl                   # Log append-only (versionado no git)
│   ├── cache/                         # Projeção SQLite FTS5 + embeddings (ignorado)
│   ├── pyproject.toml                 # Ambiente Python isolado do Mnemo
│   ├── src/mnemo/                     # Código da CLI/motor de busca
│   ├── tests/                         # Suíte de testes do Mnemo
│   └── docs/schema.md                 # Contrato formal do JSONL
├── .agents/skills/mnemo-memory/       # Skill sob demanda para agentes
├── AGENTS.md                          # Instruções enxutas do repositório
└── .gitignore
```

## Uso rápido

- Documentação completa da memória: [.mnemo/README.md](.mnemo/README.md).
- Diagnóstico rápido: `uv run --project .mnemo mnemo doctor`.
- Testes do Mnemo: `uv run --directory .mnemo pytest -v`.
