import {
  afterEach,
  describe,
  expect,
  it,
  vi,
} from 'vitest'

import {
  cleanup,
  render,
  screen,
} from '@testing-library/react'

import { IdentityClient } from './apiV2'
import type { IdentitySession } from './apiV2'
import type { Page } from './api'

import {
  KnowledgeIdentity,
  KnowledgeScope,
  useKnowledgeApi,
  createKnowledgeTransport,
  pagePrecondition,
  assertHistorySnapshot,
} from './KnowledgeContext'

import { restorePageRevision } from './mutations'

const session: IdentitySession = {
  principal_id: 'user-a',
  username: 'user-a',
  display_name: 'User A',
  global_role: 'member',
  must_change_password: false,
  absolute_expires: 9999999999,
  idle_expires: 9999999999,
  csrf_token: 'a'.repeat(64),
}

const workspace = {
  id: 'workspace-a',
  name: 'Principal',
  role: 'owner' as const,
  acl_version: 2,
}

const page: Page = {
  document_id: 'page-a',
  workspace_id: workspace.id,
  parent_id: null,
  title: 'Página sintética',
  content: 'Conteúdo autorizado',
  status: 'active',
  revision: 3,
  generation: 5,
  acl_version: 2,
  project_id: null,
  updated_at: 'synthetic',
}

function json(value: unknown) {
  return new Response(JSON.stringify(value))
}

function client() {
  return new IdentityClient(session, vi.fn())
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('Knowledge Context v2', () => {
  it('scopes project requests to the selected workspace', async () => {
    const fetch = vi.fn().mockResolvedValue(json([]))
    vi.stubGlobal('fetch', fetch)

    const transport = createKnowledgeTransport(
      client(), workspace
    )

    await transport.request('/projects')

    expect(fetch.mock.calls[0][0])
      .toBe('/api/v2/workspaces/workspace-a/projects')
  })

  it('scopes conversation searches and catalogs', async () => {
    const fetch = vi.fn()
      .mockResolvedValueOnce(json({ total: 0, items: [] }))
      .mockResolvedValueOnce(json({ total: 0, items: [] }))

    vi.stubGlobal('fetch', fetch)

    const transport = createKnowledgeTransport(
      client(), workspace
    )

    await transport.request('/conversations?q=test')
    await transport.request('/conversations/search?q=test')

    expect(fetch.mock.calls[0][0]).toBe(
      '/api/v2/workspaces/workspace-a/conversations?q=test'
    )

    expect(fetch.mock.calls[1][0]).toBe(
      '/api/v2/workspaces/workspace-a/conversations/search?q=test'
    )
  })

  it('rejects global catalog requests without workspace', async () => {
    const fetch = vi.fn()
    vi.stubGlobal('fetch', fetch)

    const transport = createKnowledgeTransport(client())

    await expect(
      transport.request('/projects')
    ).rejects.toThrow('Selecione um workspace.')

    expect(fetch).not.toHaveBeenCalled()
  })

  it('unwraps the authorized search result envelope', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      json({
        total: 1,
        items: [{ id: 'page-a', title: 'Synthetic' }],
      })
    ))

    const transport = createKnowledgeTransport(client())

    const items = await transport.api.search(
      workspace.id, 'synthetic'
    )

    expect(items).toHaveLength(1)
    expect(items[0].id).toBe('page-a')
  })

  it('rejects page updates with incomplete preconditions', () => {
    expect(() => pagePrecondition({
      ...page, acl_version: undefined,
    })).toThrow()
  })

  it('binds writes to the original page version', () => {
    expect(pagePrecondition(page)).toEqual({
      expected_workspace_id: workspace.id,
      expected_revision: 3,
      expected_generation: 5,
      expected_acl_version: 2,
    })
  })

  it('preserves the history snapshot on each revision', async () => {
    const snapshot = {
      document_id: page.document_id,
      workspace_id: page.workspace_id,
      revision: page.revision,
      generation: page.generation,
      acl_version: page.acl_version,
    }

    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      json({
        ...snapshot,
        items: [
          {
            revision: 1,
            title: 'Revision',
            content: 'Synthetic',
            created_at: 'synthetic',
          },
        ],
      })
    ))

    const transport = createKnowledgeTransport(client())

    const revisions = await transport.api.revisions(
      page.document_id
    )

    expect(revisions[0].snapshot).toEqual(snapshot)

    expect(() => assertHistorySnapshot(
      { ...page, generation: 6 },
      revisions[0],
    )).toThrow()
  })

  it('sends destructive restore confirmation and versions', async () => {
    const request = vi.fn().mockResolvedValue(page)

    await restorePageRevision(
      page,
      {
        revision: 1,
        title: 'Revision',
        content: 'Synthetic',
        created_at: 'synthetic',
        snapshot: {
          document_id: page.document_id,
          workspace_id: page.workspace_id,
          revision: 3,
          generation: 5,
          acl_version: 2,
        },
      },
      request,
    )

    expect(request.mock.calls[0][2]).toEqual({
      ...pagePrecondition(page),
      expected_target_created_at: 'synthetic',
      confirmed_delete_count: 2,
    })
  })

  it('reflects workspace roles instead of global roles', () => {
    function Probe() {
      const { canEdit, canOwn } = useKnowledgeApi()

      return (
        <p>{`${canEdit}:${canOwn}`}</p>
      )
    }

    const identity = new IdentityClient(
      {
        ...session,
        global_role: 'administrator',
      },
      vi.fn(),
    )

    const { rerender } = render(
      <KnowledgeIdentity client={identity}>
        <KnowledgeScope workspace={{
          ...workspace,
          role: 'viewer',
        }}>
          <Probe/>
        </KnowledgeScope>
      </KnowledgeIdentity>
    )

    expect(screen.getByText('false:false')).toBeTruthy()

    rerender(
      <KnowledgeIdentity client={identity}>
        <KnowledgeScope workspace={{
          ...workspace,
          role: 'editor',
        }}>
          <Probe/>
        </KnowledgeScope>
      </KnowledgeIdentity>
    )

    expect(screen.getByText('true:false')).toBeTruthy()
  })

  it('does not reuse a closed identity for old callbacks', async () => {
    const fetch = vi.fn()
    vi.stubGlobal('fetch', fetch)

    const previous = client()

    const transport = createKnowledgeTransport(
      previous, workspace
    )

    previous.close()

    await expect(
      transport.api.page('private-old')
    ).rejects.toThrow()

    expect(fetch).not.toHaveBeenCalled()
  })
})
