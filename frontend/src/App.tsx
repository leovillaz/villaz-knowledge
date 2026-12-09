import ApplicationShell, { NotebookHeader, NotebookStatus } from './design-system/ApplicationShell'
import PixelIcon from './design-system/PixelIcon'
import { useRuntime } from './RuntimeMetadata'
import { KnowledgeScope } from './KnowledgeContext'
import { useKnowledgeApi } from './KnowledgeContext'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import {
  Activity, BookOpen, ChevronRight,
  ArrowUpRight, AlertCircle, X,
} from 'lucide-react'
import KnowledgeMarkdown from './KnowledgeMarkdown'
import Editor, { type DraftState } from './Editor'
import CreateDialog from './CreateDialog'
import ManageDialog, { type Tab } from './ManageDialog'
import ContextMenu from './ContextMenu'
import WorkspaceDialog, { type WorkspaceOperation } from './WorkspaceDialog'
import TrashView from './TrashView'
import IdentityHeading from './IdentityHeading'
import AccountShellV2 from './AccountShellV2'
import AdminPanelV2 from './AdminPanelV2'
import Library from './Library'
import WorkspaceHome from './WorkspaceHome'
import WorkspaceSharingV2 from './WorkspaceSharingV2'
import AuditPanelV2 from './AuditPanelV2'
import { confirmRevisionRestore, restorePageRevision } from './mutations'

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
  className,
  children,
}: {
  title: string
  icon?: ReactNode
  className?: string
  children: ReactNode
}) {
  return (
    <section className={className ? `hud-panel ${className}` : "hud-panel"}>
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
                  aria-label={`${open ? 'Recolher' : 'Expandir'} ${node.title}`}
                  aria-expanded={open}
                  onClick={() => setCollapsed(old =>
                    open ? [...old, node.id] : old.filter(id => id !== node.id)
                  )}
                >
                  <PixelIcon name={open ? "expand" : "expandRight"} size={14} />
                </button>
              ) : <span className="tree-spacer" />}

              <button
                className="tree-label"
                aria-current={selected === node.id ? 'page' : undefined}
                disabled={selectionDisabled}
                onClick={() => onSelect(node.id)}
                title={node.title}
              >
                <PixelIcon name="page" size={15} />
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

function pageAncestors(pages: PageNode[], page: Page) {
  const byId = new Map(pages.map(item => [item.id, item]))
  const chain: PageNode[] = []
  const visited = new Set([page.document_id])
  let parent = page.parent_id
  while (parent && !visited.has(parent)) {
    const node = byId.get(parent)
    if (!node) break
    chain.unshift(node)
    visited.add(node.id)
    parent = node.parent_id
  }
  return chain
}

const noPages: PageNode[] = []
const dateFormat = new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short' })

function loadError(error: unknown, fallback: string) {
  return error instanceof ApiError && error.status === 403 ? error.message : fallback
}

