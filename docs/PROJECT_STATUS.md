# Estado do projeto

## Fase 4.5 — Notebook Edition

A produção informada está na Web v0.4.0 com SQLite v6. A homologação manual da v0.4.5 foi aprovada em 09/12/2026 no commit `962de0361c0737649a3b8c42c3fb2bd497fe96b2`. A candidata reaproveita o banco v6 e a infraestrutura Web existente. A publicação depende da autorização do CP06 e das verificações de [preflight, backup e rollback](RELEASE_NOTEBOOK_V045.md).

## Histórico anterior

A Fase 1.5 inclui SQLite v3, associação de conversas a projetos e releases isoladas; a automação simplificada de release foi preparada para uso futuro. A produção informada opera em release independente; DEV e STG são ambientes separados e sob demanda. STG é reservado para mudanças críticas e migrações. A Fase 2 — Knowledge Core possui especificação e implementação inicial em revisão.

Pendências operacionais sem evidência de conclusão:

- Recuperar e validar o primeiro backup específico da produção v3.
- Revisar a rotina Windows de cópia externa para incluir backups v3.
- Proteger criptograficamente snapshots locais e a unidade de recuperação.
- Investigar o erro conhecido de GPG/keyboxd no Windows.
- Comprovar a validação funcional cruzada dos registros sintéticos DEV e STG.

O workflow GitHub e o script Windows ainda requerem validação nos respectivos ambientes. A implementação web oferece API REST. MCP e o módulo de decisões permanecem planejados. Veja [roadmap](ROADMAP.md).

A base inclui importação ChatGPT, pesquisa FTS5, projetos e documentos Markdown com revisões, lixeira e recuperação, interface Streamlit e associação manual muitos-para-muitos de conversas a projetos. O projeto é distribuído sob a [licença MIT](../LICENSE).

A Fase 3 reúne FastAPI e React com schema v4, autenticação local de administrador, filtros de tags e pesquisa de conversas com navegação para a mensagem. O checkpoint CP-UI-03 acrescenta gerenciamento contextual, operações de workspace e transferência compatível com v4. A pesquisa identifica a incompatibilidade entre o frontend e o contrato REST anterior. A combinação que causava a falha, o aviso de versão incompatível e o fluxo corrigido foram exercitados em Chromium com serviços temporários e dados sintéticos. Consulte [Operação](OPERATION.md) para atualizar os serviços DEV em conjunto.

No fechamento da Fase 3, PRD ainda usava Streamlit e schema v3. O banco de produção permanecia na release então instalada. A recuperação comprovada do backup de produção é requisito obrigatório antes de qualquer migração real. A homologação HTTPS real e a definição da política de backup e recuperação do banco de autenticação permanecem pendentes. O acesso por administrador é de usuário único, com isolamento multiusuário previsto na Fase 3.5.
