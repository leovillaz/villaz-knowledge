import {
  afterEach,
  describe,
  expect,
  it,
  vi,
} from 'vitest'

import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react'

import AdminPanelV2 from './AdminPanelV2'

import {
  IdentityClient,
  type IdentitySession,
} from './apiV2'

Object.assign(HTMLDialogElement.prototype, {
  showModal(this: HTMLDialogElement) { this.open = true },
  close(this: HTMLDialogElement) { this.open = false },
})

const identity: IdentitySession = {
  principal_id: 'admin-a',
  username: 'admin',
  display_name: 'Administrator',
  global_role: 'administrator',
  must_change_password: false,
  absolute_expires: 9999999999,
  idle_expires: 9999999999,
  csrf_token: 'a'.repeat(64),
}

const account = {
  id: 'member-a',
  username: 'member',
  display_name: 'Synthetic Member',
  email: null,
  global_role: 'member',
  status: 'active',
  credential_version: 4,
  must_change_password: false,
  created_at: 1000,
  updated_at: 1000,
}

const temporaryPassword =
  'synthetic-temporary-password'

function json(data: unknown, status = 200) {
  return new Response(
    JSON.stringify(data),
    { status }
  )
}

function setup(
  session = identity,
  total = 1,
  expired = false,
) {
  const fetch = vi.fn(async (
    url: string,
    options: RequestInit,
  ) => {
    const parsed = new URL(
      url, 'https://villaz.example.test'
    )

    const path = parsed.pathname

    if (
      path === '/api/v2/admin/users'
      && options.method === 'GET'
    ) {
      return json({
        total,
        items: [account],
      })
    }

    if (
      path === '/api/v2/admin/sessions'
      && options.method === 'GET'
    ) {
      return json({
        total: 1,
        items: [{
          id: 'session-a',
          principal_id: account.id,
          username: account.username,
          current: false,
          created_at: 1000,
          absolute_expires: 9999999999,
          idle_expires: 9999999999,
        }],
      })
    }

    if (
      path === '/api/v2/admin/audit'
      && options.method === 'GET'
    ) {
      return json({
        total: 1,
        items: [{
          id: 'event-a',
          occurred_at: 1000,
          actor_id: 'admin-a',
          target_id: 'member-a',
          action: 'ACCOUNT_CREATED',
          result: 'success',
          correlation_id: 'correlation-a',
          actor_username: 'admin',
          target_username: 'member',
        }],
      })
    }

    if (
      path === '/api/v2/auth/reauthenticate'
      && options.method === 'POST'
    ) {
      expired = false
      return json({ status: 'ok' })
    }

    if (options.method === 'PATCH' && expired) {
      return json({detail: 'Reautenticação obrigatória.'}, 403)
    }

    if (options.method !== 'GET') {
      return json(account)
    }

    throw new Error(
      `Requisição inesperada: ${url}`
    )
  })

  vi.stubGlobal('fetch', fetch)

  vi.spyOn(window, 'confirm')
    .mockReturnValue(true)

  const lost = vi.fn()

  const client = new IdentityClient(
    session, lost
  )

  const onOpenKnowledge = vi.fn()
  const view = render(
    <AdminPanelV2
      client={client}
      onBack={vi.fn()}
      onOpenKnowledge={onOpenKnowledge}
      onLogout={vi.fn()}
    />
  )

  return {
    ...view,
    client,
    onOpenKnowledge,
    fetch,
    lost,
  }
}

