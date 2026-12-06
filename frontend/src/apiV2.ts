/** Transporte v2 isolado da sessão global da API v1. */

export type GlobalRole = 'administrator' | 'member'
export type WorkspaceRole = 'owner' | 'editor' | 'viewer'

export interface RuntimeMetadata {
  environment: 'dev' | 'prd'
  schema_version: number
}

export async function fetchRuntime(
  signal?: AbortSignal,
): Promise<RuntimeMetadata> {
  const value = await transport<RuntimeMetadata>(
    '/runtime',
    'GET',
    undefined,
    undefined,
    signal,
  )

  if (
    !value
    || !Number.isInteger(value.schema_version)
    || !(
      (
        value.environment === 'prd'
        && value.schema_version === 6
      )
      || (
        value.environment === 'dev'
        && [6004, 6005, 6].includes(value.schema_version)
      )
    )
  ) {
    throw new Error('Metadados de ambiente inválidos.')
  }

  return value
}

export interface IdentitySession {
  principal_id: string
  username: string
  display_name: string
  global_role: GlobalRole
  must_change_password: boolean
  absolute_expires: number
  idle_expires: number
  csrf_token: string
}

export interface IdentityProfile {
  id: string
  username: string
  display_name: string
  email: string | null
  global_role: GlobalRole
  must_change_password: boolean
}

export interface IdentityWorkspace {
  id: string
  name: string
  role: WorkspaceRole
  acl_version: number
}

export interface IdentitySessionItem {
  id: string
  principal_id: string
  username: string
  created_at: number
  absolute_expires: number
  idle_expires: number
  last_authenticated_at: number
  current: boolean
}

export interface Collection<T> {
  total: number
  items: T[]
}

export class V2ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
    public readonly sessionInvalid = false,
  ) {
    super(message)
    this.name = 'V2ApiError'
  }
}

export class StaleIdentityError extends Error {
  constructor() {
    super('A identidade desta requisição não está mais ativa.')
    this.name = 'StaleIdentityError'
  }
}

function verifyPath(path: string) {
  if (
    !path.startsWith('/')
    || path.startsWith('//')
    || path.includes('\\')
  ) {
    throw new Error('Rota de API inválida.')
  }

  const url = new URL(
    `/api/v2${path}`,
    'https://villaz.invalid',
  )

  if (
    url.origin !== 'https://villaz.invalid'
    || !url.pathname.startsWith('/api/v2/')
  ) {
    throw new Error('Rota fora da API v2.')
  }
}

async function transport<T>(
  path: string,
  method = 'GET',
  body?: unknown,
  csrf?: string,
  signal?: AbortSignal,
): Promise<T> {
  verifyPath(path)

  if (signal?.aborted) throw new StaleIdentityError()

  const headers = new Headers({
    Accept: 'application/json',
  })

  if (csrf) {
    headers.set('X-VillaZ-CSRF', csrf)
  }

  if (body !== undefined) {
    headers.set('Content-Type', 'application/json')
  }

  let response: Response

  try {
    response = await fetch(`/api/v2${path}`, {
      method,
      headers,
      signal,
      credentials: 'same-origin',
      cache: 'no-store',
      redirect: 'error',
      body: body === undefined
        ? undefined
        : JSON.stringify(body),
    })
  } catch {
    if (signal?.aborted) throw new StaleIdentityError()
    throw new Error('Falha de conexão com a API.')
  }

  if (signal?.aborted) throw new StaleIdentityError()

  const data = response.status === 204
    ? undefined
    : await response.json().catch(() => null)

  if (signal?.aborted) throw new StaleIdentityError()

  if (!response.ok) {
    throw new V2ApiError(
      response.status,
      typeof data?.detail === 'string'
        ? data.detail
        : `Erro HTTP ${response.status}`,
      response.status === 401
        || (
          response.status === 403
          && response.headers.get(
            'X-VillaZ-Auth-Error'
          ) === 'csrf'
        ),
    )
  }

  if (data === null) {
    throw new Error('Resposta inválida da API.')
  }

  return data as T
}

