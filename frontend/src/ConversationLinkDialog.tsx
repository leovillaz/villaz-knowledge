import { useKnowledgeApi } from './KnowledgeContext'
import { useEffect, useLayoutEffect, useRef, useState, type FormEvent } from 'react'
import { type PageNode, type Workspace } from './api'
import type { Conversation } from './ConversationSearch'

type Project = { id: string; name: string; status: string }

export default function ConversationLinkDialog({ active, conversation, kind, workspaces, onClose, onLinked }: {
  active: boolean
  conversation: Conversation
  kind: 'project' | 'page'
  workspaces: Workspace[]
  onClose: () => void
  onLinked: () => void
}) {
  const [workspace, setWorkspace] = useState('')
  const { api, request } = useKnowledgeApi()
  const [options, setOptions] = useState<{ id: string; name: string }[] | null>(null)
  const [target, setTarget] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const modal = useRef<HTMLDialogElement>(null)
  const pending = useRef(false)
  const enc = encodeURIComponent
  const toProject = kind === 'project'
  const label = toProject ? 'Associar a projeto' : 'Vincular a página'

  useLayoutEffect(() => {
    const dialog = modal.current
    if (active && dialog && !dialog.open) dialog.showModal()
    return () => { if (dialog?.open) dialog.close() }
  }, [active])

  useEffect(() => {
    if (!active || (!toProject && !workspace)) return
    const controller = new AbortController()
    const load = toProject
      ? Promise.all([
        request<Project[]>('/projects', 'GET', undefined, controller.signal),
        request<{ projects: Project[] }>(`/conversations/${enc(conversation.id)}`, 'GET', undefined, controller.signal),
      ]).then(([available, detail]) => available.filter(project => project.status === 'active'
        && !detail.projects.some(linked => linked.id === project.id)))
      : api.pages(workspace, controller.signal)
        .then((items: PageNode[]) => items.map(page => ({ id: page.id, name: page.title })))
    load.then(items => {
      if (!controller.signal.aborted) setOptions(items)
    }).catch(error => {
      if (!controller.signal.aborted) {
        setOptions([])
        setError(error.message)
      }
    })
    return () => controller.abort()
  }, [active, conversation.id, toProject, workspace])

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (pending.current || !target) return
    pending.current = true
    setBusy(true)
    setError('')
    try {
      await request(`/${toProject ? 'projects' : 'pages'}/${enc(target)}/conversations/${enc(conversation.id)}`, 'POST')
      onLinked()
      onClose()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Não foi possível vincular a conversa.')
    } finally {
      pending.current = false
      setBusy(false)
    }
  }

  return (
    <dialog ref={modal} className="create-dialog" aria-labelledby="conversation-link-title"
      onCancel={event => { event.preventDefault(); if (!pending.current) onClose() }}>
      <form onSubmit={submit}>
        <header className="panel-heading" id="conversation-link-title">{label}</header>
        <div className="create-body">
          <p>{conversation.title || 'Sem título'}</p>
          {!toProject && (
            <>
              <label htmlFor="conversation-link-workspace">Workspace</label>
              <select id="conversation-link-workspace" className="manage-select" disabled={busy} value={workspace}
                onChange={event => {
                  setOptions(null)
                  setTarget('')
                  setError('')
                  setWorkspace(event.target.value)
                }}>
                <option value="">Selecionar workspace</option>
                {workspaces.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
              </select>
            </>
          )}
          <label htmlFor="conversation-link-target">{toProject ? 'Projeto' : 'Página'}</label>
          <select id="conversation-link-target" className="manage-select" disabled={busy || !options?.length}
            value={target} onChange={event => setTarget(event.target.value)}>
            <option value="">Selecionar</option>
            {options?.map(option => <option key={option.id} value={option.id}>{option.name}</option>)}
          </select>
          {(toProject || workspace) && !options && <p role="status">Carregando…</p>}
          {options?.length === 0 && !error && <p role="status">Nenhum destino disponível.</p>}
          {error && <p className="error-panel" role="alert">{error}</p>}
          <footer className="editor-actions">
            <button className="hud-button" type="button" disabled={busy} onClick={onClose}>Cancelar</button>
            <button className="hud-button primary" disabled={busy || !target}>{busy ? 'Processando…' : label}</button>
          </footer>
        </div>
      </form>
    </dialog>
  )
}
