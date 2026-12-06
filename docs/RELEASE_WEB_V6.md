# Release Web v6 — CP07

Estado: candidata em preparação. Nenhuma ativação ou merge na main autorizado.

## CP07-A — Preparação
- `build-release.sh` e `switch-release.sh` são legados Streamlit. O segundo não
  deve ser usado na Web v6. `build-release-v6.sh SHA_COMPLETO DIRETORIO_RELEASES`
  exporta somente o commit informado, confere bytes versionados, instala locks
  Python e npm, executa regressões CP07 e build Vite com API v2 explicitamente
  selecionada. Os marcadores `.release-commit` e `.release-profile` somente são
  gravados após sucesso. CI executa suíte integral e builds v1/v2. Instalação
  requer fonte de pacotes confiável; execução da release não depende de download.
  Locks fixam versões, não necessariamente hashes de todos os pacotes.
- Ponto de entrada: `villaz_knowledge.api.production:create_app --factory`.
  Exige `VILLAZ_API_V2_PRD=1`, `VILLAZ_ENV=prd`, HTTPS, origem externa exata,
  `VILLAZ_DATABASE` absoluto/canônico igual a `VILLAZ_PRD_DATABASE`, diretório
  e arquivo privados, schema v6/application_id definitivos, sem links físicos
  ou simbólicos, fora do DEV root e sem `VILLAZ_AUTH_DATABASE` legado.
  A factory DEV permanece restrita a DEV. Não montar conteúdo v1; manter
  `/api/v1/health` com transporte autorizado e verificação de acesso ao banco.
  A inicialização valida integridade e projeções FTS. O gateway serve apenas
  build compilado em `/`, `/assets/` e `/branding/`, com no-store e CSP restritiva.
- Caddy deve preservar Host e substituir cabeçalhos de encaminhamento, manter
  Basic Auth e TLS; Uvicorn em loopback, confiar só no proxy conhecido e não
  registrar acessos. Não expor API diretamente. O exemplo systemd não é a
  unidade instalada; conferir gateway, unidades e configurações reais em CP07-B.
- `deploy/check-search-v6.py COPIA --confirm-isolated` usa SQLite mode=ro e
  snapshot em memória, recusa caminhos PRD conhecidos/configurados e imprime
  apenas agregados. Índice de páginas: documentos ativos unidos a pages; índice
  de mensagens: user/assistant, text/multimodal_text, não nulo/não vazio após
  trim. Verificar ausências, excedentes e duplicidades por projeção. FTS5 interno
  não prova completude. Divergências bloqueiam publicação da migração e
  inicialização PRD. Não reconstruir automaticamente, nem relaxar inventário
  legado. Se necessário corrigir somente em cópia isolada e repetir validação.
  Backup/restore permanecem recuperáveis mesmo se projeção derivada necessitar
  reparo; verificar projeções na cópia restaurada antes de publicar.

## CP07-B/C — Contrato de publicação e rollback (autorização obrigatória)

1. Conferir Web PRD v5 real, processo, caminhos dos bancos, release, drop-in,
   Caddy e timer. Não iniciar Streamlit legado (FIX01). Preservar arquivos,
   configurações e dados originais. Preparar release, banco e diretório de
   backups v6 separados; verificar montagem, propriedade e permissões. Validar
   sintético em endpoint isolado. Confirmar mapeamento de recursos sem vínculo,
   contas admin/Owner, CA, Basic Auth, janela e autorização.
2. Conferir GPG público e fingerprint, sem importar chave privada no Mac-mini
   (FIX02). Backup cifrado no servidor, recuperação externa; transferir apenas
   cifrado/inventário redigido. Não registrar segredos.
3. Health HTTPS autenticado pela LAN com hostname/CA válidos, --resolve e
   Basic Auth em stdin/memória (FIX03), nunca -k nem senha em argv. Verificar
   rejeição sem autenticação. Manter Caddy ativo e evitar logs de consultas.
4. Em janela autorizada adquirir lock operacional; pausar timer, aguardar
   backup em curso, parar escritores Web conhecidos. Manter Streamlit inativo.
   Testar fuser PATH (sem --): rc=1 e saída vazia indica livre; rc=0 com PID,
   outro código ou erro bloqueia (FIX04). Verificar bancos e sidecars com
   privilégios suficientes. Capturar snapshots frescos de Knowledge v5 e Auth
   v1. Não permitir gravações v5 entre snapshot definitivo e cutover; o ensaio
   CP06 retomava produção antes de migrar, não serve como snapshot definitivo.
5. Migrar cópias, conferir inventário, FKs, FTS, credenciais e zero sessões
   importadas. Gerar backup preventivo cifrado, verificar checksum e
   recuperabilidade externa. Preparar serviço de backup_v6 com mount, diretório
   e recipient explícitos; preservar timer/config legados até autorização.
   Verificar release offline antes de abrir produção aos usuários.
6. Antes de aceitar novas gravações v6: falha permite restaurar serviço Web v5,
   configuração e timer originais e confirmar HTTPS autenticado. Não apagar
   release, bancos ou backups; não fazer downgrade do banco v6. Após qualquer
   gravação v6 (inclusive sessão/auditoria): proibir rollback automático para
   v5 desatualizado. Conter escritas em janela autorizada, preservar v6 e decidir
   correção à frente ou reconciliação/restore explicitamente validados.
7. Go/no-go: CI no commit final, backup recuperável fresco, aceite explícito,
   ausência de drift, TLS/Basic Auth, identidade/schema/FTS, mapeamento e
   estratégia de backup/timer confirmados. Pós-cutover: health, login, RBAC,
   pesquisa, revisões, auditoria, backup/timer. Registrar evidência e tag final
   só após autorização. Nenhum merge, parada ou cutover durante CP07-A.
