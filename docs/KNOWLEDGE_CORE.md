# Knowledge Core — especificação funcional e técnica

**Estado:** especificação aprovada para a Fase 2; implementação inicial em revisão. Base analisada: `main` em `26beee53c945b841ae1b66f623f18eae891affdf`, SQLite v3. Esta especificação não autoriza migração ou implantação. O escopo de produto, decisões e portabilidade futuras continua no [roadmap](ROADMAP.md).

## Objetivos e fronteiras

Permitir organizar conhecimento consolidado em páginas Markdown hierárquicas, pesquisáveis e conectadas a fontes existentes. O acervo original compreende conversas importadas, JSON e nós; conhecimento consolidado é produzido e editado pelo usuário em documentos/páginas. Um vínculo fornece contexto, não comprova que o conteúdo foi derivado da fonte. A importação e as fontes não são reescritas para criar páginas.

Inclui espaços de trabalho locais, árvore, edição, movimentação, tags, referências e backlinks, associações a conversas e projetos, pesquisa, revisões e lixeira. Não inclui edição de conversas, colaboração multiusuário, permissões, anexos, blocos tipo Notion, editor rico, sincronização, API/MCP, FastAPI, React, decisões estruturadas ou design system. São possíveis evoluções posteriores, não contratos atuais.

## Base comprovada e reaproveitamento

- `database.py` inicializa v3 e mantém `projects`, `documents`, `document_revisions`, `conversation_projects`, `conversations`, `message_nodes` e `message_search`. A versão é verificada por `PRAGMA user_version`.
- `documents` já é Markdown com ID, título, conteúdo, projeto opcional, estado e contador de revisão. `document_revisions` guarda snapshots imutáveis de título, conteúdo, projeto e estado; triggers impedem UPDATE e DELETE. O domínio em `knowledge.py` usa savepoints, FKs habilitadas, revisão esperada e `RevisionConflict`.
- Projetos são ativos ou arquivados; `conversation_projects` representa muitos-para-muitos e não copia a conversa. Conversas preservam JSON e projeções de nós; o importador valida a estrutura e `save_conversation` usa transação. FKs dos nós usam chave composta `(conversation_id, node_id)`.
- `message_search` é FTS5 independente com `unicode61 remove_diacritics 2`, sincronizado por triggers de `message_nodes`: só indexa texto não vazio de papéis user/assistant e tipos text/multimodal_text. `queries.py` usa MATCH parametrizado, limita resultados e trata expressão inválida. Ainda não existe pesquisa FTS de documentos.
- A interface `web_knowledge.py` abre banco existente em `mode=rw` e usa authorizer com lista explícita de tabelas graváveis; `queries.open_readonly` usa `mode=ro` e `query_only`. A evolução precisará ajustar e testar o authorizer, inclusive operações internas de FTS e triggers, sem liberar alterações do acervo histórico. Os testes de domínio, conflitos, FTS, importação e UI são a base da regressão.

### Decisão sobre páginas e documentos

Uma página **é um documento existente com metadados de organização**. `documents` continua sendo a fonte única de título, Markdown, projeto, estado e revisão; `document_revisions` continua sendo o histórico de conteúdo. A nova tabela `pages` é uma extensão 1:1, não uma segunda cópia de conteúdo ou uma entidade `page_revisions` redundante. Todos os documentos v3 recebem uma página na migração; novos documentos e páginas passam pela mesma operação de domínio. A área atual de documentos deve chamar esse mesmo domínio, para não criar registros sem página nem contornar as regras de árvore e indexação. Identificadores e links para documentos existentes permanecem válidos.

## Requisitos funcionais

