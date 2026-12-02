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
