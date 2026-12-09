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


## Design System VillaZ Notebook

Consulte a [especificação do Design System](DESIGN_SYSTEM.md) para os temas, tokens, componentes e a validação visual e de acessibilidade da Fase 4.5.


## Validação da interface em Chromium

Com a API e o frontend instalados, execute a validação CP-UI-03 usando Playwright em um ambiente separado.

```bash
python3.12 -m venv /tmp/villaz-browser
/tmp/villaz-browser/bin/python -m pip install playwright==1.65.3
/tmp/villaz-browser/bin/python -m playwright install chromium
/tmp/villaz-browser/bin/python tests/browser_acceptance.py
```

O roteiro inicia Vite e Uvicorn em portas livres de loopback e cria os SQLite de conhecimento e autenticação em diretórios temporários. Os cenários `baseline` e `guard` usam a API do commit `12d765f`; o primeiro usa também o frontend `b8c1eb0`. O cenário `fixed` usa o checkout atual. Passe o nome do cenário para executá-lo isoladamente. O teste verifica o fluxo HTTP de loopback; a homologação HTTPS permanece uma etapa operacional.


## Aceite técnico CP05

Na raiz, com a venv Python 3.12 e as dependências dos locks instaladas, execute as etapas em sequência.

```bash
(cd frontend && npm test -- --maxWorkers=1)
PYTHONPATH=src:tests .venv/bin/python -m unittest discover -s tests
(cd frontend && VITE_VILLAZ_API_VERSION=2 npm run build)
git diff --check
```

Use GnuPG para os testes de backup com chaves descartáveis. O Chromium v1 usa o roteiro acima. Para v2, use o build compilado, o backend real e um SQLite v6 sintético isolado. Exercite login, autorização com perfis independentes, troca dos três temas, preservação de rascunho, busca, revisões e recuperação e exclusão na lixeira. Valide CSP e fontes locais. Use a [preparação da v0.4.5](RELEASE_NOTEBOOK_V045.md) para o ensaio de publicação e rollback.

## Homologação automatizada CP06

```bash
PYTHONPATH=src:tests python -m unittest discover -s tests -p 'test_cp06*.py' -v
```

As suítes CP06 promovem fixtures 6005 ao schema v6 e reaplicam os contratos
HTTP de identidade, administração, compartilhamento, conhecimento, busca,
relacionamentos e segurança. Incluem concorrência com dois clientes e
conexões SQLite independentes, correlação de auditoria, rehash e retenção
em cópia. O roteiro legado de Chromium permanece v1; a homologação real v2
exige perfis independentes e um ambiente descartável, não a instância PRD.

## VillaZ Notebook no frontend

O shell autenticado fica em `frontend/src/design-system/ApplicationShell.tsx` e recebe a navegação, a pesquisa e as ações já coordenadas por `App.tsx`. Os menus de workspace e página aplicam as permissões existentes. A barra inferior usa os metadados de `RuntimeMetadata` na API v2 e os da sessão na API v1.

O seletor nativo aplica Notebook Light, Notebook Dark ou VillaZ Cyber sem remontar a tela e persiste a preferência em `villaz.knowledge.theme`. Os ícones locais de `PixelIcon.tsx` usam uma grade de 16 × 16 e herdam a cor do controle. Os nomes acessíveis pertencem aos controles e rótulos que acompanham os ícones.

Ao validar o shell no navegador, use uma fixture sintética e confira os três temas em desktop e em largura reduzida. Percorra por teclado o seletor de temas, o atalho Ctrl/⌘+K, a abertura e o fechamento da navegação e os menus de página e workspace.

A seção **Conta e Sistema** da sidebar do Notebook concentra Minha conta, Compartilhamento e Administração. A sidebar permanece no mesmo shell em todas essas áreas. Lixeira e Workspaces excluídos são páginas com confirmação das operações em diálogo. A tela mantém as abas administrativas existentes. Os cartões da biblioteca exibem somente projetos retornados pela API do workspace.

### Área de conhecimento

O workspace abre na Home. O índice de páginas serve à Home e à árvore lateral. O frontend só consulta o documento completo após uma seleção. O índice da API v2 traz título, posição e hierarquia, por isso a seção mostra **Páginas do workspace** na ordem retornada e omite datas. Na API v2, a Home consome o catálogo de projetos do workspace. Na API v1, a Home encaminha à biblioteca existente, cujo catálogo de projetos é compartilhado.

Home e biblioteca reutilizam os cartões e as ações de projeto. O visualizador, a prévia do editor e as mensagens importadas usam a mesma renderização segura de Markdown. O campo do cabeçalho pesquisa páginas do workspace ativo. A busca por título ou conteúdo de conversas continua no acervo importado.

### Identidade e administração

Conta, administração e compartilhamento reutilizam o shell do Notebook e o indicador de runtime. A tabela administrativa usa a paginação da API. O catálogo administrativo de usuários aceita apenas `limit` e `offset`, por isso a tela não oferece filtros de usuário, perfil global ou estado. A auditoria administrativa fica na administração. O proprietário abre a auditoria do workspace pelo menu **Ações do workspace → Auditoria do workspace**. As duas telas mantêm seus filtros de servidor.

Os formulários para criar usuário e redefinir a senha temporária usam diálogos nativos estilizados. As confirmações sensíveis do navegador e a sequência de reautenticação contextual continuam nos fluxos existentes. Compartilhamento lista os workspaces em que a conta é proprietária.
