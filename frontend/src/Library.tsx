import PixelIcon from './design-system/PixelIcon'
import { useKnowledgeApi } from './KnowledgeContext'
import {
  useEffect, useRef, useState,
  type FormEvent,
} from 'react'

import {
  MessageSquare,
  Plus, Archive, ArrowLeft, Save, X,
} from 'lucide-react'

import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { ApiError, type Workspace } from './api'
import ContextMenu from './ContextMenu'
import ConversationLinkDialog from './ConversationLinkDialog'
import {
  ConversationPicker, ConversationResultsStatus, ConversationSearch, useConversationResults,
  type Conversation,
} from './ConversationSearch'

type Project = {
  id: string
  name: string
  description: string | null
  updated_at: string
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
  view: 'projects' | 'conversations'
  initialConversation: string
  workspaces: Workspace[]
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
  const { request, v2, workspace, canEdit } = useKnowledgeApi()
  const [projects, setProjects] = useState<Project[]>([])
  const [projectId, setProjectId] = useState('')
  const [project, setProject] = useState<ProjectDetail | null>(null)
  const [focusAssociations, setFocusAssociations] = useState(false)
  const associations = useRef<HTMLHeadingElement>(null)
  const [link, setLink] = useState<{ conversation: Conversation; kind: 'project' | 'page' } | null>(null)
  const [feedback, setFeedback] = useState('')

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
  const [expectedUpdatedAt, setExpectedUpdatedAt] = useState('')
  const [expectedAcl, setExpectedAcl] = useState<number | undefined>()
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
    setExpectedUpdatedAt(value?.updated_at ?? '')
    setExpectedAcl(workspace?.acl_version)
    setProjectId(value?.id || '')
    setEditing(true)
    setError('')
  }

  function saveProject(event: FormEvent) {
    event.preventDefault()

    void run(async () => {
      const fields = { name: name.trim(), description }
      try {
        const result = projectId
          ? await request<Project>(`/projects/${enc(projectId)}`, 'PATCH', {
              ...fields, expected_updated_at: expectedUpdatedAt,
              ...(v2 ? {
                expected_workspace_id: workspace?.id,
                expected_acl_version: expectedAcl,
              } : {}),
            })
          : await request<Project>('/projects', 'POST', fields)
        setProjectId(result.id)
        setEditing(false)
      } catch (err) {
        if (err instanceof ApiError && err.status === 409) setRefresh(old => old + 1)
        throw err
      }
    })
  }

  const shownProject = project?.project.id === projectId ? project : null
  const currentProject = shownProject?.project
  useEffect(() => {
    if (!focusAssociations || !shownProject || editing) return
    associations.current?.focus()
    setFocusAssociations(false)
  }, [focusAssociations, shownProject, editing])

  function selectConversation(item: Conversation) {
    setHighlight(null)
    setMissingMessage(false)
    if (conversationError && item.id === conversationId) setConversationRetry(old => old + 1)
    setConversationError('')
    setTarget({ ...item })
  }

  function changeProjectStatus(item: Project) {
    const active = item.status === 'active'
    if (!window.confirm(active ? 'Arquivar este projeto?' : 'Reativar este projeto?')) return
    const status = active ? 'archived' : 'active'

    void run(() => v2
      ? request(`/projects/${enc(item.id)}`, 'PATCH', {
        name: item.name,
        description: item.description,
        status,
        expected_workspace_id: workspace?.id,
        expected_acl_version: workspace?.acl_version,
        expected_updated_at: item.updated_at,
      })
      : request(`/projects/${enc(item.id)}/status`, 'POST', {
        status,
      })
    )
  }

  function projectMenu(item: Project) {
    if (!canEdit) return null
    return <ContextMenu label={`Ações do projeto ${item.name}`} disabled={!props.active || busy || editing}
      actions={[
        { label: 'Editar', run: () => startProject(item) },
        { label: 'Gerenciar associações', run: () => {
          setProjectId(item.id)
          setFocusAssociations(true)
        } },
        { label: item.status === 'active' ? 'Arquivar' : 'Reativar', run: () => changeProjectStatus(item) },
      ]} />
  }

  function conversationMenu(item: Conversation) {
    if (!canEdit) return null
    const openLink = (kind: 'project' | 'page') => {
      setFeedback('')
      setLink({ conversation: item, kind })
    }
    return <ContextMenu label={`Ações da conversa ${item.title || 'Sem título'}`} disabled={!props.active || busy}
      actions={[
        { label: 'Visualizar', run: () => selectConversation(item) },
        { label: 'Associar a projeto', run: () => openLink('project') },
        ...(props.workspaces.length ? [{ label: 'Vincular a página', run: () => openLink('page') }] : []),
      ]} />
  }

  const sortedProjects = [...projects].sort((first, second) =>
    Number(first.status === 'archived') - Number(second.status === 'archived'))
  const path = conversation?.paths[branch] || []

  return (
    <div className="library">

      {link && (
        <ConversationLinkDialog active={props.active} kind={link.kind} conversation={link.conversation}
          workspaces={props.workspaces} onClose={() => setLink(null)} onLinked={() => {
            if (link.conversation.id === conversationId) setConversationRetry(old => old + 1)
            setFeedback('Conversa vinculada.')
          }} />
      )}
      {feedback && <p role="status" className="success">{feedback}</p>}

      <header className="library-heading">
        {props.view === 'projects'
          ? <PixelIcon name="projects" size={32} />
          : <PixelIcon name="conversation" size={32} />}

        <div>
          <h1>
            {props.view === 'projects'
              ? 'Projetos'
              : 'Conversas'}
          </h1>
          {workspace && <span className="muted small">{workspace.name}</span>}
        </div>

        {props.view === 'projects' && (
          <button
            className="hud-button primary"
            disabled={busy || editing || !canEdit}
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
              {sortedProjects.map(p => (
                <div className={`hud-panel project-entry ${p.status === 'archived' ? 'archived-project' : ''} ${projectId === p.id ? 'selected' : ''}`}
                  key={p.id}>
                  <button className="project-card" onClick={() => {
                    setProjectId(p.id)
                    setError('')
                  }}>
                    {p.status === 'archived' ? <Archive size={25} /> : <PixelIcon name="projects" size={30} />}
                    <strong>{p.name}</strong>
                    <span className="muted">{p.description || 'Sem descrição'}</span>
                    <small className={p.status === 'active' ? 'success' : 'archived-label'}>
                      {p.status === 'active' ? 'ATIVO' : 'ARQUIVADO'}
                    </small>
                    <span className="notebook-project-open" aria-hidden="true">Abrir ›</span>
                  </button>
                  {projectMenu(p)}
                </div>
              ))}
            </div>
          )}

          {!editing && shownProject && currentProject && (
            <section className={`hud-panel library-form ${currentProject.status === 'archived' ? 'archived-project' : ''}`}>
              <div className="library-heading">
                <h2>{currentProject.name}</h2>
                {currentProject.status === 'archived' && <small className="archived-label"><Archive size={15} /> ARQUIVADO</small>}
              </div>

              <p className="muted">
                {currentProject.description}
              </p>

              <h3 tabIndex={-1} ref={associations}>Páginas associadas</h3>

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
                    disabled={busy || !canEdit}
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

              {currentProject.status === 'active' && canEdit && (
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
                  <div className="context-row conversation-entry" key={JSON.stringify([c.id, c.node_id])}>
                    <button className={`search-result ${
                      conversationId === c.id && target?.node_id === c.node_id ? 'active-revision' : ''
                    }`} onClick={() => selectConversation(c)}>
                      <strong>{c.title || 'Sem título'}</strong>
                      {c.excerpt && <span>{c.excerpt}</span>}
                    </button>
                    {conversationMenu(c)}
                  </div>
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

                  <div className="library-heading">
                    <h2>{conversation.title || 'Sem título'}</h2>
                    {conversationMenu(conversation)}
                  </div>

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
