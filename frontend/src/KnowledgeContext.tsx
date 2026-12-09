import {
  createContext,
  useContext,
  useMemo,
  type ReactNode,
} from 'react'

import * as legacy from './api'

import {
  IdentityClient,
  V2ApiError,
  StaleIdentityError,
} from './apiV2'

const IdentityContext =
  createContext<IdentityClient | null>(null)

const WorkspaceContext =
  createContext<legacy.Workspace | undefined>(undefined)

export function KnowledgeIdentity({
  client, children,
}: {
  client: IdentityClient
  children: ReactNode
}) {
  return (
    <IdentityContext.Provider value={client}>
      {children}
    </IdentityContext.Provider>
  )
}

export function KnowledgeScope({
  workspace, children,
}: {
  workspace?: legacy.Workspace
  children: ReactNode
}) {
  return (
    <WorkspaceContext.Provider value={workspace}>
      {children}
    </WorkspaceContext.Provider>
  )
}

type ContentApi = Omit<
  typeof legacy.api,
  'login' | 'session' | 'logout'
>

type Collection<T> = {
  total: number
  items: T[]
}

type HistorySnapshot = {
  document_id: string
  workspace_id: string
  revision: number
  generation: number
  acl_version: number
}

type HistoryResponse =
  HistorySnapshot & {
    items: legacy.Revision[]
  }

const enc = encodeURIComponent

export function pagePrecondition(
  page: Pick<
    legacy.Page,
    'workspace_id' | 'revision' |
    'generation' | 'acl_version'
  >,
) {
  if (
    !page.workspace_id
    || !Number.isSafeInteger(page.generation)
    || !Number.isSafeInteger(page.acl_version)
  ) {
    throw new Error(
      'Versão da página indisponível. Recarregue.'
    )
  }

  return {
    expected_workspace_id: page.workspace_id,
    expected_revision: page.revision,
    expected_generation: page.generation,
    expected_acl_version: page.acl_version,
  }
}

export function assertHistorySnapshot(
  page: legacy.Page,
  revision: legacy.Revision,
) {
  const snapshot = revision.snapshot

  if (
    !snapshot
    || snapshot.document_id !== page.document_id
    || snapshot.workspace_id !== page.workspace_id
    || snapshot.revision !== page.revision
    || snapshot.generation !== page.generation
    || snapshot.acl_version !== page.acl_version
  ) {
    throw new legacy.ApiError(
      409,
      'Histórico desatualizado. Recarregue a página.'
    )
  }
}

export function createKnowledgeTransport(
  client: IdentityClient,
  workspace?: legacy.Workspace,
) {
  async function request<T>(
    path: string,
    method = 'GET',
    body?: unknown,
    signal?: AbortSignal,
  ): Promise<T> {
    if (signal?.aborted) throw new StaleIdentityError()

    // O acervo legado possui rotas globais.
    // No v2 elas exigem workspace explícito.
    if (
      path === '/projects'
      || path.startsWith('/conversations?')
      || path.startsWith('/conversations/search?')
    ) {
      if (!workspace?.id) {
        throw new Error('Selecione um workspace.')
      }

      path =
        `/workspaces/${enc(workspace.id)}${path}`
    }

    try {
      const result = await client.request<T>(
        path, method, body
      )

      if (signal?.aborted || !client.active) {
        throw new StaleIdentityError()
      }

      if (path === '/workspaces' && method === 'POST') {
        return Object.assign({}, result, {
          role: 'owner' as const,
        })
      }

      return result

    } catch (error) {
      if (error instanceof V2ApiError) {
        throw new legacy.ApiError(
          error.status, error.message
        )
      }

      throw error
    }
  }

  function get<T>(
    path: string,
    signal?: AbortSignal,
  ) {
    return request<T>(
      path, 'GET', undefined, signal
    )
  }

  const api: ContentApi = {
    workspaces: signal =>
      get<legacy.Workspace[]>(
        '/workspaces', signal
      ),

    pages: (id, signal) =>
      get<legacy.PageNode[]>(
        `/workspaces/${enc(id)}/pages`,
        signal
      ),

    workspaceTags: (id, signal) =>
      get<legacy.Tag[]>(
        `/workspaces/${enc(id)}/tags`,
        signal
      ),

    pagesByTags: (id, tags, signal) => {
      const params = new URLSearchParams()

      tags.forEach(tag =>
        params.append('tag_id', tag)
      )

      return get<legacy.PageNode[]>(
        `/workspaces/${enc(id)}/pages?${params}`,
        signal
      )
    },

    page: (id, signal) =>
      get<legacy.Page>(
        `/pages/${enc(id)}`,
        signal
      ),

    tags: (id, signal) =>
      get<legacy.Tag[]>(
        `/pages/${enc(id)}/tags`,
        signal
      ),

    references: (id, signal) =>
      get<legacy.References>(
        `/pages/${enc(id)}/references`,
        signal
      ),

    sources: (id, signal) =>
      get<legacy.Source[]>(
        `/pages/${enc(id)}/conversations`,
        signal
      ),

    revisions: async (id, signal) => {
      const result = await get<HistoryResponse>(
        `/pages/${enc(id)}/revisions`,
        signal
      )

      if (
        result.document_id !== id
        || !Array.isArray(result.items)
      ) {
        throw new Error(
          'Contrato de histórico inválido.'
        )
      }

      const { items, ...snapshot } = result

      return items.map(revision => ({
        ...revision,
        snapshot,
      }))
    },

    search: async (id, query, signal) => {
      const params = new URLSearchParams({
        q: query,
        limit: '100',
      })

      const result =
        await get<Collection<legacy.SearchResult>>(
          `/workspaces/${enc(id)}/search?${params}`,
          signal
        )

      return result.items
    },
  }

  return { api, request }
}

export function useKnowledgeApi() {
  const client = useContext(IdentityContext)
  const workspace = useContext(WorkspaceContext)

  return useMemo(() => {
    if (!client) {
      return {
        client: null,
        api: legacy.api as ContentApi,
        request: legacy.request,
        v2: false,
        workspace,
        canEdit: true,
        canOwn: true,
      }
    }

    return {
      client,
      ...createKnowledgeTransport(
        client, workspace
      ),
      v2: true,
      workspace,
      canEdit:
        workspace?.role === 'owner'
        || workspace?.role === 'editor',
      canOwn: workspace?.role === 'owner',
    }
  }, [client, workspace])
}
