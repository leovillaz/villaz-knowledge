import {
  useEffect, useRef, useState,
  type FormEvent, type ReactNode,
} from 'react'

import {
  FolderKanban, MessageSquare,
  Plus, Archive, ArrowLeft, Save, X,
} from 'lucide-react'

import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { request } from './api'
import {
  ConversationPicker, ConversationResultsStatus, ConversationSearch, useConversationResults,
  type Conversation,
} from './ConversationSearch'

type Project = {
  id: string
  name: string
  description: string | null
  status: 'active' | 'archived'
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

type Props = {
  active: boolean
  navigation: ReactNode
  view: 'projects' | 'conversations'
  initialConversation: string
  onOpenPage: (workspace: string, id: string) => void
  onOpenConversation: (id: string) => void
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

  const [target, setTarget] = useState<Conversation | null>(
    props.initialConversation ? { id: props.initialConversation, title: null } : null,
  )
  const conversationId = target?.id ?? ''
  const [loadedConversation, setConversation] = useState<ConversationDetail | null>(null)
  const conversation = loadedConversation?.id === conversationId ? loadedConversation : null
  const [conversationError, setConversationError] = useState('')
  const [conversationRetry, setConversationRetry] = useState(0)
  const [branch, setBranch] = useState(0)
  const [highlight, setHighlight] = useState<string | null>(null)
  const [missingMessage, setMissingMessage] = useState(false)
  const highlightedMessage = useRef<HTMLElement>(null)

  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [editing, setEditing] = useState(false)

  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const pending = useRef(false)
  const [refresh, setRefresh] = useState(0)
  const catalog = useConversationResults({
    active: props.active && props.view === 'conversations', refresh, messages: true,
  })

  useEffect(() => {
    if (!props.active || props.view !== 'projects') return
    const controller = new AbortController()
    request<Project[]>('/projects', 'GET', undefined, controller.signal).then(value => {
      if (!controller.signal.aborted) setProjects(value)
    }).catch(err => {
      if (!controller.signal.aborted) setError(err.message)
    })
    return () => controller.abort()
  }, [props.active, props.view, refresh])

  useEffect(() => {
    if (!props.active || !projectId) return
    const controller = new AbortController()
    request<ProjectDetail>(`/projects/${enc(projectId)}`, 'GET', undefined, controller.signal)
      .then(value => {
        if (!controller.signal.aborted) setProject(value)
      }).catch(err => {
        if (!controller.signal.aborted) setError(err.message)
      })
    return () => controller.abort()
  }, [props.active, projectId, refresh])

  useEffect(() => {
    if (!props.active || !conversationId) return
    const controller = new AbortController()
    setConversationError('')
    request<ConversationDetail>(`/conversations/${enc(conversationId)}`, 'GET', undefined, controller.signal)
      .then(value => {
        if (!controller.signal.aborted) setConversation(value)
      }).catch(err => {
        if (!controller.signal.aborted) setConversationError(err.message)
      })
    return () => controller.abort()
  }, [props.active, conversationId, conversationRetry])

  useEffect(() => {
    if (!conversation) return
    const current = conversation.paths[conversation.current_path] ? conversation.current_path : 0
    const node = target?.node_id
    const contains = (path: Message[]) => path.some(message => message.node_id === node && message.text_content)
    const match = node
      ? (contains(conversation.paths[current] ?? []) ? current : conversation.paths.findIndex(contains))
      : -1
    setBranch(match >= 0 ? match : current)
    setHighlight(match >= 0 && node ? node : null)
    setMissingMessage(Boolean(node && match < 0))
  }, [conversation, target])

  useEffect(() => {
    if (!highlight) return
    highlightedMessage.current?.scrollIntoView?.({ block: 'center' })
    const timer = window.setTimeout(() => setHighlight(null), 3000)
    return () => window.clearTimeout(timer)
  }, [highlight, branch, target])

  async function run(operation: () => Promise<unknown>) {
    if (pending.current) return

    pending.current = true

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
      pending.current = false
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
      const result = await request<Project>(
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

  const shownProject = project?.project.id === projectId ? project : null
  const currentProject = shownProject?.project
  const path = conversation?.paths[branch] || []

  return (
    <div className="library">

      <header className="library-heading">
        {props.navigation}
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
                    setError('')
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

          {!editing && shownProject && currentProject && (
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

                    void run(() => request(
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

              {shownProject.pages.map(p => (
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

              {!shownProject.pages.length && (
                <p className="muted">Nenhuma página vinculada.</p>
              )}

              <h3>Conversas associadas</h3>

              {shownProject.conversations.map(c => (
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
                      request(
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
                <ConversationPicker
                  key={currentProject.id}
                  active={props.active}
                  disabled={busy}
                  refresh={refresh}
                  excludeProject={currentProject.id}
                  label="Conversa para associar"
                  action="Associar conversa"
                  onSelect={id => void run(() => request(
                    `/projects/${enc(currentProject.id)}/conversations/${enc(id)}`, 'POST',
                  ))}
                />
              )}
            </section>
          )}
        </>
      )}

      {props.view === 'conversations' && (
        <>
          <ConversationSearch onSearch={catalog.search} />

          <div className="conversation-grid">
            <section className="hud-panel">
              <header className="panel-heading">
                ACERVO // {catalog.total} REGISTROS
              </header>

              <div className="panel-body">
                {catalog.items.map(c => (
                  <button
                    className={`search-result ${
                      conversationId === c.id && target?.node_id === c.node_id
                        ? 'active-revision'
                        : ''
                    }`}
                    key={JSON.stringify([c.id, c.node_id])}
                    onClick={() => {
                      setHighlight(null)
                      setMissingMessage(false)
                      if (conversationError && c.id === conversationId) setConversationRetry(old => old + 1)
                      setConversationError('')
                      setTarget({ ...c })
                    }}
                  >
                    <strong>{c.title || 'Sem título'}</strong>
                    {c.excerpt && <span>{c.excerpt}</span>}
                  </button>
                ))}

                <ConversationResultsStatus catalog={catalog} />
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
                    onClick={() => {
                      setTarget(null)
                      setConversation(null)
                    }}
                  >
                    <ArrowLeft size={15} /> Fechar conversa
                  </button>

                  <h2>{conversation.title || 'Sem título'}</h2>

                  {conversation.paths.length > 1 && (
                    <select
                      className="manage-select"
                      aria-label="Ramificação"
                      value={branch}
                      onChange={e => {
                        setHighlight(null)
                        setBranch(Number(e.target.value))
                      }}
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

                  {missingMessage && <p role="status" className="muted">A mensagem encontrada está indisponível.</p>}
                  {path
                    .filter(m => m.text_content)
                    .map(message => (
                      <article
                        className={`conversation-message ${
                          message.role === 'user' ? 'user-message' : ''
                        } ${highlight === message.node_id ? 'message-highlight' : ''}`}
                        ref={highlight === message.node_id ? highlightedMessage : undefined}
                        aria-current={highlight === message.node_id ? 'true' : undefined}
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
                <div className="panel-body muted" role={conversationError ? 'alert' : 'status'}>
                  {conversationError || (conversationId ? 'Carregando conversa…' : 'Selecione uma conversa para visualizar.')}
                </div>
              )}
            </section>
          </div>
        </>
      )}
    </div>
  )
}
