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

import { useState } from 'react'

import WorkspaceSharingV2 from './WorkspaceSharingV2'

import WorkspaceAccessBoundary, {
  accessSignature,
} from './WorkspaceAccessBoundary'

import {
  IdentityClient,
  type IdentitySession,
  type IdentityWorkspace,
} from './apiV2'

const session: IdentitySession = {
  principal_id: 'owner-a',
  username: 'owner',
  display_name: 'Owner A',
  global_role: 'member',
  must_change_password: false,
  absolute_expires: 9999999999,
  idle_expires: 9999999999,
  csrf_token: 'a'.repeat(64),
}

const workspace: IdentityWorkspace = {
  id: 'workspace-a',
  name: 'Principal',
  role: 'owner',
  acl_version: 2,
}

const member = {
  principal_id: 'member-a',
  username: 'member',
  display_name: 'Member A',
  role: 'viewer',
  status: 'active',
}

function json(value: unknown) {
  return new Response(JSON.stringify(value))
}

function setup(
  spaces: IdentityWorkspace[] = [workspace],
  expired = false,
) {
  const fetch = vi.fn(async (
    url: string,
    options: RequestInit,
  ) => {
    const path = new URL(
      url, 'https://villaz.example.test'
    ).pathname

    if (path === '/api/v2/workspaces') {
      return json(spaces)
    }

    if (path.endsWith('/members')) {
      return json({
        workspace_id: workspace.id,
        acl_version: 4,
        items: [member],
      })
    }

    if (path.endsWith('/audit')) {
      return json({ total: 0, items: [] })
    }

    if (path === '/api/v2/auth/reauthenticate') {
      expired = false
      return json({ status: 'ok' })
    }
    if (path.endsWith('/member-lookup')) {
      if (expired) return new Response(JSON.stringify({detail:'Reautenticação obrigatória.'}), {status:403})
      return json({
        principal_id: 'new-a',
        username: 'newuser',
        display_name: 'New User',
      })
    }

    if (options.method !== 'GET') {
      return json({ status: 'ok' })
    }

    throw new Error(`Unexpected request: ${path}`)
  })

  vi.stubGlobal('fetch', fetch)

  vi.spyOn(window, 'confirm')
    .mockReturnValue(true)

  const client = new IdentityClient(
    session, vi.fn()
  )

  render(
    <WorkspaceSharingV2
      client={client}
      onBack={vi.fn()}
    />
  )

  return { client, fetch }
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('Workspace sharing v2', () => {
  it('does not load memberships for viewer workspaces', async () => {
    const { fetch } = setup([
      { ...workspace, role: 'viewer' },
    ])

    await screen.findByText(
      'Você não é proprietário de nenhum workspace.'
    )

    expect(fetch).toHaveBeenCalledTimes(1)
  })

  it('uses membership snapshot ACL when sharing', async () => {
    const { fetch } = setup()

    await screen.findByText('Member A')

    fireEvent.change(
      screen.getByLabelText(
        'Username para compartilhar'
      ),
      { target: { value: 'newuser' } },
    )

    fireEvent.click(
      screen.getByRole('button', {
        name: 'Localizar usuário',
      })
    )

    await screen.findByText('New User')

    fireEvent.click(
      screen.getByRole('button', {
        name: 'Compartilhar workspace',
      })
    )

    await waitFor(() => {
      const call = fetch.mock.calls.find(
        ([url, options]) =>
          url.endsWith('/members/new-a')
          && options.method === 'PUT'
      )

      expect(call).toBeDefined()

      expect(JSON.parse(
        String(call?.[1].body)
      )).toEqual({
        role: 'viewer',
        expected_acl_version: 4,
      })
    })
  })

  it('confirms identity contextually before member lookup', async () => {
    Object.assign(HTMLDialogElement.prototype, {
      showModal(this: HTMLDialogElement) { this.open = true },
      close(this: HTMLDialogElement) { this.open = false },
    })
    const { fetch } = setup([workspace], true)
    await screen.findByText('Member A')
    expect(screen.queryByLabelText('Senha atual')).toBeNull()
    fireEvent.change(screen.getByLabelText('Username para compartilhar'), {target: {value:'newuser'}})
    fireEvent.click(screen.getByRole('button', {name:'Localizar usuário'}))
    fireEvent.change(await screen.findByLabelText('Senha atual'), {target: {value:'synthetic-password'}})
    fireEvent.click(screen.getByRole('button', {name:'Confirmar identidade'}))
    await screen.findByText('New User')
    expect(fetch.mock.calls.filter(([url]) => url.includes('/member-lookup?'))).toHaveLength(2)
    expect(screen.queryByLabelText('Senha atual')).toBeNull()
  })

  it('does not remove access if confirmation is refused', async () => {
    const { fetch } = setup()

    await screen.findByText('Member A')

    vi.mocked(window.confirm)
      .mockReturnValue(false)

    fireEvent.click(
      screen.getByRole('button', {
        name: 'Remover acesso',
      })
    )

    expect(fetch.mock.calls.some(
      ([, options]) => options.method === 'DELETE'
    )).toBe(false)
  })

  it('requires explicit ownership confirmation', async () => {
    const { fetch } = setup()

    await screen.findByText('Member A')

    const prompt = vi.spyOn(window, 'prompt')
      .mockReturnValue('wrong')

    const button = screen.getByRole('button', {
      name: 'Transferir propriedade',
    })

    fireEvent.click(button)

    expect(fetch.mock.calls.some(
      ([url]) => url.endsWith('/ownership')
    )).toBe(false)

    prompt.mockReturnValue('member')

    fireEvent.click(button)

    await waitFor(() => {
      const call = fetch.mock.calls.find(
        ([url, options]) =>
          url.endsWith('/ownership')
          && options.method === 'POST'
      )

      expect(call).toBeDefined()

      expect(JSON.parse(
        String(call?.[1].body)
      )).toEqual({
        new_owner_id: 'member-a',
        confirmation: 'member-a',
        expected_acl_version: 4,
      })
    })
  })

  it('discards private component state when ACL changes', async () => {
    let spaces = [workspace]

    vi.stubGlobal('fetch', vi.fn(async () =>
      json({ workspaces: spaces })
    ))

    vi.spyOn(document, 'visibilityState', 'get')
      .mockReturnValue('visible')

    const client = new IdentityClient(
      session, vi.fn()
    )

    function PrivateState() {
      const [draft, setDraft] = useState('')

      return (
        <input
          aria-label="Private draft"
          value={draft}
          onChange={event => setDraft(event.target.value)}
        />
      )
    }

    render(
      <WorkspaceAccessBoundary
        client={client}
        onLogout={vi.fn()}
      >
        <PrivateState/>
      </WorkspaceAccessBoundary>
    )

    const input = await screen.findByLabelText(
      'Private draft'
    ) as HTMLInputElement

    fireEvent.change(input, {
      target: { value: 'private-draft' },
    })

    expect(input.value).toBe('private-draft')

    spaces = [{
      ...workspace,
      role: 'viewer',
      acl_version: 3,
    }]

    fireEvent.focus(window)

    await waitFor(() => {
      const current = screen.getByLabelText(
        'Private draft'
      ) as HTMLInputElement

      expect(current.value).toBe('')
      expect(current).not.toBe(input)
    })

    expect(
      accessSignature([workspace])
    ).not.toBe(
      accessSignature(spaces)
    )
  })
})
