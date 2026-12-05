# Configuração

`VILLAZ_DATABASE` aponta para um banco SQLite v5 existente; a aplicação não cria nem migra o banco. O processo precisa ler e gravar no diretório para projetos, documentos, associações e arquivos auxiliares SQLite. Proteja o banco, seus WAL/SHM e o diretório com permissões restritas. A pesquisa de conversas usa conexão somente leitura; o módulo de conhecimento realiza escritas previstas.

A configuração Streamlit do projeto limita a escuta a `127.0.0.1`. Escolha a porta com `--server.port` e ajuste serviço e proxy de forma consistente. Para execução contínua, adapte o [modelo systemd](../deploy/villaz-knowledge.service.example) e siga [Operação](OPERATION.md).

Para acesso via HTTPS use proxy reverso local com autenticação, por exemplo [Caddyfile.example](../deploy/Caddyfile.example). Configure `VILLAZ_HOST`, `VILLAZ_AUTH_USER` e `VILLAZ_AUTH_HASH` no ambiente privado do serviço Caddy; gere o hash com o próprio Caddy e nunca versione credenciais ou configuração privada. Configure DNS ou hosts conforme a rede e distribua apenas o certificado público da autoridade local ao usar `tls internal`. Teste TLS, autenticação e isolamento do Streamlit antes de permitir acesso. Basic Auth não substitui controle de acesso do sistema e não transforma esta aplicação em serviço multiusuário.

O backup automatizado tem uma montagem configurável por `--mount`, mas ainda exige origem e destino abaixo do mesmo ponto de montagem real; consulte [Backup](BACKUP.md).

`VILLAZ_ENV` identifica visualmente o ambiente: `prd` (verde), `stg` (laranja) ou `dev` (azul). Ausência ou qualquer outro valor mostra identificação neutra. Configure a variável na unidade correspondente na próxima implantação, por exemplo `Environment=VILLAZ_ENV=prd`; use `stg` e `dev` nas unidades respectivas. Isso não altera os serviços existentes.

## Autenticação da API REST

- `VILLAZ_AUTH_DATABASE` aponta para o SQLite de autenticação provisionado pela CLI. Use um diretório privado e mantenha o arquivo separado do banco de conhecimento, com permissão `0600` e propriedade do usuário da API.
- `VILLAZ_AUTH_ORIGIN` contém a origem externa exata do frontend e da API, com esquema, host e porta quando diferente da porta padrão. Use host em minúsculas e omita barra final, caminho e parâmetros. O proxy deve preservar o `Host` externo.
- `VILLAZ_AUTH_ALLOW_HTTP=1` habilita uma origem HTTP de loopback somente com `VILLAZ_ENV=dev`. Vincule o Uvicorn ao loopback e use `--no-proxy-headers` para esse fluxo. A API em HTTP rejeita cabeçalhos que informam a origem via proxy. Consulte o exemplo em [Instalação](INSTALLATION.md).
- Para HTTPS, defina `VILLAZ_AUTH_ORIGIN=https://SEU-HOST` com o host real em minúsculas e deixe `VILLAZ_AUTH_ALLOW_HTTP` ausente ou em `0`. Quando um proxy termina o TLS, encaminhe o esquema e limite a confiança do Uvicorn ao endereço desse proxy com `--proxy-headers --forwarded-allow-ips ENDEREÇO_DO_PROXY`. O proxy deve substituir os cabeçalhos de encaminhamento enviados pelo cliente. Limite o acesso direto à API e use uma lista explícita de endereços confiáveis. Hospede o frontend e a API na mesma origem.
- `VILLAZ_AUTH_IDLE_SECONDS` aceita um inteiro de `0` a `2592000`, em segundos. O padrão `0` desativa a expiração por inatividade. Use, por exemplo, `1800` para 30 minutos. Novas sessões e seus cookies têm prazo absoluto de 30 dias, contado desde o login. Sessões existentes conservam a expiração absoluta já gravada. Depois de alterar a configuração, faça logout e login para iniciar uma sessão com a nova política.
- Em DEV, as operações de gerenciamento continuam restritas ao diretório DEV. Em PRD, defina `VILLAZ_PRD_DATABASE` como o caminho absoluto do arquivo SQLite v5 autorizado. Ele deve coincidir com o caminho resolvido de `VILLAZ_DATABASE` e ficar fora do diretório DEV. Sem essa configuração, as rotas de gerenciamento e acervo ficam indisponíveis em PRD. Essas rotas continuam restritas em STG. Sessão autenticada, origem HTTPS e proteção CSRF continuam obrigatórias para gravar.

Inicie o Uvicorn com `--no-access-log` para manter termos de busca fora dos logs de acesso. Se houver proxy, use o mesmo cuidado nos logs dele e omita parâmetros de consulta, cookies e cabeçalhos de autenticação.


## CP05 — ambiente DEV e schema v6

`VILLAZ_DEV_ROOT` permite configurar o diretório absoluto existente de DEV
para a API v1. Se omitido, mantém `/mnt/DADOS/villaz-knowledge-environments/dev`.
Não use a raiz do sistema, links simbólicos ou caminhos relativos. Em DEV,
o banco indicado por `VILLAZ_PRD_DATABASE` é recusado mesmo dentro da raiz DEV.
O valor é configuração de confiança do serviço, não parâmetro de usuário.
As factories de homologação da API v2 permanecem exclusivas de DEV e
aceitam 6004/6005 e v6 conforme as capacidades. A factory específica Web v6
exige opt-in `VILLAZ_API_V2_PRD=1`, `VILLAZ_ENV=prd`, HTTPS, caminho canônico
privado autorizado e identidade definitiva v6. Não monta conteúdo v1.
Consulte [Release Web v6](RELEASE_WEB_V6.md). Configuração legada acima
permanece vigente até cutover autorizado; não alterar serviços durante CP07-A.
