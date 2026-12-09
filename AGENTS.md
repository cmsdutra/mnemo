# Protocolo de Memória de Projeto (Mnemo)

Este repositório usa **Mnemo** (`.mnemo/events.jsonl` como fonte de verdade; `.mnemo/cache/` descartável) para manter decisões, restrições, convenções, aprendizados e pendências vigentes.

**Princípio central:** buscar informação e decidir sua validade são operações distintas. Score de busca ordena candidatos; não prova verdade nem vigência.

---

## 1. Quando consultar (`mnemo search`)

Consulte com uma **pergunta concreta** (e `--path` / `--area` / `--symbol` / `--error` quando disponíveis) nos casos abaixo:

- Início de tarefa com dependência de contexto da área.
- Escolha entre alternativas técnicas ou alteração de contrato, arquitetura ou dependência.
- Código/comportamento aparentemente estranho (verificar exceções deliberadas).
- Erro recorrente ou referência explícita a decisões passadas.
- Contradição entre fontes ou mudança relevante de escopo durante a tarefa.

**Quando dispensar:** alterações locais, explícitas e autocontidas que não dependem de contexto anterior.
**Quando parar:** pare assim que a pergunta estiver respondida sem contradição relevante. Não repita buscas equivalentes na mesma tarefa sem nova evidência. Se retornar `"nenhuma memória relevante localizada"`, não assuma que a decisão nunca existiu.

```bash
uv run mnemo search "Há restrição vigente para alterar o formato de armazenamento?" --path src/storage/
uv run mnemo inspect <memory_id>          # para justificativa completa e histórico
uv run mnemo search "termo" --include-history
```

---

## 2. O que registrar e quando gravar

Registre **apenas** se a informação mudar ações futuras, evitar investigação repetida ou explicar uma escolha não óbvia:

- `decision` — alternativa escolhida (vigente até `supersede` ou `invalidate`).
- `constraint` — limite técnico/negócio enquanto existir.
- `convention` — prática recorrente no escopo definido.
- `learning` — conclusão reutilizável de investigação.
- `pending` — pendência a encerrar com `resolve`.

**Não registrar:** edições rotineiras de arquivo, saídas transitórias de comandos ou hipóteses não aprovadas.

O comando `create` verifica automaticamente duplicatas vigentes e bloqueia se encontrar candidatos próximos (retornando os `memory_id`s e `head`s para usar `revise`, `supersede`, `flag-conflict` ou `--force`).

```bash
# Criar
uv run mnemo create --category decision --content "..." --rationale "..." --path src/foo.py --source-kind user_statement --source-ref "conversa"

# Revisar (mantém escopo original salvo --path/--area explícitos)
uv run mnemo revise <memory_id> --expected-prev <event_id> --content "..." --source-ref "conversa"

# Substituir atomicamente
uv run mnemo supersede --target "<old_id>:<old_event_id>" --category decision --content "..." --rationale "..." --source-ref "conversa"

# Encerrar pendência ou invalidar
uv run mnemo resolve <memory_id> --expected-prev <event_id> --rationale "..." --source-ref "conversa"
uv run mnemo invalidate <memory_id> --expected-prev <event_id> --rationale "..." --source-ref "conversa"
```

Ao final de cada tarefa, revise apenas as memórias criadas ou afetadas por ela.

---

## 3. Regras de conflito (obrigatórias)

1. **Recência isolada não revoga** uma memória vigente.
2. **Exceção local não altera** automaticamente uma regra geral.
3. **Hipótese do agente não vira requisito** do usuário.
4. **Revisão mantém o escopo original**, salvo mudança expressa.
5. **Código observado e decisão registrada podem divergir** — preserve essa distinção em vez de apagar a decisão silenciosamente.
6. Em relação ambígua ou contradição sem confirmação, registre o conflito sem desativar a memória:

```bash
uv run mnemo flag-conflict <memory_id> --expected-prev <event_id> --content "Descrição da divergência" --source-kind agent_observation --source-ref "tarefa-atual"
```

Se o conflito bloquear uma decisão necessária, peça esclarecimento ao usuário. Se não bloquear, siga com o trabalho independente mantendo o conflito registrado.
