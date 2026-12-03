# Migrações SQLite

O esquema atual é a versão 4. Bancos novos são criados diretamente nessa versão por `initialize_database`. A abertura da aplicação não migra bancos: versões incompatíveis são recusadas.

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