1. Criar e listar workspaces locais; selecionar um workspace e navegar por raízes e descendentes. Na migração, criar um workspace padrão e colocar nele todos os documentos existentes como raízes, inclusive os na lixeira. Não criar um workspace por projeto. Não há exclusão ou transferência entre workspaces nesta etapa.
2. Criar página na raiz ou sob página ativa do mesmo workspace; editar título obrigatório e Markdown, visualizar com a proteção de apresentação existente, mover e ordenar entre irmãos. O ID do documento não muda. Proibir autoparentalidade, ciclo e pai inexistente, na lixeira ou de outro workspace.
3. Criar tags por workspace e associá-las ou removê-las de páginas; filtrar por tags. A associação é explícita, sem extrair tags do Markdown. Nomes duplicados após normalização não são permitidos no mesmo workspace.
4. Criar e remover referências explícitas entre páginas do mesmo workspace por seletor. A seção de referências lista destinos e a de backlinks lista origens; ambas são geradas da mesma relação. Não interpretar automaticamente URLs ou sintaxe Markdown como referências nesta etapa. Não copiar o conteúdo do destino.
5. Associar e desassociar conversas existentes a páginas, e navegar até a conversa original. Associar página a **zero ou um** projeto pelo `documents.project_id` existente; preservar `conversation_projects` independente. Um documento existente é referenciado pela sua página correspondente, sem segundo vínculo página-documento. Projetos arquivados não aceitam novas associações; vínculos anteriores continuam visíveis e removíveis. A associação não altera conversas, JSON ou nós.
6. Pesquisar título e Markdown das páginas ativas no workspace selecionado via FTS5. A pesquisa atual de mensagens permanece separada, com acesso pela interface existente. Tratar consulta vazia ou inválida, limitar resultados e não registrar termos nem trechos em logs.
7. Exibir histórico de conteúdo; restaurar uma revisão valida revisão e geração esperadas, exclui as posteriores e não cria outra revisão. Retornar conflito sem descartar texto do editor. Enviar página à lixeira e recuperá-la logicamente; preservar conteúdo, referências, tags e histórico.

## Modelo de dados proposto para v4

Nomes abaixo são propostos. IDs de workspaces e tags seguem UUID textual; os IDs de páginas são os IDs existentes de `documents`. Datas novas usam UTC ISO 8601 como no domínio atual. FKs devem estar habilitadas em **toda** conexão de escrita.

| Entidade | Atributos e integridade | Cardinalidade e índices |
| --- | --- | --- |
| `workspaces` | `id` TEXT PK; `name` TEXT NOT NULL não vazio; `name_key` TEXT NOT NULL UNIQUE; `created_at`, `updated_at` TEXT NOT NULL. | Um workspace contém muitas páginas e tags. Nome de apresentação em NFC e sem espaços externos; chave global normalizada com NFC, remoção de espaços externos e `casefold`. Sem exclusão nesta fase. |
| `pages` | `document_id` TEXT PK e FK para `documents(id)` ON DELETE RESTRICT; `workspace_id` TEXT NOT NULL FK para `workspaces(id)` RESTRICT; `parent_id` TEXT NULL; `position` INTEGER NOT NULL CHECK >= 0; `created_at`, `updated_at` TEXT NOT NULL. FK composta `(workspace_id, parent_id)` para `(workspace_id, document_id)` em `pages`, RESTRICT; UNIQUE `(workspace_id, document_id)` torna essa FK válida. CHECK `parent_id IS NULL OR parent_id <> document_id`. | 1:1 com documento; 0..1 pai e N filhos, no mesmo workspace. Índice `(workspace_id, parent_id, position, document_id)`. Ordenar por `position, document_id`, inclusive em empate; reordenação é transacional. |
| `tags` | `id` TEXT PK; `workspace_id` FK RESTRICT; `name` não vazio; `name_key` normalizado NOT NULL; UNIQUE `(workspace_id, name_key)` e UNIQUE `(workspace_id, id)`. | Muitas tags por workspace. Normalização: Unicode NFC, remoção de espaços externos e `casefold`; preservar `name` para exibição. O serviço calcula e valida `name_key`. |
| `page_tags` | `workspace_id`, `page_id`, `tag_id` NOT NULL; PK `(page_id, tag_id)`; FKs compostas `(workspace_id, page_id)` → `pages(workspace_id, document_id)` e `(workspace_id, tag_id)` → `tags(workspace_id, id)`, RESTRICT. | N:N no mesmo workspace; índice inverso `(tag_id, page_id)` para filtro. |
| `page_references` | `workspace_id`, `source_id`, `target_id` NOT NULL; PK `(source_id, target_id)`; FKs compostas de origem e destino para `pages(workspace_id, document_id)`, RESTRICT; CHECK `source_id <> target_id`. | N:N direcionado; índice `(target_id, source_id)` para backlinks. Ciclos de referências são permitidos; não são ciclos da árvore. |
| `page_conversations` | `page_id`, `conversation_id` NOT NULL; PK `(page_id, conversation_id)`; FKs para `pages(document_id)` e `conversations(id)`, RESTRICT; `created_at` TEXT NOT NULL. | N:N; índice `(conversation_id, page_id)` para navegação inversa. A conversa pertence ao acervo global, sem FK de workspace. |
| `pages_search` | FTS5 regular com `document_id` e `workspace_id` UNINDEXED, `title`, `content`, tokenizer `unicode61 remove_diacritics 2`. Projeção reconstruível, não fonte de verdade. | Uma entrada por página ativa; consulta também confirma estado/workspace por JOIN. Não indexar histórico nem lixeira. |

