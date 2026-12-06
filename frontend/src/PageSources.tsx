import { pagePrecondition } from './KnowledgeContext'
import { useKnowledgeApi } from './KnowledgeContext'
import { useEffect, useRef, useState } from 'react'
import type { Page } from './api'
import { ConversationPicker } from './ConversationSearch'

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
  section: 'project' | 'sources'
  page: Page
  active: boolean
  onChanged: () => Promise<void>
}

const enc = encodeURIComponent

export default function PageSources({
  section, page,
  active,
  onChanged,
}: Props) {
  const { request, v2 } = useKnowledgeApi()
  const [projects, setProjects] = useState<Project[]>([])
  const [linked, setLinked] = useState<Conversation[]>([])
  const [project, setProject] = useState(page.project_id || '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [completed, setCompleted] = useState(false)
  const pending = useRef(false)

  const path = `/pages/${enc(page.document_id)}`

  useEffect(() => {
    if (!active) return
    const controller = new AbortController()
    Promise.all([
      section === 'project' ? request<Project[]>('/projects', 'GET', undefined, controller.signal) : [],
      section === 'sources' ? request<Conversation[]>(`${path}/conversations`, 'GET', undefined, controller.signal) : [],
    ]).then(([available, linked]) => {
      if (controller.signal.aborted) return
      setProjects(available)
      setLinked(linked)
    }).catch(err => {
      if (!controller.signal.aborted) setError(err.message)
    })
    return () => controller.abort()
  }, [active, path, section])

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
      {section === 'project' && <>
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
            expected_generation: page.generation,
            ...(v2 ? pagePrecondition(page) : {}),
          },
        ))}
      >
        Salvar associação
      </button>

      </>}

      {section === 'sources' && <>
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

      <ConversationPicker
        active={active}
        disabled={busy || completed}
        excludePage={page.document_id}
        label="Conversa para vincular"
        action="Vincular conversa"
        onSelect={id => void run(() => request(`${path}/conversations/${enc(id)}`, 'POST'))}
      />

      </>}

      {error && (
        <div className="error-panel" role="alert">{error}</div>
      )}
    </>
  )
}
