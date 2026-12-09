import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import App from '../App'
import { IdentityClient, type WorkspaceRole } from '../apiV2'
import { KnowledgeIdentity } from '../KnowledgeContext'
import { RuntimeProvider } from '../RuntimeMetadata'
import { THEME_STORAGE_KEY, ThemeProvider } from './ThemeProvider'

const root = { id: 'root', parent_id: null, title: 'Caderno sintético', position: 0 }
const project = {
  id: 'sample-project', name: 'Projeto da fixture', description: 'Descrição retornada pela API',
  status: 'active', updated_at: '2026-12-01',
}
const child = { id: 'child', parent_id: root.id, title: 'Subpágina sintética', position: 0 }

function setup(
  role: WorkspaceRole,
  metadata: unknown = { environment: 'dev', schema_version: 6005 },
  override?: (path: string) => Promise<Response> | undefined,
  globalRole: 'member' | 'administrator' = 'member',
) {
  const workspace = { id: 'fixture', name: 'Principal', role, acl_version: 1 }
  const otherWorkspace = { id: 'isolated', name: 'Isolado', role: 'viewer', acl_version: 1 }
  const identity = new IdentityClient({
    principal_id: 'synthetic-user',
    username: 'fixture',
    display_name: 'Pessoa de teste',
    global_role: globalRole,
    must_change_password: false,
    absolute_expires: 9999999999,
    idle_expires: 9999999999,
    csrf_token: 'a'.repeat(64),
  }, vi.fn())
  const onLogout = vi.fn()
  const fetch = vi.fn(async (url: string, _options: RequestInit) => {
    const path = url.replace('/api/v2', '')
    const custom = override?.(path)
    if (custom) return custom
    if (path === '/runtime') return Response.json(metadata)
    if (path === '/me/profile') return Response.json({ display_name: 'Pessoa de teste', username: 'fixture', email: null })
    if (path.startsWith('/me/sessions')) return Response.json({ total: 0, items: [] })
    if (path.startsWith('/admin/users?')) return Response.json({ total: 0, items: [] })
    if (path === '/workspaces') return Response.json([workspace, otherWorkspace])
    if (path === '/workspaces/fixture/pages') return Response.json([root, child])
    if (path === '/workspaces/fixture/projects') return Response.json([project])
    if (path === '/projects/sample-project') return Response.json({ project, pages: [], conversations: [] })
    if (path === '/workspaces/fixture/tags' || /^\/workspaces\/isolated\/(pages|projects|tags)$/.test(path)) {
      return Response.json([])
    }
    if (path.startsWith('/workspaces/fixture/conversations?')) {
      return Response.json({ total: 1, items: [{ id: 'fixture-chat', title: 'Conversa da fixture' }] })
    }
    if (path === '/conversations/fixture-chat') {
      return Response.json({ id: 'fixture-chat', title: 'Conversa da fixture', current_path: 0, projects: [],
        paths: [[{ node_id: 'question', role: 'user', text_content: 'Pergunta sintética' },
          { node_id: 'answer', role: 'assistant', text_content: 'Resposta sintética' }]] })
    }
    if (path.startsWith('/workspaces/fixture/search?')) {
      return Response.json({ items: [{ id: child.id, title: child.title, excerpt: 'Resultado sintético' }] })
    }
    const [, , id, collection] = path.split('/')
    if (path.startsWith('/pages/') && [root.id, child.id].includes(id)) {
      if (collection === 'references') return Response.json({ references: [], backlinks: [] })
      if (collection === 'revisions') return Response.json({ document_id: id, items: [] })
      if (collection === 'tags' || collection === 'conversations') return Response.json([])
      if (!collection) {
        const node = id === root.id ? root : child
        return Response.json({
          document_id: id, title: node.title, workspace_id: workspace.id,
          parent_id: node.parent_id, content: 'Conteúdo sintético', status: 'active',
          revision: 1, generation: 1, acl_version: 1, updated_at: 'synthetic',
        })
      }
    }
    return Response.json({ detail: 'Rota não prevista na fixture.' }, { status: 404 })
  })
  vi.stubGlobal('fetch', fetch)

  render(
    <ThemeProvider>
      <RuntimeProvider>
        <KnowledgeIdentity client={identity}>
          <App session={{ environment: 'indisponível', schema_version: 0, csrf_token: identity.session.csrf_token }}
            onLogout={onLogout} loggingOut={false} logoutError=""
            identityName={identity.session.display_name} onPasswordChanged={vi.fn()} />
        </KnowledgeIdentity>
      </RuntimeProvider>
    </ThemeProvider>,
  )

  return { fetch, onLogout, user: userEvent.setup() }
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  window.localStorage.removeItem(THEME_STORAGE_KEY)
  delete document.documentElement.dataset.theme
})

