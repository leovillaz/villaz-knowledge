import { request, type Page } from './api'

export function savePage(
  id: string,
  title: string,
  content: string,
  expected_revision: number,
): Promise<Page> {
  return request<Page>(`/pages/${encodeURIComponent(id)}`, 'PATCH', {
    title, content, expected_revision,
  })
}

export function confirmRevisionRestore(revision: number) {
  return window.confirm(
    `Restaurar o conteúdo da revisão ${revision}? Uma nova revisão será criada se houver diferenças.`,
  )
}

export function restorePageRevision(page: Page, revision: number): Promise<Page> {
  return request<Page>(`/pages/${encodeURIComponent(page.document_id)}/revisions/${revision}/restore`, 'POST', {
    expected_revision: page.revision,
  })
}