`documents.project_id` permanece FK opcional para `projects`, sem duplicá-la em `pages`. O banco existente de documentos e projetos é global; a página pertence a um workspace, mas projetos e conversas podem ser referenciados de mais de um workspace. Não criar entidade para vínculo a documento, pois cada documento já possui uma página. Também não criar `page_revisions`: preserva-se o contrato de `document_revisions`.

### Hierarquia, lixeira e restauração

- As regras de pai, workspace e ciclo são verificadas no serviço dentro da mesma transação de escrita da alteração. Uma consulta recursiva percorre ancestrais a partir do novo pai e rejeita se alcançar a própria página; também rejeita árvore já inválida. Escritores concorrentes devem ser serializados antes da leitura de validação, por exemplo `BEGIN IMMEDIATE` na transação externa; savepoints isolados não substituem essa garantia. Revalidar após conflito, sem gravar parcialmente.
- Raízes têm `parent_id=NULL`. Ao criar ou mover, atualizar a posição dos irmãos na mesma transação. Empates existentes são resolvidos por ID, sem depender de UNIQUE com `NULL` no SQLite. Testar reordenação, inclusive raízes e posições iguais.
- Para evitar restaurações implícitas de subárvores, só é permitido enviar à lixeira uma página sem filhos **ativos**; filhos já na lixeira permanecem vinculados. A página na lixeira não aparece na árvore nem nos resultados normais, mas fica visível na lixeira. Para recuperar, o pai deve estar ativo; caso contrário, escolher explicitamente a raiz ou outro pai ativo do mesmo workspace na mesma transação, com validação de ciclo. Excluir permanentemente está fora do escopo.
- Uma revisão captura os campos já existentes em `document_revisions`: título, conteúdo, projeto e estado. Mudanças de hierarquia, ordem, tags, referências e vínculos são metadados atuais, não snapshots versionados nesta fase. Restaurar uma revisão de conteúdo aplica título, conteúdo e projeto histórico, preservando o estado atual e os metadados atuais; rejeitar projeto histórico inexistente e não criar associação nova com projeto arquivado. Uma associação arquivada já existente pode ser preservada. A restauração valida revisão e geração esperadas e exclui as revisões posteriores na mesma transação, mesmo quando o conteúdo é idêntico. Restaurar a revisão atual não grava. Recuperar da lixeira é uma operação explícita de estado e cria revisão quando há alteração.
- Referências e vínculos de páginas na lixeira são preservados. Na navegação normal, ocultar destinos e origens na lixeira e sinalizar vínculos indisponíveis na visualização da lixeira; recuperar faz backlinks reaparecerem. Remoção de tag ou vínculo não apaga páginas ou fontes. Nomes e conteúdo de itens ocultos não devem aparecer indevidamente em resultados normais.

