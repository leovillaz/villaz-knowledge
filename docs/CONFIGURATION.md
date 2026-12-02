# Configuração

`VILLAZ_DATABASE` aponta para um banco SQLite v3 existente; a aplicação não cria nem migra o banco. O processo precisa ler e gravar no diretório para projetos, documentos, associações e arquivos auxiliares SQLite. Proteja o banco, seus WAL/SHM e o diretório com permissões restritas. A pesquisa de conversas usa conexão somente leitura; o módulo de conhecimento realiza escritas previstas.

A configuração Streamlit do projeto limita a escuta a `127.0.0.1`. Escolha a porta com `--server.port` e ajuste serviço e proxy de forma consistente. Para execução contínua, adapte o [modelo systemd](../deploy/villaz-knowledge.service.example) e siga [Operação](OPERATION.md).

Para acesso via HTTPS use proxy reverso local com autenticação, por exemplo [Caddyfile.example](../deploy/Caddyfile.example). Configure `VILLAZ_HOST`, `VILLAZ_AUTH_USER` e `VILLAZ_AUTH_HASH` no ambiente privado do serviço Caddy; gere o hash com o próprio Caddy e nunca versione credenciais ou configuração privada. Configure DNS ou hosts conforme a rede e distribua apenas o certificado público da autoridade local ao usar `tls internal`. Teste TLS, autenticação e isolamento do Streamlit antes de permitir acesso. Basic Auth não substitui controle de acesso do sistema e não transforma esta aplicação em serviço multiusuário.

O backup automatizado tem uma montagem configurável por `--mount`, mas ainda exige origem e destino abaixo do mesmo ponto de montagem real; consulte [Backup](BACKUP.md).

`VILLAZ_ENV` identifica visualmente o ambiente: `prd` (verde), `stg` (laranja) ou `dev` (azul). Ausência ou qualquer outro valor mostra identificação neutra. Configure a variável na unidade correspondente na próxima implantação, por exemplo `Environment=VILLAZ_ENV=prd`; use `stg` e `dev` nas unidades respectivas. Isso não altera os serviços existentes.
