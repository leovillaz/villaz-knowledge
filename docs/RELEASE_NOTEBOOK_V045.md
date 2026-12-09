# v0.4.5 — Notebook Edition

Plano do CP06, sujeito à autorização de publicação. O CP05-C valida a candidata e ensaia o procedimento em recursos descartáveis. A homologação manual de 09/12/2026 aprovou a interface em `962de0361c0737649a3b8c42c3fb2bd497fe96b2`.

## Compatibilidade e pré-condições

A v0.4.0 Web identifica o banco por SQLite `user_version=6` e `application_id=0x565A4B36`. O código do backend, os contratos HTTP, as rotinas de backup e o schema são idênticos entre a tag e a candidata. A v0.4.5 usa o mesmo banco unificado de conhecimento, usuários, credenciais, permissões, sessões e auditoria. A publicação troca o código e o build estático. O preflight precisa confirmar que a release ativa é a Web v0.4.0 com schema v6 e que a cópia preventiva passa nas verificações. Divergências bloqueiam o CP06.

A v0.4.0 continua compatível com as gravações realizadas pela v0.4.5 usando o mesmo backend. O rollback reaponta os caminhos da release e conserva o banco atual, inclusive dados posteriores à troca. O backup preventivo serve para recuperação separada em caso de incidente. Uma recuperação exige análise e autorização próprias.

## Preparar a release independente

No CP06, registre o SHA aprovado da candidata e deixe a release Web v0.4.0 disponível para retorno. Use diretório privado existente de releases e o Node exato de `frontend/.nvmrc`.

```bash
previous_commit=$(git rev-parse 'v0.4.0^{commit}')
candidate_commit=SHA_COMPLETO_APROVADO
git merge-base --is-ancestor "$previous_commit" "$candidate_commit"
git diff --exit-code "$previous_commit" "$candidate_commit" -- src/villaz_knowledge deploy
git show "$candidate_commit:frontend/.nvmrc"
deploy/build-release-v6.sh "$candidate_commit" "$release_root"
candidate_release="$(realpath -e -- "$release_root/$candidate_commit")"
test "$(cat "$candidate_release/.release-commit")" = "$candidate_commit"
test "$(cat "$candidate_release/.release-profile")" = web-v6
```

O [builder Web v6](../deploy/build-release-v6.sh) exporta o commit, confere os blobs, instala os locks Python e npm em ambientes isolados, executa as verificações CP07 e gera `web-dist` com API v2. Registre Python, Node e o manifesto SHA-256 dos ativos gerados. Os locks fixam versões. Um rebuild depende da disponibilidade e confiança dos artefatos de dependências. O [switch legado Streamlit](../deploy/switch-release.sh) fica reservado às releases legadas.

## Preflight somente leitura

1. Confirme a unidade Web v6 efetivamente ativa e os caminhos canônicos de seu executável e do `VILLAZ_WEB_DIST`. Consulte estado e origem da configuração com `systemctl show "$web_unit" -p ActiveState -p MainPID -p FragmentPath -p DropInPaths`. Leia os arquivos localmente e registre no relatório apenas os caminhos e estados necessários. Confirme o marcador da release e o SHA da v0.4.0.
2. Confirme o ponto de montagem, espaço, dono, modo e inode do diretório e do banco configurados. Use `findmnt --mountpoint "$data_mount"` e `stat -c '%A %a %U %h %d:%i %n' "$knowledge_db"`. O banco canônico privado deve ser o mesmo em `VILLAZ_DATABASE` e `VILLAZ_PRD_DATABASE`, com um único link físico. A unidade Web v6 usa o SQLite unificado, sem `VILLAZ_AUTH_DATABASE` legado.
3. Confirme o listener Uvicorn de loopback e o proxy TLS existentes. Registre o host, a CA aprovada e a porta interna da configuração ativa, sem copiar a configuração completa ou seus segredos para logs. Confirme o estado e a agenda do backup existente. Faça os testes HTTPS da seção seguinte na release ativa. Compare os caminhos planejados de ida e retorno antes de agendar a janela.

## Backup preventivo e integridade

