import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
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
    if (path === '/workspaces/workspace/tags') return json([])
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

async function openInitialPage() {
  const tree = await screen.findByRole('navigation', { name: 'Árvore de páginas' })
  fireEvent.click(await within(tree).findByRole('button', { name: initialPage.title }))
}

async function edit(content: string) {
  await openInitialPage()
  fireEvent.click(await screen.findByRole('button', { name: 'Editar página' }))
  fireEvent.change(screen.getByRole('textbox', { name: 'Conteúdo Markdown' }), {
    target: { value: content },
  })
}

function save() {
  fireEvent.click(screen.getByRole('button', { name: 'Salvar' }))
}

const historicalRevision = {
  revision: 1, title: 'Título anterior', content: 'Conteúdo histórico', created_at: '2026-12-01',
}
const currentPage = { ...initialPage, revision: 2, generation: 2 }
const currentRevision = {
  revision: currentPage.revision, title: currentPage.title, content: currentPage.content, created_at: '2026-12-02',
}
const restorePath = '/pages/first/revisions/1/restore'

async function openHistoricalPreview(custom?: Handler) {
  const fetchMock = mockApi((path, options) => {
    const response = custom?.(path, options)
    if (response) return response
    if (path === '/pages/first') return json(currentPage)
    if (path === '/pages/first/revisions') return json([historicalRevision, currentRevision])
  })
  render(<Authentication />)
  await signIn()
  await openInitialPage()
  fireEvent.click(await screen.findByRole('button', { name: 'Revisão 1' }))
  return fetchMock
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

  it('cancela a visualização histórica e volta ao conteúdo atual sem gravar', async () => {
    const fetchMock = await openHistoricalPreview()
    expect(screen.getByText(historicalRevision.content)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }))
    expect(screen.getByText(currentPage.content)).toBeTruthy()
    expect(screen.queryByText('VISUALIZAÇÃO DA REVISÃO 1')).toBeNull()
    expect(screen.getByText('KNOWLEDGE NODE // REV 2')).toBeTruthy()
    expect(fetchMock.mock.calls.filter(([url, options]) =>
      url.startsWith('/api/v1/pages/') && options?.method !== 'GET')).toHaveLength(0)
  })

  it('mantém a visualização e não grava quando a confirmação é recusada', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    const fetchMock = await openHistoricalPreview()
    fireEvent.click(screen.getByRole('button', { name: 'Restaurar revisão' }))
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining('A revisão 2 será excluída definitivamente.'))
    expect(screen.getByText(historicalRevision.content)).toBeTruthy()
    expect(mutations(fetchMock, 'POST', restorePath)).toHaveLength(0)
  })

  it('confirma a restauração uma vez e atualiza conteúdo, revisão e histórico', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    const response = deferred<Response>()
    const restored = { ...currentPage, title: historicalRevision.title, content: historicalRevision.content, revision: 1, generation: 3 }
    let saved = false
    const fetchMock = await openHistoricalPreview((path, options) => {
      if (path === restorePath && options.method === 'POST') return response.promise
      if (saved && path === '/pages/first') return json(restored)
      if (saved && path === '/pages/first/revisions') {
        return json([historicalRevision])
      }
    })

    const button = screen.getByRole('button', { name: 'Restaurar revisão' })
    act(() => {
      button.click()
      button.click()
    })
    expect(confirm).toHaveBeenCalledTimes(1)
    const calls = mutations(fetchMock, 'POST', restorePath)
    expect(calls).toHaveLength(1)
    expect(JSON.parse(String(calls[0][1]?.body))).toEqual({
      expected_revision: 2,
      expected_generation: 2,
      expected_target_created_at: historicalRevision.created_at,
    })
    expect(new Headers(calls[0][1]?.headers).get('X-VillaZ-CSRF')).toBe(session.csrf_token)
    expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Cancelar' }).disabled).toBe(true)

    saved = true
    await act(async () => response.resolve(json(restored)))
    const latest = await screen.findByRole('button', { name: /^Revisão 1/ })
    expect(within(latest).getByText('ATUAL')).toBeTruthy()
    expect(screen.queryByRole('button', { name: /^Revisão 2/ })).toBeNull()
    expect(screen.queryByText('VISUALIZAÇÃO DA REVISÃO 1')).toBeNull()
    expect(screen.getByText('KNOWLEDGE NODE // REV 1')).toBeTruthy()
    expect(screen.getByRole('heading', { name: restored.title })).toBeTruthy()
    expect(screen.getByText(restored.content)).toBeTruthy()
  })

  it('preserva a visualização histórica e exibe o conflito da API', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    const fetchMock = await openHistoricalPreview(path =>
      path === restorePath ? json({ detail: 'A página foi alterada.' }, 409) : undefined)
    fireEvent.click(screen.getByRole('button', { name: 'Restaurar revisão' }))
    expect((await screen.findByRole('alert')).textContent).toBe('A página foi alterada.')
    expect(screen.getByText('VISUALIZAÇÃO DA REVISÃO 1')).toBeTruthy()
    expect(screen.getByText(historicalRevision.content)).toBeTruthy()
    expect(mutations(fetchMock, 'POST', restorePath)).toHaveLength(1)
    fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }))
    expect(screen.getByText(currentPage.content)).toBeTruthy()
    expect(screen.queryByRole('alert')).toBeNull()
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
    await openInitialPage()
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
    await openInitialPage()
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

  it('filtra por tags mantendo os ancestrais e permite remover ou limpar os filtros', async () => {
    const child = { ...nodes[0], id: 'child', title: 'Filha encontrada', parent_id: 'first' }
    const fetchMock = mockApi(path => {
      if (path === '/workspaces/workspace/tags') return json([{ id: 'a', name: 'Alfa' }, { id: 'b', name: 'Beta' }])
      if (path === '/workspaces/workspace/pages') return json([...nodes, child])
      if (path === '/workspaces/workspace/pages?tag_id=a') return json([child])
      if (path === '/workspaces/workspace/pages?tag_id=a&tag_id=b') return json([])
    })
    render(<Authentication />)
    await signIn()
    const tree = within(await screen.findByRole('navigation', { name: 'Árvore de páginas' }))
    await tree.findByRole('button', { name: 'Outra página' })

    const filter = await screen.findByRole('combobox', { name: 'Filtrar páginas por tag' })
    fireEvent.change(filter, { target: { value: 'a' } })
    fireEvent.click(screen.getByRole('button', { name: 'Adicionar filtro' }))
    await tree.findByRole('button', { name: child.title })
    expect(tree.getByRole('button', { name: initialPage.title })).toBeTruthy()
    expect(tree.queryByRole('button', { name: 'Outra página' })).toBeNull()

    fireEvent.change(filter, { target: { value: 'b' } })
    fireEvent.click(screen.getByRole('button', { name: 'Adicionar filtro' }))
    await screen.findByText('Nenhuma página corresponde aos filtros.')
    fireEvent.click(screen.getByRole('button', { name: 'Remover filtro Beta' }))
    await tree.findByRole('button', { name: child.title })
    fireEvent.click(screen.getByRole('button', { name: 'Limpar filtros' }))
    expect(tree.getByRole('button', { name: 'Outra página' })).toBeTruthy()
    expect(mutations(fetchMock, 'GET', '/workspaces/workspace/pages?tag_id=a&tag_id=b')).toHaveLength(1)
  })

  it('mantém o texto de um projeto em conflito e reabre a edição com a versão atual', async () => {
    const original = {
      id: 'p', name: 'Projeto sintético', status: 'active',
      description: 'Descrição antiga', updated_at: '2026-12-01T00:00:00+00:00',
    }
    const updated = { ...original, description: 'Descrição de outra aba', updated_at: '2026-12-02T00:00:00+00:00' }
    let latest = original
    const fetchMock = mockApi((path, options) => {
      if (path === '/projects') return json([latest])
      if (path !== '/projects/p') return
      if (options.method === 'PATCH') {
        latest = updated
        return json({ detail: 'O projeto foi alterado.' }, 409)
      }
      return json({ project: latest, pages: [], conversations: [] })
    })
    render(<Authentication />)
    await signIn()
    fireEvent.click(await screen.findByRole('button', { name: 'Projetos' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Ações do projeto Projeto sintético' }))
    fireEvent.click(screen.getByRole('menuitem', { name: 'Editar' }))
    fireEvent.change(screen.getByLabelText('Nome'), { target: { value: 'Meu rascunho' } })
    fireEvent.click(screen.getByRole('button', { name: 'Salvar projeto' }))

    expect((await screen.findByRole('alert')).textContent).toContain('O projeto foi alterado.')
    expect(JSON.parse(String(mutations(fetchMock, 'PATCH', '/projects/p')[0][1]?.body))).toEqual({
      name: 'Meu rascunho', description: original.description, expected_updated_at: original.updated_at,
    })
    expect(screen.getByDisplayValue('Meu rascunho')).toBeTruthy()
    expect(screen.getByDisplayValue(original.description)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }))
    await screen.findByRole('button', { name: /Descrição de outra aba/ })
    fireEvent.click(screen.getByRole('button', { name: 'Ações do projeto Projeto sintético' }))
    fireEvent.click(screen.getByRole('menuitem', { name: 'Editar' }))
    expect(screen.getByDisplayValue(updated.description)).toBeTruthy()
  })

  it('pagina o seletor de projeto, exclui vínculos e ignora uma pesquisa atrasada', async () => {
    const project = { id: 'p', name: 'Projeto sintético', status: 'active' }
    const oldSearch = deferred<Response>()
    let linked = false
    const fetchMock = mockApi((path, options) => {
      if (path === '/projects') return json([project])
      if (path === '/projects/p') return json({
        project, pages: [], conversations: linked ? [{ id: 'last', title: 'Resultado novo' }] : [],
      })
      if (path === '/projects/p/conversations/last' && options.method === 'POST') {
        linked = true
        return json({})
      }
      if (!path.startsWith('/conversations?')) return
      const params = new URLSearchParams(path.split('?')[1])
      expect(params.get('exclude_project_id')).toBe('p')
      if (linked) return json({ contract: 'catalog-v1', total: 0, items: [] })
      if (params.get('q') === 'antiga') return oldSearch.promise
      if (params.get('q') === 'nova') return json({ contract: 'catalog-v1', total: 1, items: [{ id: 'last', title: 'Resultado novo' }] })
      return json({ contract: 'catalog-v1', total: 51, items: params.get('offset') === '50'
        ? [{ id: 'second', title: 'Página dois do catálogo' }]
        : [{ id: 'first', title: 'Opção da primeira página' }] })
    })
    render(<Authentication />)
    await signIn()
    fireEvent.click(await screen.findByRole('button', { name: 'Projetos' }))
    fireEvent.click(await screen.findByRole('button', { name: /^Projeto sintético/ }))
    const select = await screen.findByRole<HTMLSelectElement>('combobox', { name: 'Conversa para associar' })
    await screen.findByRole('option', { name: 'Opção da primeira página' })
    fireEvent.change(select, { target: { value: 'first' } })
    fireEvent.click(screen.getByRole('button', { name: 'Próxima' }))
    await screen.findByRole('option', { name: 'Página dois do catálogo' })
    expect(select.value).toBe('')

    const input = screen.getByRole('textbox', { name: 'Pesquisar conversas' })
    fireEvent.change(input, { target: { value: 'antiga' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    await waitFor(() => expect(fetchMock.mock.calls.some(([url]) => url.includes('q=antiga'))).toBe(true))
    fireEvent.change(input, { target: { value: 'nova' } })
    fireEvent.change(screen.getByRole('combobox', { name: 'Campo da pesquisa de conversas' }), {
      target: { value: 'content' },
    })
    await screen.findByRole('option', { name: 'Resultado novo' })
    await act(async () => oldSearch.resolve(json({ contract: 'catalog-v1', total: 1, items: [{ id: 'old', title: 'Resposta antiga' }] })))
    expect(screen.queryByRole('option', { name: 'Resposta antiga' })).toBeNull()
    fireEvent.change(select, { target: { value: 'last' } })
    fireEvent.click(screen.getByRole('button', { name: 'Associar conversa' }))
    await screen.findByText('Nenhum resultado encontrado.')
    expect(mutations(fetchMock, 'POST', '/projects/p/conversations/last')).toHaveLength(1)
  })

  it('oferece criar workspace após excluir o último workspace vazio', async () => {
    const fetchMock = mockApi((path, options) => {
      if (path === '/workspaces/workspace/pages') return json([])
      if (path === '/workspaces/workspace' && options.method === 'DELETE') return json({ status: 'ok' })
    })
    render(<Authentication />)
    await signIn()
    await screen.findByRole('heading', { name: 'Principal' })
    fireEvent.click(screen.getByRole('button', { name: 'Ações do workspace Principal' }))
    fireEvent.click(screen.getByRole('menuitem', { name: 'Excluir workspace vazio' }))
    const modal = within(screen.getByRole('dialog'))
    const submit = modal.getByRole<HTMLButtonElement>('button', { name: 'Excluir workspace vazio' })
    expect(submit.disabled).toBe(true)
    fireEvent.change(modal.getByLabelText('Digite o nome do workspace para confirmar'), {
      target: { value: 'Principal' },
    })
    fireEvent.click(submit)
    await screen.findByRole('heading', { name: 'Nenhum workspace' })
    expect(within(screen.getByRole('main')).getByRole('button', { name: 'Criar workspace' })).toBeTruthy()
    expect(mutations(fetchMock, 'DELETE', '/workspaces/workspace')).toHaveLength(1)
  })

  it('mostra a incompatibilidade quando a API antiga ignora o filtro ou devolve um array', async () => {
    mockApi(path => {
      if (path.startsWith('/conversations/search?')) return json([{ id: 'old', title: 'Acerto antigo' }])
      if (path.startsWith('/conversations?')) return json({ total: 1, items: [{ id: 'old', title: 'Registro sem filtro' }] })
    })
    render(<Authentication />)
    await signIn()
    fireEvent.click(await screen.findByRole('button', { name: 'Conversas' }))
    expect(await screen.findByText(/Pesquisa incompatível com a API/)).toBeTruthy()
    const input = screen.getByRole('textbox', { name: 'Pesquisar conversas' })
    fireEvent.change(input, { target: { value: 'maçã' } })
    fireEvent.change(screen.getByRole('combobox', { name: 'Campo da pesquisa de conversas' }), {
      target: { value: 'content' },
    })
    expect(await screen.findByText(/Pesquisa incompatível com a API/)).toBeTruthy()
    expect(screen.queryByText('Registro sem filtro')).toBeNull()
    expect(screen.queryByText('Acerto antigo')).toBeNull()
  })

  it('abre o ramo correto e destaca o nó pesquisado, com fallback para mensagem ausente', async () => {
    const message = (id: string, text: string) => ({ node_id: id, text_content: text, role: 'user' })
    const shared = message('shared', 'Mensagem comum')
    const scroll = vi.fn()
    Object.assign(HTMLElement.prototype, { scrollIntoView: scroll })
    mockApi(path => {
      if (path.startsWith('/conversations/search?')) return json({ total: 3, items: [
        { id: 'sample', title: 'Exemplo', node_id: 'shared', excerpt: 'Acerto comum' },
        { id: 'sample', title: 'Exemplo', node_id: 'other', excerpt: 'Acerto alternativo' },
        { id: 'sample', title: 'Exemplo', node_id: 'missing', excerpt: 'Acerto indisponível' },
      ] })
      if (path.startsWith('/conversations?')) return json({ contract: 'catalog-v1', total: 0, items: [] })
      if (path === '/conversations/sample') return json({
        id: 'sample', title: 'Exemplo', current_path: 1, projects: [],
        paths: [[shared, message('other', 'Mensagem alternativa')], [shared, message('current', 'Ramo atual')]],
      })
    })
    render(<Authentication />)
    await signIn()
    fireEvent.click(await screen.findByRole('button', { name: 'Conversas' }))
    fireEvent.change(await screen.findByRole('textbox', { name: 'Pesquisar conversas' }), {
      target: { value: 'marcador' },
    })
    fireEvent.change(screen.getByRole('combobox', { name: 'Campo da pesquisa de conversas' }), {
      target: { value: 'content' },
    })
    fireEvent.click(await screen.findByRole('button', { name: /Acerto comum/ }))
    const branch = await screen.findByRole<HTMLSelectElement>('combobox', { name: 'Ramificação' })
    await waitFor(() => expect(branch.value).toBe('1'))
    expect(screen.getByText('Mensagem comum').closest('article')?.classList.contains('message-highlight')).toBe(true)

    fireEvent.click(screen.getByRole('button', { name: /Acerto alternativo/ }))
    expect(branch.value).toBe('0')
    expect(screen.getByText('Mensagem alternativa').closest('article')?.getAttribute('aria-current')).toBe('true')
    expect(scroll).toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: /Acerto indisponível/ }))
    expect(branch.value).toBe('1')
    expect(screen.getByText('A mensagem encontrada está indisponível.')).toBeTruthy()
    expect(screen.getByText('Ramo atual')).toBeTruthy()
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
    await openInitialPage()
    await screen.findByText('[Imagem: Imagem externa]')
    expect(container.querySelector('.markdown-content iframe, .markdown-content img, .markdown-content a'))
      .toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Editar página' }))
    expect(screen.getByText('Link externo')).toBeTruthy()
    expect(container.querySelector('.editor-preview iframe, .editor-preview img, .editor-preview a'))
      .toBeNull()
  })
})
