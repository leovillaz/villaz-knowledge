# Segurança e privacidade

O projeto processa dados potencialmente pessoais. Banco SQLite, WAL/SHM, exportações, backups, chaves, certificados privados e credenciais devem permanecer fora do Git. `.gitignore` não remove conteúdo já rastreado ou histórico; audite os commits e referências antes de publicar.

Por padrão, a aplicação escuta em loopback e não implementa autenticação nem controle multiusuário. Para acesso pela rede, utilize proxy HTTPS autenticado, controle os clientes e mantenha Streamlit inacessível diretamente. A pré-visualização desativa HTML ativo e neutraliza imagens remotas conforme a implementação atual; não trate isso como garantia contra todas as formas de conteúdo malicioso. Proteja o sistema operacional e mantenha dependências atualizadas.

Backups podem conter todo o histórico e documentos. Use criptografia, armazene a chave privada separadamente e teste a recuperação; TLS não cifra o banco em repouso. Evite publicar logs, capturas de tela ou relatórios que exponham conteúdo.

Não existe canal privado de vulnerabilidades confirmado neste projeto. Até o proprietário definir um, não publique detalhes exploráveis em issues públicas; contate o proprietário por um canal privado previamente combinado.

Não acesse o banco PRD em desenvolvimento ou testes. As pendências de proteção criptográfica de snapshots locais e da unidade de recuperação permanecem abertas; consulte [estado](PROJECT_STATUS.md).