No CP06, coordene a janela pelo lock operacional vigente. Aguarde backups em curso e garanta que o destino do backup preventivo seja um diretório `0700` separado da retenção operacional, no ponto de montagem validado. Confirme o fingerprint por canal confiável. Use o Python da release Web ativa e a chave **pública** configurada.

```bash
"$active_release/.venv/bin/python" -I -m villaz_knowledge.backup_v6 \
  --database "$knowledge_db" --directory "$preventive_directory" \
  --mount "$data_mount" --fingerprint "$gpg_fingerprint" --identity "$gpg_identity"
```

Confira a origem do conjunto, tamanho, checksum SHA-256 e fingerprint do manifesto. Valide a recuperação em armazenamento privado isolado conforme [Backup e recuperação v6](BACKUP.md#fase-4--backup-e-restauração-v6-cp05-cd). Use o verificador `deploy/check-search-v6.py CAMINHO_DA_CÓPIA_ISOLADA --confirm-isolated` na cópia recuperada. Verifique SQLite, FKs, versão, application ID e correspondência das projeções FTS. Preserve o backup preventivo e o conjunto anterior de recuperação. Guarde a chave privada no ambiente de recuperação.

## Ativação controlada

1. Preserve a configuração da unidade e os caminhos atuais para retorno. Na janela autorizada, suspenda apenas o componente de backup identificado se ele concorrer com a ativação, e aguarde qualquer execução em curso. Pare apenas a unidade Web v6 validada. Confirme a parada e a ausência de escritores conhecidos. Mantenha Caddy e o banco no lugar.
2. Aplique a mesma configuração Web v6, mudando os caminhos de código para `$candidate_release`. Use os caminhos canônicos de `WorkingDirectory`, `ExecStart` e `VILLAZ_WEB_DIST`. Se o mecanismo vigente usa um drop-in de systemd para esses caminhos, preserve uma cópia privada e use o mesmo drop-in para a troca. Mantenha execução, usuário, limites, flags, origem HTTPS, upstream de loopback e configuração SQLite existentes. O gateway exige que `VILLAZ_WEB_DIST` seja canônico.
3. Faça `systemctl daemon-reload` se a configuração da unidade mudou. Inicie somente `$web_unit`. Confira estado, PID, release configurada e logs redigidos. Valide HTTPS e autenticação antes de concluir a janela. Retome a agenda de backup anterior e confirme o estado.

## Validação HTTPS e decisão

Use o hostname e a CA da instalação, sem desativar a validação TLS. O exemplo usa a forma de `--user` que solicita a senha interativamente. Use uma sessão controlada da aplicação para o login.

```bash
curl --fail --silent --show-error --cacert "$approved_ca" \
  --resolve "$host:443:$lan_ip" --user "$basic_user" "https://$host/api/v1/health"
curl --fail --silent --show-error --cacert "$approved_ca" \
  --resolve "$host:443:$lan_ip" --user "$basic_user" "https://$host/api/v2/runtime"
```

Confirme health `ok`, runtime `prd` com schema `6`, exigência da autenticação do proxy, carregamento de HTML e ativos locais sob CSP e ausência de exposição direta do Uvicorn. No navegador, valide login e logout, cookie de sessão Secure/HttpOnly/SameSite, uma consulta de workspace autorizada, uma negativa esperada e separação de Administração e permissões locais. Evite operações destrutivas na verificação da publicação. Use somente contas e escopos autorizados. Registre resultados sem credenciais ou conteúdo privado.

## Rollback para v0.4.0

Se health, runtime, HTTPS ou autenticação falharem, pare somente a unidade Web candidata. Reponha a configuração preservada da v0.4.0, incluindo os três caminhos de release, e reaplique `daemon-reload` se necessário. Inicie a unidade anterior e repita o roteiro HTTPS. Valide o mesmo caminho e inode do banco e a agenda de backup. Se o próprio SQLite apresentar falha de integridade, interrompa o corte e trate recuperação como incidente separado. Os dois builds e o backup preventivo permanecem disponíveis.

Referências operacionais [Release Web v6 histórica](RELEASE_WEB_V6.md) e [Configuração de segurança](SECURITY.md).
