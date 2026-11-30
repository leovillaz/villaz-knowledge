# Desenvolvimento

Use o ambiente descrito em [Instalação](INSTALLATION.md). Na raiz do projeto, execute:

```bash
.venv/bin/python -m unittest discover -s tests
git diff --check
```

Os testes usam dados sintéticos e diretórios temporários; testes de backup requerem GnuPG. Execute-os com ambiente que permita subprocessos locais. A interface requer o extra `web`. Não use exportações, banco de produção nem credenciais reais em testes ou capturas de tela.

O workflow em [.github/workflows/tests.yml](../.github/workflows/tests.yml) prepara Python 3.12 e executa a suíte em Ubuntu; sua execução no GitHub ainda não foi confirmada. Preserve compatibilidade com o esquema e valide migrações apenas em bancos sintéticos. Consulte [Arquitetura](ARCHITECTURE.md) e [Contribuição](../CONTRIBUTING.md).
