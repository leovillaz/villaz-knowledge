# Changelog

## v0.4.5 — Notebook Edition

Candidata com homologação manual aprovada em 09/12/2026 no commit `962de0361c0737649a3b8c42c3fb2bd497fe96b2`. A publicação aguarda o CP06.

- Design System VillaZ Notebook com Notebook Light, Notebook Dark e VillaZ Cyber, preferência local, fontes locais e biblioteca PixelIcon.
- Interfaces de acesso, workspace, documentos, projetos, conversas, conta e administração revisadas. Editor Markdown e painel de propriedades preservam os fluxos existentes.
- Sidebar compartilhada entre Conhecimento, Minha conta, Compartilhamento e Administração, com seleção de workspace e continuidade do rascunho ao alternar áreas.
- Lixeira de páginas e Workspaces excluídos como páginas do shell, com ações, confirmações e escopos preservados. Auditoria do workspace acessível pelo menu do proprietário.
- Compatível com o SQLite v6 da Web v0.4.0. A atualização troca a release e mantém o banco, condicionada à confirmação do schema, application ID, integridade e projeções FTS no preflight autorizado.

O Vite mantém o aviso de tamanho do bundle. As tabelas largas usam rolagem local. A avaliação de acessibilidade cobre os fluxos verificados no Chromium. As propostas posteriores estão no [roadmap](docs/ROADMAP.md).

## v0.4.0

Release Web da Fase 4 com API v2, SQLite v6, identidade e permissões por workspace. [Procedimento histórico](docs/RELEASE_WEB_V6.md)