## Pesquisa e consistência

Criar `pages_search` em v4 e popular a partir de `pages JOIN documents` ativos. Triggers sobre as alterações necessárias de `documents` e `pages` mantêm a projeção na mesma transação: inserção, edição, lixeira, recuperação e exclusão física eventualmente autorizada no futuro. Não usar triggers de `message_search` para páginas nem indexar JSON original. Backfill e reconstrução devem produzir exatamente uma linha por página ativa; definir rotina explícita de reconstrução transacional e verificações de duplicatas/órfãos em testes. Consultas usam MATCH parametrizado, filtro de workspace e estado via JOIN, limite e ordenação determinística por relevância e ID; não concatenar SQL com entrada do usuário. A projeção de FTS é descartável e pode ser reconstruída dos dados persistentes.

## Interface Streamlit temporária

Acrescentar navegação por workspace e árvore, lista de lixeira e pesquisa de páginas; seleção mostra editor de título/Markdown, prévia segura, projeto, tags, referências, backlinks, conversas e histórico. Formulários explícitos para criar, mover/reordenar, associar e recuperar; exibir erros de validação, projeto arquivado e conflitos sem perder rascunho. Não usar HTML ativo nem carregar imagens remotas sem tratamento: reutilizar `safe_markdown` e os controles existentes, respeitando seus limites. Usar somente dados sintéticos em capturas e testes. A interface é provisória; FastAPI e React são assunto de fase própria, não dependências deste checkpoint.

## Migração e compatibilidade

Proposta v3 → v4 explícita e transacional, nunca executada na abertura da aplicação:

1. Em DEV, construir fixtures v3 sintéticas com documentos ativos e na lixeira, revisões, projetos, associações e conversas ramificadas. Confirmar `user_version=3`, objetos esperados, FKs e ausência das novas tabelas; rejeitar estado inesperado antes de mudar qualquer dado.
2. Com escrita exclusiva, criar novas tabelas, índices e triggers; inserir um workspace padrão e uma linha `pages` raiz por documento, com IDs originais, ordenação estável por `created_at, id` e posições consecutivas. Os registros `documents`, revisões, projetos, conversas, nós e `message_search` permanecem inalterados. Preencher `pages_search` só com páginas ativas. Alterar `user_version` para 4 apenas ao final; qualquer falha faz rollback integral.
3. Atualizar separadamente a inicialização de bancos vazios para criar diretamente v4, mantendo a mesma estrutura final da migração. A abertura e o backup devem verificar v4 e continuar recusando versões incompatíveis; atualizar consultas e authorizer sem ampliar acesso ao acervo. O fluxo atual de backup valida especificamente a versão do schema e precisa de adaptação e testes antes da implantação.
4. Validar `integrity_check`, `foreign_key_check`, preservação de IDs, snapshots, associações, JSON e resultados FTS de mensagens; conferir FTS de páginas e regressão. Exercitar falha em cada etapa e confirmar que o banco permanece v3. Repetir em STG com dados sintéticos se a mudança crítica justificar.
5. Antes de qualquer migração real futura, definir procedimento explícito de backup recuperável, janela, verificação e recuperação, com cópia consistente e teste isolado. Releases v3 não abrem banco v4; o script atual de release só aceita schema compatível e não faz downgrade. Rollback de código após migração exige plano próprio para o banco, nunca restauração automática. Não acessar banco PRD para desenvolvimento ou testes.

## Critérios de aceitação e plano de testes

