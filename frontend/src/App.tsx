import ThemeSwitcher from './design-system/ThemeSwitcher'
import { KnowledgeScope } from './KnowledgeContext'
import { useKnowledgeApi } from './KnowledgeContext'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import {
  Activity, BookOpen, ChevronDown, ChevronRight,
  FileText, Folder, History, Layers, Link2,
  MessageSquare, Search, ShieldCheck, Tag,
  ArrowUpRight, AlertCircle, Menu, X, LogOut, Trash2,
} from 'lucide-react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import Editor, { type DraftState } from './Editor'
import CreateDialog from './CreateDialog'
import ManageDialog, { type Tab } from './ManageDialog'
import ContextMenu from './ContextMenu'
import WorkspaceDialog, { type WorkspaceOperation } from './WorkspaceDialog'
import { WorkspaceTrashDialog } from './ContentLifecycle'
import Library from './Library'
import { confirmRevisionRestore, restorePageRevision } from './mutations'
import { FolderKanban } from 'lucide-react'
import { Plus } from 'lucide-react'

import {
  ApiError,
  type Session,
  type Workspace,
  type PageNode,
  type Page,
  type Tag as PageTag,
  type References,
  type Revision,
  type Source,
  type SearchResult,
} from './api'

function Panel({
  title,
  icon,
  children,
}: {
  title: string
  icon?: ReactNode
  children: ReactNode
}) {
  return (
    <section className="hud-panel">
      <header className="panel-heading">
        {icon}
        <span>{title}</span>
      </header>
      <div className="panel-body">{children}</div>
    </section>
  )
}

