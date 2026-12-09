---
name: mnemo-memory
description: >-
  Guides on-demand management of Mnemo project memory (.mnemo/events.jsonl).
  Use this skill when querying historical/complex project context, recording or
  updating decisions, constraints, conventions, learnings, or pendings,
  superseding or invalidating memories, resolving version/duplicate blocks, or
  flagging and resolving conflicts between code and recorded decisions.
---

# Gerenciamento de Memória do Projeto (Mnemo)

Este runbook orienta o uso do CLI autocontido em `.mnemo/` sobre `.mnemo/events.jsonl` (fonte de verdade) e `.mnemo/cache/` (projeção descartável).

**Princípio central:** buscar informação e decidir sua validade são operações distintas. Score de busca ordena candidatos; não prova verdade nem vigência.

---

## 1. Consultar Memória

Comece sempre com uma **pergunta concreta** e passe `--path`, `--area`, `--symbol` ou `--error` quando disponíveis:

```bash
uv run --project .mnemo mnemo search "Há restrição vigente para alterar o formato de armazenamento?" --path src/storage/
uv run --project .mnemo mnemo inspect <memory_id>                # justificativa completa, origem e histórico
uv run --project .mnemo mnemo search "termo" --include-history   # incluir substituídas e invalidadas
```

### Gatilhos de consulta
- Início de tarefa com dependência de contexto da área.
- Escolha entre alternativas técnicas ou alteração de contrato, arquitetura ou dependência.
- Código ou comportamento aparentemente estranho (checar exceções deliberadas).
- Erro recorrente ou referência explícita a decisões passadas.
- Contradição entre fontes ou mudança relevante de escopo durante a tarefa.

### Quando parar ou refinar
- **Pare** assim que a pergunta estiver respondida sem contradição relevante. Não repita buscas equivalentes sem nova evidência.
- **Refine** se os resultados forem de outro escopo, citarem outra decisão ainda não lida, mostrarem conflito/substituição ou faltarem justificativas (use `inspect <memory_id>`).
- `"nenhuma memória relevante localizada"` **não** significa que a decisão nunca existiu.

---

## 2. O que Registrar (Critério de Admissão)

Registre **apenas** se a informação mudar ações futuras, evitar investigação repetida ou explicar uma escolha não óbvia:

| Categoria | Quando usar | Vigência |
|---|---|---|
| `decision` | Alternativa escolhida | Até `supersede` ou `invalidate` |
| `constraint` | Limite técnico ou de negócio | Enquanto a condição existir |
| `convention` | Prática recorrente no escopo | Dentro do escopo definido |
| `learning` | Conclusão reutilizável de investigação | Enquanto as premissas valerem |
| `pending` | Pendência para resolver depois | Até `resolve` ou `invalidate` |

**Não registrar:** edições rotineiras de arquivo, saídas transitórias de comandos ou hipóteses não aprovadas (`--source-kind hypothesis` é rejeitado pelo CLI).

---

## 3. Comandos de Escrita e Guardrails

Use `--dry-run` se quiser validar antes de gravar, e `--json` quando precisar extrair `event_id`/`memory_id` de forma estruturada.

```bash
# Criar (bloqueia automaticamente com exit code 4 se houver duplicata vigente)
uv run --project .mnemo mnemo create \
  --category decision \
  --content "..." \
  --rationale "..." \
  --path src/modulo/ \
  --area persistencia \
  --source-kind user_statement \
  --source-ref "conversa"

# Revisar (mantém o escopo original, salvo --path/--area explícitos)
uv run --project .mnemo mnemo revise <memory_id> \
  --expected-prev <event_id> \
  --content "..." \
  --source-ref "conversa"

# Substituir atomicamente uma ou mais memórias vigentes
uv run --project .mnemo mnemo supersede \
  --target "<old_id>:<old_event_id>" \
  --category decision \
  --content "..." \
  --rationale "..." \
  --source-ref "conversa"

# Encerrar pendência ou invalidar sem substituta
uv run --project .mnemo mnemo resolve <memory_id> --expected-prev <event_id> --rationale "..." --source-ref "conversa"
uv run --project .mnemo mnemo invalidate <memory_id> --expected-prev <event_id> --rationale "..." --source-ref "conversa"
```

### Tratamento de bloqueios do CLI
- **Exit code `4` (duplicata detectada):** analise os `memory_id`s e `head`s retornados e decida entre `revise`, `supersede`, `flag-conflict` ou `create --force` (apenas se forem de fato independentes).
- **Exit code `3` (conflito de versão):** outro evento alterou a memória. Rode `uv run --project .mnemo mnemo inspect <memory_id>`, releia o estado atual e só então repita a operação com o novo `head`.

---

## 4. Regras de Conflito (Obrigatórias)

1. **Recência isolada não revoga** uma memória vigente.
2. **Exceção local não altera** automaticamente uma regra geral.
3. **Hipótese do agente não vira requisito** do usuário.
4. **Revisão mantém o escopo original**, salvo mudança expressa.
5. **Código observado e decisão registrada podem divergir** — preserve a distinção em vez de apagar a decisão silenciosamente.
6. Em relação ambígua ou contradição sem confirmação, registre o conflito sem desativar a memória:

```bash
uv run --project .mnemo mnemo flag-conflict <memory_id> \
  --expected-prev <event_id> \
  --content "Descrição objetiva da divergência" \
  --source-kind agent_observation \
  --source-ref "tarefa-atual"

# Quando esclarecido:
uv run --project .mnemo mnemo resolve-conflict <memory_id> \
  --expected-prev <event_id> \
  --conflict-event <conflict_event_id> \
  --rationale "Esclarecimento obtido" \
  --source-ref "conversa"
```

Se o conflito bloquear uma decisão necessária, peça esclarecimento ao usuário. Se não bloquear, siga com o trabalho independente mantendo o conflito registrado.

---

## 5. Verificação ao Fim da Tarefa

1. Revise **apenas** as memórias criadas ou afetadas pela tarefa atual.
2. Opcionalmente, rode `uv run --project .mnemo mnemo doctor` para checar integridade do log, conflitos abertos e caminhos obsoletos.
