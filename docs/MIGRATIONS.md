# Migrações SQLite

O esquema legado operacional é a versão 5. Bancos novos legados são criados diretamente nessa versão por `initialize_database`. A abertura da aplicação não migra bancos: versões incompatíveis são recusadas.

## v2 → v3

A migração explícita `migrate_v2_to_v3(connection)` cria `conversation_projects` com:

- `project_id` e `conversation_id` como chaves estrangeiras;
- chave primária composta para impedir duplicidade;
- `created_at` para auditoria;
- índice por conversa para consultas nas duas direções.

Ela valida `PRAGMA user_version`, exige as tabelas do v2, rejeita estruturas inesperadas e executa tudo em `BEGIN IMMEDIATE`. Falhas fazem rollback e deixam a versão e os dados anteriores intactos. Conversas, `raw_json`, `message_nodes`, FTS5, projetos, documentos e revisões não são regravados.

## Procedimento seguro futuro

1. Pare a aplicação e faça uma cópia verificável do banco, incluindo o estado WAL/SHM consistente.
2. Nunca use o banco real como ambiente de ensaio; opere em uma cópia isolada.
3. Abra a cópia com `sqlite3`, confirme `user_version=2`, `integrity_check` e `foreign_key_check`.
4. Execute `migrate_v2_to_v3` em um script controlado e confirme `user_version=3`, a integridade e a preservação de contagens, JSON e pesquisa FTS5.
5. Teste a aplicação com a cópia migrada.
6. Só após aprovação, planeje a atualização da instalação de produção e mantenha a cópia anterior para rollback.

Não execute essa rotina na instalação de produção durante este ciclo.

## v3 → v4

A função `migrate_v3_to_v4` é explícita, transacional e exige FKs habilitadas. Ela cria o workspace padrão, metadados de páginas e índice FTS sem alterar o conteúdo dos documentos ou as conversas. Teste apenas com fixtures sintéticas. Bancos v3 são recusados na abertura e não são migrados automaticamente; uma implantação futura exige procedimento específico de recuperação e janela de migração. O rollback automático de releases aceita somente schemas compatíveis.


## v4 para v5

A migração adiciona document_generations e triggers
de restauração linear destrutiva.

Nenhuma revisão existente é excluída durante a migração.

A ferramenta migrate_v5 cria uma cópia consistente,
verifica integridade, chaves estrangeiras, contagens
e hashes lógicos dos dados.

Executar com a release v5 e um diretório privado novo.

    python -m villaz_knowledge.migrate_v5 --help

Parâmetros obrigatórios:

- --source: banco SQLite v4 existente.
- --destination: novo arquivo em diretório privado.

A ferramenta não sobrescreve destinos existentes.

### Procedimento de publicação

1. Preparar uma release independente.
2. Coordenar a parada dos escritores e do backup.
3. Criar e validar a cópia migrada.
4. Preservar o banco de autenticação.
5. Gerar backup criptografado v5.
6. Validar a aplicação antes da publicação.
7. Preservar release, banco e configuração anteriores.

Não realizar downgrade automático do schema.
Se houver gravações em v5, retornar ao v4 exige
avaliar a perda dessas alterações.

O gateway deve ser legível pelo usuário do serviço.
As variáveis GPG precisam ser expandidas pelo systemd.
A ferramenta de migração não modifica serviços ou Caddy.


## v5 + autenticação v1 → v6 (CP05, ensaio isolado)

A migração multiusuário cria um terceiro banco SQLite a partir de duas
**cópias independentes, offline**. Não altera o banco PRD, o DEV em uso,
a configuração, serviços ou a release ativa. A API v1 continua no v5.
O v6 ainda não constitui autorização de cutover.

Prepare um diretório absoluto privado (0700), pertencente ao usuário
que executará a ferramenta, com as duas cópias consistentes em arquivos
0600, sem links físicos adicionais, links simbólicos ou sidecars
`-wal`, `-shm`, `-journal`. Obtenha ambas as cópias na mesma janela
sem escritores; a confirmação da CLI não é um mecanismo de lock
distribuído. Nunca copie um SQLite ativo ignorando seu WAL.

Exemplo exclusivamente para ensaio sintético (substitua o ID pelo
workspace realmente presente na cópia):

