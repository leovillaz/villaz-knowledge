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
