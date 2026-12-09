# Design System VillaZ Notebook

O Mockup 4 aprovado é a referência visual da Fase 4.5. Os quatro quadros orientam a composição do login, do workspace, do documento com propriedades e da administração. A implementação preserva a lista **Páginas do workspace**, os metadados fornecidos pelo serviço, o acesso às áreas pelo contexto correspondente e as ações administrativas existentes.

## Temas e tokens

| Tema | Fundo / superfície / elevada | Texto / ação primária | Seleção e foco |
| --- | --- | --- | --- |
| Notebook Light | `#F3F0E7` / `#FAF8F1` / `#EBE8DF` | Grafite `#202428`, com texto off-white no preenchimento primário | Seleção ciano suave `#CBE3E8` e foco `#246D80` |
| Notebook Dark | `#202326` / `#2B2E32` / `#363A3F` | Papel `#EDEAE1`, com texto carvão no preenchimento primário | Seleção `#344950` e foco `#69BDCC` |
| VillaZ Cyber | `#10091c` / `#1c102c` / `#2c1940` | Texto `#f0e6fa` e preenchimento primário `#43215e` | Seleção `#38204d` e foco `#22d3d1` |

Os temas declaram as cores em [themes](../frontend/src/design-system/themes). [tokens.css](../frontend/src/design-system/tokens.css) fornece os papéis compartilhados de ação, foco e contorno. As bordas têm 1 px, com 2 px na moldura do login e no indicador de foco. O raio pequeno mede 4 px, e os controles comuns têm altura mínima de 36 px. A escala de espaçamento parte de 4 px. A sombra rígida marca cartões, menus e diálogos. O pontilhado aparece nas áreas de fundo. A leitura, as tabelas e os formulários usam superfícies sólidas.

A paleta Cyber foi conferida com `git show v0.4.0:frontend/src/styles.css`. Os 12 valores cromáticos originais e os dois extremos do gradiente da sidebar coincidem com os valores no tema atual. O Cyber reaproveita a cor semântica do resultado negado para o texto destrutivo e deriva contornos e hover das cores declaradas. O Dark usa um acento claro derivado para selos e interações e cerca de 50% de opacidade no fundo do diálogo de identidade. O Light escurece os tons funcionais de erro e sucesso.

[ThemeProvider](../frontend/src/design-system/ThemeProvider.tsx) aplica o tema em `html[data-theme]` e grava apenas a preferência no `localStorage` pela chave `villaz.knowledge.theme`. A seleção vale por origem do navegador. Notebook Light é o padrão quando o valor é desconhecido ou o armazenamento está indisponível.

## Tipografia e iconografia

Press Start 2P aparece no identificador Notebook e em rótulos curtos das seções, da árvore e do painel de contexto. O build empacota um WOFF2 Latin de aproximadamente 12,5 kB na mesma origem, com peso 400 e fallback monoespaçado. O arquivo e a licença SIL OFL 1.1 vieram da distribuição Fontsource 5.3.0. O subconjunto Latin inclui os caracteres acentuados usados em português. Documentos Markdown usam a fonte de sistema. Quicksand, Josefin Sans e JetBrains Mono continuam nas suas funções de interface, títulos de conteúdo e código. [Fontsource Press Start 2P](https://fontsource.org/fonts/press-start-2p/about) · [Licença local](../frontend/src/design-system/fonts/OFL-Press-Start-2P.txt)

[PixelIcon](../frontend/src/design-system/PixelIcon.tsx) desenha em uma grade ortogonal de 16 × 16. As variações ilustrativas combinam a silhueta com camadas ciano e azul. Cartões de projetos compartilham o mesmo desenho. A representação de arquivado acompanha o estado do projeto. Os ícones são decorativos na árvore de acessibilidade. Ações destrutivas exibem texto e ícone de atenção, e os controles somente com ícone recebem nome acessível.

## Shell e componentes

[ApplicationShell](../frontend/src/design-system/ApplicationShell.tsx) mantém marca, pesquisa contextual, tema, conta e metadados reais da aplicação. A sidebar de conhecimento agrupa o seletor de workspace, a árvore e as funções de conteúdo. Minha conta, Compartilhamento, Administração, auditoria e as lixeiras usam o mesmo shell de conhecimento. A seção **Conta e Sistema** marca a área ativa e oferece Administração conforme o papel global. Workspace, árvore e rascunho permanecem montados ao visitar essas áreas, enquanto a troca de documento ou workspace mantém a confirmação de saída. A lixeira de páginas segue o workspace selecionado. **Workspaces excluídos** usa a lista autorizada da conta. As listas são páginas, e os diálogos ficam reservados à confirmação de operações. A administração identifica papéis globais e escopo de workspace em áreas distintas. Os diálogos de identidade usam o elemento nativo `dialog`, e as confirmações existentes continuam no navegador.

Em telas de até 720 px, a navegação de conhecimento recolhe e o cabeçalho usa duas linhas. O contexto do documento vai abaixo da leitura em larguras de até 1150 px e pode ser recolhido pelo botão **Contexto da página**. Editor, formulários e cartões reorganizam suas colunas conforme o espaço. No desktop, o conteúdo e a navegação têm rolagens independentes. Parágrafos e listas mantêm uma largura confortável, enquanto blocos de código e tabelas aproveitam a coluna de leitura. Tabelas Markdown largas rolam dentro dessa coluna. Na auditoria, o contêiner tem nome acessível, foco por teclado, barra horizontal contrastante e orientação visível quando a largura é insuficiente. As colunas **Resultado** e **Detalhes** permanecem na tabela, com o controle nativo **Ver detalhes**.

## Validação do CP04-E

A avaliação usou Chromium com fixtures sintéticas, nos três temas, em 1440 × 900, 1366 × 768 e 390 × 844. O zoom de navegador de 200% foi testado em cenários representativos de login, workspace e administração/auditoria. A matriz e as medições estão no pacote de evidências local do checkpoint.

A amostra de contraste usa o CSS computado no Chromium e compõe as cores alfa sobre os fundos efetivos. Foram avaliados texto auxiliar, rótulos, placeholder, mensagens de erro, ações em repouso e hover, seleção, contornos, foco e selos. Os limiares aplicados foram 4,5:1 para texto normal e 3:1 para texto grande, contornos de controles e indicadores visuais de estado. O foco foi exercitado por Tab, setas e Escape nos componentes representativos, incluindo menu, diálogo e tabela. A revisão incluiu rótulos, erros, estados desabilitados e a preferência de movimento reduzido. [WCAG 2.2](https://www.w3.org/TR/WCAG22/) · [Contraste de texto](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum) · [Contraste não textual](https://www.w3.org/WAI/WCAG22/Understanding/non-text-contrast)

| Menor contraste da amostra | Light | Dark | Cyber |
| --- | --- | --- | --- |
| Texto normal | 4,79:1 | 4,86:1 | 4,98:1 |
| Contorno, foco e indicador de seleção | 4,39:1 | 4,40:1 | 6,68:1 |
| Título do login | 14,70:1 | 11,34:1 | 15,01:1 |

A avaliação cobre os fluxos e critérios documentados no Chromium e permite homologação visual pelo responsável pelo produto. Uma auditoria integral com leitores de tela e outros motores de navegador fica fora dessa amostra. O aviso de tamanho do bundle segue em backlog. A validação integrada e a suíte Python completa fazem parte do CP05.