function accountAction(label: string) {
  fireEvent.click(screen.getByRole('button', { name: 'Ações de member' }))
  fireEvent.click(screen.getByRole('menuitem', { name: label }))
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('Administration Panel v2', () => {
  it('blocks administration for members', () => {
    const { fetch } = setup({
      ...identity,
      global_role: 'member',
    })

    expect(screen.getByRole('alert').textContent)
      .toContain('Administração não autorizada')

    expect(fetch).not.toHaveBeenCalled()
  })

  it('shares the Notebook shell and returns to the existing knowledge view', async () => {
    const { onOpenKnowledge } = setup()
    await screen.findByText('Synthetic Member')

    expect(screen.getByRole('banner', { name: 'VillaZ Notebook' }).textContent).toContain('VillaZ Knowledge')
    expect(screen.getByRole('heading', { name: 'Administração' })).toBeTruthy()
    expect(screen.getByRole('contentinfo', { name: 'Metadados da aplicação' }).textContent)
      .toContain('Metadados indisponíveis')
    expect(screen.queryByText(/\bDEV\b/)).toBeNull()
    expect(screen.getByRole('navigation', { name: 'Administração do Notebook' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Início' }))
    expect(onOpenKnowledge).toHaveBeenCalledOnce()
  })

  it('loads users using the bound session', async () => {
    const { fetch } = setup()

    await screen.findByText('Synthetic Member')

    expect(fetch.mock.calls[0][0]).toBe(
      '/api/v2/admin/users?limit=25&offset=0'
    )

    const headers = new Headers(
      fetch.mock.calls[0][1].headers
    )

    expect(headers.get('X-VillaZ-CSRF'))
      .toBe(identity.csrf_token)
  })

  it('paginates the account list', async () => {
    const { fetch } = setup(identity, 26)

    await screen.findByText('Synthetic Member')

    fireEvent.click(
      screen.getByRole('button', {
        name: 'Próxima',
      })
    )

    await waitFor(() => {
      expect(fetch.mock.calls.some(([url]) =>
        url.includes('offset=25')
      )).toBe(true)
    })
  })

  it('creates a temporary account and clears password input', async () => {
    const { fetch } = setup()

    await screen.findByText('Synthetic Member')

    fireEvent.click(screen.getByRole('button', { name: 'Novo usuário' }))
    fireEvent.change(
      screen.getByLabelText('Usuário'),
      { target: { value: 'newmember' } },
    )

    fireEvent.change(
      screen.getByLabelText('Nome de exibição'),
      { target: { value: 'New Member' } },
    )

    const password = screen.getByLabelText(
      'Senha temporária',
      { exact: true },
    ) as HTMLInputElement

    fireEvent.change(password, {
      target: { value: temporaryPassword },
    })

    fireEvent.click(
      screen.getByRole('button', {
        name: 'Criar usuário',
      })
    )

    await waitFor(() => {
      const call = fetch.mock.calls.find(
        ([url, options]) =>
          url === '/api/v2/admin/users'
          && options.method === 'POST'
      )

      expect(call).toBeDefined()

      expect(JSON.parse(
        String(call?.[1].body)
      )).toEqual({
        username: 'newmember',
        display_name: 'New Member',
        email: null,
        password: temporaryPassword,
        global_role: 'member',
      })
    })

    expect(password.value).toBe('')
  })

  it('renders a user table with the global profile and account status', async () => {
    setup()
    await screen.findByText('Synthetic Member')
    expect(screen.getByRole('table', { name: 'Usuários' })).toBeTruthy()
    expect(screen.getByRole('columnheader', { name: 'Perfil global' })).toBeTruthy()
    expect(screen.getByText('Membro')).toBeTruthy()
    expect(screen.getByText('Ativo')).toBeTruthy()
  })

  it('clears the temporary password and uses the displayed version after confirming reset', async () => {
    const { fetch } = setup()
    await screen.findByText('Synthetic Member')
    accountAction('Resetar senha')
    const password = screen.getByLabelText('Nova senha temporária de member') as HTMLInputElement
    fireEvent.change(password, { target: { value: temporaryPassword } })
    fireEvent.click(screen.getByRole('button', { name: 'Confirmar reset' }))

    await screen.findByText('Senha temporária definida. Novo login obrigatório.')
    const reset = fetch.mock.calls.find(([url]) => url.endsWith('/member-a/reset-password'))
    expect(JSON.parse(String(reset?.[1].body))).toEqual({
      password: temporaryPassword,
      expected_credential_version: 4,
    })
    expect(password.value).toBe('')
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('uses the displayed credential version for role changes', async () => {
    const { fetch } = setup()

    await screen.findByText('Synthetic Member')

    accountAction('Promover a administrador')

    await waitFor(() => {
      const call = fetch.mock.calls.find(
        ([url, options]) =>
          url === '/api/v2/admin/users/member-a'
          && options.method === 'PATCH'
      )

      expect(call).toBeDefined()

      expect(JSON.parse(
        String(call?.[1].body)
      )).toEqual({
        global_role: 'administrator',
        status: 'active',
        expected_credential_version: 4,
      })
    })
  })

  it('does not change account access if confirmation is refused', async () => {
    const { fetch } = setup()

    await screen.findByText('Synthetic Member')

    vi.mocked(window.confirm)
      .mockReturnValue(false)

    accountAction('Desativar conta')

    expect(fetch.mock.calls.some(
      ([, options]) => options.method === 'PATCH'
    )).toBe(false)
  })

  it('filters sessions by account and revokes the selected session', async () => {
    const { fetch } = setup()

    await screen.findByText('Synthetic Member')

    accountAction('Ver sessões')

    await screen.findByText('Conta: member')

    const revoke = await screen.findByRole(
      'button',
      { name: 'Revogar sessão' },
    )

    expect(fetch.mock.calls.some(([url]) =>
      url.includes('principal_id=member-a')
    )).toBe(true)

    fireEvent.click(revoke)

    await waitFor(() => {
      expect(fetch.mock.calls.some(
        ([url, options]) =>
          url === '/api/v2/admin/sessions/session-a'
          && options.method === 'DELETE'
      )).toBe(true)
    })
  })

  it('loads administrative audit without workspace data', async () => {
    const { fetch } = setup()

    await screen.findByText('Synthetic Member')

    fireEvent.click(
      screen.getByRole('button', {
        name: 'Auditoria',
      })
    )

    await screen.findByText('Conta criada', {selector: 'strong'})
    const results = screen.getByRole('region', { name: 'Resultados da auditoria' })
    expect(results.tabIndex).toBe(0)
    expect(document.getElementById(results.getAttribute('aria-describedby') ?? '')?.textContent)
      .toContain('Resultado e Detalhes')
    expect(screen.getByRole('columnheader', { name: 'Resultado' })).toBeTruthy()
    expect(screen.getByRole('columnheader', { name: 'Detalhes' })).toBeTruthy()
    expect(screen.getAllByText('admin', {exact: true}).length).toBeGreaterThan(0)
    fireEvent.change(screen.getByLabelText('Resultado'), {target: {value: 'denied'}})
    fireEvent.click(screen.getByRole('button', {name: 'Filtrar'}))
    await waitFor(() => expect(fetch.mock.calls.some(([url]) => url.includes('result=denied'))).toBe(true))

    expect(fetch.mock.calls.some(([url]) =>
      url.startsWith('/api/v2/admin/audit?')
    )).toBe(true)

    expect(
      screen.queryByText('Synthetic Member')
    ).toBeNull()
  })

  it('requests identity only after a challenge and retries the original version once', async () => {
    const { fetch } = setup(identity, 1, true)
    await screen.findByText('Synthetic Member')
    expect(screen.queryByLabelText('Senha atual')).toBeNull()
    accountAction('Promover a administrador')
    const input = await screen.findByLabelText('Senha atual') as HTMLInputElement
    fireEvent.change(input, {target: {value: temporaryPassword}})
    fireEvent.click(screen.getByRole('button', {name: 'Confirmar identidade'}))
    await waitFor(() => expect(fetch.mock.calls.filter(([, options]) => options.method === 'PATCH')).toHaveLength(2))
    const updates = fetch.mock.calls.filter(([, options]) => options.method === 'PATCH')
    expect(updates[0][1].body).toBe(updates[1][1].body)
    expect(JSON.parse(String(updates[1][1].body)).expected_credential_version).toBe(4)
    expect(input.value).toBe('')
    await waitFor(() => expect(screen.queryByLabelText('Senha atual')).toBeNull())
  })

  it('does not retry a sensitive operation after contextual cancellation', async () => {
    const { fetch } = setup(identity, 1, true)
    await screen.findByText('Synthetic Member')
    accountAction('Promover a administrador')
    await screen.findByRole('dialog', {name: 'Confirmar identidade'})
    fireEvent.click(screen.getByRole('button', {name: 'Cancelar'}))
    await screen.findByText('Operação cancelada.')
    expect(fetch.mock.calls.filter(([, options]) => options.method === 'PATCH')).toHaveLength(1)
    expect(fetch.mock.calls.some(([url]) => url === '/api/v2/auth/reauthenticate')).toBe(false)
  })

  it('rejects administration with a temporary password', () => {
    const { fetch } = setup({
      ...identity,
      must_change_password: true,
    })

    expect(screen.getByRole('alert').textContent)
      .toContain('Administração não autorizada')

    expect(fetch).not.toHaveBeenCalled()
  })
})
