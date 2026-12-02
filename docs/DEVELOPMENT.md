# Desenvolvimento

Use o ambiente descrito em [Instalação](INSTALLATION.md). Na raiz do projeto, execute:

```bash
.venv/bin/python -m unittest discover -s tests
git diff --check
```

O ambiente de desenvolvimento usa apenas bancos sintéticos e descartáveis. Bancos novos são v3; para exercitar a evolução, os testes constroem um v2 sintético e chamam explicitamente `migrate_v2_to_v3`. A associação conversa-projeto é manual, muitos-para-muitos e não altera o JSON ou as mensagens importadas.

O fluxo recomendado é branch de funcionalidade → pull request → revisão → `main`. Consulte [Processo de release](RELEASE_PROCESS.md) e [Migrações](MIGRATIONS.md) antes de preparar uma atualização futura.

Os testes usam dados sintéticos e diretórios temporários; testes de backup requerem GnuPG. Execute-os com ambiente que permita subprocessos locais. A interface requer o extra `web`. Não use exportações, banco de produção nem credenciais reais em testes ou capturas de tela.

O workflow em [.github/workflows/tests.yml](../.github/workflows/tests.yml) prepara Python 3.12 e executa a suíte em Ubuntu; sua execução no GitHub ainda não foi confirmada. Preserve compatibilidade com o esquema e valide migrações apenas em bancos sintéticos. Consulte [Arquitetura](ARCHITECTURE.md) e [Contribuição](../CONTRIBUTING.md).

Defina `VILLAZ_ENV=dev` na execução local e `VILLAZ_ENV=stg` na homologação sob demanda. Nunca acesse o banco PRD no desenvolvimento ou nos testes.
