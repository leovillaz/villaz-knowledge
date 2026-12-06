import { confirmRevisionIdentity } from './RevisionReauthentication'
import { pagePrecondition, assertHistorySnapshot } from './KnowledgeContext'
import { request, type Page, type Revision } from './api'

export function savePage(
  id: string,
  title: string,
  content: string,
  expected_revision: number,
  expected_generation?: number,
): Promise<Page> {
  return request<Page>(`/pages/${encodeURIComponent(id)}`, 'PATCH', {
    title, content, expected_revision, expected_generation,
  })
}

export function confirmRevisionRestore(page: Page, revision: Revision) {
  // Compatibilidade temporaria com o schema v4.
  if (page.generation === undefined) {
    return window.confirm(
      `Restaurar o conteúdo da revisão ${revision.revision}? Uma nova revisão será criada se houver diferenças.`,
    )
  }

  if (revision.revision >= page.revision) return false

  const first = revision.revision + 1
  const last = page.revision

  const warning = first === last
    ? `A revisão ${first} será excluída definitivamente.`
    : `As revisões ${first} a ${last} serão excluídas definitivamente.`

  return window.confirm(
    `Restaurar revisão ${revision.revision}?\n\n${warning}\n\n`
    + `A revisão ${revision.revision} passará a ser a atual. `
    + 'Esta operação não pode ser desfeita pela interface.',
  )
}

export async function restorePageRevision(
  page: Page,
  revision: Revision,
  transport?: typeof request,
): Promise<Page> {
  if (transport) {
    assertHistorySnapshot(page, revision)

    // CP04-E5: preserva o snapshot durante a reautenticacao.
    const path =
      `/pages/${encodeURIComponent(page.document_id)}/revisions/${revision.revision}/restore`

    const body = {
      ...pagePrecondition(page),
      expected_target_created_at: revision.created_at,
      confirmed_delete_count: page.revision - revision.revision,
    }

    const restore = () => transport<Page>(
      path, 'POST', body,
    )

    try {
      return await restore()
    } catch (error) {
      if (
        !(error instanceof Error) ||
        error.message !== 'Reautenticação obrigatória.'
      ) {
        throw error
      }
    }

    await confirmRevisionIdentity(
      transport,
      revision.revision,
      page.revision,
    )

    // Repete apenas uma vez, com o mesmo snapshot.
    return restore()
  }

  return request<Page>(`/pages/${encodeURIComponent(page.document_id)}/revisions/${revision.revision}/restore`, 'POST', {
    expected_revision: page.revision,
    expected_generation: page.generation,
    expected_target_created_at: page.generation === undefined
      ? undefined : revision.created_at,
  })
}
