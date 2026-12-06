# Segurança e privacidade

O projeto processa dados potencialmente pessoais. Banco SQLite, WAL/SHM, exportações, backups, chaves, certificados privados e credenciais devem permanecer fora do Git. `.gitignore` não remove conteúdo já rastreado ou histórico; audite os commits e referências antes de publicar.

A interface Streamlit escuta em loopback e depende de um proxy HTTPS autenticado para acesso pela rede. Mantenha Streamlit inacessível diretamente. A pré-visualização desativa HTML ativo e neutraliza imagens remotas conforme a implementação atual; não trate isso como garantia contra todas as formas de conteúdo malicioso. Proteja o sistema operacional e mantenha dependências atualizadas.

Backups podem conter todo o histórico e documentos. Use criptografia, armazene a chave privada separadamente e teste a recuperação; TLS não cifra o banco em repouso. Evite publicar logs, capturas de tela ou relatórios que exponham conteúdo.

Não existe canal privado de vulnerabilidades confirmado neste projeto. Até o proprietário definir um, não publique detalhes exploráveis em issues públicas; contate o proprietário por um canal privado previamente combinado.

Não acesse o banco PRD em desenvolvimento ou testes. As pendências de proteção criptográfica de snapshots locais e da unidade de recuperação permanecem abertas; consulte [estado](PROJECT_STATUS.md).

## API v1 legada e administrador único (PRD atual)

A CLI provisiona um único administrador com Argon2id. O SQLite de autenticação guarda o hash da senha, o contador de tentativas e os hashes dos identificadores de sessão. Mantenha esse banco e seus arquivos auxiliares fora do Git.

As novas sessões expiram no máximo 30 dias após o login. O timeout por inatividade vem desativado e pode ser habilitado com `VILLAZ_AUTH_IDLE_SECONDS`. A atividade na API pode renovar apenas o prazo de inatividade, até o limite absoluto. O login gera um novo identificador e revoga a sessão anterior apresentada pelo navegador. O logout revoga a sessão no servidor. Após cinco tentativas de login em uma janela de cinco minutos, novas tentativas recebem HTTP 429 até o fim da janela. Um login bem-sucedido zera o contador.

O navegador recebe a sessão em um cookie persistente por 30 dias, com HttpOnly e SameSite=Strict. Sob HTTPS, o cookie também usa Secure e o prefixo `__Host-`. Operações autenticadas de escrita exigem a origem configurada e o token CSRF da sessão. O login também exige a origem configurada. A API valida o `Host` e, quando enviado, o `Origin` também nas leituras. A documentação HTTP fica desativada. As respostas incluem `Cache-Control: no-store` e cabeçalhos que impedem inclusão em frames e interpretação do corpo como outro tipo de conteúdo.

A API limita o corpo recebido a 16 KiB no login, 256 KiB nas operações comuns e 24.262.144 bytes na criação e edição de páginas para acomodar Markdown escapado em JSON. O limite vale para corpos com ou sem `Content-Length`. Erros de validação e de SQLite retornam mensagens genéricas que omitem valores recebidos e detalhes internos. Na leitura, na prévia e nas conversas, o React suprime HTML e renderiza imagens e links externos como texto.

Se uma operação detectar uma sessão expirada, o frontend pede nova autenticação e preserva os rascunhos na memória da aba. O logout e o fechamento da aba descartam esse estado. Consulte [Configuração](CONFIGURATION.md) para os requisitos de transporte.


O banco de autenticação requer política própria de backup e recuperação, com cópia protegida, teste de restauração isolada e decisão explícita sobre revogação das sessões após recuperar uma cópia. Uma cópia antiga pode conter sessões que já haviam sido revogadas. O administrador local pode acessar o acervo autenticado. A autenticação atual não substitui regras de isolamento multiusuário.


## API v2 multiusuário e schema v6 (CP06, exclusivamente DEV)

A identidade, credenciais, sessões e ACL são incorporadas ao banco v6. A API
v2 continua restrita ao transporte DEV; não monta rotas de conteúdo v1.
Cada workspace possui um Owner ativo. Editor e Viewer têm capacidades
limitadas. Um administrador global não recebe acesso implícito ao conteúdo
privado. O RBAC é revalidado na transação de escrita; versões de ACL,
revisões e gerações rejeitam operações concorrentes obsoletas.

