# Arquitetura

O Streamlit apresenta pesquisa e gestão de conhecimento. A camada de consultas lê histórico SQLite; os serviços de domínio gerenciam projetos e documentos em transações. A importação valida dados e persiste conversas por transação. SQLite v2 é a fonte de verdade; FTS5 é uma projeção de pesquisa atualizada por triggers.

As conversas guardam o JSON original e nós consultáveis com relações de pai e ordem de filhos. Documentos guardam Markdown integral, projeto opcional e revisões imutáveis. Restaurações criam novas revisões; conflito de revisão evita sobrescrita silenciosa. Arquivamento de projeto e lixeira são lógicos.

O esquema usa `PRAGMA user_version`; abertura de versão incompatível é recusada. A migração v1 → v2 é uma operação explícita e transacional, não executada pela interface. Preserve e teste cópias consistentes antes de qualquer migração.

Em implantação LAN: cliente → Caddy (TLS e autenticação) → Streamlit em loopback → SQLite. Não há autenticação embutida, isolamento multiusuário nem criptografia do banco em repouso. Veja [Segurança](SECURITY.md).
