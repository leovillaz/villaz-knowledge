# Processo de release

## Fluxo

- `main` permanece estável e recebe mudanças por pull request.
- Cada funcionalidade usa uma branch curta, com testes e documentação no mesmo pull request.
- A revisão verifica escopo, segurança, migrações, dados sintéticos e `git diff --check`.
- A versão publicada deve ser identificável por commit e, quando aplicável, por tag semântica.

Desenvolvimento e produção atualmente possuem históricos Git diferentes. Não se deve mesclar ou substituir automaticamente a instalação do Mac Mini. A reconciliação futura deve partir de uma versão publicada identificável, banco de cópia isolada, backup verificado e ensaio de rollback.

## Antes do merge e release

1. Executar a suíte `python -m unittest discover -s tests` no ambiente virtual.
2. Executar `git diff --check` e revisar arquivos versionados, dependências e workflow do GitHub Actions.
3. Testar abertura, `integrity_check`, `foreign_key_check` e migrações em bancos sintéticos.
4. Confirmar que nenhum banco real, exportação, WAL/SHM, credencial ou dado pessoal entrou no commit.
5. Registrar notas de release com mudanças, limitações e versão do esquema.

Atualizações de dependências devem ser pequenas, justificadas e acompanhadas de testes. Produção não recebe implantação automática nesta etapa.

## Atualização futura da produção

Antes de atualizar o Mac Mini, fazer backup criptografado e verificá-lo, parar a janela controlada de manutenção, trabalhar em uma cópia do banco e executar a migração explicitamente. Validar integridade, abrir a aplicação em ambiente isolado e só então substituir a instalação conforme o procedimento operacional. Em caso de falha, restaurar a cópia anterior do código e do banco; não tentar corrigir uma migração incompleta no arquivo original.

O pull request deve ser revisado e mesclado manualmente. Não criar release ou tag definitiva antes dessa validação.