- Migração e inicialização v4 equivalentes; documentos existentes permanecem acessíveis pelo mesmo ID, conteúdo e histórico, com uma única página por documento e sem cópias de Markdown. Falha injetada em cada etapa preserva v3 integralmente.
- Criar, editar, mover, ordenar e recuperar páginas; testar raízes, filhos, empate de ordem, pai inexistente, outro workspace, autopai, ciclos diretos e indiretos, pai na lixeira, transações concorrentes e rollback sem alterações parciais.
- Testar lixeira de pai com filho ativo, filho já na lixeira, recuperação com pai indisponível e escolha explícita de novo pai; referências e backlinks ficam ocultos/restabelecidos conforme os estados.
- Testar unicidade e normalização de tags, FKs e índices inversos; referências duplicadas, auto-referência, backlinks, desvinculação e isolamento entre workspaces. Testar vínculos válidos/inválidos com conversas e projetos ativos ou arquivados e preservação de `raw_json`, nós e vínculos existentes.
- Testar edição simultânea com conexões distintas, revisão esperada obsoleta, restauração de revisão antiga, ausência de alteração, histórico imutável e preservação do rascunho. Verificar que alterações na interface antiga de documentos passam pelo mesmo domínio.
- Testar FTS de páginas em criação, edição, lixeira, recuperação, reconstrução e rollback; acentos, consultas vazias/inválidas, limite, workspace e ausência de duplicatas/órfãos. Garantir que `message_search` e busca anterior não regridem. Testar explicitamente o authorizer com tabelas internas FTS e triggers, rejeitando escrita em conversas e nós pela interface.
- Testes de interface com bancos e registros sintéticos cobrem navegação, edição Markdown, tags, referências, pesquisa, lixeira e conflito. Executar a suíte completa e `pip check`; nenhum teste acessa dados de produção. Revisar privacidade, documentação e `git diff --check`.

## Limitações e riscos

FTS é uma projeção e falhas de sincronização ou permissões do authorizer podem torná-la incompleta; comparações e reconstrução são obrigatórias. SQLite serializa escritores: validar concorrência e não prometer colaboração multiusuário. A restauração de revisão não restaura árvore, tags ou referências; isso deve estar visível na interface. Ligações a mensagens específicas, proveniência verificável, importação automática de links Markdown e referências entre workspaces ficam para especificação posterior. Snapshot histórico v3 não possui metadados de árvore. A política de projeto opcional único é intencional para reaproveitar o contrato atual.

## Direção artística futura — Fase 3

Referência funcional: Notion. Identidade **VillaZ Cyber HUD**, inspirada em interfaces futuristas e Cyberpunk HUD, com molduras angulares, separadores tecnológicos, indicadores de progresso e visualizações de dados. A direção é referência, não implementação nesta fase. Temas previstos: VillaZ Minimal e VillaZ Cyber. Priorizar legibilidade, acessibilidade, desempenho e consistência; não incorporar gráficos de terceiros sem verificar licenças.

| Papel | Cor |
| --- | --- |
| Background | `#10091C` |
| Surface | `#1C102C` |
| Surface elevated | `#2C1940` |
| Border | `#65358B` |
| Primary | `#A855F7` |
| Highlight | `#D8A4FF` |
| Information | `#22D3D1` |
| Warning | `#FACC15` |
| Error | `#FF405F` |
| Success | `#4ADE80` |
| Text primary | `#F0E6FA` |
| Text secondary | `#B2A0C4` |

Tipografia preliminar: Josefin Sans para títulos; Quicksand para interface e conteúdo; JetBrains Mono para código e informações técnicas. Confirmar licenças, distribuição e contraste antes do uso.

## Plano consolidado para CP-KC-02

