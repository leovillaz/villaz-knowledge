import { useKnowledgeApi } from './KnowledgeContext'
import { useLayoutEffect, useRef, useState } from 'react'
import { FolderPlus, FilePlus, X } from 'lucide-react'
import { type Workspace, type Page } from './api'

type Props = {
  active: boolean
  kind: 'workspace' | 'page'
  workspace: string
  workspaceName: string
  parentId: string
  parentTitle: string
  initialChild?: boolean
  onClose: () => void
  onWorkspace: (workspace: Workspace) => void
  onPage: (page: Page) => Promise<void>
}

export default function CreateDialog(props: Props) {
  const { request } = useKnowledgeApi()
  const [name, setName] = useState('')
  const [location, setLocation] =
    useState<'root' | 'child'>(props.initialChild ? 'child' : 'root')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [created, setCreated] = useState<Page | null>(null)

  const dialog = useRef<HTMLDialogElement>(null)
  const pending = useRef(false)

  useLayoutEffect(() => {
    const element = dialog.current
    if (props.active && element && !element.open) element.showModal()

    return () => {
      if (element?.open) element.close()
    }
  }, [props.active])

  const isWorkspace = props.kind === 'workspace'

  async function create() {
    if (pending.current || (!created && !name.trim())) return

    pending.current = true
    setBusy(true)
    setError('')

    const endpoint = isWorkspace
      ? '/workspaces'
      : `/workspaces/${encodeURIComponent(props.workspace)}/pages`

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
      if (isWorkspace) {
        props.onWorkspace(await request<Workspace>(endpoint, 'POST', body))
      } else {
        const page = created ?? await request<Page>(endpoint, 'POST', body)
        setCreated(page)
        await props.onPage(page)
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
            disabled={busy || created !== null}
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
                  disabled={busy || created !== null}
                  onChange={() => setLocation('root')}
                />
                Página raiz
              </label>

              <label>
                <input
                  type="radio"
                  name="location"
                  checked={location === 'child'}
                  disabled={!props.parentId || busy || created !== null}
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
                  A página foi criada. Atualize a lista para consultá-la.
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
              disabled={busy || !name.trim()}
            >
              {busy
                ? 'Processando...'
                : created
                  ? 'Atualizar lista'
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
