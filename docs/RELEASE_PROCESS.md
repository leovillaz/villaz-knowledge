# Processo de release

`main` permanece estável; mudanças seguem por branch, pull request e revisão manual. Execute a suíte, `pip check`, `git diff --check` e revise dados pessoais, segredos, bancos e backups antes de publicar. Atualize `deploy/requirements-lock.txt` com versões exatas e teste em ambiente isolado quando atualizar dependências. A Fase 1.5 usa releases independentes; STG é homologação sob demanda para alterações críticas e migrações, não etapa obrigatória de toda mudança.

## Construção

No checkout revisado, como usuário que executa a aplicação, com Python 3.12, GnuPG e acesso às dependências, prepare um diretório de releases existente e execute:

```bash
./deploy/build-release.sh COMMIT_SHA_COMPLETO /caminho/para/releases
```

O script exporta os arquivos do commit, ignora alterações locais, cria venv próprio, instala versões fixadas de `deploy/requirements-lock.txt` e o projeto com o extra `web`, verifica dependências e executa `unittest`. A release só é considerada pronta quando contém `.release-commit`. Não substitui diretórios existentes. O lock fixa versões, não hashes: obtenha pacotes de fonte confiável. Arquivos gerados pelo processo de build e pelo venv não fazem parte do commit.

Os testes REST usam a dependência opcional `api`. O build da release Streamlit executa a suíte do extra `web`; para validar a API, instale os dois extras com o lock da API conforme [Instalação](INSTALLATION.md) e execute a suíte completa.

## Ativação e rollback

Somente em janela operacional autorizada, com backup recuperável verificado, inspecione a release, a unidade systemd e os caminhos de banco e backup efetivamente configurados. A raiz deve conter `releases/` e o link `current`; ambos os destinos devem ser releases diretas dessa pasta, preparadas e confiáveis. Uma release histórica sem `.release-commit` pode ser restaurada automaticamente após falha; ela não pode ser selecionada posteriormente como destino de rollback por este script e requer procedimento operacional próprio. O arquivo `.backup.lock` deve existir no diretório efetivamente utilizado pelo serviço de backup, com permissões para o usuário do backup. Execute o comando com permissões de systemd e de escrita na raiz:

```bash
sudo ./deploy/switch-release.sh /caminho/para/aplicacao /caminho/para/aplicacao/releases/COMMIT /caminho/para/banco.sqlite3 /caminho/para/backups
```

O mesmo comando, com o caminho da release anterior, faz rollback de código. Registre previamente o destino de `current`: o script preserva a release anterior, mas não mantém um histórico próprio. A unidade de aplicação deve usar `current` para o diretório de trabalho e executável; a unidade de backup deve usar o mesmo link e o mesmo diretório de lock informado. O comando usa os nomes `villaz-knowledge.service`, `villaz-backup.service` e `villaz-backup.timer`, e health check na porta 8503. O script compara os caminhos informados e a configuração das unidades com o systemd e recusa divergências ou configurações não reconhecidas.

O timer é parado, o backup em execução termina sem o lock estar retido e então o mesmo lock do backup é adquirido. A troca do link é atômica; ambos os códigos devem aceitar a versão do banco. Falha após a troca tenta restaurar a release anterior, desde que continue compatível, e verifica sua saúde; falha nessa verificação exige intervenção. O timer é reativado ao sair; uma falha nessa reativação exige intervenção do operador. Nenhum banco é migrado, substituído ou restaurado. Migrações futuras exigem procedimento próprio conforme [Migrações](MIGRATIONS.md).

A execução em produção não ocorreu neste checkpoint. Pull request, merge e implantação são manuais.
