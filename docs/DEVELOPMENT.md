# Desenvolvimento

Use o ambiente descrito em [Instalação](INSTALLATION.md). Na raiz do projeto, valide Python e o frontend com os extras `api,web,test` e o lock npm instalados.

```bash
.venv/bin/python -m unittest discover -s tests
.venv/bin/python -m pip check
(cd frontend && npm test && npm run build)
git diff --check
```

O ambiente de desenvolvimento usa apenas bancos sintéticos e descartáveis. Bancos novos são v4; os testes usam fixtures sintéticas e exercitam explicitamente as migrações. A associação conversa-projeto é manual, muitos-para-muitos e não altera o JSON ou as mensagens importadas.

O fluxo recomendado é branch de funcionalidade → pull request → revisão → `main`. Consulte [Processo de release](RELEASE_PROCESS.md) e [Migrações](MIGRATIONS.md) antes de preparar uma atualização futura.

Os testes usam dados sintéticos e diretórios temporários; testes de backup requerem GnuPG. Execute-os com ambiente que permita subprocessos locais. A interface requer o extra `web`. Não use exportações, banco de produção nem credenciais reais em testes ou capturas de tela.

O workflow [Testes](../.github/workflows/tests.yml) instala os três locks Python e executa a suíte completa, inclusive Streamlit e REST. O job frontend lê `frontend/.nvmrc` e executa `npm ci`, Vitest e o build TypeScript/Vite. Os testes usam fixtures sintéticas. A validação local replica os comandos da CI, cuja execução remota depende de publicação. Para rodar apenas REST, use `.venv/bin/python -m unittest discover -s tests -p test_api_rest.py`.

As dependências de teste e as ferramentas de build são fixadas nos locks. Verifique `npm audit` durante a validação. Os locks Python fixam versões e usam wheels disponíveis para a plataforma, com verificação de compatibilidade via `pip check`.

Defina `VILLAZ_ENV=dev` na execução local e `VILLAZ_ENV=stg` na homologação sob demanda. Nunca acesse o banco PRD no desenvolvimento ou nos testes.
