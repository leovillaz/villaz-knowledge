# Instruções para agentes

VillaZ Knowledge é uma base pessoal local-first para pesquisar e organizar conhecimento. Python e Streamlit usam SQLite v3 e FTS5; importação, domínio, consultas e backup ficam em `src/villaz_knowledge/`, a interface em `app.py`, testes em `tests/`, exemplos operacionais em `deploy/` e guias em `docs/`.

Use DEV e STG com bancos sintéticos separados; STG é homologação sob demanda. PRD usa release independente e dados reais. É proibido acessar ou modificar o banco PRD durante desenvolvimento e testes. Não versione informações pessoais, segredos, chaves, bancos reais ou backups.

Instale conforme [instalação](docs/INSTALLATION.md): `python3.12 -m venv .venv` e `.venv/bin/python -m pip install -e '.[web]'`. Execute `.venv/bin/python -m unittest discover -s tests` e `git diff --check`. Preserve o contrato das dependências e use dados sintéticos.

Prefira soluções simples, incrementais e testáveis. Alterações de esquema exigem migração explícita e testes em cópias isoladas; a aplicação não migra automaticamente. Leia [migrações](docs/MIGRATIONS.md), [segurança](docs/SECURITY.md) e [release](docs/RELEASE_PROCESS.md) antes de mudanças correspondentes. Deploy e rollback devem preservar código anterior e dados; nunca substitua ou restaure o banco automaticamente.

Conclua tarefas com testes pertinentes aprovados, documentação atualizada, revisão de privacidade e `git diff --check`; relate limitações e validações não executadas.
