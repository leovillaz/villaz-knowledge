# Backup e recuperação

SQLite em WAL exige snapshot consistente: copiar somente o arquivo principal enquanto o banco está ativo pode perder transações. Proteja o banco, WAL/SHM, snapshots temporários em texto claro e a chave privada. Prefira disco criptografado e permissões restritas.

## Rotina automatizada Linux

A CLI usa a API de backup SQLite, valida integridade e o esquema suportado pela release, cifra com GPG assimétrico, registra SHA-256 e mantém sete conjuntos válidos. Requer Linux, GnuPG, chave pública validada, espaço e permissões. Origem e destino devem estar sob o mesmo **ponto de montagem real**, informado por `--mount`; a rotina recusa execução se não estiver montado. Usar `/` não verifica a presença de um disco de dados separado.

Prepare a chave pública e a identidade em um `GNUPGHOME` privado e crie o diretório de destino protegido antes de executar. Use dados sintéticos para validar primeiro:

```bash
.venv/bin/python -m villaz_knowledge.backup \
  --database /caminho/montagem/banco.sqlite3 \
  --directory /caminho/montagem/backups \
  --mount /caminho/montagem \
  --fingerprint FINGERPRINT_DA_CHAVE_PUBLICA \
  --identity IDENTIDADE_DA_CHAVE_PUBLICA
```

O procedimento cria snapshot temporário descriptografado no diretório de destino; interrupção abrupta pode deixá-lo em `.backup-tmp-*` e impedir novas execuções. Inspecione e trate temporários de forma segura. Os arquivos gerados são `backup.sqlite3.gpg` e `manifest.json`; checksum não autentica o emissor nem prova recuperabilidade. Guarde a chave privada separadamente e copie conjuntos cifrados para outro local.

O script [Windows](../deploy/windows-backup.ps1) recebe explicitamente usuário/host, diretório remoto, destino e chave SSH; valida idade e checksum e mantém categorias semanal e mensal separadas. Valide o host SSH por canal confiável, teste transferência e recuperação em ambiente isolado antes de agendar. O script adaptado para parâmetros ainda não foi validado no Windows. As unidades de backup da instalação pessoal não são distribuídas: crie e revise unidades próprias para a máquina de destino.

## Teste isolado de recuperação

Confirme o SHA-256 com o manifesto obtido por canal confiável, crie diretório privado novo, use a chave privada em ambiente isolado e descriptografe para um arquivo novo. O exemplo a seguir não deve apontar para produção:

```bash
umask 077
mkdir /caminho/novo-diretorio-privado
chmod 700 /caminho/novo-diretorio-privado
gpg --output /caminho/novo-diretorio-privado/restaurado.sqlite3 --decrypt /caminho/backup.sqlite3.gpg
```

Abra a cópia em modo somente leitura e verifique `PRAGMA user_version`, `PRAGMA integrity_check` e `PRAGMA foreign_key_check`; compare também contagens agregadas com os registros esperados. Teste a interface somente em instância isolada apontada para essa cópia. Uma recuperação de produção requer procedimento específico de parada, preservação do estado e tratamento coordenado de WAL/SHM. Não substitua bancos em uso como teste.

A troca de releases coordena o timer e o arquivo `.backup.lock` deste diretório, conforme [Processo de release](RELEASE_PROCESS.md). Não inicie o serviço de backup manualmente durante a janela de troca. O backup interrompido ou com estado de falha exige revisão operacional; a troca não executa nem verifica uma recuperação.


## Atualização para schema v5

O backup da aplicação v5 deve utilizar o Python da release
correta e execução isolada com -I.

A rotina protege o banco de conhecimento. O banco de
autenticação exige proteção e recuperação próprias.

Preservar os conjuntos v4 durante a transição.
Validar um novo backup criptografado v5 antes do cutover.

## Fase 4 — backup e restauração v6 (CP05-C+D)

