import { act, cleanup, configure, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Authentication from './Authentication'
import { setSession } from './api'

configure({ asyncUtilTimeout: 3_000 })

// jsdom não implementa a abertura e o fechamento de diálogos modais.
Object.assign(HTMLDialogElement.prototype, {
  showModal(this: HTMLDialogElement) { this.open = true },
  close(this: HTMLDialogElement) { this.open = false },
})

const initialPage = {
  document_id: 'first', workspace_id: 'workspace', parent_id: null,
  title: 'Página sintética', content: 'Texto original', revision: 1,
  status: 'active', project_id: null,
}
const nodes = [
  { id: 'first', parent_id: null, position: 0, title: initialPage.title, status: 'active' },
  { id: 'second', parent_id: null, position: 1, title: 'Outra página', status: 'active' },
]
const session = { csrf_token: 'csrf-sintetico', environment: 'dev', schema_version: 4 }

function json(data: unknown, status = 200) {
  return new Response(JSON.stringify(data), { status })
}

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>(done => { resolve = done })
  return { promise, resolve }
}

type Handler = (path: string, options: RequestInit) => Response | Promise<Response> | undefined

function mockApi(custom?: Handler) {
  const fetchMock = vi.fn(async (url: string, options: RequestInit = {}) => {
    const path = url.replace(/^\/api\/v1/, '')
    const response = custom?.(path, options)
    if (response) return response
    if (path === '/auth/session') return json({}, 401)
    if (path === '/auth/login') return json(session)
    if (path === '/auth/logout') return new Response(null, { status: 204 })
    if (path === '/workspaces') return json([{ id: 'workspace', name: 'Principal' }])
    if (path === '/workspaces/workspace/pages') return json(nodes)
    if (path === '/pages/first') return json(initialPage)
    if (path === '/pages/second') {
      return json({ ...initialPage, document_id: 'second', title: 'Outra página' })
    }
    if (path.endsWith('/references')) return json({ references: [], backlinks: [] })
    if (/\/(tags|revisions|conversations)$/.test(path)) return json([])
    throw new Error(`Requisição inesperada: ${options.method} ${path}`)
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

function mutations(fetchMock: ReturnType<typeof mockApi>, method: string, path: string) {
  return fetchMock.mock.calls.filter(([url, options]) =>
    url === `/api/v1${path}` && options?.method === method,
  )
}

async function signIn() {
  const password = await screen.findByLabelText('Senha')
  fireEvent.change(password, { target: { value: 'Senha sintética' } })
  fireEvent.click(screen.getByRole('button', { name: 'Entrar' }))
}

async function edit(content: string) {
  fireEvent.click(await screen.findByRole('button', { name: 'Editar página' }))
  fireEvent.change(screen.getByRole('textbox', { name: 'Conteúdo Markdown' }), {
    target: { value: content },
  })
}

function save() {
  fireEvent.click(screen.getByRole('button', { name: 'Salvar' }))
}

describe('Sessão e editor', () => {
  beforeEach(() => {
    setSession(null)
    localStorage.clear()
  })

  afterEach(() => {
    cleanup()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  it('entra, envia o CSRF no logout e descarta o rascunho ao sair', async () => {
    const fetchMock = mockApi()
    render(<Authentication />)
    await signIn()
    await edit('Rascunho descartável')

    vi.spyOn(window, 'confirm').mockReturnValue(false)
    fireEvent.click(screen.getByRole('button', { name: 'Sair' }))
    expect(mutations(fetchMock, 'POST', '/auth/logout')).toHaveLength(0)

    vi.mocked(window.confirm).mockReturnValue(true)
    await userEvent.click(screen.getByRole('button', { name: 'Sair' }))
    await screen.findByLabelText('Senha')
    expect(screen.queryByText('Rascunho descartável')).toBeNull()
    const [[, options]] = mutations(fetchMock, 'POST', '/auth/logout')
    expect(new Headers(options?.headers).get('X-VillaZ-CSRF')).toBe(session.csrf_token)
    expect(options?.cache).toBe('no-store')
    expect(localStorage.length).toBe(0)
  })

  it('preserva o rascunho, reautentica e salva com o novo CSRF', async () => {
    let saves = 0
    let logins = 0
    const saved = { ...initialPage, content: 'Rascunho preservado', revision: 2 }
    let current = initialPage
    const fetchMock = mockApi((path, options) => {
      if (path === '/auth/login') return json({ ...session, csrf_token: `csrf-${++logins}` })
      if (path !== '/pages/first') return
      if (options.method === 'GET') return json(current)
      if (++saves === 1) return json({ detail: 'Sessão expirada.' }, 401)
      current = saved
      return json(saved)
    })
    render(<Authentication />)
    await signIn()
    await edit(saved.content)
    save()

    await screen.findByText('Entre novamente para continuar.')
    expect(screen.queryByRole('textbox', { name: 'Conteúdo Markdown' })).toBeNull()
    await signIn()
    const field = await screen.findByRole<HTMLInputElement>('textbox', { name: 'Conteúdo Markdown' })
    expect(field.value).toBe(saved.content)
    save()
    await screen.findByRole('button', { name: 'Editar página' })
    expect(screen.getByText(saved.content)).toBeTruthy()

    const calls = mutations(fetchMock, 'PATCH', '/pages/first')
    expect(calls.map(([, options]) => new Headers(options?.headers).get('X-VillaZ-CSRF')))
      .toEqual(['csrf-1', 'csrf-2'])
    expect(JSON.parse(String(calls[1][1]?.body))).toMatchObject({
      content: saved.content, expected_revision: 1,
    })
    expect(localStorage.length).toBe(0)
  })

  it('impede submissão duplicada e mantém a página salva visível quando a atualização falha', async () => {
    const response = deferred<Response>()
    const saved = { ...initialPage, content: 'Versão salva', revision: 2 }
    let refreshFailed = false
    const fetchMock = mockApi((path, options) => {
      if (path === '/pages/first' && options.method === 'PATCH') return response.promise
      if (path.endsWith('/revisions') && refreshFailed) {
        return json({ detail: 'Indisponível' }, 503)
      }
    })
    render(<Authentication />)
    await signIn()
    await edit(saved.content)
    const button = screen.getByRole<HTMLButtonElement>('button', { name: 'Salvar' })
    act(() => {
      button.click()
      button.click()
    })
    expect(mutations(fetchMock, 'PATCH', '/pages/first')).toHaveLength(1)
    refreshFailed = true
    await act(async () => { response.resolve(json(saved)) })

    await screen.findByText('Não foi possível atualizar os dados da página.')
    expect(screen.getByText(saved.content)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Editar página' })).toBeTruthy()
    expect(screen.queryByRole('textbox', { name: 'Conteúdo Markdown' })).toBeNull()
  })

  it('preserva o texto após conflito de revisão e impede reenvio com revisão antiga', async () => {
    mockApi((path, options) => {
      if (path === '/pages/first' && options.method === 'PATCH') {
        return json({ detail: 'A revisão mudou.' }, 409)
      }
    })
    render(<Authentication />)
    await signIn()
    await edit('Texto em conflito')
    save()
    await screen.findByText('A revisão mudou.')
    expect(screen.getByRole<HTMLInputElement>('textbox', { name: 'Conteúdo Markdown' }).value)
      .toBe('Texto em conflito')
    expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Salvar' }).disabled).toBe(true)
  })

  it('mantém o login em falhas HTTP e o rascunho em falhas de rede', async () => {
    let rejected = false
    mockApi((path, options) => {
      if (path === '/auth/login' && !rejected) {
        rejected = true
        return json({ detail: 'Senha inválida.' }, 401)
      }
      if (path === '/pages/first' && options.method === 'PATCH') {
        return Promise.reject(new TypeError('Offline'))
      }
    })
    render(<Authentication />)
    await signIn()
    await screen.findByText('Senha inválida.')
    expect(screen.getByLabelText<HTMLInputElement>('Senha').value).toBe('')
    await signIn()
    await edit('Texto durante falha')
    save()
    await screen.findByText('Falha de conexão com a API.')
    expect(screen.getByRole<HTMLInputElement>('textbox', { name: 'Conteúdo Markdown' }).value)
      .toBe('Texto durante falha')
    expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Salvar' }).disabled).toBe(false)
  })

  it.each([200, 401])('ignora uma resposta antiga %i após selecionar outra página', async status => {
    const oldPage = deferred<Response>()
    const fetchMock = mockApi(path => {
      if (path === '/pages/first') return oldPage.promise
    })
    render(<Authentication />)
    await signIn()
    await waitFor(() => expect(mutations(fetchMock, 'GET', '/pages/first')).toHaveLength(1))
    fireEvent.click(screen.getByRole('button', { name: 'Outra página' }))
    await screen.findByRole('heading', { name: 'Outra página' })

    await act(async () => { oldPage.resolve(json(initialPage, status)) })
    expect(screen.getByRole('heading', { name: 'Outra página' })).toBeTruthy()
    expect(screen.queryByRole('heading', { name: initialPage.title })).toBeNull()
  })

  it('repete apenas a leitura quando a criação conclui e a atualização da lista falha', async () => {
    const createdPage = { ...initialPage, document_id: 'created', title: 'Nova página' }
    const createdNode = { ...nodes[0], id: createdPage.document_id, title: createdPage.title }
    let created = false
    let refreshes = 0
    const fetchMock = mockApi((path, options) => {
      if (path === '/workspaces/workspace/pages' && options.method === 'POST') {
        created = true
        return json(createdPage, 201)
      }
      if (path === '/workspaces/workspace/pages' && created) {
        return ++refreshes === 1 ? json({}, 503) : json([...nodes, createdNode])
      }
      if (path === '/pages/created') return json(createdPage)
    })

    render(<Authentication />)
    await signIn()
    await screen.findByRole('heading', { name: initialPage.title })
    fireEvent.click(screen.getByRole('button', { name: 'Criar página' }))
    fireEvent.change(screen.getByLabelText('Título da página'), { target: { value: createdPage.title } })
    const dialog = screen.getByRole('dialog')
    fireEvent.submit(dialog.querySelector('form')!)

    await screen.findByText('A página foi criada. Atualize a lista para consultá-la.')
    fireEvent.click(screen.getByRole('button', { name: 'Atualizar lista' }))
    await screen.findByRole('heading', { name: createdPage.title })
    expect(mutations(fetchMock, 'POST', '/workspaces/workspace/pages')).toHaveLength(1)
    expect(refreshes).toBe(2)
  })

  it('neutraliza HTML, imagens remotas e links externos na leitura e na prévia', async () => {
    const markup = [
      '<iframe src="https://example.test/privado"></iframe>',
      '![Imagem externa](https://example.test/externa.png)',
      '[Link externo](https://example.test/destino)',
    ].join('\n\n')
    mockApi(path => {
      if (path === '/pages/first') return json({ ...initialPage, content: markup })
    })
    const { container } = render(<Authentication />)
    await signIn()
    await screen.findByText('[Imagem: Imagem externa]')
    expect(container.querySelector('.markdown-content iframe, .markdown-content img, .markdown-content a'))
      .toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Editar página' }))
    expect(screen.getByText('Link externo')).toBeTruthy()
    expect(container.querySelector('.editor-preview iframe, .editor-preview img, .editor-preview a'))
      .toBeNull()
  })
})
