# Operação

A aplicação executa em loopback e pode ser protegida por Caddy com TLS e autenticação: cliente → Caddy → Streamlit → SQLite. Consulte [Configuração](CONFIGURATION.md) para TLS e [Backup](BACKUP.md) para cópias e recuperação.

## systemd

O [modelo de unidade](../deploy/villaz-knowledge.service.example) usa caminhos ilustrativos em `/opt` e `/var/lib`. Crie um usuário dedicado, instale o projeto e seu ambiente virtual nos caminhos escolhidos, crie o banco e diretório de dados com permissões adequadas e altere a unidade antes de instalá-la. Se usar disco separado, acrescente verificação explícita do ponto de montagem; `RequiresMountsFor` sozinho não verifica que o disco esperado está presente.

Após revisão, numa máquina que use systemd:

```bash
sudo install -m 644 deploy/villaz-knowledge.service.example /etc/systemd/system/villaz-knowledge.service
sudo systemctl daemon-reload
sudo systemctl enable --now villaz-knowledge.service
systemctl status villaz-knowledge.service
journalctl -u villaz-knowledge.service -n 100 --no-pager
```

Atenção: ajuste o arquivo de exemplo **antes** de executar a instalação. Use `sudo systemctl stop`, `start` ou `restart villaz-knowledge.service` conforme necessário. Verifique o acesso HTTPS autorizado e confirme que a porta Streamlit não está exposta na rede. Uma resposta HTTP não comprova integridade dos dados nem recuperação de backup. Logs podem conter dados sensíveis.

Para atualizar, faça backup recuperável, teste em cópia isolada, revise dependências e alterações, e só então atualize e reinicie o serviço. A aplicação não migra esquemas automaticamente; nunca substitua o banco em uso ou remova WAL/SHM manualmente.

## Releases independentes

Construa a partir de um commit e use a troca controlada e o rollback de código descritos em [Processo de release](RELEASE_PROCESS.md). Confirme previamente os caminhos reais das unidades e do lock de backup. O procedimento aceita apenas versões de schema compatíveis e não modifica nem restaura o banco. DEV e STG são serviços sob demanda; STG é usado para mudanças críticas ou migrações que exijam homologação adicional.


## Atualizar o DEV React e FastAPI

O navegador carrega o código React a partir do Vite. O Uvicorn mantém em memória os módulos Python importados na inicialização. O processo observado na homologação havia iniciado antes das mudanças no contrato REST dos commits `06b6a49` e `b8c1eb0`. Em Chromium, a combinação do frontend `b8c1eb0` com a API `12d765f` reproduziu os sintomas com dados sintéticos. O catálogo ignorava `q`, `mode` e as exclusões de vínculo. A rota de conteúdo ignorava `paginated` e devolvia um array, que o frontend interpretava como uma lista vazia.

Com o checkout já atualizado, execute os comandos abaixo a partir da raiz do repositório no DEV. Use a unidade de usuário `villaz-knowledge-api-dev.service`. No terminal que executa o Vite atual, encerre-o com **Ctrl+C** antes de executar as duas últimas linhas.

```bash
.venv/bin/python -m pip check
(cd frontend && npm ci && npm run build)
systemctl --user restart villaz-knowledge-api-dev.service
systemctl --user is-active villaz-knowledge-api-dev.service
cd frontend
npm run dev
```

Em outro terminal, verifique a API pelo proxy do frontend com `curl --fail --silent --show-error http://127.0.0.1:5173/api/v1/health`. Recarregue a página e faça logout e login para usar a nova política de sessão. Em um acervo sintético, pesquise um título parcial e uma palavra acentuada do conteúdo e verifique a exclusão de vínculos já existentes nos seletores. Para HTTPS, siga os requisitos de [Configuração](CONFIGURATION.md).
