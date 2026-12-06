import {
  afterEach,
  describe,
  expect,
  it,
  vi,
} from 'vitest'

import {
  IdentityClient,
  type IdentitySession,
  StaleIdentityError,
  V2ApiError,
  loginIdentity,
  logoutIdentity,
} from './apiV2'

function identity(id = 'principal-a'): IdentitySession {
  return {
    principal_id: id,
    username: id,
    display_name: id,
    global_role: 'member',
    must_change_password: false,
    absolute_expires: 9999999999,
    idle_expires: 9999999999,
    csrf_token: (id === 'principal-a' ? 'a' : 'b').repeat(64),
  }
}

function response(data: unknown, status = 200) {
  return new Response(
    JSON.stringify(data),
    {
      status,
      headers: {
        'Content-Type': 'application/json',
      },
    },
  )
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('IdentityClient v2', () => {
  it('binds reads to the expected session', async () => {
    const fetch = vi.fn()
      .mockResolvedValue(response([]))

    vi.stubGlobal('fetch', fetch)

    const client = new IdentityClient(
      identity(), vi.fn()
    )

    await client.workspaces()

    expect(fetch.mock.calls[0][0])
      .toBe('/api/v2/workspaces')

    const options = fetch.mock.calls[0][1]

    expect(options.headers.get('X-VillaZ-CSRF'))
      .toBe('a'.repeat(64))

    expect(options.cache).toBe('no-store')
    expect(options.credentials).toBe('same-origin')
  })

  it('rejects successful responses from a closed identity', async () => {
    let resolve!: (value: Response) => void

    const fetch = vi.fn().mockImplementation(
      () => new Promise<Response>(done => {
        resolve = done
      })
    )

    vi.stubGlobal('fetch', fetch)

    const previous = new IdentityClient(
      identity(), vi.fn()
    )

    const pending = previous.workspaces()
    const assertion = expect(pending)
      .rejects.toBeInstanceOf(StaleIdentityError)

    previous.close()

    resolve(response([{ id: 'private-old' }]))

    await assertion
  })

  it('cannot reuse a closed client', async () => {
    const fetch = vi.fn()
    vi.stubGlobal('fetch', fetch)

    const client = new IdentityClient(
      identity(), vi.fn()
    )

    client.close()

    await expect(client.profile())
      .rejects.toBeInstanceOf(StaleIdentityError)

    expect(fetch).not.toHaveBeenCalled()
  })

  it('invalidates a session after HTTP 401', async () => {
    const lost = vi.fn()

    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        response({ detail: 'Sessão inválida' }, 401)
      )
    )

    const client = new IdentityClient(identity(), lost)

    await expect(client.profile())
      .rejects.toBeInstanceOf(V2ApiError)

    expect(client.active).toBe(false)
    expect(lost).toHaveBeenCalledTimes(1)
  })

  it('keeps session active after ordinary permission denial', async () => {
    const lost = vi.fn()

    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        response({ detail: 'Não autorizado' }, 403)
      )
    )

    const client = new IdentityClient(identity(), lost)

    await expect(client.profile())
      .rejects.toBeInstanceOf(V2ApiError)

    expect(client.active).toBe(true)
    expect(lost).not.toHaveBeenCalled()
  })

  it('invalidates an old CSRF binding', async () => {
    const lost = vi.fn()

    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({ detail: 'CSRF inválido' }),
          {
            status: 403,
            headers: {
              'X-VillaZ-Auth-Error': 'csrf',
            },
          },
        )
      )
    )

    const client = new IdentityClient(identity(), lost)

    await expect(client.profile())
      .rejects.toBeInstanceOf(V2ApiError)

    expect(client.active).toBe(false)
    expect(lost).toHaveBeenCalledTimes(1)
  })

  it('detects a different identity during verification', async () => {
    const lost = vi.fn()

    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        response(identity('principal-b'))
      )
    )

    const client = new IdentityClient(identity(), lost)

    await expect(client.verify())
      .rejects.toBeInstanceOf(StaleIdentityError)

    expect(client.active).toBe(false)
    expect(lost).toHaveBeenCalledTimes(1)
  })

  it('validates identity after login', async () => {
    const fetch = vi.fn()
      .mockResolvedValueOnce(response(identity()))
      .mockResolvedValueOnce(response(identity()))

    vi.stubGlobal('fetch', fetch)

    const session = await loginIdentity(
      'principal-a',
      'synthetic-password',
    )

    expect(session.principal_id).toBe('principal-a')

    expect(fetch.mock.calls[1][1].headers
      .get('X-VillaZ-CSRF'))
      .toBe('a'.repeat(64))
  })

  it('rejects an account change during login', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn()
        .mockResolvedValueOnce(response(identity()))
        .mockResolvedValueOnce(
          response(identity('principal-b'))
        )
    )

    await expect(loginIdentity(
      'principal-a', 'synthetic-password'
    )).rejects.toBeInstanceOf(StaleIdentityError)
  })

  it('does not reopen local state when logout fails', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockRejectedValue(
        new Error('synthetic-network-failure')
      )
    )

    const client = new IdentityClient(
      identity(), vi.fn()
    )

    await expect(logoutIdentity(client)).rejects.toThrow()

    expect(client.active).toBe(false)
  })

  it('rejects paths that escape API v2', async () => {
    const fetch = vi.fn()
    vi.stubGlobal('fetch', fetch)

    const client = new IdentityClient(
      identity(), vi.fn()
    )

    await expect(
      client.request('/../v1/workspaces')
    ).rejects.toThrow()

    expect(fetch).not.toHaveBeenCalled()
  })
})
