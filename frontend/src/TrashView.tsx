import { useEffect, useState } from 'react'
import type { PageNode } from './api'
import { LifecycleDialog } from './ContentLifecycle'
import IdentityHeading from './IdentityHeading'
import { useKnowledgeApi } from './KnowledgeContext'
import PixelIcon from './design-system/PixelIcon'

type PageItem = PageNode & { revision: number; generation?: number }
type DiscardedWorkspace = { id: string; name: string }
type TrashData = { pages: PageItem[] } | { workspaces: DiscardedWorkspace[] }
type TrashAction = {
  operation: 'page-restore' | 'page-purge' | 'trash-empty' | 'workspace-restore'
  title: string
  pageId?: string
  workspace: string
}

export default function TrashView({ kind, workspace, workspaceName, onChanged }: {
  kind: 'pages' | 'workspaces'
  workspace: string
  workspaceName: string
  onChanged: () => void | Promise<void>
}) {
  const { request, v2, canOwn } = useKnowledgeApi()
  const [data, setData] = useState<TrashData | null>(null)
  const [action, setAction] = useState<TrashAction | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [reload, setReload] = useState(0)

  useEffect(() => {
    let cancelled = false
    const load = kind === 'workspaces'
      ? request<DiscardedWorkspace[]>('/trashed-workspaces').then(workspaces => ({ workspaces }))
      : request<{ pages: PageItem[] }>(`/workspaces/${encodeURIComponent(workspace)}/management`)
    setError('')
    setData(null)
    load.then(result => {
      if (!cancelled) setData(result)
    }).catch(err => {
      if (!cancelled) setError(err instanceof Error ? err.message : 'Falha ao abrir a lixeira.')
    })
    return () => { cancelled = true }
  }, [kind, workspace, request, reload])

  const pages = data && 'pages' in data ? data.pages.filter(page => page.status === 'trashed') : []
  const workspaces = data && 'workspaces' in data ? data.workspaces : []

  async function changed() {
    setReload(value => value + 1)
    await onChanged()
  }

  async function recoverLegacy(page: PageItem) {
    if (busy || !data || !('pages' in data)) return
    const parent = data.pages.find(item => item.id === page.parent_id && item.status === 'active')
    if (!window.confirm(parent ? `Recuperar em "${parent.title}"?` : 'Recuperar na raiz do workspace?')) return

    setBusy(true)
    setError('')
    try {
      await request(`/pages/${encodeURIComponent(page.id)}/restore`, 'POST', {
        parent_id: parent?.id ?? null,
        expected_revision: page.revision,
        expected_generation: page.generation,
      })
      await changed()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Falha ao recuperar a página.')
    } finally {
      setBusy(false)
    }
  }

  function pageAction(operation: 'page-restore' | 'page-purge', page: PageItem) {
    setAction({
      operation, workspace, pageId: page.id,
      title: operation === 'page-restore' ? `Recuperar ${page.title}` : `Excluir permanentemente ${page.title}`,
    })
  }

  const title = kind === 'pages' ? 'Lixeira' : 'Workspaces excluídos'
  return (
    <>
      <IdentityHeading title={title} icon="trash" subtitle={kind === 'pages' ? workspaceName : undefined} />
      <section className="hud-panel identity-data-panel">
        <div className="panel-body">
          {error && <div className="error-panel" role="alert">
            {error} <button className="hud-button" onClick={() => setReload(value => value + 1)}>Tentar novamente</button>
          </div>}
          {!data && !error && <p role="status">Carregando…</p>}
          {data && pages.length === 0 && workspaces.length === 0 &&
            <p className="muted" role="status">{kind === 'pages' ? 'Lixeira vazia.' : 'Nenhum workspace descartado.'}</p>}
          {kind === 'pages' && v2 && canOwn && pages.length > 0 && (
            <div className="identity-actionbar">
              <button className="hud-button danger" onClick={() => setAction({
                operation: 'trash-empty', workspace, title: 'Esvaziar lixeira',
              })}>
                <PixelIcon name="caution" /> Esvaziar lixeira
              </button>
            </div>
          )}
          {(pages.length > 0 || workspaces.length > 0) && (
            <ul className="trash-list" aria-label={kind === 'pages' ? 'Páginas excluídas' : 'Lista de workspaces excluídos'}>
              {pages.map(page => (
                <li className="identity-row-v2" key={page.id}>
                  <strong>{page.title}</strong>
                  <div className="editor-controls">
                    <button className="hud-button" disabled={busy}
                      onClick={() => v2 ? pageAction('page-restore', page) : void recoverLegacy(page)}>
                      Recuperar
                    </button>
                    {v2 && canOwn && <button className="hud-button danger" onClick={() => pageAction('page-purge', page)}>
                      <PixelIcon name="caution" /> Excluir permanentemente
                    </button>}
                  </div>
                </li>
              ))}
              {workspaces.map(item => (
                <li className="identity-row-v2" key={item.id}>
                  <strong>{item.name}</strong>
                  <button className="hud-button" onClick={() => setAction({
                    operation: 'workspace-restore', workspace: item.id, title: `Recuperar ${item.name}`,
                  })}>Recuperar</button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>
      {action && <LifecycleDialog {...action} onCancel={() => setAction(null)} onDone={async () => {
        await changed()
        setAction(null)
      }} />}
    </>
  )
}