1. Implementar e testar juntos o schema v4, migração explícita e inicialização nova, com fixtures sintéticas e preservação dos contratos v3 descritos acima.
2. Evoluir o domínio existente para páginas, workspace, árvore, tags, referências, vínculos e revisões, com invariantes e concorrência transacionais; integrar FTS e authorizer preservando o acervo.
3. Adicionar a interface Streamlit mínima, cobrir fluxos e executar a regressão completa. Documentar apenas contratos efetivamente implementados e resultados.
4. Entregar código e migração para revisão, sem migrar PRD ou implantar automaticamente. A homologação crítica e o procedimento operacional de migração ficam condicionados a plano explícito posterior.


## Operações na interface React

O menu de três pontos de cada workspace permite renomear, criar página, receber uma página de outro workspace, abrir a lixeira e excluir o workspace vazio. A renomeação preserva o identificador e os vínculos. Para excluir, digite o nome atual exatamente como exibido. Páginas ativas, itens na lixeira ou tags cadastradas impedem a exclusão. Ao excluir o último workspace, a interface oferece a criação de um novo.

Em workspaces sem páginas ativas, a interface oferece criação de página, acesso à lixeira e transferência quando há outro workspace. A transferência coloca a página na raiz do destino e leva seus descendentes, inclusive os que estão na lixeira. Ela preserva históricos, referências internas e vínculos com projetos e conversas, atualiza a ordenação e a pesquisa e verifica as chaves estrangeiras no commit. Tags associadas à subárvore e referências ou backlinks para páginas que ficariam na origem impedem a operação. A interface informa o impedimento e conserva todos os vínculos. Mover ou reordenar uma página exige o workspace, o pai e a posição que a interface carregou. Se a localização mudar, a API devolve HTTP 409.

Os menus de página abrem diretamente a operação escolhida. O gerenciamento de tags continua aberto depois de criar, associar ou remover uma associação e atualiza as tags da página e os filtros. Projetos arquivados aparecem em cinza com o ícone e o rótulo **ARQUIVADO**, após os ativos. Continuam disponíveis para consulta e reativação. A edição de projeto verifica o campo `updated_at` carregado na abertura do formulário. Se outra alteração já tiver sido salva, a API devolve HTTP 409 e a interface mantém o texto digitado. Novos vínculos exigem um projeto ativo. Pelo menu de conversa, é possível visualizar a conversa e vinculá-la a projetos ativos ou páginas ativas.

A pesquisa de conversas aceita títulos parciais, ignorando diferenças de maiúsculas e acentos. A pesquisa por conteúdo consulta o FTS5 e conserva o resultado por mensagem na biblioteca. Os seletores mostram conversas únicas e excluem vínculos existentes antes da paginação. Limpar a consulta volta ao catálogo. Sintaxe FTS inválida recebe uma mensagem de erro.

Em **Histórico de revisões**, **Visualizar revisão** abre a prévia histórica. Na barra da prévia, **Cancelar** retorna à página atual sem gravar e **Restaurar revisão** pede confirmação antes de copiar a versão histórica para a página atual. **Restaurar conteúdo**, no histórico, executa a mesma operação. No schema v5, a restauração exclui as revisões posteriores sem criar outra. A geração interna protege contra conflitos de concorrência ABA.


## Fase 3.5 - Versionamento linear destrutivo

Requisito aprovado em 03/12/2026.

- Visualizar ou cancelar não grava dados.
- Restaurar a revisão 3 de um histórico 1-5 exclui 4 e 5.
- A próxima edição com alteração gera a revisão 4.
- Restaurar a revisão atual não grava.
- A restauração exige confirmação na interface.
- A geração interna cresce independentemente da revisão.
- Conflitos retornam HTTP 409 e preservam o rascunho.
- A operação é transacional e atualiza o FTS5.
- Hierarquia, tags, referências e conversas são preservadas.
- A lixeira possui acesso permanente na navegação.
- Backups anteriores seguem a política de retenção.

Homologação DEV: 174 testes Python, 24 testes frontend,
build TypeScript/Vite e aceite Chromium aprovados.
