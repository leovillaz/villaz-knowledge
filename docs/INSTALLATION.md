# Instalação

Ambiente verificado: Linux, Python 3.12 e SQLite com FTS5. O pacote declara Python >= 3.12 e Streamlit >= 1.44, < 2; isso não certifica todas as versões ou outros sistemas. O extra `web` instala a interface Streamlit. O backup automatizado requer Linux, GnuPG e uma montagem adequada; consulte [Backup](BACKUP.md).

## Instalação local

Clone o repositório de uma URL autorizada quando ele estiver disponível e entre no diretório:

```bash
git clone https://github.com/leovillaz/villaz-knowledge.git
cd villaz-knowledge
python3.12 -m venv .venv
.venv/bin/python -m pip install -e '.[web]'
```

Verifique o suporte a FTS5 sem abrir dados existentes:

```bash
.venv/bin/python -c 'import sqlite3; c=sqlite3.connect(":memory:"); c.execute("create virtual table probe using fts5(text)"); print(sqlite3.sqlite_version)'
```

Crie um diretório privado e um **novo** banco vazio. O comando abaixo recusa banco ou auxiliares já existentes; escolha outro caminho se algum existir. Não aponte para uma instalação existente. A inicialização usa WAL e cria o esquema v4; ela não migra bancos antigos.

```bash
umask 077
mkdir -p "$HOME/.local/share/villaz-knowledge"
chmod 700 "$HOME/.local/share/villaz-knowledge"
export VILLAZ_DATABASE="$HOME/.local/share/villaz-knowledge/villaz.sqlite3"
.venv/bin/python - <<'PY'
import os
from contextlib import closing
from pathlib import Path
from villaz_knowledge.storage import open_database
p = Path(os.environ['VILLAZ_DATABASE'])
for suffix in ('', '-wal', '-shm', '-journal'):
    if os.path.lexists(str(p) + suffix):
        raise SystemExit('Destino ou arquivo auxiliar já existe; escolha outro caminho.')
fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
os.close(fd)
with closing(open_database(p)) as db:
    print('Versão do esquema:', db.execute('PRAGMA user_version').fetchone()[0])
PY
```

Inicie a aplicação na raiz do projeto:

```bash
.venv/bin/streamlit run app.py --server.address=127.0.0.1 --server.port=8503 --server.headless=true --browser.gatherUsageStats=false
```

Acesse `http://127.0.0.1:8503` no próprio computador, crie um projeto e um documento de teste e confira sua persistência após reiniciar. A interface não cria nem migra o banco automaticamente. Use `Ctrl+C` para encerrar. Consulte [Configuração](CONFIGURATION.md) se a porta estiver ocupada.

## Importação opcional

Pré-valide arquivos fornecidos por você; os relatórios são agregados:

```bash
.venv/bin/python -m villaz_knowledge.validate_chatgpt /caminho/conversations-000.json
```

O importador cria um banco novo; para importar no banco vazio criado acima, a opção `--reimport` autoriza explicitamente o uso de destino existente:

```bash
.venv/bin/python -m villaz_knowledge.import_chatgpt_cli --database "$VILLAZ_DATABASE" --reimport /caminho/conversations-000.json
```

Execute primeiro com dados sintéticos. A importação é transacional por conversa, não por arquivo inteiro: verifique os contadores, conflitos e erros. Cada arquivo JSON é carregado em memória; arquivos grandes exigem RAM proporcional. Nunca compartilhe exportações reais no repositório.

## Serviço, atualização e diagnóstico

Para execução contínua, revise o [modelo systemd](../deploy/villaz-knowledge.service.example) e o procedimento de [operação](OPERATION.md). Para acesso HTTPS, configure Caddy e autenticação antes de liberar acesso à rede; veja [Configuração](CONFIGURATION.md). Backup e restauração são opcionais, mas indispensáveis para dados que não possam ser perdidos: veja [Backup](BACKUP.md).

Antes de atualizar, faça backup recuperável, leia as alterações e teste a nova versão em uma cópia isolada. Atualize o ambiente virtual e reinicie o serviço somente após revisão. A versão do banco é verificada e versões incompatíveis são recusadas; migrações são explícitas. Se FTS5 falhar, instale uma distribuição Python/SQLite que o inclua. Em erro de banco, verifique caminho, permissões do diretório e versão; não apague WAL/SHM. Para erro de porta, escolha outra porta livre e ajuste o proxy correspondente.

## API autenticada e frontend React

Para reproduzir a instalação da CI, use Python 3.12 e a versão de Node indicada em `frontend/.nvmrc`. Em um checkout limpo, prepare o ambiente:

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install --only-binary=:all: --no-deps \
  -r deploy/requirements-lock.txt -r deploy/requirements-api-lock.txt \
  -r deploy/requirements-test-lock.txt
.venv/bin/python -m pip install --no-index --no-build-isolation -e '.[web,api,test]'
.venv/bin/python -m pip check
(cd frontend && nvm use && npm ci && npm test && npm run build)
```

Se o Node já estiver no PATH, confira a versão com `node --version`. Para API sem Streamlit, em outro ambiente use apenas `requirements-api-lock.txt` e o extra `api`. Para rodar REST nesse ambiente, acrescente `requirements-test-lock.txt` e o extra `test`. O lock `requirements-lock.txt` atende à release Streamlit.

Para DEV, aponte `VILLAZ_DATABASE` para um SQLite v4 **sintético** já inicializado sob `/mnt/DADOS/villaz-knowledge-environments/dev`. Use o caminho real resolvido para o banco e um caminho novo para as credenciais.

```bash
export VILLAZ_ENV=dev
export VILLAZ_DATABASE=/mnt/DADOS/villaz-knowledge-environments/dev/knowledge.sqlite3
export VILLAZ_AUTH_DATABASE=/mnt/DADOS/villaz-knowledge-environments/dev/auth.sqlite3
export VILLAZ_AUTH_ORIGIN=http://127.0.0.1:5173
export VILLAZ_AUTH_ALLOW_HTTP=1
.venv/bin/python -m villaz_knowledge.auth provision
```

O provisionamento pede e confirma uma senha de 12 a 1024 caracteres em um terminal interativo. Ele cria um SQLite separado com permissão `0600` e recusa sobrescrever credenciais existentes. Execute o comando como o usuário que rodará a API.

Em terminais com o ambiente DEV configurado, inicie a API e o frontend:

```bash
.venv/bin/python -m uvicorn villaz_knowledge.api.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers --no-access-log
(cd frontend && npm run dev)
```

Abra `http://127.0.0.1:5173`. Para desenvolvimento a partir de outra máquina, mantenha API e Vite em loopback na máquina DEV e encaminhe apenas o Vite:

```bash
ssh -N -L 127.0.0.1:5173:127.0.0.1:5173 usuario@host-dev
```

Use a mesma URL local no navegador. Se a porta local precisar mudar, ajuste também `VILLAZ_AUTH_ORIGIN` para a origem efetivamente exibida no navegador. O host no comando SSH identifica a máquina DEV, enquanto o host HTTP permanece `127.0.0.1`.

O proxy Vite mantém o cabeçalho `Host` da origem e encaminha `/api` à porta 8000. O endpoint público de liveness é `GET /api/v1/health` na mesma origem e retorna apenas `{"status":"ok"}`. Consulte [Configuração](CONFIGURATION.md) para HTTPS.
