# Arquitetura

O Streamlit apresenta pesquisa e gestão de conhecimento. A camada de consultas lê histórico SQLite; os serviços de domínio gerenciam projetos, documentos e associações em transações. A importação valida dados e persiste conversas por transação. SQLite v4 é a fonte de verdade; FTS5 é uma projeção de pesquisa atualizada por triggers.

As conversas guardam o JSON original e nós consultáveis com relações de pai e ordem de filhos. Documentos guardam Markdown integral, projeto opcional e revisões imutáveis. Restaurações criam novas revisões; conflito de revisão evita sobrescrita silenciosa. Arquivamento de projeto e lixeira são lógicos.

`conversation_projects` implementa o relacionamento muitos-para-muitos entre conversas e projetos, com chave primária composta, FKs e índice por conversa. O esquema usa `PRAGMA user_version`; abertura de versão incompatível é recusada. As migrações v1 → v2 e v2 → v3 são explícitas e transacionais, não executadas pela interface. Preserve e teste cópias consistentes antes de qualquer migração.

Em implantação LAN: cliente → Caddy (TLS e autenticação) → Streamlit em loopback → SQLite. Não há autenticação embutida, isolamento multiusuário nem criptografia do banco em repouso. Veja [Segurança](SECURITY.md).

DEV e STG usam bancos isolados; STG é homologação sob demanda para alterações críticas e migrações. PRD executa uma release independente do checkout e o indicador visual depende de `VILLAZ_ENV`, não da porta.

O Knowledge Core organiza documentos em páginas hierárquicas e workspaces. Tags, referências e vínculos a conversas são relações; o conteúdo e as revisões permanecem em `documents` e `document_revisions`. `pages_search` é uma projeção FTS5 separada do índice de mensagens. A interface Streamlit é provisória; veja [especificação](KNOWLEDGE_CORE.md).
