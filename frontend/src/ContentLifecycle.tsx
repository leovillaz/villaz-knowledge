import PixelIcon from './design-system/PixelIcon'
import { useEffect, useLayoutEffect, useRef, useState, type FormEvent } from 'react'
import { useKnowledgeApi } from './KnowledgeContext'

type Operation = 'workspace-trash' | 'workspace-restore' |
  'page-trash' | 'page-restore' | 'page-purge' | 'trash-empty'

type Preview = {
  workspace_name: string
  page_id: string | null
  acl_version: number
  impact: Record<string, number>
  fingerprint: string
  destination: string | null
}

const titles: Record<Operation, string> = {
  'workspace-trash': 'Excluir workspace',
  'workspace-restore': 'Recuperar workspace',
  'page-trash': 'Enviar hierarquia à lixeira',
  'page-restore': 'Recuperar página e subpáginas do lote',
  'page-purge': 'Excluir permanentemente',
  'trash-empty': 'Esvaziar lixeira',
}

const impactLabels: Record<string, string> = {
  active_pages: 'Páginas ativas', trashed_pages: 'Páginas na lixeira', pages: 'Páginas afetadas',
  revisions: 'Revisões', references: 'Referências', tags: 'Tags', page_tags: 'Vínculos com tags',
  page_conversations: 'Vínculos com conversas', conversation_projects: 'Vínculos entre conversas e projetos',
  projects: 'Projetos', conversations: 'Conversas', members: 'Membros compartilhados',
}

export function LifecycleConfirm({
  workspace, operation, pageId, onDone, onCancel, onPending,
}: {
  workspace: string
  operation: Operation
  pageId?: string
  onDone: () => void | Promise<void>
  onCancel: () => void
  onPending: (pending: boolean) => void
}) {
  const { request } = useKnowledgeApi()
  const [preview, setPreview] = useState<Preview | null>(null)
  const [confirmation, setConfirmation] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [completed, setCompleted] = useState(false)
  const [reload, setReload] = useState(0)
  const pending = useRef(false)
  const path = `/workspaces/${encodeURIComponent(workspace)}/lifecycle/${operation}`
  const purge = operation === 'page-purge' || operation === 'trash-empty'
  const destructive = purge || operation === 'page-trash' || operation === 'workspace-trash'
  const reauth = purge || operation === 'workspace-trash' || operation === 'workspace-restore'
  const requiredText = purge ? 'EXCLUIR'
    : operation === 'workspace-trash' ? preview?.workspace_name : undefined

  useEffect(() => {
    let cancelled = false
    const query = pageId ? `?${new URLSearchParams({ page_id: pageId })}` : ''
    request<Preview>(path + query).then(plan => {
      if (!cancelled) setPreview(plan)
    }).catch(err => {
      if (!cancelled) setError(err instanceof Error ? err.message : 'Falha ao calcular o impacto.')
    })
    return () => { cancelled = true }
  }, [path, pageId, request, reload])

  const valid = preview && (!purge || preview.impact.pages > 0) &&
    (!requiredText || confirmation === requiredText) && (!reauth || password.length > 0)

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!valid || !preview || pending.current || completed) return
    pending.current = true
    onPending(true)
    setBusy(true)
    setError('')
    try {
      if (reauth) {
        await request('/auth/reauthenticate', 'POST', { password })
        setPassword('')
      }
      await request(path, 'POST', {
        page_id: preview.page_id,
        fingerprint: preview.fingerprint,
        expected_acl_version: preview.acl_version,
        confirmation,
      })
      setCompleted(true)
      await onDone()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Falha ao concluir a operação.')
    } finally {
      pending.current = false
      onPending(false)
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} className="create-body">
      <h3>{titles[operation]}</h3>
      {!preview && !error && <p role="status">Calculando impacto…</p>}
      {preview && (
        <>
          <p>{preview.workspace_name}</p>
          <ul>
            {Object.entries(preview.impact).map(([key, value]) => (
              <li key={key}>{impactLabels[key] ?? key} {value}</li>
            ))}
          </ul>
          {operation === 'workspace-trash' && <p>O proprietário pode recuperar o workspace com seu conteúdo e membros.</p>}
          {operation === 'page-restore' && !preview.destination && <p>A recuperação começa na raiz do workspace.</p>}
          {purge && <p>Esta exclusão é definitiva. Projetos, conversas e tags permanecem no workspace.</p>}
          {requiredText && (
            <label>
              Digite {requiredText} para confirmar
              <input className="editor-input" value={confirmation} disabled={busy || completed}
                onChange={event => setConfirmation(event.target.value)} />
            </label>
          )}
          {reauth && (
            <label>
              Senha atual
              <input className="editor-input" type="password" autoComplete="current-password"
                value={password} disabled={busy || completed}
                onChange={event => setPassword(event.target.value)} />
            </label>
          )}
        </>
      )}
      {error && <p className="error-panel" role="alert">{error}</p>}
      {error && !completed && (
        <button className="hud-button" type="button" disabled={busy} onClick={() => {
          setPreview(null)
          setError('')
          setReload(previous => previous + 1)
        }}>Recarregar prévia</button>
      )}
      <footer className="editor-actions">
        <button type="button" className="hud-button" disabled={busy} onClick={onCancel}>Fechar</button>
        <button className={destructive ? 'hud-button danger' : 'hud-button primary'}
          disabled={!valid || busy || completed}>
          {destructive && <PixelIcon name="caution" />}
          {titles[operation]}
        </button>
      </footer>
    </form>
  )
}

export function LifecycleDialog({ title, ...props }: Omit<Parameters<typeof LifecycleConfirm>[0], 'onPending'> & {
  title: string
}) {
  const modal = useRef<HTMLDialogElement>(null)
  const pending = useRef(false)

  useLayoutEffect(() => {
    const dialog = modal.current
    dialog?.showModal()
    return () => { if (dialog?.open) dialog.close() }
  }, [])

  return (
    <dialog ref={modal} className="create-dialog" aria-label={title}
      onCancel={event => {
        event.preventDefault()
        if (!pending.current) props.onCancel()
      }}>
      <LifecycleConfirm {...props} onPending={value => { pending.current = value }} />
    </dialog>
  )
}
