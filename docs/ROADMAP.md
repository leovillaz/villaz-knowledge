# Roadmap proposto

Já existem importação de conversas, pesquisa textual, projetos e documentos com revisões. Os itens seguintes são propostas sujeitas a especificação, não funcionalidades disponíveis:

1. ✅ Organizar e associar conversas a projetos, preservando o histórico importado.
2. Vincular documentos a mensagens e fontes originais, com proveniência rastreável.
3. Registrar decisões e sua relação com fontes e projetos.
4. Integrar navegação e pesquisa entre conversas, documentos e decisões.
5. Definir exportação e portabilidade dos dados, preservando estrutura e revisões.

Cada etapa precisa de contrato de dados, regras de integridade e testes antes da implementação.

A Fase 1.5 prioriza operação simples e releases isoladas; STG é sob demanda. A próxima fase é Knowledge Core, sujeita à especificação aprovada e às pendências em [estado](PROJECT_STATUS.md).

O Knowledge Core da Fase 2 segue a [especificação](KNOWLEDGE_CORE.md).


## Fase 3 — Interface web

FastAPI e React com identidade VillaZ Cyber HUD, schema v4 e autenticação local de administrador. A integração funcional está pronta para revisão de PR e homologação consolidada.

## Fase 3.5 — User Administration & Access Control

Evoluir para uma aplicação local multiusuário com administração centralizada, propriedade de dados e compartilhamento controlado. Perfis iniciais previstos: administrador local, conta pessoal do proprietário e conta pessoal da esposa do proprietário. O provisionamento usará identidades definidas na instalação, sem nomes ou credenciais pessoais em fixtures e sem contas pessoais pré-criadas.

- Painel administrativo no Cyber HUD com criação, edição, ativação e desativação de contas, redefinição segura de senhas, alteração de senha própria, gestão e revogação de sessões.
- Papéis administrativos e comuns, workspaces privados e compartilhados, permissões de leitura e edição.
- Propriedade e autorização de páginas, projetos e conversas. Isolamento de pesquisas e controle de acesso a referências, backlinks, tags, revisões e lixeira.
- Auditoria administrativa, migração controlada de dados existentes e testes automatizados de isolamento.
- Arquivamento de workspaces com estado próprio, recuperação e regras para o conteúdo arquivado. Definir a migração e a interação com autorização, filtros e pesquisa.
- Ampliação da transferência entre workspaces para subárvores com tags locais ou referências que cruzem a fronteira da transferência. Definir o mapeamento de tags, o tratamento explícito de vínculos e as permissões de origem e destino.
- Separar a revisão ativa, o contador monotônico de novas versões e o controle de concorrência. Ativar versões históricas sem duplicar snapshots e garantir histórico imutável, auditoria de cada mudança de versão ativa e migração compatível com os documentos existentes. Ativar versões 3 e 4 de um documento com histórico até a 4 deve deixar a próxima edição numerada como 5.

A autorização será validada no backend, com menor privilégio e negação por padrão. A fase preservará o conhecimento existente e protegerá o conteúdo privado contra acesso cruzado, usando identidades locais sem provedor externo. O trabalho poderá exigir evolução do esquema e revisão transversal das regras de autorização.

A Fase 3.5 precede o editor visual, os bancos dinâmicos, MCP e RAG. As integrações posteriores deverão respeitar propriedade e permissões desde a concepção.

## Fase 4 — Editor visual de blocos

Planejar o editor visual após administração de usuários e controle de acesso.
