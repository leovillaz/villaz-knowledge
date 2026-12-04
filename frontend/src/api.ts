export interface Session {
  csrf_token: string
  schema_version: number
  environment: string
}

export class ApiError extends Error {
  constructor(public readonly status: number, message: string) {
    super(message)
  }
}

let csrfToken = ''
let sessionVersion = 0
let onSessionLost: (() => void) | undefined

export function setSession(session: Session | null) {
  csrfToken = session?.csrf_token ?? ''
  sessionVersion += 1
}

export function observeSessionLoss(listener: () => void) {
  onSessionLost = listener
  return () => { onSessionLost = undefined }
}

export interface Workspace {
  id: string
  name: string
  role?: 'owner' | 'editor' | 'viewer'
  acl_version?: number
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
  generation?: number
  acl_version?: number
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
  snapshot?: {
    document_id: string
    workspace_id: string
    revision: number
    generation: number
    acl_version: number
  }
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

export async function request<T>(
  path: string,
  method = 'GET',
  body?: unknown,
  signal?: AbortSignal,
): Promise<T> {
  const version = sessionVersion
  const headers = new Headers({ Accept: 'application/json' })
  if (body !== undefined) headers.set('Content-Type', 'application/json')
  if (method !== 'GET' && csrfToken) headers.set('X-VillaZ-CSRF', csrfToken)

  let response: Response
  try {
    response = await fetch(`/api/v1${path}`, {
      method,
      signal,
      headers,
      credentials: 'same-origin',
      cache: 'no-store',
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch (error) {
    if (signal?.aborted) throw error
    throw new Error('Falha de conexão com a API.')
  }

  if (response.ok && response.status === 204) return undefined as T
  const data = await response.json().catch(() => null)

  if (!response.ok) {
    const sessionLost = response.status === 401
      || (response.status === 403 && response.headers.get('X-VillaZ-Auth-Error') === 'csrf')
    if (sessionLost && csrfToken && version === sessionVersion && !signal?.aborted && path !== '/auth/login') {
      setSession(null)
      onSessionLost?.()
    }
    throw new ApiError(response.status, typeof data?.detail === 'string'
      ? data.detail
      : `Erro HTTP ${response.status}`)
  }
  if (data === null) throw new Error('Resposta inválida da API.')
  return data as T
}

function get<T>(path: string, signal?: AbortSignal) {
  return request<T>(path, 'GET', undefined, signal)
}

export const api = {
  login: (password: string) => request<Session>('/auth/login', 'POST', { password }),

  session: (signal?: AbortSignal) => get<Session>('/auth/session', signal),

  logout: () => request<void>('/auth/logout', 'POST'),

  workspaces: (s?: AbortSignal) =>
    get<Workspace[]>('/workspaces', s),

  pages: (id: string, s?: AbortSignal) =>
    get<PageNode[]>(`/workspaces/${encodeURIComponent(id)}/pages`, s),

  workspaceTags: (id: string, s?: AbortSignal) =>
    get<Tag[]>(`/workspaces/${encodeURIComponent(id)}/tags`, s),

  pagesByTags: (id: string, tags: string[], s?: AbortSignal) => {
    const params = new URLSearchParams()
    tags.forEach(tag => params.append('tag_id', tag))
    return get<PageNode[]>(`/workspaces/${encodeURIComponent(id)}/pages?${params}`, s)
  },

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
