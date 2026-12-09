import { useEffect, useState } from 'react'
import type { PageNode, Workspace } from './api'
import { useKnowledgeApi } from './KnowledgeContext'
import ProjectCards, { type Project } from './ProjectCards'
import PixelIcon from './design-system/PixelIcon'

export default function WorkspaceHome({
  workspace, pages, pagesLoading, pagesError, onRetryPages, onPage,
  onCreatePage, onProject, onCreateProject, onProjects, onTransfer, onTrash,
}: {
  workspace: Workspace
  pages: PageNode[]
  pagesLoading: boolean
  pagesError: string
  onRetryPages: () => void
  onPage: (id: string) => void
  onCreatePage?: () => void
  onProject: (id: string) => void
  onCreateProject?: () => void
  onProjects: () => void
  onTransfer?: () => void
  onTrash?: () => void
}) {
  const { request, v2 } = useKnowledgeApi()
  const [projects, setProjects] = useState<Project[] | null>(null)
  const [projectError, setProjectError] = useState('')
  const [retry, setRetry] = useState(0)

  useEffect(() => {
    if (!v2) return
    const controller = new AbortController()
    setProjectError('')
    request<Project[]>('/projects', 'GET', undefined, controller.signal)
      .then(items => {
        if (!controller.signal.aborted) setProjects(items)
      })
      .catch(error => {
        if (!controller.signal.aborted) setProjectError(error.message || 'Não foi possível carregar os projetos.')
      })
    return () => controller.abort()
  }, [v2, workspace.id, retry, request])

  return (
    <div className="workspace-home">
      <nav className="breadcrumbs" aria-label="Localização">
        <PixelIcon name="workspace" /> Workspace
        <span aria-hidden="true">›</span>
        <span aria-current="page">{workspace.name}</span>
      </nav>
      <header className="workspace-home-heading">
        <PixelIcon name="home" size={48} illustrated />
        <div>
          <h1>{workspace.name}</h1>
          <p className="muted">Espaço de conhecimento do workspace</p>
        </div>
      </header>

      <section aria-labelledby="workspace-projects-heading">
        <header className="workspace-section-heading">
          <h2 id="workspace-projects-heading">Projetos</h2>
          {onCreateProject && <button type="button" className="hud-button" onClick={onCreateProject}>
            <PixelIcon name="add" /> Novo projeto
          </button>}
          <button type="button" className="hud-button" onClick={onProjects}>Abrir biblioteca de projetos</button>
        </header>
        {!v2 ? (
          <p className="knowledge-state muted">Nesta versão da API, o catálogo de projetos é compartilhado entre workspaces.</p>
        ) : projectError ? (
          <div className="knowledge-state" role="alert">
            {projectError} <button className="hud-button" onClick={() => setRetry(value => value + 1)}>Recarregar projetos</button>
          </div>
        ) : projects === null ? (
          <p className="knowledge-state muted" role="status">Carregando projetos…</p>
        ) : projects.length ? (
          <ProjectCards projects={projects} onOpen={project => onProject(project.id)} />
        ) : <p className="knowledge-state muted">Nenhum projeto neste workspace.</p>}
      </section>

      <section aria-labelledby="workspace-pages-heading">
        <header className="workspace-section-heading">
          <h2 id="workspace-pages-heading">Páginas do workspace</h2>
          {onCreatePage && <button type="button" className="hud-button" onClick={onCreatePage}>
            <PixelIcon name="add" /> Criar página
          </button>}
        </header>
        {pagesError ? (
          <div className="knowledge-state" role="alert">
            {pagesError} <button className="hud-button" onClick={onRetryPages}>Recarregar páginas</button>
          </div>
        ) : pagesLoading ? (
          <p className="knowledge-state muted" role="status">Carregando páginas…</p>
        ) : pages.length ? (
          <ul className="workspace-page-list">
            {pages.map(page => (
              <li key={page.id}>
                <button type="button" onClick={() => onPage(page.id)}>
                  <PixelIcon name="page" /> <span>{page.title}</span>
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <div className="knowledge-state">
            <p className="muted">Este workspace ainda não tem páginas ativas.</p>
            <div className="editor-controls">
              {onTransfer && <button className="hud-button" onClick={onTransfer}>Mover página existente</button>}
              {onTrash && <button className="hud-button" onClick={onTrash}>Abrir lixeira</button>}
            </div>
          </div>
        )}
      </section>
    </div>
  )
}