describe('Application Shell do Notebook', () => {
  it('organiza os marcos da aplicação e exibe o runtime recebido', async () => {
    const { onLogout, user } = setup('owner')
    const header = screen.getByRole('banner', { name: 'VillaZ Notebook' })
    expect(within(header).getByText('VillaZ Knowledge')).toBeTruthy()
    expect(within(header).getByText('Notebook')).toBeTruthy()
    const account = within(header).getByRole('button', { name: 'Conta de Pessoa de teste' })
    expect(screen.getByRole('search')).toBeTruthy()
    await within(screen.getByRole('main')).findByRole('heading', { name: 'Principal' })
    const status = screen.getByRole('contentinfo', { name: 'Metadados da aplicação' })
    expect(within(status).getByText('API v2')).toBeTruthy()
    await within(status).findByText('Ambiente DEV')
    expect(within(status).getByText('SQLite · Schema 6005')).toBeTruthy()
    expect(within(status).getByText('Principal')).toBeTruthy()

    account.focus()
    await user.keyboard('{ArrowDown}')
    expect(document.activeElement).toBe(screen.getByRole('menuitem', { name: 'Minha conta' }))
    await user.keyboard('{Enter}')
    await user.click(account)
    await user.click(screen.getByRole('menuitem', { name: 'Sair' }))
    expect(screen.getByRole('heading', { name: 'Minha conta' })).toBeTruthy()
    expect(onLogout).toHaveBeenCalledOnce()
  })

  it('muda os três temas sem perder a página selecionada ou o rascunho', async () => {
    const { fetch, user } = setup('owner')
    const tree = screen.getByRole('navigation', { name: 'Árvore de páginas' })
    await user.click(await within(tree).findByRole('button', { name: child.title }))
    await screen.findByRole('heading', { name: child.title })
    await user.click(screen.getByRole('button', { name: 'Editar página' }))
    const editor = screen.getByRole('textbox', { name: 'Conteúdo Markdown' }) as HTMLTextAreaElement
    fireEvent.change(editor, { target: { value: 'Rascunho sintético' } })
    const select = screen.getByRole('combobox', { name: 'Tema visual' }) as HTMLSelectElement
    expect(Array.from(select.options, option => option.label)).toEqual([
      'Notebook Light', 'Notebook Dark', 'VillaZ Cyber',
    ])
    expect(select.value).toBe('notebook-light')
    const requests = fetch.mock.calls.length
    for (const theme of ['notebook-dark', 'villaz-cyber', 'notebook-light']) {
      await user.selectOptions(select, theme)
      expect(document.documentElement.dataset.theme).toBe(theme)
      expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe(theme)
      expect(screen.getByRole('textbox', { name: 'Conteúdo Markdown' })).toBe(editor)
      expect(editor.value).toBe('Rascunho sintético')
      expect(within(tree).getByRole('button', { name: child.title }).getAttribute('aria-current')).toBe('page')
    }
    expect(fetch.mock.calls).toHaveLength(requests)
  })

  it('controla a navegação e a árvore com teclado e mantém a pesquisa nas abas existentes', async () => {
    const { user } = setup('owner')
    const desktop = screen.getByRole('button', { name: 'Recolher navegação' })
    desktop.focus()
    await user.keyboard('{Enter}')
    expect(desktop.getAttribute('aria-expanded')).toBe('false')
    await user.keyboard(' ')
    expect(desktop.getAttribute('aria-expanded')).toBe('true')
    const mobile = screen.getByRole('button', { name: 'Alternar navegação' })
    await user.click(mobile)
    expect(mobile.getAttribute('aria-expanded')).toBe('true')
    const branch = await screen.findByRole('button', { name: `Recolher ${root.title}` })
    branch.focus()
    await user.keyboard('{Enter}')
    expect(branch.getAttribute('aria-expanded')).toBe('false')
    expect(within(screen.getByRole('navigation', { name: 'Árvore de páginas' })).queryByRole('button', { name: child.title })).toBeNull()
    await user.keyboard('{Escape}')
    expect(mobile.getAttribute('aria-expanded')).toBe('false')
    expect(document.activeElement).toBe(mobile)

    await user.click(screen.getByRole('button', { name: 'Projetos' }))
    await screen.findByRole('heading', { name: 'Projetos' })
    await user.keyboard('{Control>}k{/Control}')
    const search = screen.getByRole('searchbox', { name: 'Pesquisar páginas no workspace' })
    expect(document.activeElement).toBe(search)
    fireEvent.change(search, { target: { value: 'sintética' } })
    await user.click(await screen.findByRole('button', { name: /Resultado sintético/ }))
    await screen.findByRole('heading', { name: child.title })
  })

  it('exibe o índice e os projetos reais sem carregar documentos, isolando a troca de workspace', async () => {
    const { fetch, user } = setup('owner')
    const main = within(screen.getByRole('main'))
    await main.findByRole('heading', { name: 'Principal' })
    expect(await main.findByText(project.description)).toBeTruthy()
    expect(main.queryByRole('button', { name: 'Abrir biblioteca de projetos' })).toBeNull()
    expect(main.getByRole('button', { name: 'Novo projeto' })).toBeTruthy()
    expect(await main.findByRole('button', { name: child.title })).toBeTruthy()
    expect(fetch.mock.calls.some(([url]) => url.startsWith('/api/v2/pages/'))).toBe(false)
    await user.click(main.getByRole('button', { name: /Projeto da fixture/ }))
    await main.findByRole('heading', { name: project.name })
    await user.selectOptions(screen.getByRole('combobox', { name: 'Workspace' }), 'isolated')
    await main.findByText('Nenhum projeto neste workspace.')
    expect(await main.findByText('Este workspace ainda não tem páginas ativas.')).toBeTruthy()
    expect(main.queryByText(project.name)).toBeNull()
    expect(main.queryByRole('button', { name: child.title })).toBeNull()
    expect(fetch.mock.calls.some(([url]) => url === '/api/v2/workspaces/isolated/projects')).toBe(true)
  })

  it('ignora projetos atrasados do workspace anterior', async () => {
    let resolveProjects!: (response: Response) => void
    const pending = new Promise<Response>(resolve => { resolveProjects = resolve })
    const { user, fetch } = setup('owner', undefined, path =>
      path === '/workspaces/fixture/projects' ? pending : undefined)
    const main = within(screen.getByRole('main'))
    await main.findByText('Carregando projetos…')
    expect(fetch.mock.calls.some(([url]) => url === '/api/v2/workspaces/fixture/projects')).toBe(true)
    await user.selectOptions(screen.getByRole('combobox', { name: 'Workspace' }), 'isolated')
    await main.findByText('Nenhum projeto neste workspace.')
    await act(async () => resolveProjects(Response.json([project])))
    expect(main.queryByText(project.name)).toBeNull()
  })

  it('encaminha a criação da Home para o formulário da biblioteca', async () => {
    const { fetch, user } = setup('editor')
    const main = within(screen.getByRole('main'))
    await user.click(await main.findByRole('button', { name: 'Novo projeto' }))
    expect(main.getByRole('heading', { name: 'Novo projeto' })).toBeTruthy()
    expect((main.getByRole('textbox', { name: 'Nome' }) as HTMLInputElement).value).toBe('')
    expect(fetch.mock.calls.every(([, options]) => options.method === 'GET')).toBe(true)
  })

  it('preserva o rascunho ao recusar o retorno à Home e recolhe as propriedades', async () => {
    const { user } = setup('owner')
    const main = within(screen.getByRole('main'))
    await user.click(await main.findByRole('button', { name: child.title }))
    await main.findByRole('heading', { name: child.title })
    const trail = main.getByRole('navigation', { name: 'Localização do documento' })
    expect(within(trail).getByRole('button', { name: root.title })).toBeTruthy()
    await user.click(main.getByRole('button', { name: 'Recolher contexto da página' }))
    expect(main.queryByRole('complementary', { name: 'Contexto da página' })).toBeNull()
    await user.click(main.getByRole('button', { name: 'Expandir contexto da página' }))
    expect(main.getByRole('complementary', { name: 'Contexto da página' })).toBeTruthy()

    await user.click(main.getByRole('button', { name: 'Editar página' }))
    fireEvent.change(main.getByRole('textbox', { name: 'Conteúdo Markdown' }), { target: { value: 'Rascunho local' } })
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    await user.click(screen.getByRole('button', { name: 'Início' }))
    expect(confirm).toHaveBeenCalledOnce()
    expect((main.getByRole('textbox', { name: 'Conteúdo Markdown' }) as HTMLTextAreaElement).value).toBe('Rascunho local')
    confirm.mockReturnValue(true)
    await user.click(screen.getByRole('button', { name: 'Início' }))
    await main.findByRole('heading', { name: 'Principal' })
    expect(main.queryByRole('textbox', { name: 'Conteúdo Markdown' })).toBeNull()
  })

  it('abre uma conversa do catálogo do workspace e identifica os autores', async () => {
    const { user, fetch } = setup('owner')
    await user.click(screen.getByRole('button', { name: 'Conversas' }))
    await user.click(await screen.findByRole('button', { name: 'Conversa da fixture' }))
    expect(await screen.findByText('Pergunta sintética')).toBeTruthy()
    expect(screen.getByText('Resposta sintética')).toBeTruthy()
    expect(screen.getByText('USUÁRIO')).toBeTruthy()
    expect(screen.getByText('ASSISTENTE')).toBeTruthy()
    expect(fetch.mock.calls.some(([url]) => url.startsWith('/api/v2/workspaces/fixture/conversations?'))).toBe(true)
  })

  it('mantém o workspace selecionado em Compartilhamento e abre a auditoria pelo menu do proprietário', async () => {
    const { fetch, user } = setup('owner', undefined, path => {
      if (path === '/workspaces') return Promise.resolve(Response.json([
        { id: 'fixture', name: 'Principal', role: 'owner', acl_version: 1 },
        { id: 'isolated', name: 'Isolado', role: 'owner', acl_version: 2 },
      ]))
      if (path === '/workspaces/isolated/members') {
        return Promise.resolve(Response.json({ workspace_id: 'isolated', acl_version: 2, items: [] }))
      }
      if (path.startsWith('/workspaces/isolated/audit?')) {
        return Promise.resolve(Response.json({ total: 1, items: [{
          id: 'isolated-event', occurred_at: 1796601600, actor_id: 'synthetic-user',
          target_id: null, action: 'PAGE_EDITED', result: 'success', correlation_id: 'isolated',
        }] }))
      }
    })
    const main = within(screen.getByRole('main'))
    const sidebar = within(screen.getByRole('complementary', { name: 'Navegação do Notebook' }))
    await main.findByRole('heading', { name: 'Principal' })
    await user.selectOptions(sidebar.getByRole('combobox', { name: 'Workspace' }), 'isolated')
    await user.click(sidebar.getByRole('button', { name: 'Compartilhamento' }))
    await main.findByRole('heading', { name: 'Compartilhamento' })
    const selector = await main.findByRole('combobox', { name: 'Workspace de sua propriedade' }) as HTMLSelectElement
    expect(selector.value).toBe('isolated')
    expect(main.queryByRole('form', { name: 'Filtros de auditoria' })).toBeNull()
    expect(fetch.mock.calls.some(([url]) => url.includes('/audit'))).toBe(false)

    await user.click(sidebar.getByRole('button', { name: 'Ações do workspace Isolado' }))
    await user.click(screen.getByRole('menuitem', { name: 'Auditoria do workspace' }))
    await main.findByRole('heading', { name: 'Auditoria · Isolado' })
    await within(await main.findByRole('table', { name: 'Eventos de auditoria' })).findByText('Página editada')
    expect(main.getByRole('form', { name: 'Filtros de auditoria' })).toBeTruthy()
    expect(fetch.mock.calls.some(([url]) => url.includes('/admin/audit'))).toBe(false)
    await user.click(sidebar.getByRole('button', { name: 'Início' }))
    await main.findByRole('heading', { name: 'Isolado' })
  })

  it('mantém a sidebar, o workspace e o rascunho entre conta, compartilhamento e administração', async () => {
    const { user } = setup('editor', undefined, undefined, 'administrator')
    const confirm = vi.spyOn(window, 'confirm')
    const sidebar = screen.getByRole('complementary', { name: 'Navegação do Notebook' })
    const navigation = within(sidebar)
    const tree = within(navigation.getByRole('navigation', { name: 'Árvore de páginas' }))
    await user.click(await tree.findByRole('button', { name: root.title }))
    await screen.findByRole('heading', { name: root.title })
    await user.click(screen.getByRole('button', { name: 'Editar página' }))
    const editor = screen.getByRole('textbox', { name: 'Conteúdo Markdown' }) as HTMLTextAreaElement
    fireEvent.change(editor, { target: { value: 'Rascunho na mesma sessão' } })
    await user.click(navigation.getByRole('button', { name: `Recolher ${root.title}` }))

    for (const name of ['Minha conta', 'Compartilhamento', 'Administração']) {
      const destination = navigation.getByRole('button', { name })
      await user.click(destination)
      await screen.findByRole('heading', { name })
      expect(screen.getByRole('complementary', { name: 'Navegação do Notebook' })).toBe(sidebar)
      expect(destination.getAttribute('aria-current')).toBe('page')
      expect((navigation.getByRole('combobox', { name: 'Workspace' }) as HTMLSelectElement).value).toBe('fixture')
      expect(navigation.getByRole('button', { name: `Expandir ${root.title}` }).getAttribute('aria-expanded')).toBe('false')
    }
    await user.click(tree.getByRole('button', { name: root.title }))
    expect(screen.getByRole('textbox', { name: 'Conteúdo Markdown' })).toBe(editor)
    expect(editor.value).toBe('Rascunho na mesma sessão')
    expect(confirm).not.toHaveBeenCalled()
  })

  it('abre a lixeira do workspace e a lista independente de workspaces excluídos no conteúdo principal', async () => {
    const { user, fetch } = setup('editor', undefined, path => {
      if (path === '/workspaces/fixture/management') return Promise.resolve(Response.json({
        pages: [{ id: 'discarded-page', title: 'Página descartada', status: 'trashed' }],
      }))
      if (path === '/trashed-workspaces') return Promise.resolve(Response.json([
        { id: 'discarded-workspace', name: 'Workspace descartado' },
      ]))
    })
    const sidebar = within(screen.getByRole('complementary', { name: 'Navegação do Notebook' }))
    const main = within(screen.getByRole('main'))
    await main.findByRole('heading', { name: 'Principal' })
    await user.click(sidebar.getByRole('button', { name: 'Lixeira' }))
    await main.findByText('Página descartada')
    expect(main.getByRole('button', { name: 'Recuperar' })).toBeTruthy()
    expect(main.queryByRole('button', { name: 'Excluir permanentemente' })).toBeNull()
    expect(screen.queryByRole('dialog')).toBeNull()

    await user.click(sidebar.getByRole('button', { name: 'Workspaces excluídos' }))
    await main.findByText('Workspace descartado')
    expect(main.queryByText('Página descartada')).toBeNull()
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(fetch.mock.calls.some(([url]) => url === '/api/v2/trashed-workspaces')).toBe(true)
  })

  it.each(['viewer', 'editor', 'owner'] as const)('preserva as ações permitidas para %s', async role => {
    const { user } = setup(role, null)
    const home = within(screen.getByRole('main'))
    await home.findByRole('heading', { name: 'Principal' })
    expect(Boolean(home.queryByRole('button', { name: 'Criar página' }))).toBe(role !== 'viewer')
    expect(Boolean(home.queryByRole('button', { name: 'Novo projeto' }))).toBe(role !== 'viewer')
    await user.click(await home.findByRole('button', { name: root.title }))
    await screen.findByRole('heading', { name: root.title })
    const sidebar = screen.getByRole('complementary', { name: 'Navegação do Notebook' })
    expect(within(sidebar).queryByRole('button', { name: 'Administração' })).toBeNull()
    const create = within(sidebar).getByRole('button', { name: 'Criar página' }) as HTMLButtonElement
    const trash = within(sidebar).getByRole('button', { name: 'Lixeira' }) as HTMLButtonElement
    expect(create.disabled).toBe(role === 'viewer')
    expect(trash.disabled).toBe(role === 'viewer')
    const revisions = screen.getByRole('button', { name: 'Revisões' }) as HTMLButtonElement
    expect(revisions.disabled).toBe(role === 'viewer')
    expect(!!within(sidebar).queryByRole('button', { name: `Ações da página ${root.title}` })).toBe(role !== 'viewer')
    const workspaceMenu = within(sidebar).queryByRole('button', { name: 'Ações do workspace Principal' })
    expect(!!workspaceMenu).toBe(role !== 'viewer')
    if (workspaceMenu) {
      workspaceMenu.focus()
      await user.keyboard('{ArrowDown}')
      expect(!!screen.queryByRole('menuitem', { name: 'Renomear' })).toBe(role === 'owner')
      expect(!!screen.queryByRole('menuitem', { name: 'Excluir workspace' })).toBe(role === 'owner')
      expect(!!screen.queryByRole('menuitem', { name: 'Auditoria do workspace' })).toBe(role === 'owner')
    }

    const status = screen.getByRole('contentinfo', { name: 'Metadados da aplicação' })
    expect(within(status).getByText('Metadados indisponíveis')).toBeTruthy()
    expect(within(status).queryByText(/Ambiente DEV|SQLite/)).toBeNull()
  })
})
