import PixelIcon from './design-system/PixelIcon'
import { useKnowledgeApi } from './KnowledgeContext'
import { LifecycleConfirm } from './ContentLifecycle'
import { useEffect, useLayoutEffect, useRef, useState, type FormEvent } from 'react'
import { type Page, type PageNode, type Workspace } from './api'

export type WorkspaceOperation = 'rename' | 'delete' | 'transfer'

const titles = {
  rename: 'Renomear workspace',
  delete: 'Excluir workspace vazio',
  transfer: 'Mover página existente',
}

export default function WorkspaceDialog({ active, operation, workspace, others, onClose, onChanged, onTransfer }: {
  active: boolean
  operation: WorkspaceOperation
  workspace: Workspace
  others: Workspace[]
  onClose: () => void
  onChanged: (workspace: Workspace, deleted: boolean) => void
  onTransfer: (page: Page) => void
}) {
  const [name, setName] = useState(operation === 'rename' ? workspace.name : '')
  const { api, request, v2 } = useKnowledgeApi()
  const [source, setSource] = useState('')
  const [pages, setPages] = useState<PageNode[] | null>(null)
  const [pageId, setPageId] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const modal = useRef<HTMLDialogElement>(null)
  const pending = useRef(false)

  useLayoutEffect(() => {
    const dialog = modal.current
    if (active && dialog && !dialog.open) dialog.showModal()
    return () => { if (dialog?.open) dialog.close() }
  }, [active])

  useEffect(() => {
    if (!active || !source) return
    const controller = new AbortController()
    api.pages(source, controller.signal).then(items => {
      if (!controller.signal.aborted) setPages(items)
    }).catch(error => {
      if (!controller.signal.aborted) {
        setPages([])
        setError(error.message)
      }
    })
    return () => controller.abort()
  }, [active, source])

  const titlesById = new Map(pages?.map(page => [page.id, page.title]))
  const selected = pages?.find(page => page.id === pageId)
  const valid = operation === 'rename' ? Boolean(name.trim())
    : operation === 'delete' ? name === workspace.name : Boolean(selected)

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (pending.current || !valid) return
    setBusy(true)
    pending.current = true
    setError('')
    try {
      const path = `/workspaces/${encodeURIComponent(workspace.id)}`
      if (operation === 'rename') {
        const updated = await request<Workspace>(path, 'PATCH', {
          name, expected_name: workspace.name,
          ...(v2 ? {
            expected_acl_version: workspace.acl_version,
          } : {}),
        })
        onChanged(v2
          ? { ...workspace, ...updated }
          : updated, false)
      } else if (operation === 'delete') {
        await request(path, 'DELETE', {
          confirmation: name,
          ...(v2 ? {
            expected_acl_version: workspace.acl_version,
          } : {}),
        })
        onChanged(workspace, true)
      } else if (selected) {
        const pagePath = `/pages/${encodeURIComponent(selected.id)}`

        const plan = v2
          ? await request<{
            confirmed_count: number
            fingerprint: string
          }>(
            `${pagePath}/transfer-preview?`
              + new URLSearchParams({ workspace_id: workspace.id })
          )
          : {
            workspace_id: workspace.id,
            expected_workspace_id: source,
            expected_parent_id: selected.parent_id,
            expected_position: selected.position,
          }

        if (v2 && 'confirmed_count' in plan) {
          if (!window.confirm(
            `Transferir ${plan.confirmed_count} página(s) para "${workspace.name}"? `
            + 'Os membros do destino poderão acessar o conteúdo transferido.'
          )) return
        }

        const moved = await request<Page>(
          `${pagePath}/transfer`, 'POST', plan
        )
        onTransfer(moved)
      }
      onClose()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Não foi possível concluir a operação.')
    } finally {
      pending.current = false
      setBusy(false)
    }
  }

  if (v2 && operation === 'delete') {
    return (
      <dialog ref={modal} className="create-dialog" aria-labelledby="workspace-dialog-title"
        onCancel={event => { event.preventDefault(); if (!pending.current) onClose() }}>
        <header className="panel-heading" id="workspace-dialog-title">Excluir workspace</header>
        <LifecycleConfirm workspace={workspace.id} operation="workspace-trash"
          onPending={value => { pending.current = value }}
          onCancel={onClose} onDone={() => {
            onChanged(workspace, true)
            onClose()
          }} />
      </dialog>
    )
  }

  return (
    <dialog ref={modal} className="create-dialog" aria-labelledby="workspace-dialog-title"
      onCancel={event => { event.preventDefault(); if (!pending.current) onClose() }}>
      <form onSubmit={submit}>
        <header className="panel-heading" id="workspace-dialog-title">{titles[operation]}</header>
        <div className="create-body">
          <p>{workspace.name}</p>
          {operation === 'transfer' ? (
            <>
              <label htmlFor="source-workspace">Workspace de origem</label>
              <select id="source-workspace" className="manage-select" value={source} disabled={busy}
                onChange={event => {
                  setError('')
                  setPages(null)
                  setPageId('')
                  setSource(event.target.value)
                }}>
                <option value="">Selecionar workspace</option>
                {others.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
              </select>
              <label htmlFor="transfer-page">Página a mover</label>
              <select id="transfer-page" className="manage-select" value={pageId} disabled={busy || !pages?.length}
                onChange={event => setPageId(event.target.value)}>
                <option value="">Selecionar página</option>
                {pages?.map(item => (
                  <option key={item.id} value={item.id}>
                    {item.parent_id && titlesById.has(item.parent_id) ? `${titlesById.get(item.parent_id)} / ` : ''}
                    {item.title}
                  </option>
                ))}
              </select>
              {source && !pages && <p role="status">Carregando páginas…</p>}
              {source && pages?.length === 0 && !error && <p role="status">Nenhuma página ativa na origem.</p>}
              <p className="muted small">A página e suas subpáginas vão para a raiz. Tags associadas ou referências que cruzariam workspaces impedem a transferência.</p>
            </>
          ) : (
            <>
              <label htmlFor="workspace-name-operation">
                {operation === 'delete' ? 'Digite o nome do workspace para confirmar' : 'Novo nome'}
              </label>
              <input id="workspace-name-operation" className="editor-input" autoFocus maxLength={operation === 'rename' ? 200 : undefined}
                disabled={busy} value={name} onChange={event => setName(event.target.value)} />
              {operation === 'delete' && (
                <p className="muted small">A exclusão é definitiva e exige um workspace sem páginas, itens na lixeira ou tags.</p>
              )}
            </>
          )}
          {error && <p className="error-panel" role="alert">{error}</p>}
          <footer className="editor-actions">
            <button className="hud-button" type="button" disabled={busy} onClick={onClose}>Cancelar</button>
            <button className={`hud-button ${operation === 'delete' ? 'danger' : 'primary'}`}
              disabled={busy || !valid}>
              {operation === 'delete' && <PixelIcon name="caution" />}
              {busy ? 'Processando…' : titles[operation]}
            </button>
          </footer>
        </div>
      </form>
    </dialog>
  )
}
