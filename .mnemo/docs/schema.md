# Mnemo — Especificação do Schema JSONL e Máquina de Estados (v1)

## 1. Layout no Repositório

```text
<repo>/
├── .mnemo/
│   ├── events.jsonl        # Fonte de verdade (versionado no git, append-only)
│   └── cache/              # Ignorado no .gitignore (reconstruível)
│       ├── index.sqlite    # Projeção vigente + FTS5 + cache de embeddings
│       └── events.lock     # Arquivo de lock para exclusão mútua na escrita
└── AGENTS.md               # Protocolo operacional enxuto para agentes
```

## 2. Categorias Permitidas

| Categoria | Quando registrar | Critério de vigência |
|---|---|---|
| `decision` | Uma alternativa foi escolhida | Até substituição (`supersede`) ou invalidação |
| `constraint` | Condição externa/técnica que limita o trabalho | Enquanto a condição existir |
| `convention` | Prática que deve orientar tarefas futuras | Dentro do escopo definido |
| `learning` | Conclusão reutilizável de investigação | Enquanto suas premissas permanecerem |
| `pending` | Pendência que precisa ser resolvida depois | Até `resolve` ou `invalidate` |

Propostas não aprovadas e hipóteses não confirmadas (`source.kind == "hypothesis"`) são rejeitadas como memórias vigentes.

## 3. Operações de Evento

| Operação | Efeito | `expected_prev_event` |
|---|---|---|
| `create` | Cria nova memória em estado `active` | Não aplicável (`null`) |
| `revise` | Corrige/complementa memória `active` (mantém escopo original se omitido) | Obrigatório |
| `supersede` | **Atômico:** cria nova memória `active` e marca alvos em `supersedes` como `superseded` | Obrigatório por alvo em `supersedes` |
| `invalidate` | Marca memória `active` como `invalidated` sem substituta | Obrigatório |
| `resolve` | Marca memória `pending` em estado `active` como `resolved` | Obrigatório |
| `flag_conflict` | Anexa conflito aberto a uma memória `active` sem desativá-la | Obrigatório |
| `resolve_conflict` | Encerra um conflito aberto específico (`conflict_event_id`) | Obrigatório |

## 4. Estrutura do Evento JSONL

Cada linha de `.mnemo/events.jsonl` é um objeto JSON UTF-8:

```json
{
  "schema_version": 1,
  "event_id": "evt_01a2b3c4d5e6f7a8",
  "memory_id": "mem_sqlite_cache_local",
  "operation": "create",
  "category": "decision",
  "content": "Manter SQLite apenas no cache local ignorado pelo git; JSONL é a fonte de verdade.",
  "scope": {
    "paths": ["src/mnemo/projector.py"],
    "areas": ["persistencia"]
  },
  "rationale": "Evita conflitos de merge binário no git mantendo busca FTS5 rápida.",
  "source": {
    "kind": "user_statement",
    "reference": "conversa_arquitetura_v1"
  },
  "recorded_at": "2026-12-09T16:15:00Z",
  "expected_prev_event": null,
  "supersedes": [],
  "related_memories": [],
  "conflict_event_id": null
}
```

### Exemplo de `supersede` atômico

```json
{
  "schema_version": 1,
  "event_id": "evt_9988776655443322",
  "memory_id": "mem_postgres_principal",
  "operation": "supersede",
  "category": "decision",
  "content": "Migrar persistência principal de SQLite para PostgreSQL.",
  "scope": {
    "paths": ["src/storage/"],
    "areas": ["persistencia"]
  },
  "rationale": "Necessidade de acesso concorrente multi-instância.",
  "source": {
    "kind": "user_statement",
    "reference": "adr-004"
  },
  "recorded_at": "2026-12-09T17:00:00Z",
  "expected_prev_event": null,
  "supersedes": [
    {
      "memory_id": "mem_banco_principal",
      "expected_prev_event": "evt_01a2b3c4d5e6f7a8"
    }
  ],
  "related_memories": [],
  "conflict_event_id": null
}
```

## 5. Máquina de Estados

```text
(inexistente) --create / supersede(nova)--> active
active --revise / flag_conflict / resolve_conflict--> active
active --supersede(alvo)--> superseded   (terminal)
active --invalidate--> invalidated       (terminal)
active (pending) --resolve--> resolved   (terminal)
```

Estados terminais (`superseded`, `invalidated`, `resolved`) não aceitam novas mutações.