- Sessões v2: limite absoluto de sete dias; inatividade de 30 minutos;
  reautenticação recente de cinco minutos para operações sensíveis.
  `GET /auth/session` (bootstrap/foco) e `GET /me/access-state` são passivos,
  sem renovar a inatividade. Atividade autenticada de conteúdo/conta pode
  renovar até o limite absoluto. Cookie, CSRF e vínculo de leitura previnem
  uso acidental de outra identidade em aba antiga.
- A migração aceita hashes Argon2id v19 com parâmetros dentro do orçamento
  atual. O primeiro login correto reprocessa o hash quando necessário,
  incrementa `credential_version` e invalida sessões antigas antes de
  emitir nova sessão. Não muda a senha do usuário nem relaxa a API v1.
- Conexões de conteúdo, administração e compartilhamento usam capacidades
  SQL separadas. Administração e compartilhamento não leem conteúdo de
  documentos, conversas, nós ou índices FTS, nem hashes de senha/sessão por
  SQL direto. O hash de sessão é acessível somente na resolução temporária
  da identidade. Administração pode alterar credenciais pelas operações
  de conta; compartilhamento pode alterar membros e propriedade. Essas
  capacidades não são um sandbox Python nem substituem filtros de linha e RBAC
  nos serviços, inclusive a separação entre auditoria global e de workspace.
- Cada requisição HTTP v2 recebe um UUID gerado pelo servidor em
  `X-VillaZ-Request-ID`; eventos produzidos durante a requisição compartilham
  o valor. Cabeçalhos enviados pelo cliente não determinam o identificador.
  Negativas autenticadas de conteúdo mantêm ator validado, sem recurso ou
  workspace. Nas demais negativas de rotas reconhecidas (401, 403, 404,
  429), há registro genérico sem identidade atribuída nem dados da requisição,
  quando não há evento de negativa com a mesma correlação. Transporte inválido,
  PRD e rotas inexistentes não disparam acesso adicional ao banco. Esse registro
  de negativa é best-effort, não uma garantia de entrega em falha do processo.
- Retenção: nenhum período padrão ou job automático de exclusão foi ativado.
  `python -m villaz_knowledge.audit_retention --help` simula por data UTC
  explícita. Com destino novo e confirmação de isolamento, publica outra
  cópia v6 com eventos anteriores ao corte removidos, sem alterar a origem.
  A CLI recusa bancos configurados, links, sidecars e sobrescrita.
  Defina a política definitiva e a manutenção segura antes do cutover.
- O CP06 automatizado usa apenas fixtures e clientes HTTP independentes,
  incluindo disputa de gravação simultânea. Aceite Chromium em perfis
  separados, ensaio com cópia controlada do acervo e recuperação com a chave
  operacional continuam separados; não autorizam publicação automática.

### CP06-C — Apresentação da auditoria

As rotas existentes `/api/v2/admin/audit` e `/api/v2/workspaces/{workspace_id}/audit`
continuam sujeitas às mesmas autorizações. A primeira exige administrador e
reautenticação recente; a segunda exige proprietário do workspace. Os filtros
opcionais `q` (nome de usuário, nome de exibição ou código), `action`, `result`,
`since` (Unix inclusivo) e `until` (Unix exclusivo) são parametrizados e aplicados
antes da paginação e da contagem. `counts` contém os totais por resultado dentro
dos filtros aplicados. Nenhum conteúdo de páginas ou conversas é consultado.
Os nomes são os atuais do cadastro, não uma fotografia histórica. Alvos são
resolvidos apenas em eventos de identidade conhecidos e bem-sucedidos; negativas
não resolvem nem retornam o identificador do alvo. Não inferimos papéis anteriores
a partir do estado atual. Identificadores técnicos autorizados ficam em detalhes.

Na interface, operações sensíveis solicitam reautenticação somente quando a API
retorna o desafio HTTP 403 específico. Uma confirmação bem-sucedida permite
repetir uma única vez a mesma requisição com as mesmas precondições. Conflitos,
negativas comuns, troca de identidade e cancelamento não repetem mutações.
A consulta administrativa de auditoria oferece confirmação contextual explícita
quando necessário. Não há alterações nas regras de retenção nem nos registros.