O banco multiusuário v6 incorpora identidades, credenciais, permissões, sessões,
conteúdo e histórico. A CLI legada `villaz_knowledge.backup` permanece restrita
à versão v5 e não foi modificada. As novas CLIs são explícitas; não alteram
unidades systemd, Caddy, timers ou configuração PRD. Não executar sobre produção
antes da homologação e do cutover autorizados.

Use diretório privado dedicado ao v6 (0700), banco privado (0600), caminhos
canônicos sem links e ponto de montagem real. O snapshot SQLite inclui
transações já confirmadas em WAL. O pacote valida versão e application ID,
SQLite, FKs, invariantes de escopo e integridade interna FTS5 antes da cifra.
A chave pública deve corresponder ao fingerprint e identidade configurados.

```bash
.venv/bin/python -m villaz_knowledge.backup_v6 \
  --database /montagem/ensaio/knowledge-v6.sqlite3 \
  --directory /montagem/ensaio/backups-v6 \
  --mount /montagem \
  --fingerprint FINGERPRINT_DA_CHAVE_PUBLICA \
  --identity IDENTIDADE_DA_CHAVE_PUBLICA
```

Formato 2: `backup-v6-*` contém apenas `backup.sqlite3.gpg` e `manifest.json`.
O manifesto inclui SHA-256 do cifrado, tamanho, versão, application ID,
fingerprint e UTC. Cada execução cria novo conjunto; a retenção mantém os sete
conjuntos v6 mais recentes com manifesto e checksum válidos, não removendo
conjuntos legados nem conjuntos inválidos. Retenção não comprova recuperação.
Preserve cópias fora da máquina e chaves antigas se houver rotação. Não misture
bancos distintos no mesmo diretório de backup. O script Windows legado não foi
adaptado para o novo formato nesta entrega.

Para restaurar em um diretório privado independente e previamente vazio de
arquivos de destino, configure o GNUPGHOME de recuperação com a chave privada;
utilize o agente GPG (desbloqueie a chave quando necessário). Nunca informe
senha privada na linha de comando. Confirme o fingerprint por canal confiável.

```bash
.venv/bin/python -m villaz_knowledge.restore_v6 \
  --bundle /montagem/ensaio/backups-v6/backup-v6-... \
  --directory /montagem/ensaio/recuperacao \
  --destination restored-v6.sqlite3 \
  --fingerprint FINGERPRINT_DA_CHAVE_PUBLICA \
  --confirm-isolated
```

A rotina valida o manifesto, confere o checksum do cifrado copiado em staging,
exige sucesso e integridade MDC na descriptografia e fingerprint da chave
primária de recuperação, valida o banco e invalida todas as sessões não
revogadas. Preserva o histórico das sessões e os demais registros da cópia.
Publica novo arquivo 0600 sem sobrescrever destino; rejeita sidecars, nomes com
caminho e destinos configurados nas variáveis de ambiente conhecidas.

A cifra assimétrica **não autentica a autoria do backup**: quem possui a chave
pública pode produzir outro cifrado válido. Use conjunto de origem confiável;
checksum e fingerprint não substituem assinatura ou canal autenticado. A
restauração reverte credenciais, ACLs e outros estados ao instante do snapshot,
portanto revise contas, senhas, acessos revogados e auditoria antes de qualquer
uso operacional. Sessões antigas não voltam a funcionar. Dados posteriores ao
snapshot não são recuperados. Não há ativação automática nem troca de banco.

Snapshots e arquivos recuperados contêm dados em claro, inclusive hashes de
credenciais. Utilize armazenamento criptografado; remoção de temporários não
é apagamento seguro. Uma interrupção abrupta pode deixar temporários privados
que exigem revisão. Um erro de I/O na publicação ou retenção exige inspeção do
destino antes de repetir. Valide recuperação, transferência externa, chave
privada e espaço no Mac-mini antes da homologação. Os testes usam apenas dados
sintéticos e chave GPG descartável, com ponto de montagem simulado.