```bash
python -m villaz_knowledge.migrate_v6 \
  --directory /caminho/privado/ensaio-v6 \
  --knowledge knowledge-v5.sqlite3 \
  --auth auth-v1.sqlite3 \
  --destination knowledge-v6.sqlite3 \
  --username legacy-admin \
  --display-name "Administrador legado" \
  --fallback-workspace-id ID_DO_WORKSPACE \
  --confirm-isolated-offline
```

Os nomes de arquivo devem ser distintos e não podem conter caminhos.
A CLI recusa os bancos indicados pelas variáveis `VILLAZ_DATABASE`,
`VILLAZ_AUTH_DATABASE` e `VILLAZ_PRD_DATABASE` quando presentes,
mas não consegue descobrir todos os bancos de serviços externos.
O operador deve garantir que as origens não são bancos ativos.

O mecanismo preserva as colunas legadas por inventário lógico de
contagens e hashes, converte a identidade administrativa com hash
compatível, não importa sessões antigas, mapeia projetos e conversas
(inclusive vínculos históricos) aos workspaces e valida integridade,
FKs e os índices FTS5. Recursos sem vínculo recebem o workspace
informado; conflitos de escopo interrompem a migração.
A publicação é atômica e não sobrescreve o destino. Erros da CLI
retornam código diferente de zero e uma categoria, sem conteúdo
privado ou caminhos no relatório. Um erro de persistência após a
publicação pode exigir inspeção do destino isolado antes de nova tentativa.

A migração não substitui as futuras verificações de backup/restore,
homologação real em cópia e cutover.


### CP05-E/F — constraints do v6 final

`page_conversations` e `conversation_projects` agora incluem `workspace_id`
obrigatório e duas FKs compostas por associação. `projects` e `conversations`
possuem chaves únicas `(workspace_id, id)`. A promoção 6005 → v6 conserva
as colunas legadas, índices explícitos e triggers, atribui o escopo das
associações e valida as FKs antes do commit. Documentos e revisões mantêm
as guardas de projeto/escopo existentes. As fixtures v6 preliminares do CP05-A/B/C/D
sem essas constraints devem ser recriadas a partir de uma cópia 6005 ou v5;
não se autoriza atualização in-place desses protótipos. A validação privilegiada
de integridade rejeita estrutura v6 sem as FKs esperadas.

### Importação offline de JSON grande (v6)

A CLI recebe uma cópia v6 e um JSON independente no mesmo diretório privado
(0700, arquivos 0600), e publica um **novo banco**, sem alterar a origem.
O operador deve assegurar que as cópias estão offline. Exemplo:

```bash
python -m villaz_knowledge.import_v6_cli \
  --directory /caminho/privado/ensaio-v6 \
  --source knowledge-v6.sqlite3 \
  --json conversations.json \
  --destination imported-v6.sqlite3 \
  --username legacy-admin \
  --workspace-id ID_DO_WORKSPACE \
  --confirm-isolated-offline
```

A senha é solicitada sem eco; não há senha em argumentos. O leitor incremental
processa um objeto JSON por vez, com limite de 16 Mi caracteres por objeto e
10.000 nós por conversa. Não depende de biblioteca nova. A rotina utiliza
RBAC e a conexão de conteúdo, preserva deduplicação por workspace, recusa
conflitos e conteúdo inválido, valida FTS5 e integridade, revoga todas as sessões
na cópia publicada e não sobrescreve arquivos. Não há importação automática
no serviço ativo. A confirmação de isolamento é declaratória, não é lock externo.
O arquivo pode exigir espaço livre para a cópia, índices e journal; o limite
individual não representa limite total de RAM exato. Use apenas cópias privadas.


### Credencial legada no CP06

O hash Argon2id v19 pode ser importado sem alteração se seus parâmetros
estiverem dentro do orçamento atual de memória, tempo e paralelismo.
Hashes inválidos, outros tipos ou parâmetros acima do limite são recusados.
A autenticação v1 permanece inalterada. No v2, o primeiro login correto
atualiza um hash compatível que precise de rehash; a alteração é transacional,
revalida a versão da credencial, revoga sessões anteriores e emite uma nova.
Não é necessário informar a senha durante a migração.
