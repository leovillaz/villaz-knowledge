import {
  useEffect, useState,
  type FormEvent,
} from 'react'

import {
  FolderKanban, MessageSquare, Search,
  Plus, Archive, ArrowLeft, Save, X, Link2,
} from 'lucide-react'

import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

type Project = {
  id: string
  name: string
  description: string | null
  status: 'active' | 'archived'
}

type Conversation = {
  id: string
  title: string | null
  excerpt?: string
  node_id?: string
}

type Message = {
  node_id: string
  role: string | null
  content_type: string | null
  text_content: string | null
}

type ConversationDetail = {
  id: string
  title: string | null
  paths: Message[][]
  current_path: number
  projects: Project[]
}

type ProjectDetail = {
  project: Project
  conversations: Conversation[]
  pages: {
    id: string
    title: string
    workspace_id: string
    status: string
  }[]
}

type ConversationList = {
  total: number
  items: Conversation[]
}

type Props = {
  view: 'projects' | 'conversations'
  initialConversation: string
  onOpenPage: (workspace: string, id: string) => void
  onOpenConversation: (id: string) => void
}

export async function libraryRequest<T>(
  path: string,
  method = 'GET',
  body?: unknown,
): Promise<T> {
  const response = await fetch(`/api/v1${path}`, {
    method,
    headers: {
      'Content-Type': 'application/json',
      'Accept': 'application/json',
      'X-VillaZ-Write': '1',
    },
    body: body === undefined
      ? undefined
      : JSON.stringify(body),
  })

  const data = await response.json().catch(() => null)

  if (!response.ok) {
    throw new Error(
      typeof data?.detail === 'string'
        ? data.detail
        : `Falha na operação: HTTP ${response.status}`
    )
  }

  return data as T
}

const enc = encodeURIComponent

function SafeContent({ text }: { text: string }) {
  return (
    <div className="markdown-content message-content">
      <Markdown
        skipHtml
        remarkPlugins={[remarkGfm]}
        components={{
          img: ({ alt }) =>
            <span>[Imagem: {alt || 'anexo'}]</span>,
          a: ({ children }) =>
            <span className="markdown-link">{children}</span>,
        }}
      >
        {text}
      </Markdown>
    </div>
  )
}

