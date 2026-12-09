# {REPOSITÓRIO}

<!-- OUTRAS REFERÊNCIAS DO PROJETO -->

## Memória do Projeto (Mnemo)

Este repositório usa **Mnemo** (autocontido em `.mnemo/`; `.mnemo/events.jsonl` como fonte de verdade e `.mnemo/cache/` descartável).

- **Consultar antes de agir** em tarefas dependentes de contexto, escolhas técnicas, mudanças de contrato/arquitetura, código estranho ou erros recorrentes:
  ```bash
  uv run --project .mnemo mnemo search "<pergunta concreta>" --path <caminho>
  ```
  *(Dispensar em alterações locais, explícitas e autocontidas.)*
- **Gerenciar memória sob demanda:** para gravar, revisar, substituir, encerrar pendências ou tratar conflitos, ative a skill **`mnemo-memory`** (`.agents/skills/mnemo-memory/SKILL.md`).
- **Regras invariantes:** busca não prova vigência; recência não revoga decisão; exceção local não altera regra geral; hipótese não vira requisito.
