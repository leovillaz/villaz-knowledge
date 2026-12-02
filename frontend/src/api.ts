export interface Health {
  status: string
  application: string
  api_version: string
  schema_version: number
  environment: string
}

export interface Workspace {
  id: string
  name: string
}

export interface PageNode {
  id: string
  parent_id: string | null
  position: number
  title: string
  status: string
}

export interface Page {
  document_id: string
  workspace_id: string
  parent_id: string | null
  title: string
  content: string
  status: string
  revision: number
  project_id: string | null
  updated_at: string
}

export interface Tag {
  id: string
  name: string
}

export interface Reference {
  id: string
  title: string
}

export interface References {
  references: Reference[]
  backlinks: Reference[]
}

export interface Revision {
  revision: number
  title: string
  content: string
  created_at: string
}

export interface Source {
  id: string
  title: string
}

export interface SearchResult {
  id: string
  title: string
  excerpt: string
}

async function get<T>(
  path: string,
  signal?: AbortSignal,
): Promise<T> {
  const response = await fetch(`/api/v1${path}`, {
    signal,
    headers: { Accept: 'application/json' },
  })

  if (!response.ok) {
    throw new Error(`Falha na API: HTTP ${response.status}`)
  }

  return response.json() as Promise<T>
}

export const api = {
  health: (s?: AbortSignal) =>
    get<Health>('/health', s),

  workspaces: (s?: AbortSignal) =>
    get<Workspace[]>('/workspaces', s),

  pages: (id: string, s?: AbortSignal) =>
    get<PageNode[]>(`/workspaces/${encodeURIComponent(id)}/pages`, s),

  page: (id: string, s?: AbortSignal) =>
    get<Page>(`/pages/${encodeURIComponent(id)}`, s),

  tags: (id: string, s?: AbortSignal) =>
    get<Tag[]>(`/pages/${encodeURIComponent(id)}/tags`, s),

  references: (id: string, s?: AbortSignal) =>
    get<References>(`/pages/${encodeURIComponent(id)}/references`, s),

  revisions: (id: string, s?: AbortSignal) =>
    get<Revision[]>(`/pages/${encodeURIComponent(id)}/revisions`, s),

  sources: (id: string, s?: AbortSignal) =>
    get<Source[]>(`/pages/${encodeURIComponent(id)}/conversations`, s),

  search: (workspace: string, query: string, s?: AbortSignal) =>
    get<SearchResult[]>('/search?' + new URLSearchParams({
      workspace_id: workspace,
      q: query,
    }), s),
}
