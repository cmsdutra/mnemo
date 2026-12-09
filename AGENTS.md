# {REPOSITÓRIO}

<!-- OUTRAS REFERÊNCIAS DO PROJETO -->

## Memória do Projeto (Mnemo)

Este repositório usa **Mnemo** (autocontido em `.mnemo/`; `.mnemo/events.jsonl` como fonte de verdade e `.mnemo/cache/` descartável).

- **Consultar antes de agir** em tarefas dependentes de contexto, escolhas técnicas, mudanças de contrato/arquitetura, código estranho ou erros recorrentes:
  ```bash
  uv run --project .mnemo mnemo search "<pergunta concreta>" --path <caminho>
  ```
  *(Dispensar em alterações locais, explícitas e autocontidas.)*
- **Registrar e gerenciar memória** (ativando a skill **`mnemo-memory`** em `.agents/skills/mnemo-memory/SKILL.md`) sempre que:
  - o usuário declarar uma regra, convenção ou preferência recorrente (*"lembre-se de..."*, *"sempre..."*, *"nunca..."*);
  - houver decisão técnica, restrição, aprendizado reutilizável ou pendência que deva valer além da conversa atual;
  - for necessário revisar, substituir, encerrar pendências ou sinalizar conflitos com memórias vigentes.
- **Regras invariantes:** busca não prova vigência; recência não revoga decisão; exceção local não altera regra geral; hipótese não vira requisito.
