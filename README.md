# VillaZ Knowledge

Aplicação pessoal de gerenciamento de conhecimento: importa conversas ChatGPT, permite pesquisar mensagens e organizar documentos Markdown. Os dados permanecem em SQLite sob controle do operador. O projeto está em estágio inicial; não há garantia de compatibilidade de formatos de exportação futuros.

## Recursos implementados

- Importação e pré-validação de arquivos JSON de conversas, com preservação do registro original, ramificações e detecção de conflitos de reimportação.
- Pesquisa textual de mensagens com SQLite FTS5 e visualização de conversas no Streamlit.
- Projetos e documentos Markdown, com revisões, restauração e lixeira.
- Backup consistente SQLite com criptografia GPG e ferramentas operacionais para Linux e Windows.

A pesquisa de conversas, os projetos e os documentos têm interfaces próprias; associações entre conversas e projetos, proveniência de documentos e decisões são propostas, não recursos implementados. Não há API pública, MCP nem autenticação na aplicação.

## Começar

O ambiente validado é Linux com Python 3.12, SQLite com FTS5 e Streamlit. Para criar um ambiente isolado e um banco vazio, consulte [Instalação](docs/INSTALLATION.md). Para execução local, a interface usa `127.0.0.1`; exposição em rede requer proteção externa adequada.

## Documentação

- [Instalação](docs/INSTALLATION.md) e [configuração](docs/CONFIGURATION.md)
- [Arquitetura](docs/ARCHITECTURE.md) e [desenvolvimento](docs/DEVELOPMENT.md)
- [Operação](docs/OPERATION.md), [backups](docs/BACKUP.md) e [segurança](docs/SECURITY.md)
- [Estado do projeto](docs/PROJECT_STATUS.md) e [roadmap](docs/ROADMAP.md)
- [Contribuição](CONTRIBUTING.md)

Não há capturas de tela distribuídas: imagens de uso real poderiam expor dados pessoais. O proprietário ainda não selecionou uma licença; consulte-o antes de reutilizar ou redistribuir o código.

Uma [proposta de licença](docs/LICENSE_PROPOSAL.md) está disponível para decisão do proprietário; ela não concede licença de uso.
