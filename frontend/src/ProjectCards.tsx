import type { ReactNode } from 'react'
import PixelIcon from './design-system/PixelIcon'

export type Project = {
  id: string
  name: string
  description: string | null
  updated_at: string
  status: 'active' | 'archived'
}

export default function ProjectCards({
  projects, selected, onOpen, renderMenu,
}: {
  projects: Project[]
  selected?: string
  onOpen: (project: Project) => void
  renderMenu?: (project: Project) => ReactNode
}) {
  const ordered = [...projects].sort((first, second) =>
    Number(first.status === 'archived') - Number(second.status === 'archived'))

  return (
    <div className="project-grid">
      {ordered.map(project => {
        const archived = project.status === 'archived'
        return (
          <div className={`hud-panel project-entry ${archived ? 'archived-project' : ''} ${selected === project.id ? 'selected' : ''}`}
            key={project.id}>
            <button type="button" className="project-card" aria-current={selected === project.id || undefined}
              onClick={() => onOpen(project)}>
              <PixelIcon name={archived ? "archive" : "projects"} size={32} illustrated />
              <strong>{project.name}</strong>
              {project.description && <span className="muted">{project.description}</span>}
              <small className={archived ? 'archived-label' : 'success'}>{archived ? 'ARQUIVADO' : 'ATIVO'}</small>
              <span className="notebook-project-open" aria-hidden="true">Abrir ›</span>
            </button>
            {renderMenu?.(project)}
          </div>
        )
      })}
    </div>
  )
}
