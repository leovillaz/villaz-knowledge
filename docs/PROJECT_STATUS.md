# Estado do projeto

A Fase 1.5 inclui SQLite v3, associação de conversas a projetos e releases isoladas; a automação simplificada de release foi preparada para uso futuro. A produção informada opera em release independente; DEV e STG são ambientes separados e sob demanda. STG é reservado para mudanças críticas e migrações. A Fase 2 — Knowledge Core possui especificação e implementação inicial em revisão.

Pendências operacionais sem evidência de conclusão:

- Recuperar e validar o primeiro backup específico da produção v3.
- Revisar a rotina Windows de cópia externa para incluir backups v3.
- Proteger criptograficamente snapshots locais e a unidade de recuperação.
- Investigar o erro conhecido de GPG/keyboxd no Windows.
- Comprovar a validação funcional cruzada dos registros sintéticos DEV e STG.

O workflow GitHub e o script Windows ainda requerem validação nos respectivos ambientes. A implementação web oferece API REST. MCP e o módulo de decisões permanecem planejados. Veja [roadmap](ROADMAP.md).

A base inclui importação ChatGPT, pesquisa FTS5, projetos e documentos Markdown com revisões, lixeira e recuperação, interface Streamlit e associação manual muitos-para-muitos de conversas a projetos. O projeto é distribuído sob a [licença MIT](../LICENSE).

A Fase 3 reúne FastAPI e React com schema v4, autenticação local de administrador, filtros de tags e pesquisa de conversas com navegação para a mensagem. A implementação está pronta para revisão de PR e homologação consolidada.

PRD continua usando Streamlit e schema v3. O banco de produção segue na release instalada, sem migração neste checkpoint. A recuperação comprovada do backup de produção é requisito obrigatório antes de qualquer migração real. A homologação HTTPS real e a definição da política de backup e recuperação do banco de autenticação permanecem pendentes. O acesso por administrador é de usuário único, com isolamento multiusuário previsto na Fase 3.5.
