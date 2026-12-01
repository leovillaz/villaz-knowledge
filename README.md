<div align="center">

# 🧠 VillaZ Knowledge

### Suas conversas. Seus documentos. Seu conhecimento.

**Uma base de conhecimento pessoal, local-first e auto-hospedada.**  
Importe conversas do ChatGPT, encontre informações com pesquisa textual e organize documentos em um só lugar — mantendo o controle sobre os dados.

[![Testes](https://github.com/leovillaz/villaz-knowledge/actions/workflows/tests.yml/badge.svg)](https://github.com/leovillaz/villaz-knowledge/actions/workflows/tests.yml)
[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![SQLite](https://img.shields.io/badge/SQLite-FTS5-003B57?logo=sqlite&logoColor=white)](https://www.sqlite.org/fts5.html)
[![Licença MIT](https://img.shields.io/badge/Licen%C3%A7a-MIT-22A06B)](LICENSE)
[![Self--hosted](https://img.shields.io/badge/Deploy-self--hosted-6366F1)](docs/INSTALLATION.md)

[**Começar a instalar**](docs/INSTALLATION.md) · [**Conhecer a arquitetura**](docs/ARCHITECTURE.md) · [**Consultar o roadmap**](docs/ROADMAP.md)

</div>

---

## ✨ Por que o VillaZ Knowledge?

Conversas longas guardam soluções, ideias e decisões úteis. Mas, com o tempo, encontrar aquela resposta importante pode ficar difícil.

O **VillaZ Knowledge** nasce para transformar um histórico de conversas em uma base pessoal **pesquisável, organizada e sob seu controle**, sem depender de um serviço externo para armazenar e consultar os dados depois de importados.

> **Filosofia do projeto:** preservar a informação original, facilitar sua recuperação e evoluir gradualmente para conectar conversas, projetos, documentos e decisões.

## 🧩 O que já funciona

| Recurso | O que oferece |
| :--- | :--- |
| 💬 **Importação ChatGPT** | Pré-validação de arquivos JSON, preservação do registro original e estrutura de ramificações das conversas. |
| 🔎 **Pesquisa rápida** | Busca textual em mensagens com **SQLite FTS5** e leitura pela interface Streamlit. |
| 🗂️ **Projetos** | Organização do espaço de conhecimento em projetos. |
| 📝 **Documentos Markdown** | Criação e edição com histórico de revisões, restauração e lixeira. |
| 🛡️ **Integridade dos dados** | Esquema SQLite versionado, operações transacionais e testes automatizados. |
| 🔐 **Backups criptografados** | Snapshot consistente do SQLite, criptografia assimétrica GPG e verificação por SHA-256; configuração opcional. |

**Estágio atual:** projeto em desenvolvimento ativo. A vinculação de conversas a projetos, a proveniência de documentos e o registro estruturado de decisões **ainda estão planejados**, não implementados.

## 🏗️ Arquitetura em uma visão

```mermaid
flowchart TD
    J["Exportação ChatGPT (JSON)"] --> I["Validação e importação"]
    I --> D[("SQLite v3")]
    U["Usuário local"] --> S["Streamlit"]
    S <--> D
    D <--> F[("FTS5 · índice de pesquisa")]
    D -. "snapshot consistente" .-> B["Backup GPG criptografado"]
    R["Cliente na rede local"] --> C["Caddy · HTTPS + autenticação (opcional)"]
    C --> S
```

O núcleo utiliza **Python + SQLite**, com **Streamlit** na interface. Para acesso pela rede, o projeto documenta o uso de **Caddy** como proxy reverso protegido. A interface, por padrão, é destinada ao acesso local.

[Detalhes da arquitetura](docs/ARCHITECTURE.md) · [Configuração](docs/CONFIGURATION.md) · [Segurança](docs/SECURITY.md)

## 🚀 Comece por aqui

Ambiente verificado: **Linux, Python 3.12 e SQLite com FTS5**.

**1. Clone o projeto e instale as dependências:**

```bash
git clone https://github.com/leovillaz/villaz-knowledge.git
cd villaz-knowledge
python3.12 -m venv .venv
.venv/bin/python -m pip install -e '.[web]'
```

**2. Inicialize um banco SQLite vazio**, seguindo o procedimento seguro de [instalação](docs/INSTALLATION.md#instalação-local). A aplicação **não cria nem migra automaticamente** o banco ao iniciar.

**3. Inicie a interface:**

```bash
.venv/bin/streamlit run app.py \
  --server.address=127.0.0.1 \
  --server.port=8503 \
  --server.headless=true \
  --browser.gatherUsageStats=false
```

Acesse **http://127.0.0.1:8503** no próprio computador.

A importação de conversas é **opcional**. Recomenda-se começar com dados sintéticos e consultar o guia antes de utilizar uma exportação real do ChatGPT.

📖 **[Guia completo de instalação](docs/INSTALLATION.md)** — inclui preparação do banco, importação, serviços e resolução de problemas.

## 🧭 O que vem depois?

| Etapa proposta | Objetivo | Situação |
| :--- | :--- | :--- |
| **Associação de conversas** | Relacionar conversas importadas a um ou mais projetos. | ✅ Implementado nesta branch |
| **Proveniência** | Vincular documentos a mensagens e fontes originais. | 📋 Planejado |
| **Decisões rastreáveis** | Registrar decisões com contexto e referências. | 📋 Planejado |
| **Navegação integrada** | Pesquisar conversas, documentos e decisões em conjunto. | 📋 Planejado |
| **Portabilidade** | Definir exportação de dados e estrutura de revisões. | 📋 Planejado |

As etapas são propostas e dependem de especificação e testes. Consulte o [roadmap completo](docs/ROADMAP.md).

## 📚 Documentação

| Guia | Conteúdo |
| :--- | :--- |
| [📦 Instalação](docs/INSTALLATION.md) | Requisitos, ambiente virtual, banco e primeira execução. |
| [⚙️ Configuração](docs/CONFIGURATION.md) | Parâmetros, Streamlit, systemd e HTTPS. |
| [🏛️ Arquitetura](docs/ARCHITECTURE.md) | Componentes, persistência, revisões e FTS5. |
| [🔧 Operação](docs/OPERATION.md) | Serviços, atualização e diagnóstico. |
| [🔒 Segurança](docs/SECURITY.md) | Privacidade, limites de autenticação e proteção dos dados. |
| [💾 Backup e recuperação](docs/BACKUP.md) | Snapshots SQLite e criptografia GPG. |
| [🧪 Desenvolvimento](docs/DEVELOPMENT.md) | Ambiente de desenvolvimento e testes. |
| [🚀 Processo de release](docs/RELEASE_PROCESS.md) | Branches, revisão, release e rollback. |
| [🗃️ Migrações](docs/MIGRATIONS.md) | Evolução segura do esquema SQLite. |
| [📍 Estado do projeto](docs/PROJECT_STATUS.md) | Implementado, validado e pendente. |
| [🗺️ Roadmap](docs/ROADMAP.md) | Próximas funcionalidades propostas. |

## 🧪 Qualidade e testes

A suíte automatizada roda em Python 3.12 pelo **GitHub Actions** a cada push ou pull request.

```bash
.venv/bin/python -m unittest discover -s tests
```

[![Status do CI](https://github.com/leovillaz/villaz-knowledge/actions/workflows/tests.yml/badge.svg)](https://github.com/leovillaz/villaz-knowledge/actions/workflows/tests.yml)

> **Privacidade primeiro:** o banco SQLite não é criptografado em repouso pelo aplicativo e não existe autenticação interna ou isolamento multiusuário. Não exponha o Streamlit diretamente à internet; para acesso em rede, configure um proxy autenticado e HTTPS. Exportações pessoais, bancos, backups e chaves privadas não devem ser versionados.

## 🤝 Contribuições e licença

Sugestões, correções e melhorias são bem-vindas. Leia [CONTRIBUTING.md](CONTRIBUTING.md) antes de contribuir e utilize apenas dados sintéticos em testes e exemplos.

Distribuído sob a **[licença MIT](LICENSE)**. As dependências possuem suas próprias licenças.

---

<div align="center">

**VillaZ Knowledge** · Construído para preservar, encontrar e organizar conhecimento pessoal.

[⬆ Voltar ao início](#-villaz-knowledge)

</div>
