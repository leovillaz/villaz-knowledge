import { useEffect, useRef, useState } from 'react'
import { FolderPlus, FilePlus, X } from 'lucide-react'
import type { Workspace, Page } from './api'

type Props = {
  kind: 'workspace' | 'page'
  workspace: string
  workspaceName: string
  parentId: string
  parentTitle: string
  onClose: () => void
  onWorkspace: (workspace: Workspace) => void
  onPage: (page: Page) => Promise<void>
}

export default function CreateDialog(props: Props) {
  const [name, setName] = useState('')
  const [location, setLocation] =
    useState<'root' | 'child'>('root')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [created, setCreated] = useState(false)

  const dialog = useRef<HTMLDialogElement>(null)
  const pending = useRef(false)

  useEffect(() => {
    const element = dialog.current
    if (element && !element.open) element.showModal()

    return () => {
      if (element?.open) element.close()
    }
  }, [])

  const isWorkspace = props.kind === 'workspace'

  async function create() {
    if (pending.current || created || !name.trim()) return

    pending.current = true
    setBusy(true)
    setError('')

    const endpoint = isWorkspace
      ? '/api/v1/workspaces'
      : `/api/v1/workspaces/${encodeURIComponent(props.workspace)}/pages`

    const body = isWorkspace
      ? { name: name.trim() }
      : {
          title: name.trim(),
          content: '',
          parent_id:
            location === 'child' && props.parentId
              ? props.parentId
              : null,
        }

    try {
      const response = await fetch(endpoint, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Accept': 'application/json',
          'X-VillaZ-Write': '1',
        },
        body: JSON.stringify(body),
      })

      const data = await response.json().catch(() => null)

      if (!response.ok) {
        throw new Error(
          typeof data?.detail === 'string'
            ? data.detail
            : `Falha na criação: HTTP ${response.status}`
        )
      }

      setCreated(true)

      if (isWorkspace) {
        props.onWorkspace(data as Workspace)
      } else {
        await props.onPage(data as Page)
      }

      props.onClose()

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

  return (
    <dialog
      ref={dialog}
      className="create-dialog"
      aria-labelledby="create-title"
      onCancel={e => {
        e.preventDefault()
        if (!pending.current) props.onClose()
      }}
    >
      <form onSubmit={e => {
        e.preventDefault()
        void create()
      }}>
        <header className="panel-heading">
          {isWorkspace
            ? <FolderPlus size={19} />
            : <FilePlus size={19} />}

          <span id="create-title">
            {isWorkspace ? 'NOVO WORKSPACE' : 'NOVA PÁGINA'}
          </span>

          <button
            type="button"
            className="dialog-close"
            aria-label="Fechar"
            disabled={busy}
            onClick={props.onClose}
          >
            <X size={18} />
          </button>
        </header>

        <div className="create-body">
          {!isWorkspace && (
            <div className="muted small">
              Workspace: {props.workspaceName}
            </div>
          )}

          <label htmlFor="create-name">
            {isWorkspace ? 'Nome do workspace' : 'Título da página'}
          </label>

          <input
            id="create-name"
            className="editor-input"
            autoFocus
            required
            disabled={busy || created}
            value={name}
            maxLength={isWorkspace ? 200 : 300}
            onChange={e => setName(e.target.value)}
          />

          {!isWorkspace && (
            <fieldset className="location-options">
              <legend>Localização</legend>

              <label>
                <input
                  type="radio"
                  name="location"
                  checked={location === 'root'}
                  disabled={busy || created}
                  onChange={() => setLocation('root')}
                />
                Página raiz
              </label>

              <label>
                <input
                  type="radio"
                  name="location"
                  checked={location === 'child'}
                  disabled={!props.parentId || busy || created}
                  onChange={() => setLocation('child')}
                />
                Subpágina da página selecionada
              </label>

              {location === 'child' && (
                <p className="muted small">
                  Página pai: {props.parentTitle}
                </p>
              )}
            </fieldset>
          )}

          {error && (
            <div className="error-panel" role="alert">
              {error}
              {created && (
                <p>
                  O registro foi criado. Feche esta janela
                  e atualize a aplicação para consultá-lo.
                </p>
              )}
            </div>
          )}

          <footer className="editor-actions">
            <button
              type="button"
              className="hud-button"
              disabled={busy}
              onClick={props.onClose}
            >
              {created ? 'Fechar' : 'Cancelar'}
            </button>

            <button
              type="submit"
              className="hud-button primary"
              disabled={busy || created || !name.trim()}
            >
              {busy
                ? 'Criando...'
                : isWorkspace
                  ? 'Criar workspace'
                  : 'Criar página'}
            </button>
          </footer>
        </div>
      </form>
    </dialog>
  )
}
