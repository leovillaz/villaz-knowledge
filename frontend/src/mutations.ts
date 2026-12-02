import type { Page } from './api'

export class ApiError extends Error {
  constructor(public readonly status: number, message: string) {
    super(message)
  }
}

export async function savePage(
  id: string,
  title: string,
  content: string,
  expected_revision: number,
): Promise<Page> {
  const response = await fetch(
    `/api/v1/pages/${encodeURIComponent(id)}`,
    {
      method: 'PATCH',
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'X-VillaZ-Write': '1',
      },
      body: JSON.stringify({
        title, content, expected_revision,
      }),
    },
  )

  const data = await response.json().catch(() => null)

  if (!response.ok) {
    throw new ApiError(
      response.status,
      typeof data?.detail === 'string'
        ? data.detail
        : `Erro HTTP ${response.status}`,
    )
  }

  return data as Page
}
