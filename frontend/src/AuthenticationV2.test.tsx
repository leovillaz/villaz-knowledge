import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import AuthenticationV2 from './AuthenticationV2'
import { ThemeProvider, THEMES, THEME_STORAGE_KEY } from './design-system/ThemeProvider'
import { RuntimeProvider } from './RuntimeMetadata'

const identity = {
  principal_id: 'synthetic-user',
  username: 'fixture-user',
  display_name: 'Pessoa sintética',
  global_role: 'member',
  must_change_password: false,
  absolute_expires: 9999999999,
  idle_expires: 9999999999,
  csrf_token: 'a'.repeat(64),
}

function setup(restricted = false) {
  let authenticated = restricted
  const fetch = vi.fn(async (url: string, options: RequestInit = {}) => {
    const path = url.replace('/api/v2', '')
    if (path === '/runtime') return Response.json({ environment: 'dev', schema_version: 6 })
    if (path === '/auth/session') return authenticated
      ? Response.json({ ...identity, must_change_password: restricted })
      : Response.json({ detail: 'Sessão ausente.' }, { status: 401 })
    if (path === '/auth/login' && options.method === 'POST') {
      authenticated = true
      return Response.json({ principal_id: identity.principal_id, csrf_token: identity.csrf_token })
    }
    if (path === '/me/access-state') return Response.json({ workspaces: [] })
    if (path === '/workspaces') return Response.json([])
    if (path === '/me/password' && options.method === 'POST') {
      authenticated = false
      return new Response(null, { status: 204 })
    }
    return Response.json({ detail: 'Rota fora da fixture.' }, { status: 404 })
  })
  vi.stubGlobal('fetch', fetch)
  render(<ThemeProvider><RuntimeProvider><AuthenticationV2 /></RuntimeProvider></ThemeProvider>)
  return fetch
}

function fill(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label, { exact: true }), { target: { value } })
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  window.localStorage.removeItem(THEME_STORAGE_KEY)
  delete document.documentElement.dataset.theme
})

describe('Autenticação Notebook v2', () => {
  it.each(THEMES)('aceita login no tema %s e mantém a sessão ao trocar a aparência', async theme => {
    const fetch = setup()
    await screen.findByRole('button', { name: 'Entrar' })
    await screen.findByText(/Ambiente de desenvolvimento/)
    fireEvent.change(screen.getByRole('combobox', { name: 'Tema visual' }), { target: { value: theme } })
    fill('Usuário', identity.username)
    fill('Senha', 'senha-de-fixture-apenas')
    fireEvent.click(screen.getByRole('button', { name: 'Entrar' }))
    await screen.findByRole('heading', { name: 'Nenhum workspace' })
    expect(document.documentElement.dataset.theme).toBe(theme)
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe(theme)

    const nextTheme = theme === 'notebook-dark' ? 'villaz-cyber' : 'notebook-dark'
    const calls = fetch.mock.calls.length
    fireEvent.change(screen.getByRole('combobox', { name: 'Tema visual' }), { target: { value: nextTheme } })
    expect(document.documentElement.dataset.theme).toBe(nextTheme)
    expect(screen.getByRole('button', { name: 'Conta de Pessoa sintética' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Entrar' })).toBeNull()
    expect(fetch.mock.calls).toHaveLength(calls)
    const login = fetch.mock.calls.find(([url]) => url === '/api/v2/auth/login')
    expect(JSON.parse(String(login?.[1]?.body))).toEqual({
      username: identity.username, password: 'senha-de-fixture-apenas',
    })
  })

  it('exige a troca temporária, preserva o CSRF e pede novo login quando concluída', async () => {
    const fetch = setup(true)
    await screen.findByRole('heading', { name: 'Alteração obrigatória de senha' })
    expect(fetch.mock.calls.some(([url]) => url === '/api/v2/me/access-state')).toBe(false)

    fill('Senha temporária', 'senha-temporaria-sintetica')
    fill('Nova senha', 'nova-senha-sintetica')
    fill('Confirmar nova senha', 'confirmacao-divergente')
    fireEvent.click(screen.getByRole('button', { name: 'Alterar senha' }))
    expect(screen.getByRole('alert').textContent).toContain('não coincidem')
    expect(fetch.mock.calls.some(([url]) => url === '/api/v2/me/password')).toBe(false)

    fill('Senha temporária', 'senha-temporaria-sintetica')
    fill('Nova senha', 'nova-senha-sintetica')
    fill('Confirmar nova senha', 'nova-senha-sintetica')
    fireEvent.click(screen.getByRole('button', { name: 'Alterar senha' }))
    await screen.findByText('Senha alterada. Entre novamente.')
    expect((screen.getByLabelText('Senha', { exact: true }) as HTMLInputElement).value).toBe('')
    await waitFor(() => {
      const changes = fetch.mock.calls.filter(([url]) => url === '/api/v2/me/password')
      expect(changes).toHaveLength(1)
      expect(new Headers(changes[0]?.[1]?.headers).get('X-VillaZ-CSRF')).toBe(identity.csrf_token)
      expect(JSON.parse(String(changes[0]?.[1]?.body))).toEqual({
        current_password: 'senha-temporaria-sintetica', new_password: 'nova-senha-sintetica',
      })
    })
  })
})