function validateSession(value: IdentitySession) {
  if (
    !value
    || typeof value.principal_id !== 'string'
    || !value.principal_id
    || typeof value.username !== 'string'
    || typeof value.display_name !== 'string'
    || !['administrator', 'member'].includes(value.global_role)
    || typeof value.must_change_password !== 'boolean'
    || !Number.isFinite(value.absolute_expires)
    || !Number.isFinite(value.idle_expires)
    || typeof value.csrf_token !== 'string'
    || !/^[a-f0-9]{64}$/.test(value.csrf_token)
  ) {
    throw new Error('Contrato de sessão inválido.')
  }

  return value
}

/** Uma instância pertence exclusivamente a uma sessão.
 *
 * Não é possível reativar ou substituir a identidade
 * de uma instância encerrada.
 */
export class IdentityClient {
  private readonly controller = new AbortController()

  readonly session: Readonly<IdentitySession>

  constructor(
    session: IdentitySession,
    private readonly onLost: () => void,
  ) {
    this.session = Object.freeze({
      ...validateSession(session),
    })
  }

  get active() {
    return !this.controller.signal.aborted
  }

  close() {
    this.controller.abort()
  }

  private lose() {
    if (!this.active) return
    this.close()
    this.onLost()
  }

  async request<T>(
    path: string,
    method = 'GET',
    body?: unknown,
  ): Promise<T> {
    if (!this.active) throw new StaleIdentityError()

    try {
      const result = await transport<T>(
        path,
        method,
        body,
        this.session.csrf_token,
        this.controller.signal,
      )

      if (!this.active) throw new StaleIdentityError()

      return result

    } catch (error) {
      if (!this.active) throw new StaleIdentityError()

      if (
        error instanceof V2ApiError
        && error.sessionInvalid
      ) {
        this.lose()
      }

      throw error
    }
  }

  async verify() {
    const current = validateSession(
      await this.request<IdentitySession>(
        '/auth/session'
      )
    )

    if (
      current.principal_id !== this.session.principal_id
      || current.csrf_token !== this.session.csrf_token
      || current.global_role !== this.session.global_role
      || current.must_change_password
        !== this.session.must_change_password
    ) {
      this.lose()
      throw new StaleIdentityError()
    }

    return current
  }

  profile() {
    return this.request<IdentityProfile>('/me/profile')
  }

  updateProfile(
    display_name: string,
    email: string | null,
  ) {
    return this.request<IdentityProfile>(
      '/me/profile', 'PATCH', {
        display_name, email,
      }
    )
  }

  workspaces() {
    return this.request<IdentityWorkspace[]>(
      '/workspaces'
    )
  }

  sessions() {
    return this.request<Collection<IdentitySessionItem>>(
      '/me/sessions?limit=100'
    )
  }

  revokeSession(id: string) {
    return this.request<{ status: string }>(
      `/me/sessions/${encodeURIComponent(id)}`,
      'DELETE',
    )
  }

  changePassword(
    current_password: string,
    new_password: string,
  ) {
    return this.request<void>(
      '/me/password',
      'POST',
      { current_password, new_password },
    )
  }
}

export async function restoreIdentity(
  signal?: AbortSignal,
): Promise<IdentitySession> {
  return validateSession(
    await transport<IdentitySession>(
      '/auth/session',
      'GET',
      undefined,
      undefined,
      signal,
    )
  )
}

export async function loginIdentity(
  username: string,
  password: string,
  signal?: AbortSignal,
): Promise<IdentitySession> {
  const initial = await transport<{
    principal_id: string
    csrf_token: string
  }>(
    '/auth/login',
    'POST',
    { username, password },
    undefined,
    signal,
  )

  if (
    typeof initial?.principal_id !== 'string'
    || typeof initial?.csrf_token !== 'string'
    || !/^[a-f0-9]{64}$/.test(initial.csrf_token)
  ) {
    throw new Error('Resposta de autenticação inválida.')
  }

  const session = validateSession(
    await transport<IdentitySession>(
      '/auth/session',
      'GET',
      undefined,
      initial.csrf_token,
      signal,
    )
  )

  if (
    session.principal_id !== initial.principal_id
    || session.csrf_token !== initial.csrf_token
  ) {
    throw new StaleIdentityError()
  }

  return session
}

export async function logoutIdentity(
  client: IdentityClient,
): Promise<void> {
  const csrf = client.session.csrf_token

  // Impede novas operações pela interface antiga,
  // mesmo se o logout remoto falhar.
  client.close()

  await transport<void>(
    '/auth/logout',
    'POST',
    undefined,
    csrf,
  )
}
