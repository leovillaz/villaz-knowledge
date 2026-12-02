import { useEffect, useRef, useState } from 'react'
import { request } from './api'
import type { Page } from './api'

type Project = {
  id: string
  name: string
  status: string
}

type Conversation = {
  id: string
  title: string | null
}

type Props = {
  page: Page
  onChanged: () => Promise<void>
}

const enc = encodeURIComponent

export default function PageSources({
  page,
  onChanged,
}: Props) {
  const [projects, setProjects] = useState<Project[]>([])
  const [conversations, setConversations] =
    useState<Conversation[]>([])

  const [linked, setLinked] = useState<Conversation[]>([])
  const [project, setProject] = useState(page.project_id || '')
  const [conversation, setConversation] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [completed, setCompleted] = useState(false)
  const pending = useRef(false)
  const [offset, setOffset] = useState(0)
  const [total, setTotal] = useState(0)

  const path = `/pages/${enc(page.document_id)}`

  useEffect(() => {
    let live = true

    Promise.all([
      request<Project[]>('/projects'),
      request<{
        items: Conversation[]
        total: number
      }>(`/conversations?offset=${offset}&limit=50`),
      request<Conversation[]>(`${path}/conversations`),
    ]).then(([p, c, l]) => {
      if (!live) return

      setProjects(p)
      setConversations(c.items)
      setTotal(c.total)
      setLinked(l)
    }).catch(err => {
      if (live) setError(err.message)
    })

    return () => { live = false }
  }, [path, offset])

  async function run(operation: () => Promise<unknown>) {
    if (pending.current || completed) return

    pending.current = true

    setBusy(true)
    setError('')

    try {
      await operation()
      setCompleted(true)
      try {
        await onChanged()
      } catch {
        setError('O vínculo foi alterado. Reabra o gerenciamento para atualizar a tela.')
      }
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : 'Não foi possível alterar o vínculo.'
      )
    } finally {
      pending.current = false
      setBusy(false)
    }
  }

  return (
    <>
      <h3>Projeto associado</h3>

      <select
        className="manage-select"
        aria-label="Projeto associado"
        value={project}
        disabled={busy || completed}
        onChange={e => setProject(e.target.value)}
      >
        <option value="">Sem projeto</option>
        {projects
          .filter(p =>
            p.status === 'active' || p.id === page.project_id
          )
          .map(p => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
      </select>

      <button
        className="hud-button primary"
        disabled={
          busy || completed || project === (page.project_id || '')
        }
        onClick={() => void run(() => request(
          `${path}/project`,
          'PATCH',
          {
            project_id: project || null,
            expected_revision: page.revision,
          },
        ))}
      >
        Salvar associação
      </button>

      <h3>Conversas vinculadas</h3>

      {linked.map(c => (
        <div className="manage-item" key={c.id}>
          <span>{c.title || 'Sem título'}</span>
          <button
            className="hud-button"
            disabled={busy || completed}
            onClick={() => void run(() => request(
              `${path}/conversations/${enc(c.id)}`,
              'DELETE',
            ))}
          >
            Remover
          </button>
        </div>
      ))}

      <select
        className="manage-select"
        aria-label="Conversa para vincular"
        value={conversation}
        disabled={busy || completed}
        onChange={e => setConversation(e.target.value)}
      >
        <option value="">Selecionar conversa</option>

        {conversations
          .filter(c => !linked.some(l => l.id === c.id))
          .map(c => (
            <option key={c.id} value={c.id}>
              {c.title || 'Sem título'}
            </option>
          ))}
      </select>

      <div className="editor-controls">
        <button
          className="hud-button"
          disabled={busy || completed || offset === 0}
          onClick={() => {
            setConversation('')
            setOffset(old => Math.max(0, old - 50))
          }}
        >
          Anterior
        </button>

        <button
          className="hud-button"
          disabled={busy || completed || offset + 50 >= total}
          onClick={() => {
            setConversation('')
            setOffset(old => old + 50)
          }}
        >
          Próxima
        </button>
      </div>

      <button
        className="hud-button primary"
        disabled={busy || completed || !conversation}
        onClick={() => void run(() => request(
          `${path}/conversations/${enc(conversation)}`,
          'POST',
        ))}
      >
        Vincular conversa
      </button>

      {error && (
        <div className="error-panel" role="alert">{error}</div>
      )}
    </>
  )
}