export default function Library(props: Props) {
  const [projects, setProjects] = useState<Project[]>([])
  const [projectId, setProjectId] = useState('')
  const [project, setProject] = useState<ProjectDetail | null>(null)

  const [conversations, setConversations] =
    useState<Conversation[]>([])

  const [total, setTotal] = useState(0)
  const [offset, setOffset] = useState(0)

  const [conversationId, setConversationId] =
    useState(props.initialConversation)

  const [conversation, setConversation] =
    useState<ConversationDetail | null>(null)

  const [branch, setBranch] = useState(0)
  const [search, setSearch] = useState('')
  const [activeSearch, setActiveSearch] = useState('')

  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [editing, setEditing] = useState(false)

  const [linkId, setLinkId] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [refresh, setRefresh] = useState(0)

  useEffect(() => {
    let live = true
    libraryRequest<Project[]>('/projects')
      .then(value => {
        if (live) setProjects(value)
      })
      .catch(err => {
        if (live) setError(err.message)
      })
    return () => { live = false }
  }, [refresh])

  useEffect(() => {
    let live = true

    if (!projectId) {
      setProject(null)
      return
    }

    libraryRequest<ProjectDetail>(
      `/projects/${enc(projectId)}`
    ).then(value => {
      if (live) setProject(value)
    }).catch(err => {
      if (live) setError(err.message)
    })

    return () => { live = false }
  }, [projectId, refresh])

  useEffect(() => {
    let live = true

    const url = activeSearch
      ? '/conversations/search?' +
        new URLSearchParams({ q: activeSearch })
      : `/conversations?offset=${offset}&limit=50`

    libraryRequest<ConversationList | Conversation[]>(url)
      .then(value => {
        if (!live) return

        if (Array.isArray(value)) {
          setConversations(value)
          setTotal(value.length)
        } else {
          setConversations(value.items)
          setTotal(value.total)
        }
      })
      .catch(err => {
        if (live) setError(err.message)
      })

    return () => { live = false }
  }, [offset, activeSearch, refresh])

  useEffect(() => {
    let live = true

    setConversation(null)

    if (!conversationId) return

    libraryRequest<ConversationDetail>(
      `/conversations/${enc(conversationId)}`
    ).then(value => {
      if (!live) return

      setConversation(value)
      setBranch(value.current_path)
    }).catch(err => {
      if (live) setError(err.message)
    })

    return () => { live = false }
  }, [conversationId, refresh])

  async function run(operation: () => Promise<unknown>) {
    if (busy) return

    setBusy(true)
    setError('')

    try {
      await operation()
      setRefresh(old => old + 1)
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : 'Não foi possível concluir a operação.'
      )
    } finally {
      setBusy(false)
    }
  }

  function startProject(value?: Project) {
    setName(value?.name || '')
    setDescription(value?.description || '')
    setProjectId(value?.id || '')
    setEditing(true)
    setError('')
  }

  function saveProject(event: FormEvent) {
    event.preventDefault()

    void run(async () => {
      const result = await libraryRequest<Project>(
        projectId
          ? `/projects/${enc(projectId)}`
          : '/projects',
        projectId ? 'PATCH' : 'POST',
        {
          name: name.trim(),
          description,
        },
      )

      setProjectId(result.id)
      setEditing(false)
    })
  }

  function doSearch(event: FormEvent) {
    event.preventDefault()
    setError('')
    setOffset(0)
    setActiveSearch(search.trim())
  }

  const currentProject = project?.project
  const path = conversation?.paths[branch] || []

  return (
    <div className="library">

      <header className="library-heading">
        {props.view === 'projects'
          ? <FolderKanban size={30} />
          : <MessageSquare size={30} />}

        <div>
          <h1>
            {props.view === 'projects'
              ? 'Projetos'
              : 'Conversas'}
          </h1>
          <span className="muted small">
            KNOWLEDGE LIBRARY
          </span>
        </div>

        {props.view === 'projects' && (
          <button
            className="hud-button primary"
            disabled={busy || editing}
            onClick={() => startProject()}
          >
            <Plus size={16} /> Novo projeto
          </button>
        )}
      </header>

      <div className="hud-divider" />

      {error && (
        <div className="error-panel" role="alert">
          {error}
          <button onClick={() => setError('')}>Fechar</button>
        </div>
      )}

      {props.view === 'projects' && (
        <>
          {editing ? (
            <form
              className="hud-panel library-form"
              onSubmit={saveProject}
            >
              <h2>
                {projectId ? 'Editar projeto' : 'Novo projeto'}
              </h2>

              <label htmlFor="project-name">Nome</label>

              <input
                id="project-name"
                className="editor-input"
                value={name}
                maxLength={200}
                required
                disabled={busy}
                onChange={e => setName(e.target.value)}
              />

              <label htmlFor="project-description">Descrição</label>

              <textarea
                id="project-description"
                className="markdown-editor project-description"
                value={description}
                maxLength={20000}
                disabled={busy}
                onChange={e => setDescription(e.target.value)}
              />

              <footer className="editor-actions">
                <button
                  type="button"
                  className="hud-button"
                  disabled={busy}
                  onClick={() => setEditing(false)}
                >
                  Cancelar
                </button>

                <button
                  className="hud-button primary"
                  disabled={busy || !name.trim()}
                >
                  <Save size={15} /> Salvar projeto
                </button>
              </footer>
            </form>
          ) : (
            <div className="project-grid">
              {projects.map(p => (
                <button
                  className={`hud-panel project-card ${
                    projectId === p.id ? 'selected' : ''
                  }`}
                  key={p.id}
                  onClick={() => {
                    setProjectId(p.id)
                    setLinkId('')
                  }}
                >
                  <FolderKanban size={25} />

                  <strong>{p.name}</strong>

                  <span className="muted">
                    {p.description || 'Sem descrição'}
                  </span>

                  <small className={
                    p.status === 'active'
                      ? 'success'
                      : 'muted'
                  }>
                    {p.status === 'active'
                      ? 'ATIVO'
                      : 'ARQUIVADO'}
                  </small>
                </button>
              ))}
            </div>
          )}

          {!editing && currentProject && (
            <section className="hud-panel library-form">
              <div className="library-heading">
                <h2>{currentProject.name}</h2>

                <button
                  className="hud-button"
                  disabled={busy}
                  onClick={() => startProject(currentProject)}
                >
                  Editar
                </button>

                <button
                  className="hud-button"
                  disabled={busy}
                  onClick={() => {
                    if (!window.confirm(
                      currentProject.status === 'active'
                        ? 'Arquivar este projeto?'
                        : 'Reativar este projeto?'
                    )) return

                    void run(() => libraryRequest(
                      `/projects/${enc(currentProject.id)}/status`,
                      'POST',
                      {
                        status:
                          currentProject.status === 'active'
                            ? 'archived'
                            : 'active',
                      },
                    ))
                  }}
                >
                  <Archive size={15} />
                  {currentProject.status === 'active'
                    ? 'Arquivar'
                    : 'Reativar'}
                </button>
              </div>

              <p className="muted">
                {currentProject.description}
              </p>

              <h3>Páginas associadas</h3>

              {project.pages.map(p => (
                <button
                  className="manage-item"
                  key={p.id}
                  disabled={p.status !== 'active'}
                  onClick={() =>
                    props.onOpenPage(p.workspace_id, p.id)
                  }
                >
                  {p.title}
                  {p.status !== 'active' && ' — Lixeira'}
                </button>
              ))}

              {!project.pages.length && (
                <p className="muted">Nenhuma página vinculada.</p>
              )}

              <h3>Conversas associadas</h3>

              {project.conversations.map(c => (
                <div className="manage-item" key={c.id}>
                  <button
                    onClick={() =>
                      props.onOpenConversation(c.id)
                    }
                  >
                    {c.title || 'Sem título'}
                  </button>

                  <button
                    className="hud-button"
                    aria-label="Remover associação"
                    disabled={busy}
                    onClick={() => void run(() =>
                      libraryRequest(
                        `/projects/${enc(projectId)}/conversations/${enc(c.id)}`,
                        'DELETE',
                      )
                    )}
                  >
                    <X size={15} />
                  </button>
                </div>
              ))}

              {currentProject.status === 'active' && (
                <>
                  <select
                    className="manage-select"
                    aria-label="Conversa para associar"
                    value={linkId}
                    onChange={e => setLinkId(e.target.value)}
                  >
                    <option value="">Selecionar conversa</option>
                    {conversations
                      .filter(c => !project.conversations.some(
                        linked => linked.id === c.id
                      ))
                      .map(c => (
                        <option key={c.id} value={c.id}>
                          {c.title || 'Sem título'}
                        </option>
                      ))}
                  </select>

                  <button
                    className="hud-button primary"
                    disabled={busy || !linkId}
                    onClick={() => void run(async () => {
                      await libraryRequest(
                        `/projects/${enc(projectId)}/conversations/${enc(linkId)}`,
                        'POST',
                      )
                      setLinkId('')
                    })}
                  >
                    <Link2 size={15} /> Associar conversa
                  </button>
                </>
              )}
            </section>
          )}
        </>
      )}

      {props.view === 'conversations' && (
        <>
          <form className="search-box" onSubmit={doSearch}>
            <Search size={18} />

            <input
              aria-label="Pesquisar mensagens"
              placeholder="Pesquisar no acervo de conversas..."
              value={search}
              onChange={e => setSearch(e.target.value)}
            />

            <button className="hud-button">Pesquisar</button>

            {activeSearch && (
              <button
                type="button"
                aria-label="Limpar pesquisa"
                onClick={() => {
                  setSearch('')
                  setActiveSearch('')
                  setOffset(0)
                }}
              >
                <X size={16} />
              </button>
            )}
          </form>

          <div className="conversation-grid">
            <section className="hud-panel">
              <header className="panel-heading">
                ACERVO // {total} REGISTROS
              </header>

              <div className="panel-body">
                {conversations.map((c, index) => (
                  <button
                    className={`search-result ${
                      conversationId === c.id
                        ? 'active-revision'
                        : ''
                    }`}
                    key={`${c.id}-${c.node_id || index}`}
                    onClick={() => setConversationId(c.id)}
                  >
                    <strong>{c.title || 'Sem título'}</strong>
                    {c.excerpt && <span>{c.excerpt}</span>}
                  </button>
                ))}

                {!activeSearch && (
                  <div className="editor-controls">
                    <button
                      className="hud-button"
                      disabled={offset === 0}
                      onClick={() =>
                        setOffset(old => Math.max(0, old - 50))
                      }
                    >
                      Anterior
                    </button>
                    <button
                      className="hud-button"
                      disabled={offset + 50 >= total}
                      onClick={() => setOffset(old => old + 50)}
                    >
                      Próxima
                    </button>
                  </div>
                )}
              </div>
            </section>

            <section className="hud-panel">
              <header className="panel-heading">
                <MessageSquare size={16} />
                CONVERSA ORIGINAL
              </header>

              {conversation ? (
                <div className="library-form">
                  <button
                    className="hud-button"
                    onClick={() => setConversationId('')}
                  >
                    <ArrowLeft size={15} /> Fechar conversa
                  </button>

                  <h2>{conversation.title || 'Sem título'}</h2>

                  {conversation.paths.length > 1 && (
                    <select
                      className="manage-select"
                      aria-label="Ramificação"
                      value={branch}
                      onChange={e =>
                        setBranch(Number(e.target.value))
                      }
                    >
                      {conversation.paths.map((_, i) => (
                        <option key={i} value={i}>
                          Ramificação {i + 1}
                          {i === conversation.current_path
                            ? ' — Atual'
                            : ''}
                        </option>
                      ))}
                    </select>
                  )}

                  {conversation.projects.length > 0 && (
                    <div className="tag-list">
                      {conversation.projects.map(p => (
                        <span className="tag" key={p.id}>
                          {p.name}
                        </span>
                      ))}
                    </div>
                  )}

                  {path
                    .filter(m => m.text_content)
                    .map(message => (
                      <article
                        className={`conversation-message ${
                          message.role === 'user'
                            ? 'user-message'
                            : ''
                        }`}
                        key={message.node_id}
                      >
                        <div className="message-role">
                          {message.role === 'user'
                            ? 'USUÁRIO'
                            : message.role === 'assistant'
                              ? 'ASSISTENTE'
                              : message.role || 'MENSAGEM'}
                        </div>

                        <SafeContent
                          text={message.text_content || ''}
                        />
                      </article>
                    ))}

                  <span className="muted small">
                    ACERVO ORIGINAL // SOMENTE LEITURA
                  </span>
                </div>
              ) : (
                <div className="panel-body muted">
                  Selecione uma conversa para visualizar.
                </div>
              )}
            </section>
          </div>
        </>
      )}
    </div>
  )
}