function Tree({
  nodes,
  parent = null,
  selected,
  onSelect,
  selectionDisabled,
  depth = 0,
  ancestors = [],
  matching,
  renderMenu,
}: {
  nodes: PageNode[]
  parent?: string | null
  selected: string
  onSelect: (id: string) => void
  selectionDisabled: boolean
  depth?: number
  ancestors?: string[]
  matching?: Set<string>
  renderMenu: (node: PageNode) => ReactNode
}) {
  const [collapsed, setCollapsed] = useState<string[]>([])

  const children = nodes
    .filter(n => n.parent_id === parent && !ancestors.includes(n.id))
    .sort((a, b) => a.position - b.position)

  return (
    <>
      {children.map(node => {
        const hasChildren = nodes.some(n => n.parent_id === node.id)
        const open = matching !== undefined || !collapsed.includes(node.id)

        return (
          <div key={node.id}>
            <div
              className={`tree-row ${selected === node.id ? 'selected' : ''} ${matching && !matching.has(node.id) ? 'tree-context' : ''}`}
              style={{ paddingLeft: 8 + Math.min(depth, 12) * 14 }}
            >
              {hasChildren && !matching ? (
                <button
                  className="tree-toggle"
                  aria-label={open ? 'Recolher' : 'Expandir'}
                  aria-expanded={open}
                  onClick={() => setCollapsed(old =>
                    open ? [...old, node.id] : old.filter(id => id !== node.id)
                  )}
                >
                  {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                </button>
              ) : <span className="tree-spacer" />}

              <button
                className="tree-label"
                disabled={selectionDisabled}
                onClick={() => onSelect(node.id)}
                title={node.title}
              >
                <FileText size={15} />
                <span>{node.title}</span>
              </button>
              {renderMenu(node)}
            </div>

            {hasChildren && open && (
              <Tree
                nodes={nodes}
                parent={node.id}
                selected={selected}
                onSelect={onSelect}
                selectionDisabled={selectionDisabled}
                depth={depth + 1}
                ancestors={[...ancestors, node.id]}
                matching={matching}
                renderMenu={renderMenu}
              />
            )}
          </div>
        )
      })}
    </>
  )
}

function withAncestors(pages: PageNode[], matching: Set<string>) {
  const byId = new Map(pages.map(page => [page.id, page]))
  const visible = new Set(matching)
  for (const id of matching) {
    let parent = byId.get(id)?.parent_id
    while (parent && !visible.has(parent)) {
      visible.add(parent)
      parent = byId.get(parent)?.parent_id
    }
  }
  return pages.filter(page => visible.has(page.id))
}

function MarkdownContent({ content }: { content: string }) {
  return (
    <div className="markdown-content">
      <Markdown
        remarkPlugins={[remarkGfm]}
        skipHtml
        components={{
          img: ({ alt }) => <span>[Imagem: {alt || 'anexo'}]</span>,
          a: ({ children }) => <span className="markdown-link">{children}</span>,
        }}
      >
        {content || '_Página sem conteúdo._'}
      </Markdown>
    </div>
  )
}

function loadError(error: unknown, fallback: string) {
  return error instanceof ApiError && error.status === 403 ? error.message : fallback
}

export default function App({
  session, onLogout, loggingOut, logoutError,
  identityName, onAccount,
}: {
  session: Session | null
  onLogout: () => void
  loggingOut: boolean
  logoutError: string
  identityName?: string
  onAccount?: () => void
}) {
  const active = session !== null
  const { api, request, v2 } = useKnowledgeApi()
  const [workspaces, setWorkspaces] = useState<Workspace[]>([])
  const [workspace, setWorkspace] = useState('')
  const [pages, setPages] = useState<PageNode[]>([])
  const [selected, setSelected] = useState('')
  const [page, setPage] = useState<Page | null>(null)
  const [tags, setTags] = useState<PageTag[]>([])
  const [relations, setRelations] = useState<References>({
    references: [], backlinks: [],
  })
  const [revisions, setRevisions] = useState<Revision[]>([])
  const [sources, setSources] = useState<Source[]>([])
  const [revision, setRevision] = useState<Revision | null>(null)
  const [restoring, setRestoring] = useState(false)
  const [restoreError, setRestoreError] = useState('')
  const restorePending = useRef(false)
  const previewBaseline = useRef<Page | null>(null)
  const [query, setQuery] = useState('')
  const [results, setResults] = useState<SearchResult[]>([])
  const [searching, setSearching] = useState(false)
  const [searchError, setSearchError] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [sidebar, setSidebar] = useState(false)
  const [logoFailed, setLogoFailed] = useState(false)
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState<DraftState>({ dirty: false, saving: false })
  const [view, setView] =
    useState<'pages' | 'projects' | 'conversations'>('pages')
  const [conversationToOpen, setConversationToOpen] = useState('')
  const [pageToOpen, setPageToOpen] = useState('')
  const [managing, setManaging] = useState<Tab | null>(null)
  const [workspaceAction, setWorkspaceAction] = useState<{
    target: Workspace; operation: WorkspaceOperation
  } | null>(null)
  const [showWorkspaceTrash, setShowWorkspaceTrash] = useState(false)
  const [creating, setCreating] = useState<{
    kind: 'workspace' | 'page'; root?: boolean; child?: boolean
  } | null>(null)
  const [pageAction, setPageAction] = useState<{
    id: string; action: Tab | 'edit' | 'child'
  } | null>(null)
  const [treeRefresh, setTreeRefresh] = useState(0)
  const [refresh, setRefresh] = useState(0)
  const [tagRefresh, setTagRefresh] = useState(0)
  const [workspaceTags, setWorkspaceTags] = useState<PageTag[]>([])
  const [tagError, setTagError] = useState('')
  const [tagIds, setTagIds] = useState<string[]>([])
  const [tagToAdd, setTagToAdd] = useState('')
  const [tagMatches, setTagMatches] = useState<{ key: string; ids: Set<string> }>()
  const [filterError, setFilterError] = useState('')
  const pageBusy = editing || restoring
  const navigationBusy = restoring || (v2 ? draft.saving : editing)
  const menuButton = useRef<HTMLButtonElement>(null)
  const filterKey = JSON.stringify([workspace, tagIds, tagRefresh])

  useEffect(() => {
    if (!active) return
    const controller = new AbortController()

    api.workspaces(controller.signal).then(spaces => {
      if (controller.signal.aborted) return
      setWorkspaces(spaces)
      setWorkspace(current => spaces.some(item => item.id === current) ? current
        : spaces.find(w => w.name === 'Principal')?.id
        || spaces[0]?.id || ''
      )
      if (!spaces.length) setLoading(false)
    }).catch(err => {
      if (!controller.signal.aborted) {
        setError(loadError(err, 'Não foi possível conectar à API.'))
        setLoading(false)
      }
    })

    return () => controller.abort()
  }, [active])

  useEffect(() => {
    setPages([])
    setSelected('')
    setPage(null)
    if (v2) {
      setTags([])
      setRelations({ references: [], backlinks: [] })
      setRevisions([])
      setSources([])
      setRevision(null)
      previewBaseline.current = null
      setConversationToOpen('')
      setEditing(false)
      setManaging(null)
    }
    setError('')
    setLoading(Boolean(workspace))
    setResults([])
    setWorkspaceTags([])
    setTagIds([])
    setTagToAdd('')
    setTagError('')
  }, [workspace])

  useEffect(() => {
    if (!active || !workspace) return
    const controller = new AbortController()

    api.pages(workspace, controller.signal).then(nodes => {
      if (controller.signal.aborted) return
      setPages(nodes)

      const root = nodes
        .filter(n => n.parent_id === null)
        .sort((a, b) => a.position - b.position)[0]

      setSelected(current => nodes.some(node => node.id === current) ? current : root?.id || nodes[0]?.id || '')
      if (!nodes.length) setLoading(false)
    }).catch(err => {
      if (!controller.signal.aborted) {
        setError(loadError(err, 'Não foi possível carregar as páginas.'))
        setLoading(false)
      }
    })

    return () => controller.abort()
  }, [active, workspace, treeRefresh])

  useEffect(() => {
    if (!active || !selected || editing) return

    const controller = new AbortController()

    setError('')
    if (page?.document_id !== selected) {
      setLoading(true)
      setPage(null)
      previewRevision(null)
      setTags([])
      setRelations({ references: [], backlinks: [] })
      setRevisions([])
      setSources([])
    }

    Promise.all([
      api.page(selected, controller.signal),
      api.tags(selected, controller.signal),
      api.references(selected, controller.signal),
      api.revisions(selected, controller.signal),
      api.sources(selected, controller.signal),
    ]).then(([p, t, r, h, s]) => {
      if (controller.signal.aborted) return
      setPage(p)
      setTags(t)
      setRelations(r)
      setRevisions(h)
      setSources(s)
      setLoading(false)
    }).catch(err => {
      if (!controller.signal.aborted) {
        setError(loadError(err, 'Não foi possível atualizar os dados da página.'))
        setLoading(false)
      }
    })

    return () => controller.abort()
  }, [active, selected, editing, refresh])

  useEffect(() => {
    if (!active) return
    if (!workspace || !query.trim()) {
      setResults([])
      setSearchError('')
      setSearching(false)
      return
    }

    const controller = new AbortController()

    setSearching(true)
    setSearchError('')
    setResults([])

    const timer = window.setTimeout(() => {
      api.search(workspace, query, controller.signal)
        .then(value => {
          if (!controller.signal.aborted) setResults(value)
        })
        .catch(err => {
          if (!controller.signal.aborted) {
            setSearchError(loadError(err, 'Pesquisa inválida ou indisponível.'))
          }
        })
        .finally(() => {
          if (!controller.signal.aborted) setSearching(false)
        })
    }, 350)

    return () => {
      window.clearTimeout(timer)
      controller.abort()
    }
  }, [active, workspace, query])

  useEffect(() => {
    if (!active || !workspace) return
    const controller = new AbortController()
    setTagError('')
    api.workspaceTags(workspace, controller.signal).then(items => {
      if (controller.signal.aborted) return
      setWorkspaceTags(items)
      setTagIds(current => current.every(id => items.some(tag => tag.id === id))
        ? current : current.filter(id => items.some(tag => tag.id === id)))
    }).catch(err => {
      if (!controller.signal.aborted) setTagError(loadError(err, 'Não foi possível carregar as tags.'))
    })
    return () => controller.abort()
  }, [active, workspace, tagRefresh])

  useEffect(() => {
    setFilterError('')
    if (!active || !workspace || tagIds.length === 0) return
    const controller = new AbortController()
    api.pagesByTags(workspace, tagIds, controller.signal).then(items => {
      if (!controller.signal.aborted) setTagMatches({ key: filterKey, ids: new Set(items.map(item => item.id)) })
    }).catch(err => {
      if (!controller.signal.aborted) setFilterError(loadError(err, 'Não foi possível filtrar as páginas.'))
    })
    return () => controller.abort()
  }, [active, workspace, tagIds, filterKey])

  function confirmLeavingDraft() {
    return !draft.saving && (
      !editing || !draft.dirty ||
      window.confirm('Descartar alterações não salvas?')
    )
  }

  function leavePage() {
    if (navigationBusy || !confirmLeavingDraft()) return false
    setEditing(false)
    return true
  }

  function changeView(next: typeof view) {
    if (view !== next && !leavePage()) return
    if (next === 'conversations') setConversationToOpen('')
    setView(next)
    setSidebar(false)
  }

  function openConversation(id: string) {
    if (!leavePage()) return
    setPageAction(null)
    setConversationToOpen(id)
    setView('conversations')
    setSidebar(false)
  }

  useEffect(() => {
    if (pageToOpen && pages.some(n => n.id === pageToOpen)) {
      setSelected(pageToOpen)
      setPageToOpen('')
    }
  }, [pages, pageToOpen])

  function selectPage(id: string) {
    if (editing && view === 'pages' && selected === id) return false
    if (!leavePage()) return false
    setPageAction(null)
    setView('pages')
    if (selected !== id) setLoading(true)
    setSelected(id)
    previewRevision(null)
    setSidebar(false)
    return true
  }

  function previewRevision(value: Revision | null) {
    previewBaseline.current = value ? page : null
    setRevision(value)
    setRestoreError('')
  }

  function updatePage(updated: Page) {
    setPage(updated)
    setPages(old => old.map(node =>
      node.id === updated.document_id ? { ...node, title: updated.title } : node
    ))
  }

  async function restorePreview() {
    if (!active || !page || !revision || restorePending.current) return

    const baseline = previewBaseline.current

    if (
      !baseline ||
      baseline.document_id !== page.document_id ||
      baseline.revision !== page.revision ||
      baseline.generation !== page.generation
    ) {
      setRestoreError('A página mudou. Cancele a prévia e recarregue o histórico.')
      return
    }

    if (!confirmRevisionRestore(baseline, revision)) return

    restorePending.current = true
    setRestoring(true)
    setRestoreError('')
    try {
      updatePage(await restorePageRevision(
        baseline, revision, v2 ? request : undefined
      ))
      previewRevision(null)
      setRefresh(old => old + 1)
    } catch (err) {
      setRestoreError(err instanceof Error ? err.message : 'Não foi possível restaurar a revisão.')
    } finally {
      restorePending.current = false
      setRestoring(false)
    }
  }

  useEffect(() => {
    if (!pageAction || view !== 'pages' || loading || page?.document_id !== pageAction.id) return
    setPageAction(null)
    if (pageAction.action === 'edit') setEditing(true)
    else if (pageAction.action === 'child') setCreating({ kind: 'page', child: true })
    else setManaging(pageAction.action)
  }, [pageAction, view, loading, page])

  function openWorkspace(id: string) {
    if (v2) {
      if (editing && workspace === id && view === 'pages') return
      if (!leavePage()) return
    }
    setPageAction(null)
    setPageToOpen('')
    setQuery('')
    setView('pages')
    setWorkspace(id)
    setSidebar(false)
  }

  function workspaceMenu(target: Workspace) {
    if (v2 && target.role === 'viewer') return null

    const owner = !v2 || target.role === 'owner'

    const open = (operation: WorkspaceOperation) => setWorkspaceAction({ target, operation })
    return <ContextMenu label={`Ações do workspace ${target.name}`} disabled={!session || pageBusy}
      actions={[
        ...(owner ? [
          { label: 'Renomear', run: () => open('rename') },
        ] : []),
        { label: 'Criar página', run: () => {
          openWorkspace(target.id)
          setCreating({ kind: 'page', root: true })
        } },
        ...(owner && workspaces.filter(
          item => !v2 || item.role === 'owner'
        ).length > 1 ? [
          { label: 'Mover página existente', run: () => open('transfer') }
        ] : []),
        { label: 'Abrir lixeira', run: () => {
          openWorkspace(target.id)
          setManaging('trash')
        } },
        ...(owner ? [
          { label: v2 ? 'Excluir workspace' : 'Excluir workspace vazio', run: () => open('delete') },
        ] : []),
      ]} />
  }

  function pageMenu(node: { id: string; title: string }) {
    if (!canEdit) return null
    const actions: [string, Tab | 'edit' | 'child'][] = [
      ['Editar', 'edit'], ['Criar subpágina', 'child'], ['Mover', 'move'], ['Ordenar', 'order'],
      ['Gerenciar tags', 'tags'], ['Gerenciar referências', 'links'], ['Associar projeto', 'project'],
      ['Gerenciar conversas de origem', 'sources'], ['Histórico de revisões', 'history'],
      ['Enviar à lixeira', 'discard'],
    ]
    return <ContextMenu label={`Ações da página ${node.title}`} disabled={!session || pageBusy || loading}
      actions={actions.map(([label, action]) => ({ label, run: () => {
        selectPage(node.id)
        setPageAction({ id: node.id, action })
      } }))} />
  }

  useEffect(() => {
    if (!active) return
    const shortcut = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        document.getElementById('global-search')?.focus()
      }
    }

    window.addEventListener('keydown', shortcut)
    return () => window.removeEventListener('keydown', shortcut)
  }, [active])

  const currentWorkspace =
    workspaces.find(w => w.id === workspace)

  const workspaceName =
    currentWorkspace?.name || 'Workspace'

  const canEdit = !v2 ||
    currentWorkspace?.role === 'owner' ||
    currentWorkspace?.role === 'editor'

  const canOwn = !v2 ||
    currentWorkspace?.role === 'owner'

  const environment = session?.environment.toUpperCase() || 'OFFLINE'

  const mobileMenu = (
    <button
      ref={menuButton}
      className="mobile-menu"
      aria-label="Alternar navegação"
      aria-expanded={sidebar}
      aria-controls="app-sidebar"
      onClick={() => setSidebar(!sidebar)}
    >
      {sidebar ? <X size={20} /> : <Menu size={20} />}
    </button>
  )

  const matching = tagIds.length && tagMatches?.key === filterKey ? tagMatches.ids : undefined

  return (
    <KnowledgeScope workspace={currentWorkspace}>
    <div className="app-shell">

      {managing && (
        <ManageDialog
          active={active}
          workspace={workspace}
          page={managing === 'trash' ? null : page}
          tab={managing}
          onPreview={previewRevision}
          onTagsChanged={(linked, available) => {
            setTags(linked)
            setWorkspaceTags(available)
            setTagRefresh(old => old + 1)
          }}
          tags={tags}
          relations={relations}
          revisions={revisions}
          onClose={() => setManaging(null)}
          onChanged={async preferred => {
            const nodes = await api.pages(workspace)

            setPages(nodes)
            setTagRefresh(old => old + 1)
            previewRevision(null)
            setQuery('')

            const next =
              nodes.find(n => n.id === preferred)?.id
              || nodes.find(n => n.id === selected)?.id
              || nodes.find(n => n.parent_id === null)?.id
              || nodes[0]?.id
              || ''

            if (!next) {
              setPage(null)
              setLoading(false)
              setTags([])
              setRelations({ references: [], backlinks: [] })
              setRevisions([])
              setSources([])
            }

            if (next === selected && next) {
              setRefresh(old => old + 1)
            }

            setSelected(next)
          }}
        />
      )}

      {workspaceAction && (
        <WorkspaceDialog active={active} workspace={workspaceAction.target} operation={workspaceAction.operation}
          others={workspaces.filter(item =>
            item.id !== workspaceAction.target.id &&
            (!v2 || item.role === 'owner')
          )}
          onClose={() => setWorkspaceAction(null)}
          onChanged={(item, deleted) => {
            const next = workspaces.flatMap(old => old.id === item.id ? (deleted ? [] : [item]) : [old])
              .sort((a, b) => a.name.localeCompare(b.name, 'pt-BR'))
            setWorkspaces(next)
            if (deleted && workspace === item.id) openWorkspace(next[0]?.id || '')
          }}
          onTransfer={moved => {
            openWorkspace(moved.workspace_id)
            setPageToOpen(moved.document_id)
            setTreeRefresh(old => old + 1)
          }}
        />
      )}

      {showWorkspaceTrash && (
        <WorkspaceTrashDialog onClose={() => setShowWorkspaceTrash(false)}
          onRestored={async () => {
            const updated = await api.workspaces()
            setWorkspaces(updated)
            if (!workspace) openWorkspace(updated[0]?.id || '')
          }} />
      )}

      {creating && (
        <CreateDialog
          active={active}
          kind={creating.kind}
          workspace={workspace}
          workspaceName={workspaceName}
          parentId={creating.root ? '' : page?.document_id || ''}
          initialChild={creating.child}
          parentTitle={page?.title || ''}
          onClose={() => setCreating(null)}
          onWorkspace={created => {
            setWorkspaces(old => [...old, created].sort(
              (a, b) => a.name.localeCompare(b.name, 'pt-BR')
            ))
            openWorkspace(created.id)
          }}
          onPage={async created => {
            const nodes = await api.pages(workspace)
            setPages(nodes)
            setQuery('')
            selectPage(created.document_id)
          }}
        />
      )}

      <aside id="app-sidebar" className={`sidebar ${sidebar ? 'sidebar-open' : ''}`}
        onKeyDown={event => {
          if (event.key === 'Escape' && sidebar) {
            setSidebar(false)
            menuButton.current?.focus()
          }
        }}>
        <div className="sidebar-content">
        <div className="brand">
          {!logoFailed && (
            <img
              src="/branding/villaz-logo.png"
              alt="Logo oficial VillaZ"
              onError={() => setLogoFailed(true)}
            />
          )}
          <div>
            <strong>VillaZ</strong>
            <span>KNOWLEDGE</span>
          </div>
        </div>

        <div className="hud-divider" />

        <div className="section-label">NAVEGAÇÃO</div>

        <nav className="workspace-list">
          <button
            className={`workspace-item ${view === 'pages' ? 'active' : ''}`}
            disabled={navigationBusy}
            onClick={() => changeView('pages')}
          >
            <BookOpen size={17} /> Páginas
          </button>

          <button
            className={`workspace-item ${view === 'projects' ? 'active' : ''}`}
            disabled={navigationBusy}
            onClick={() => changeView('projects')}
          >
            <FolderKanban size={17} /> Projetos
          </button>

          <button
            className={`workspace-item ${view === 'conversations' ? 'active' : ''}`}
            disabled={navigationBusy}
            onClick={() => changeView('conversations')}
          >
            <MessageSquare size={17} /> Conversas
          </button>

          <button
            className="workspace-item"
            disabled={pageBusy || !active || !workspace || !canEdit}
            title={`Lixeira: ${workspaceName}`}
            onClick={() => {
              setView('pages')
              setSidebar(false)
              setManaging('trash')
            }}
          >
            <Trash2 size={17} /> Lixeira
          </button>
        </nav>

        <div className="hud-divider" />

        <div className="section-label">
          <Layers size={15} /> WORKSPACES
          <button
            className="section-add"
            aria-label="Criar workspace"
            title="Criar workspace"
            disabled={pageBusy || !session}
            onClick={() => setCreating({ kind: 'workspace' })}
          >
            <Plus size={17} />
          </button>
        </div>

        <nav className="workspace-list" aria-label="Workspaces">
          {workspaces.map(w => (
            <div className="context-row" key={w.id}>
              <button className={`workspace-item ${workspace === w.id ? 'active' : ''}`}
                disabled={navigationBusy} onClick={() => openWorkspace(w.id)}>
                <Folder size={17} />
                <span>{w.name}{v2 && (
                  <small className="muted"> · {w.role}</small>
                )}</span>
              </button>
              {workspaceMenu(w)}
            </div>
          ))}
        </nav>
        {v2 && <button className="hud-button" disabled={!active || pageBusy}
          onClick={() => setShowWorkspaceTrash(true)}>Workspaces excluídos</button>}

        <div className="hud-divider" />

        <div className="section-label">
          <BookOpen size={15} /> PÁGINAS
          <button
            className="section-add"
            aria-label="Criar página"
            title="Criar página ou subpágina"
            disabled={pageBusy || !workspace || loading || !canEdit}
            onClick={() => setCreating({ kind: 'page' })}
          >
            <Plus size={17} />
          </button>
        </div>

        {(workspaceTags.length > 0 || tagIds.length > 0) && (
          <div className="page-tag-filters">
            <select aria-label="Filtrar páginas por tag" className="manage-select"
              value={tagToAdd} disabled={editing || tagIds.length === 50}
              onChange={event => setTagToAdd(event.target.value)}>
              <option value="">Selecionar tag</option>
              {workspaceTags.filter(tag => !tagIds.includes(tag.id)).map(tag =>
                <option key={tag.id} value={tag.id}>{tag.name}</option>
              )}
            </select>
            <button className="hud-button" disabled={editing || !tagToAdd || tagIds.length === 50}
              onClick={() => {
                setTagIds(current => [...current, tagToAdd])
                setTagToAdd('')
              }}>Adicionar filtro</button>
            {tagIds.length > 0 && (
              <div className="tag-list">
                {workspaceTags.filter(tag => tagIds.includes(tag.id)).map(tag => (
                  <button className="tag" key={tag.id} aria-label={`Remover filtro ${tag.name}`}
                    disabled={editing} onClick={() => setTagIds(current => current.filter(id => id !== tag.id))}>
                    {tag.name} <X size={12} />
                  </button>
                ))}
                <button className="hud-button" disabled={editing} onClick={() => setTagIds([])}>Limpar filtros</button>
              </div>
            )}
          </div>
        )}
        {(tagError || filterError) && (
          <p className="muted small" role="alert">
            {tagError || filterError}{' '}
            <button className="text-button" onClick={() => setTagRefresh(old => old + 1)}>Tentar novamente</button>
          </p>
        )}
        <nav className="tree" aria-label="Árvore de páginas">
          {(tagIds.length === 0 || matching) && (
            <Tree
              key={workspace}
              nodes={matching ? withAncestors(pages, matching) : pages}
              selected={selected}
              onSelect={selectPage}
              selectionDisabled={restoring || (v2 && draft.saving)}
              matching={matching}
              renderMenu={pageMenu}
            />
          )}
          {!!tagIds.length && !matching && !filterError && (
            <p className="muted small" role="status">Filtrando páginas…</p>
          )}
          {matching?.size === 0 && (
            <p className="muted small" role="status">Nenhuma página corresponde aos filtros.</p>
          )}
          {!tagIds.length && !pages.length && !loading && (
            <p className="muted small">Nenhuma página neste workspace.</p>
          )}
        </nav>
        </div>

        <footer className="sidebar-footer">
          {identityName && (
            <div className="muted small">{identityName}</div>
          )}
          {onAccount && (
            <button className="hud-button" disabled={navigationBusy} onClick={() => {
              if (confirmLeavingDraft()) onAccount()
            }}>Minha conta</button>
          )}
          <div className="system-status">
            <Activity size={16} />
            {session ? 'API CONECTADA' : 'API INDISPONÍVEL'}
          </div>
          <div className="muted small">LOCAL-FIRST // SQLite {session?.schema_version || '—'}</div>
          <div className="environment">{environment}</div>
          <button className="hud-button" disabled={loggingOut || (v2 && draft.saving)} onClick={() => {
            const confirmed = v2 ? confirmLeavingDraft()
              : !editing || window.confirm('Sair e descartar alterações não salvas?')
            if (confirmed) onLogout()
          }}>
            <LogOut size={15} /> {loggingOut ? 'Saindo…' : 'Sair'}
          </button>
        </footer>
      </aside>

      <main className="main-area">
        {active && logoutError && <div className="error-panel" role="alert">{logoutError}</div>}

        {view !== 'pages' ? (
          <Library
            key={`${view}-${conversationToOpen}-${v2 ? workspace : ''}`}
            active={active}
            view={view}
            navigation={mobileMenu}
            initialConversation={conversationToOpen}
            workspaces={v2
              ? workspaces.filter(item => item.id === workspace)
              : workspaces}
            onOpenConversation={openConversation}
            onOpenPage={(ws, id) => {
              setPageToOpen(id)
              setWorkspace(ws)
              setView('pages')
            }}
          />
        ) : (
          <>

        <header className="topbar">
          <ThemeSwitcher />

          {mobileMenu}

          <div className="search-box">
            <Search size={19} />
            <input
              id="global-search"
              aria-label="Pesquisar páginas no workspace"
              placeholder="Pesquisar neste workspace..."
              value={query}
              onChange={e => setQuery(e.target.value)}
            />
            {query ? (
              <button aria-label="Limpar pesquisa" onClick={() => setQuery('')}>
                <X size={16} />
              </button>
            ) : <kbd>CTRL K</kbd>}
          </div>

          <span className={`status-pill ${session ? 'online' : ''}`}>
            <span className="status-dot" /> {environment}
          </span>

        </header>

        {query.trim() && (
          <Panel title="RESULTADOS DA PESQUISA" icon={<Search size={16} />}>
            {searching && <p className="muted">Pesquisando...</p>}
            {searchError && <p role="alert">{searchError}</p>}
            {!searching && !searchError && !results.length && (
              <p className="muted">Nenhuma página encontrada.</p>
            )}
            {results.map(result => (
              <button
                className="search-result"
                key={result.id}
                disabled={restoring || (v2 && draft.saving)}
                onClick={() => {
                  if (selectPage(result.id) || !v2) setQuery('')
                }}
              >
                <strong>{result.title}</strong>
                <span>{result.excerpt}</span>
              </button>
            ))}
          </Panel>
        )}

        {error && (
          <div className="error-panel" role="alert">
            <AlertCircle size={20} />
            {error}
            <button onClick={() => {
              if (selected) setRefresh(old => old + 1)
              else window.location.reload()
            }}>Tentar novamente</button>
          </div>
        )}

        {loading && <div className="loading">CARREGANDO KNOWLEDGE CORE...</div>}

        {!loading && !page && !error && (
          <section className="hud-panel workspace-empty">
            <BookOpen size={32} />
            <h1>{workspace ? workspaceName : 'Nenhum workspace'}</h1>
            <p className="muted">{workspace ? 'Este workspace ainda não tem páginas ativas.' : 'Crie um workspace para organizar suas páginas.'}</p>
            <div className="editor-controls">
              <button className="hud-button primary"
                disabled={!active || Boolean(workspace && !canEdit)}
                onClick={() => setCreating(
                workspace ? { kind: 'page', root: true } : { kind: 'workspace' }
              )}><Plus size={16} /> {workspace ? 'Criar página' : 'Criar workspace'}</button>
              {workspace && canOwn && workspaces.filter(
                item => !v2 || item.role === 'owner'
              ).length > 1 && (
                <button className="hud-button" disabled={!active} onClick={() => {
                  const target = workspaces.find(item => item.id === workspace)
                  if (target) setWorkspaceAction({ target, operation: 'transfer' })
                }}>Mover página existente</button>
              )}
              {workspace && canEdit && <button className="hud-button" disabled={!active}
                onClick={() => setManaging('trash')}>Abrir lixeira</button>}
            </div>
          </section>
        )}

        {!loading && page?.document_id === selected && (
          <>
            <section className="page-header">
              <div className="breadcrumbs">
                <Folder size={15} />
                {workspaceName}
                <ChevronRight size={14} />
                {page.title}
                {pageMenu({ id: page.document_id, title: page.title })}
              </div>

              <div className="page-title">
                <div className="page-icon"><FileText size={29} /></div>
                <div>
                  <h1>{page.title}</h1>
                  <span className="muted">KNOWLEDGE NODE // REV {page.revision}</span>
                </div>
              </div>

              <div className="tag-list">
                {tags.map(t => <span className="tag" key={t.id}># {t.name}</span>)}
              </div>

              <div className="hud-divider" />
            </section>

            <div className="content-grid">
              {editing ? (
                <Editor
                  key={selected}
                  page={page}
                  onDraftState={v2 ? setDraft : undefined}
                  onSaved={saved => {
                    updatePage(saved)
                    setEditing(false)
                  }}
                  onCancel={() => {
                    setEditing(false)
                  }}
                />
              ) : (

              <section className="document-panel hud-panel">
                <header className={`panel-heading${revision ? ' revision-preview-heading' : ''}`}>
                  {revision ? (
                    <>
                      <span className="revision-preview-title">
                        <BookOpen size={17} /> VISUALIZAÇÃO DA REVISÃO {revision.revision}
                      </span>
                      <div className="revision-preview-actions">
                        <button className="hud-button" disabled={restoring} onClick={() => previewRevision(null)}>
                          Cancelar
                        </button>
                        <button className="hud-button primary"
                          disabled={restoring || !canOwn}
                          onClick={() => void restorePreview()}>
                          {restoring ? 'Restaurando…' : 'Restaurar revisão'}
                        </button>
                      </div>
                    </>
                  ) : (
                    <>
                      <BookOpen size={17} /> CONTEÚDO DA PÁGINA
                      <button className="text-button hud-button primary"
                        disabled={!canEdit}
                        onClick={() => setEditing(true)}>
                        Editar página
                      </button>
                    </>
                  )}
                </header>

                {revision && restoreError && <p className="error-panel" role="alert">{restoreError}</p>}
                <MarkdownContent content={revision?.content ?? page.content} />

                <footer className="document-footer">
                  <ShieldCheck size={15} /> MODO LEITURA
                </footer>
              </section>
              )}

              <aside className="inspector">

                <Panel title="INFORMAÇÕES" icon={<Activity size={16} />}>
                  <div className="metadata">
                    <span>Status</span><strong className="success">Ativa</strong>
                    <span>Revisão</span><strong>{page.revision}</strong>
                    <span>Workspace</span><strong>{workspaceName}</strong>
                  </div>
                </Panel>

                <Panel title="TAGS" icon={<Tag size={16} />}>
                  <div className="tag-list">
                    {tags.length
                      ? tags.map(t => <span className="tag" key={t.id}># {t.name}</span>)
                      : <span className="muted">Nenhuma tag.</span>}
                  </div>
                </Panel>

                <Panel title="REFERÊNCIAS" icon={<Link2 size={16} />}>
                  {relations.references.length ? relations.references.map(r => (
                    <button className="linked-item" key={r.id} disabled={restoring} onClick={() => selectPage(r.id)}>
                      <FileText size={15} /> <span>{r.title}</span> <ArrowUpRight size={13} />
                    </button>
                  )) : <p className="muted">Nenhuma referência.</p>}
                </Panel>

                <Panel title="BACKLINKS" icon={<Link2 size={16} />}>
                  {relations.backlinks.length ? relations.backlinks.map(r => (
                    <button className="linked-item" key={r.id} disabled={restoring} onClick={() => selectPage(r.id)}>
                      <FileText size={15} /> <span>{r.title}</span> <ArrowUpRight size={13} />
                    </button>
                  )) : <p className="muted">Nenhum backlink.</p>}
                </Panel>

                <Panel title="CONVERSAS DE ORIGEM" icon={<MessageSquare size={16} />}>
                  {sources.length ? sources.map(s => (
                    <button
                      key={s.id}
                      className="linked-item"
                      disabled={navigationBusy}
                      onClick={() => openConversation(s.id)}
                    >
                      <MessageSquare size={14} />
                      <span>{s.title || 'Conversa sem título'}</span>
                      <ArrowUpRight size={13} />
                    </button>
                  )) : <p className="muted">Nenhuma conversa vinculada.</p>}
                </Panel>

                <Panel title="HISTÓRICO" icon={<History size={16} />}>
                  {[...revisions].reverse().map(r => (
                    <button
                      className={`linked-item ${revision?.revision === r.revision ? 'active-revision' : ''}`}
                      key={r.revision}
                      disabled={pageBusy}
                      onClick={() => previewRevision(r)}
                    >
                      <History size={15} />
                      <span>Revisão {r.revision}</span>
                      {r.revision === page.revision && <small>ATUAL</small>}
                    </button>
                  ))}
                </Panel>

              </aside>
            </div>
          </>
        )}

                  </>
        )}

        <footer className="main-footer">
          VILLAZ KNOWLEDGE // CYBER HUD
          <span>API {v2 ? 'V2' : 'V1'} · SCHEMA {session?.schema_version || '—'}</span>
        </footer>

      </main>
    </div>
    </KnowledgeScope>
  )
}
