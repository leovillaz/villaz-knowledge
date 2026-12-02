# Arquitetura

React apresenta a interface web Cyber HUD e usa FastAPI na mesma origem. Streamlit é a interface independente da release legada. A camada de consultas lê histórico SQLite; os serviços de domínio gerenciam projetos, documentos e associações em transações. A importação valida dados e persiste conversas por transação. SQLite v4 é a fonte de verdade; FTS5 é uma projeção de pesquisa atualizada por triggers.

As conversas guardam o JSON original e nós consultáveis com relações de pai e ordem de filhos. Documentos guardam Markdown integral, projeto opcional e revisões imutáveis. Restaurações criam novas revisões; conflito de revisão evita sobrescrita silenciosa. Arquivamento de projeto e lixeira são lógicos.

`conversation_projects` implementa o relacionamento muitos-para-muitos entre conversas e projetos, com chave primária composta, FKs e índice por conversa. O esquema usa `PRAGMA user_version`; abertura de versão incompatível é recusada. As migrações são explícitas e transacionais. As interfaces recusam esquemas incompatíveis. Preserve e teste cópias consistentes antes de qualquer migração.

Em implantação LAN: cliente → Caddy (TLS e autenticação) → Streamlit em loopback → SQLite. Nesse fluxo, o proxy autentica o acesso ao Streamlit. Veja [Segurança](SECURITY.md).

DEV e STG usam bancos isolados; STG é homologação sob demanda para alterações críticas e migrações. PRD executa uma release independente do checkout e o indicador visual depende de `VILLAZ_ENV`, não da porta.

O Knowledge Core organiza documentos em páginas hierárquicas e workspaces. Tags, referências e vínculos a conversas são relações; o conteúdo e as revisões permanecem em `documents` e `document_revisions`. `pages_search` é uma projeção FTS5 separada do índice de mensagens. Veja a [especificação](KNOWLEDGE_CORE.md).


## Implementação web v4

- `frontend/src/App.tsx` coordena workspaces, árvore de páginas e editor. `Library.tsx` apresenta projetos e conversas. `ConversationSearch.tsx` compartilha pesquisa, paginação e seleção de conversas. `api.ts` centraliza o transporte, o CSRF e a perda de sessão.
- `api/main.py` monta a API e as leituras do Knowledge Core. `api/write.py`, `manage.py` e `library.py` expõem as operações DEV de edição, organização e acervo. `api/auth.py` e `api/http.py` protegem a sessão e o transporte. `villaz_knowledge.auth` provisiona o administrador em SQLite separado.
- `core.py` trata a árvore e seus vínculos. `knowledge.py` mantém revisões e projetos. `queries.py` consulta o catálogo e os índices FTS5. `domain_database.py` limita escritas às tabelas do domínio e protege conversas importadas. A API usa esses módulos diretamente e pode ser instalada sem Streamlit.

### Contratos REST v1

Os caminhos são relativos a `/api/v1`. Health é público na origem autorizada. Login exige a origem configurada, leituras privadas exigem sessão e alterações autenticadas exigem também CSRF. A documentação interativa fica desabilitada.

| Operação | Contrato |
| --- | --- |
| `GET /workspaces/{id}/tags` | Tags do workspace, incluindo tags ainda sem páginas. |
| `GET /workspaces/{id}/pages?tag_id=A&tag_id=B` | Páginas ativas com todas as tags selecionadas, até 50 filtros. A resposta preserva pai e posição. A árvore React usa a listagem completa para mostrar os ancestrais como contexto. |
| `GET /conversations` | `{total, items}` com `offset` e `limit` (1–100). `q` pesquisa parte do `title` sem distinção de maiúsculas ou conteúdo FTS5 com `mode=content`. Cada conversa aparece uma vez. `exclude_page_id` e `exclude_project_id` excluem vínculos antes da contagem e da paginação. |
| `GET /conversations/search` | Busca FTS5 por mensagem com `q`, `limit` e `offset`. Cada acerto contém `id`, `node_id` e trecho. A resposta é uma lista por padrão e passa a `{total, items}` com `paginated=true`. |
| `GET /conversations/{id}` | Mensagens originais agrupadas em caminhos e índice `current_path`. A interface prioriza o caminho atual e, quando necessário, seleciona o primeiro caminho retornado que contém a mensagem visível. |
| `PATCH /pages/{id}` e operações de revisão, lixeira e vínculo ao projeto | `expected_revision` protege contra modificações concorrentes. Movimentações aceitam `expected_parent_id` e `expected_position`. |

A API retorna 404 para recursos ausentes, 409 para conflitos de revisão e duplicidades, 422 para entradas e operações inválidas e 503 para indisponibilidade de SQLite. A paginação por deslocamento usa ordenação estável. Inserções ou exclusões entre requisições podem deslocar itens entre páginas.
