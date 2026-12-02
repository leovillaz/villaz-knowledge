# Estado do projeto

A Fase 1.5 inclui SQLite v3, associação de conversas a projetos e releases isoladas; a automação simplificada de release foi preparada para uso futuro. A produção informada opera em release independente; DEV e STG são ambientes separados e sob demanda. STG é reservado para mudanças críticas e migrações. A Fase 2 — Knowledge Core possui especificação e implementação inicial em revisão.

Pendências operacionais sem evidência de conclusão:

- Recuperar e validar o primeiro backup específico da produção v3.
- Revisar a rotina Windows de cópia externa para incluir backups v3.
- Proteger criptograficamente snapshots locais e a unidade de recuperação.
- Investigar o erro conhecido de GPG/keyboxd no Windows.
- Comprovar a validação funcional cruzada dos registros sintéticos DEV e STG.

O workflow GitHub e o script Windows ainda requerem validação nos respectivos ambientes. A aplicação não implementa API/MCP nem módulo de decisões. Veja [roadmap](ROADMAP.md).

A base inclui importação ChatGPT, pesquisa FTS5, projetos e documentos Markdown com revisões, lixeira e recuperação, interface Streamlit e associação manual muitos-para-muitos de conversas a projetos. O projeto é distribuído sob a [licença MIT](../LICENSE).

Na branch de implementação, o Knowledge Core usa schema v4 e interface Streamlit provisória. Isso não comprova implantação ou migração em produção: as pendências v3 acima continuam abertas.