export default function App({
  session, onLogout, loggingOut, logoutError,
  identityName, onPasswordChanged,
}: {
  session: Session | null
  onLogout: () => void
  loggingOut: boolean
  logoutError: string
  identityName?: string
  onPasswordChanged?: () => void
}) {
  const active = session !== null
  const { api, request, v2, client } = useKnowledgeApi()
  const runtime = useRuntime()
  const [workspaces, setWorkspaces] = useState<Workspace[]>([])
  const [workspace, setWorkspace] = useState('')
  const [index, setIndex] = useState<{ workspace: string; pages: PageNode[]; error?: string }>()
  const [workspaceLoading, setWorkspaceLoading] = useState(true)
  const [workspaceError, setWorkspaceError] = useState('')
  const currentIndex = index?.workspace === workspace ? index : undefined
  const pages = currentIndex?.pages ?? noPages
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
  const [searchRetry, setSearchRetry] = useState(0)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [sidebar, setSidebar] = useState(false)
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false)
  const [inspectorOpen, setInspectorOpen] = useState(true)
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState<DraftState>({ dirty: false, saving: false })
  const [view, setView] =
    useState<'home' | 'pages' | 'projects' | 'conversations'>('home')
  const [area, setArea] = useState<'account' | 'sharing' | 'admin' | 'workspace-audit' | 'trash' | 'workspace-trash' | null>(null)
  const [identityBusy, setIdentityBusy] = useState(false)
  const [displayName, setDisplayName] = useState(identityName)
  const [projectToOpen, setProjectToOpen] = useState<string | null>(null)
  const [conversationToOpen, setConversationToOpen] = useState('')
  const [pageToOpen, setPageToOpen] = useState('')
  const [managing, setManaging] = useState<Tab | null>(null)
  const [workspaceAction, setWorkspaceAction] = useState<{
    target: Workspace; operation: WorkspaceOperation
  } | null>(null)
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
  const pageBusy = identityBusy || editing || restoring
  const navigationBusy = identityBusy || restoring || (v2 ? draft.saving : editing)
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
      setWorkspaceLoading(false)
    }).catch(err => {
      if (!controller.signal.aborted) {
        setWorkspaceError(loadError(err, 'Não foi possível conectar à API.'))
        setWorkspaceLoading(false)
      }
    })

    return () => controller.abort()
  }, [active])

  useEffect(() => {
    document.getElementById('notebook-main')?.scrollTo?.({ top: 0 })
  }, [area, view, selected, workspace])

  useEffect(() => {
    setIndex(undefined)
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
    setLoading(false)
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
      setIndex({ workspace, pages: nodes })
    }).catch(err => {
      if (!controller.signal.aborted) {
        setIndex({ workspace, pages: [], error: loadError(err, 'Não foi possível carregar as páginas.') })
      }
    })

    return () => controller.abort()
  }, [active, workspace, treeRefresh])

  useEffect(() => {
    if (!active || view !== 'pages' || !selected || editing) return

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
  }, [active, view, selected, editing, refresh])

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
  }, [active, workspace, query, searchRetry])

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

  function showArea(next: NonNullable<typeof area>) {
    if (navigationBusy) return
    setQuery('')
    setArea(next)
    setSidebar(false)
  }

  function changeView(next: typeof view) {
    if (navigationBusy || (view !== next && !leavePage())) return
    if (next === 'conversations') setConversationToOpen('')
    if (next === 'projects') setProjectToOpen(null)
    setView(next)
    setArea(null)
    setSidebar(false)
  }

  function openConversation(id: string) {
    if (!leavePage()) return
    setPageAction(null)
    setConversationToOpen(id)
    setView('conversations')
    setArea(null)
    setSidebar(false)
  }

  useEffect(() => {
    if (!pageToOpen || !currentIndex || currentIndex.error) return
    if (pages.some(node => node.id === pageToOpen)) selectPage(pageToOpen)
    setPageToOpen('')
  }, [currentIndex, pageToOpen])

  function selectPage(id: string) {
    if (navigationBusy) return false
    if (editing && view === 'pages' && selected === id) {
      if (!area) return false
      setArea(null)
      setSidebar(false)
      return true
    }
    if (!leavePage()) return false
    setArea(null)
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
    setIndex(current => current?.workspace === workspace ? {
      ...current, pages: current.pages.map(node =>
        node.id === updated.document_id ? { ...node, title: updated.title } : node
      ),
    } : current)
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

  function openWorkspace(id: string, next: typeof area = null) {
    if (identityBusy) return
    if (v2) {
      if (editing && workspace === id && view === 'pages') return
      if (!leavePage()) return
    }
    setPageAction(null)
    setPageToOpen('')
    setQuery('')
    setView('home')
    setArea(next)
    setWorkspace(id)
    setSidebar(false)
    return true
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
        ...(v2 && owner ? [{
          label: 'Auditoria do workspace',
          run: () => showArea('workspace-audit'),
        }] : []),
        { label: 'Abrir lixeira', run: () => showArea('trash') },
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
        if (selectPage(node.id)) setPageAction({ id: node.id, action })
      } }))} />
  }

  useEffect(() => {
    if (!active) return
    const shortcut = (event: KeyboardEvent) => {
      if (event.defaultPrevented || !(event.ctrlKey || event.metaKey)
        || event.key.toLowerCase() !== 'k' || document.querySelector('dialog[open]')) return
      event.preventDefault()
      document.getElementById('global-search')?.focus()
    }

    window.addEventListener('keydown', shortcut)
    return () => window.removeEventListener('keydown', shortcut)
  }, [active])

  const currentWorkspace =
    workspaces.find(w => w.id === workspace)

  const workspaceName =
    currentWorkspace?.name || 'Workspace'
  const updatedAt = page ? Date.parse(page.updated_at) : NaN

  const canEdit = !v2 ||
    currentWorkspace?.role === 'owner' ||
    currentWorkspace?.role === 'editor'

  const canOwn = !v2 ||
    currentWorkspace?.role === 'owner'
  const canAdmin = client?.active && client.session.global_role === 'administrator'
    && !client.session.must_change_password

  const mobileMenu = (
    <button
      ref={menuButton}
      className="mobile-menu"
      aria-label="Alternar navegação"
      aria-expanded={sidebar}
      aria-controls="app-sidebar"
      onClick={() => setSidebar(open => !open)}
    >
      {sidebar ? <X size={18} /> : <PixelIcon name="sidebar" size={18} />}
    </button>
  )

  const matching = tagIds.length && tagMatches?.key === filterKey ? tagMatches.ids : undefined

  return (
    <KnowledgeScope workspace={currentWorkspace}>
      {managing && (
        <ManageDialog
          active={active}
          workspace={workspace}
          page={page}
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

            setIndex({ workspace, pages: nodes })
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
              setView('home')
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
            setIndex(undefined)
            setPageToOpen(moved.document_id)
            setTreeRefresh(old => old + 1)
          }}
        />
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
            setIndex({ workspace, pages: nodes })
            setQuery('')
            selectPage(created.document_id)
          }}
        />
      )}

      <ApplicationShell
        collapsed={sidebarCollapsed}
        mainClassName={area ? 'notebook-identity' : undefined}
        header={
          <NotebookHeader
            navigation={<>
              <button type="button" className="desktop-menu"
                aria-label={sidebarCollapsed ? 'Expandir navegação' : 'Recolher navegação'}
                aria-expanded={!sidebarCollapsed} aria-controls="app-sidebar"
                onClick={() => setSidebarCollapsed(value => !value)}>
                <PixelIcon name="sidebar" size={18} />
              </button>
              {mobileMenu}
            </>}
            search={{ query, onChange: value => {
              if (!query.trim() && value.trim()) document.getElementById('notebook-main')?.scrollTo?.({ top: 0 })
              setQuery(value)
            } }}
            identityName={displayName}
            onAccount={client ? () => showArea('account') : undefined}
            onLogout={() => {
              const confirmed = v2 ? confirmLeavingDraft()
                : !editing || window.confirm('Sair e descartar alterações não salvas?')
              if (confirmed) onLogout()
            }}
            accountDisabled={navigationBusy}
            logoutDisabled={v2 && (draft.saving || (area === 'account' && identityBusy))}
            loggingOut={loggingOut}
          />
        }
        status={<NotebookStatus apiVersion={v2 ? 2 : 1}
          environment={(v2 ? runtime : session)?.environment}
          schemaVersion={(v2 ? runtime : session)?.schema_version}
          workspace={currentWorkspace?.name} />}
        sidebar={
          <aside id="app-sidebar" aria-label="Navegação do Notebook"
            className={`sidebar ${sidebar ? 'sidebar-open' : ''}`}
            onKeyDown={event => {
              if (event.key === 'Escape' && sidebar) {
                setSidebar(false)
                menuButton.current?.focus()
              }
            }}>
            <div className="sidebar-content">
              <div className="sidebar-workspaces">
                <label className="sidebar-workspace-label" htmlFor="notebook-workspace">Workspace</label>
                <div className="sidebar-workspace-selector">
                  <div className="sidebar-workspace-select">
                    <PixelIcon name="workspace" />
                    <select id="notebook-workspace" value={workspace}
                      onChange={event => openWorkspace(event.target.value, area === 'workspace-audit' ? null : area)}
                      disabled={navigationBusy || !workspaces.length}>
                      {!workspace && <option value="">Nenhum workspace</option>}
                      {workspaces.map(item => (
                        <option key={item.id} value={item.id}>{item.name}</option>
                      ))}
                    </select>
                  </div>
                  {currentWorkspace && workspaceMenu(currentWorkspace)}
                  <button type="button" className="section-add"
                    aria-label="Criar workspace" title="Criar workspace" disabled={pageBusy || !session}
                    onClick={() => setCreating({ kind: 'workspace' })}>
                    <PixelIcon name="add" />
                  </button>
                </div>
              </div>

              <nav className="workspace-list" aria-label="Funcionalidades">
                <button
                  className={`workspace-item ${!area && view === 'home' ? 'active' : ''}`}
                  aria-current={!area && view === 'home' ? 'page' : undefined}
                  disabled={navigationBusy}
                  onClick={() => changeView('home')}
                >
                  <PixelIcon name="home" size={17} /> Início
                </button>

                <button type="button" className="workspace-item"
                  onClick={() => document.getElementById('global-search')?.focus()}>
                  <PixelIcon name="search" size={17} /> Pesquisa
                </button>

                <button
                  className={`workspace-item ${!area && view === 'conversations' ? 'active' : ''}`}
                  aria-current={!area && view === 'conversations' ? 'page' : undefined}
                  disabled={navigationBusy}
                  onClick={() => changeView('conversations')}
                >
                  <PixelIcon name="conversation" size={17} /> Conversas
                </button>

                <button
                  className={`workspace-item ${!area && view === 'projects' ? 'active' : ''}`}
                  aria-current={!area && view === 'projects' ? 'page' : undefined}
                  disabled={navigationBusy}
                  onClick={() => changeView('projects')}
                >
                  <PixelIcon name="projects" size={17} /> Projetos
                </button>

              </nav>

              <div className="sidebar-divider" />

              <div className="section-label">
                <PixelIcon name="page" size={15} /> PÁGINAS
                <button
                  className="section-add"
                  aria-label="Criar página"
                  title="Criar página ou subpágina"
                  disabled={pageBusy || !workspace || loading || !canEdit}
                  onClick={() => setCreating({ kind: 'page' })}
                >
                  <PixelIcon name="add" size={17} />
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
                    selected={!area && view === 'pages' ? selected : ''}
                    onSelect={selectPage}
                    selectionDisabled={identityBusy || restoring || (v2 && draft.saving)}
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
                {!tagIds.length && !pages.length && currentIndex && !currentIndex.error && (
                  <p className="muted small">Nenhuma página neste workspace.</p>
                )}
              </nav>
              <div className="sidebar-trash">
                <button type="button" className={`workspace-item ${area === 'trash' ? 'active' : ''}`}
                  aria-current={area === 'trash' ? 'page' : undefined}
                  disabled={navigationBusy || !active || !workspace || !canEdit}
                  title={`Lixeira: ${workspaceName}`} onClick={() => showArea('trash')}>
                  <PixelIcon name="trash" size={17} /> Lixeira
                </button>
                {v2 && (
                  <button type="button" className={`workspace-item ${area === 'workspace-trash' ? 'active' : ''}`}
                    aria-current={area === 'workspace-trash' ? 'page' : undefined}
                    disabled={!active || navigationBusy} onClick={() => showArea('workspace-trash')}>
                    <PixelIcon name="trash" size={17} /> Workspaces excluídos
                  </button>
                )}
              </div>
              {client && (
                <nav className="sidebar-system" aria-label="Conta e Sistema">
                  <div className="section-label" aria-hidden="true">Conta e Sistema</div>
                  {([
                    { id: 'account', icon: 'users', label: 'Minha conta' },
                    { id: 'sharing', icon: 'workspace', label: 'Compartilhamento' },
                    ...(canAdmin ? [{ id: 'admin', icon: 'admin', label: 'Administração' } as const] : []),
                  ] as const).map(({ id, label, icon }) => (
                    <button key={id} type="button" className={`workspace-item ${area === id ? 'active' : ''}`}
                      aria-current={area === id ? 'page' : undefined}
                      disabled={navigationBusy} onClick={() => showArea(id)}>
                      <PixelIcon name={icon} size={17} /> {label}
                    </button>
                  ))}
                </nav>
              )}
            </div>
          </aside>
        }
      >
        {active && logoutError && <div className="error-panel" role="alert">{logoutError}</div>}

        {query.trim() && (
          <Panel title="Resultados da pesquisa" icon={<PixelIcon name="search" size={16} />} className="notebook-search-results">
            <p className="search-scope muted">{workspace ? `Páginas em ${workspaceName}` : 'Selecione um workspace para pesquisar.'}</p>
            {searching && <p className="muted" role="status">Pesquisando…</p>}
            {searchError && <div className="knowledge-state" role="alert">
              {searchError}
              <button type="button" className="hud-button" onClick={() => setSearchRetry(value => value + 1)}>
                Tentar pesquisa novamente
              </button>
            </div>}
            {workspace && !searching && !searchError && !results.length && (
              <p className="muted" role="status">Nenhuma página encontrada.</p>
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
                <strong><PixelIcon name="page" /> {result.title}</strong>
                {result.excerpt && <span>{result.excerpt}</span>}
              </button>
            ))}
          </Panel>
        )}

        {area === 'account' && client && onPasswordChanged && (
          <AccountShellV2 client={client} onLogout={onLogout} onPasswordChanged={onPasswordChanged}
            onBusyChange={setIdentityBusy} onDisplayNameChange={setDisplayName} />
        )}
        {area === 'admin' && client && (
          <AdminPanelV2 client={client} onLogout={onLogout} onBack={() => showArea('account')}
            onBusyChange={setIdentityBusy} />
        )}
        {area === 'sharing' && client && (
          <WorkspaceSharingV2 client={client} selected={workspace}
            onSelect={id => openWorkspace(id, 'sharing')} onWorkspacesUpdated={setWorkspaces} />
        )}
        {area === 'workspace-audit' && (
          <>
            <IdentityHeading title={`Auditoria · ${workspaceName}`} icon="history"
              subtitle="Atividades registradas neste workspace." />
            {client && currentWorkspace?.role === 'owner'
              ? <AuditPanelV2 key={workspace} client={client} path={`/workspaces/${encodeURIComponent(workspace)}/audit`} />
              : <p className="identity-empty muted">Somente o proprietário pode consultar esta auditoria.</p>}
          </>
        )}
        {area === 'trash' && workspace && canEdit && (
          <TrashView key={workspace} kind="pages" workspace={workspace} workspaceName={workspaceName}
            onChanged={() => {
              setTreeRefresh(value => value + 1)
              setTagRefresh(value => value + 1)
            }} />
        )}
        {area === 'trash' && (!workspace || !canEdit) && (
          <>
            <IdentityHeading title="Lixeira" icon="trash" subtitle={workspaceName} />
            <p className="identity-empty muted">Selecione um workspace com permissão para gerenciar a lixeira.</p>
          </>
        )}
        {area === 'workspace-trash' && v2 && (
          <TrashView kind="workspaces" workspace="" workspaceName="" onChanged={async () => {
            const updated = await api.workspaces()
            setWorkspaces(updated)
            if (!workspace) setWorkspace(updated[0]?.id ?? '')
          }} />
        )}

        <div className="knowledge-content" hidden={area !== null}>
        {view === 'home' ? (
          workspaceLoading ? <p className="knowledge-state" role="status">Carregando workspaces…</p>
            : workspaceError ? <div className="error-panel" role="alert">
              {workspaceError} <button type="button" onClick={() => window.location.reload()}>Tentar novamente</button>
            </div>
            : currentWorkspace ? <WorkspaceHome
              key={workspace}
              workspace={currentWorkspace}
              pages={pages}
              pagesLoading={!currentIndex}
              pagesError={currentIndex?.error ?? ''}
              onRetryPages={() => {
                setIndex(undefined)
                setTreeRefresh(value => value + 1)
              }}
              onPage={selectPage}
              onCreatePage={active && canEdit ? () => setCreating({ kind: 'page', root: true }) : undefined}
              onProject={id => { changeView('projects'); setProjectToOpen(id) }}
              onCreateProject={active && canEdit ? () => { changeView('projects'); setProjectToOpen('') } : undefined}
              onTransfer={active && canOwn && workspaces.filter(item => !v2 || item.role === 'owner').length > 1
                ? () => setWorkspaceAction({ target: currentWorkspace, operation: 'transfer' }) : undefined}
              onTrash={active && canEdit ? () => showArea('trash') : undefined}
            /> : (
              <section className="hud-panel workspace-empty">
                <PixelIcon name="workspace" size={32} illustrated />
                <h1>Nenhum workspace</h1>
                <p className="muted">Crie um workspace para organizar suas páginas.</p>
                <button type="button" className="hud-button primary" disabled={!active}
                  onClick={() => setCreating({ kind: 'workspace' })}>
                  <PixelIcon name="add" /> Criar workspace
                </button>
              </section>
            )
        ) : view !== 'pages' ? (
          <Library
            key={`${view}-${conversationToOpen}-${v2 ? workspace : ''}`}
            active={active}
            view={view}
            initialConversation={conversationToOpen}
            initialProject={projectToOpen}
            workspaces={v2
              ? workspaces.filter(item => item.id === workspace)
              : workspaces}
            onOpenConversation={openConversation}
            onOpenPage={(ws, id) => {
              if (ws === workspace) selectPage(id)
              else if (openWorkspace(ws)) setPageToOpen(id)
            }}
          />
        ) : (
          <>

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

        {!loading && page?.document_id === selected && (
          <>
            <section className="page-header">
              <div className="breadcrumbs">
                <nav className="document-trail" aria-label="Localização do documento">
                  <button type="button" disabled={navigationBusy} onClick={() => changeView('home')}>
                    <PixelIcon name="workspace" size={15} /> {workspaceName}
                  </button>
                  {pageAncestors(pages, page).map(ancestor => (
                    <span key={ancestor.id}>
                      <ChevronRight size={14} aria-hidden="true" />
                      <button type="button" disabled={navigationBusy} onClick={() => selectPage(ancestor.id)}>
                        {ancestor.title}
                      </button>
                    </span>
                  ))}
                  <ChevronRight size={14} aria-hidden="true" />
                  <span aria-current="page">{page.title}</span>
                </nav>
                <div className="notebook-document-actions">
                  {!editing && !revision && (
                    <button type="button" className="hud-button" disabled={!canEdit}
                      onClick={() => setEditing(true)}>Editar página</button>
                  )}
                  <button type="button" className="hud-button"
                    disabled={!canEdit || pageBusy} onClick={() => setManaging('history')}>
                    <PixelIcon name="history" /> Revisões
                  </button>
                  {pageMenu({ id: page.document_id, title: page.title })}
                </div>
              </div>

              <div className="page-title">
                <div className="page-icon"><PixelIcon name="page" size={32} illustrated /></div>
                <div>
                  <h1>{page.title}</h1>
                  <span className="muted small">KNOWLEDGE NODE // REV {page.revision}</span>
                </div>
              </div>

              <div className="tag-list">
                {tags.map(t => <span className="tag" key={t.id}># {t.name}</span>)}
              </div>

            </section>

            <div className={`content-grid notebook-reading${inspectorOpen ? '' : ' inspector-collapsed'}`}>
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
                {revision && (
                  <header className="panel-heading revision-preview-heading">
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
                  </header>
                )}

                {revision && restoreError && <p className="error-panel" role="alert">{restoreError}</p>}
                <KnowledgeMarkdown className="notebook-page-text" content={revision?.content ?? page.content} />

                <footer className="document-footer">
                  <PixelIcon name="security" size={15} /> MODO LEITURA
                </footer>
              </section>
              )}

              <div className="notebook-inspector">
                <button type="button" className="notebook-inspector-toggle hud-button"
                  aria-label={inspectorOpen ? 'Recolher contexto da página' : 'Expandir contexto da página'}
                  aria-expanded={inspectorOpen} aria-controls="notebook-page-context"
                  onClick={() => setInspectorOpen(value => !value)}>
                  <PixelIcon name={inspectorOpen ? "expand" : "expandRight"} /> Contexto da página
                </button>
                <aside className="inspector" id="notebook-page-context"
                  aria-label="Contexto da página" hidden={!inspectorOpen}>

                <Panel title="PROPRIEDADES" icon={<Activity size={16} />}>
                  <div className="metadata">
                    <span>Status</span><strong className="success">Ativa</strong>
                    <span>Revisão</span><strong>{page.revision}</strong>
                    <span>Workspace</span><strong>{workspaceName}</strong>
                    {Number.isFinite(updatedAt) && <>
                      <span>Atualizada em</span>
                      <time dateTime={page.updated_at}>{dateFormat.format(updatedAt)}</time>
                    </>}
                  </div>
                </Panel>

                <Panel title="TAGS" icon={<PixelIcon name="tag" size={16} />}>
                  <div className="tag-list">
                    {tags.length
                      ? tags.map(t => <span className="tag" key={t.id}># {t.name}</span>)
                      : <span className="muted">Nenhuma tag.</span>}
                  </div>
                </Panel>

                <Panel title="REFERÊNCIAS" icon={<PixelIcon name="reference" size={16} />}>
                  {relations.references.length ? relations.references.map(r => (
                    <button className="linked-item" key={r.id} disabled={restoring} onClick={() => selectPage(r.id)}>
                      <PixelIcon name="page" size={15} /> <span>{r.title}</span> <ArrowUpRight size={13} />
                    </button>
                  )) : <p className="muted">Nenhuma referência.</p>}
                </Panel>

                <Panel title="BACKLINKS" icon={<PixelIcon name="reference" size={16} />}>
                  {relations.backlinks.length ? relations.backlinks.map(r => (
                    <button className="linked-item" key={r.id} disabled={restoring} onClick={() => selectPage(r.id)}>
                      <PixelIcon name="page" size={15} /> <span>{r.title}</span> <ArrowUpRight size={13} />
                    </button>
                  )) : <p className="muted">Nenhum backlink.</p>}
                </Panel>

                <Panel title="CONVERSAS DE ORIGEM" icon={<PixelIcon name="conversation" size={16} />}>
                  {sources.length ? sources.map(s => (
                    <button
                      key={s.id}
                      className="linked-item"
                      disabled={navigationBusy}
                      onClick={() => openConversation(s.id)}
                    >
                      <PixelIcon name="conversation" size={14} />
                      <span>{s.title || 'Conversa sem título'}</span>
                      <ArrowUpRight size={13} />
                    </button>
                  )) : <p className="muted">Nenhuma conversa vinculada.</p>}
                </Panel>

                <Panel title="HISTÓRICO" icon={<PixelIcon name="history" size={16} />}>
                  {[...revisions].reverse().map(r => (
                    <button
                      className={`linked-item ${revision?.revision === r.revision ? 'active-revision' : ''}`}
                      key={r.revision}
                      disabled={pageBusy}
                      onClick={() => previewRevision(r)}
                    >
                      <PixelIcon name="history" size={15} />
                      <span>Revisão {r.revision}</span>
                      {r.revision === page.revision && <small>ATUAL</small>}
                    </button>
                  ))}
                </Panel>

                </aside>
              </div>
            </div>
          </>
        )}

          </>
        )}

        </div>
      </ApplicationShell>
    </KnowledgeScope>
  )
}
