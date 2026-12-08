import PixelIcon from './design-system/PixelIcon'
import ApplicationShell, { NotebookHeader, NotebookStatus } from './design-system/ApplicationShell'
import { useRuntime } from './RuntimeMetadata'
import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from 'react'

import {
  Monitor,
  ClipboardList,
  RefreshCw,
} from 'lucide-react'

import {
  type IdentityClient,
  type IdentitySessionItem,
  type GlobalRole,
  type Collection,
  V2ApiError,
} from './apiV2'

import AuditPanelV2 from './AuditPanelV2'
import { useContextualRequest } from './ContextualReauthentication'

type Account = {
  id: string
  username: string
  display_name: string
  email: string | null
  global_role: GlobalRole
  status: 'active' | 'disabled'
  credential_version: number
  must_change_password: boolean | number
  created_at: number
  updated_at: number
}

type Tab = 'users' | 'sessions' | 'audit'

type Data =
  | {
      kind: 'users'
      result: Collection<Account>
    }
  | {
      kind: 'sessions'
      result: Collection<IdentitySessionItem>
    }

type LoadState = {
  key: string
  data?: Data
  error?: string
}

type Props = {
  client: IdentityClient
  onBack: () => void
  onOpenKnowledge?: () => void
  onLogout: () => void
}

const PAGE_SIZE = 25

const enc = encodeURIComponent

function date(value: number) {
  return new Date(value * 1000)
    .toLocaleString('pt-BR')
}

function errorMessage(error: unknown) {
  return error instanceof Error
    ? error.message
    : 'Não foi possível concluir a operação.'
}

function validateCollection<T>(
  result: Collection<T>,
) {
  if (
    !result
    || !Array.isArray(result.items)
    || !Number.isSafeInteger(result.total)
    || result.total < 0
  ) {
    throw new Error(
      'Contrato administrativo inválido.'
    )
  }

  return result
}

export default function AdminPanelV2(props: Props) {
  // Não monta os serviços administrativos para
  // identidades sem o papel global necessário.
  if (
    !props.client.active
    || props.client.session.global_role !== 'administrator'
    || props.client.session.must_change_password
  ) {
    return (
      <section className="hud-panel">
        <p role="alert">
          Administração não autorizada.
        </p>

        <button
          className="hud-button"
          onClick={props.onBack}
        >
          Voltar
        </button>
      </section>
    )
  }

  return (
    <Administration
      key={props.client.session.csrf_token}
      {...props}
    />
  )
}

function Administration({
  client,
  onBack,
  onOpenKnowledge,
  onLogout,
}: Props) {
  const runtime = useRuntime()
  const sensitiveRequest = useContextualRequest(client)
  const [tab, setTab] = useState<Tab>('users')
  const [offset, setOffset] = useState(0)
  const [refresh, setRefresh] = useState(0)

  const [filter, setFilter] = useState<{
    id: string
    username: string
  } | null>(null)

  const [state, setState] =
    useState<LoadState>()

  const [error, setError] = useState('')
  const [feedback, setFeedback] = useState('')
  const [busy, setBusy] = useState(false)

  const pending = useRef(false)
  const mounted = useRef(false)

  const key = JSON.stringify([
    tab, offset, refresh, filter?.id,
  ])

  const current = state?.key === key
    ? state : undefined

  const data = current?.data

  useEffect(() => {
    mounted.current = true

    return () => {
      mounted.current = false
    }
  }, [])

  useEffect(() => {
    if (tab === 'audit') return
    let cancelled = false

    const params = new URLSearchParams({
      limit: String(PAGE_SIZE),
      offset: String(offset),
    })

    if (tab === 'sessions' && filter) {
      params.set('principal_id', filter.id)
    }

    async function load(): Promise<Data> {
      const path = `/admin/${tab}?${params}`

      if (tab === 'users') {
        return {
          kind: 'users',
          result: validateCollection(
            await client.request<Collection<Account>>(
              path
            )
          ),
        }
      }

      if (tab === 'sessions') {
        return {
          kind: 'sessions',
          result: validateCollection(
            await client.request<
              Collection<IdentitySessionItem>
            >(path)
          ),
        }
      }

      throw new Error('Aba inválida.')
    }

    load().then(value => {
      if (cancelled || !client.active) return

      const total = value.result.total

      if (offset > 0 && offset >= total) {
        setOffset(
          Math.max(
            0,
            Math.floor((total - 1) / PAGE_SIZE)
              * PAGE_SIZE
          )
        )
        return
      }

      setState({ key, data: value })

    }).catch(err => {
      if (!cancelled && client.active) {
        setState({
          key,
          error: errorMessage(err),
        })
      }
    })

    return () => {
      cancelled = true
    }

  }, [client, key, tab, offset, filter])

  function navigate(
    next: Tab,
    principal: typeof filter = null,
  ) {
    if (pending.current) return

    setTab(next)
    setFilter(principal)
    setOffset(0)
    setRefresh(old => old + 1)
    setError('')
    setFeedback('')
  }

  async function run(
    operation: () => Promise<unknown>,
    success: string,
  ) {
    if (
      pending.current
      || !client.active
      || !mounted.current
    ) return

    pending.current = true
    setBusy(true)
    setError('')
    setFeedback('')

    try {
      await operation()

      if (!client.active || !mounted.current) return

      setFeedback(success)
      setRefresh(old => old + 1)

    } catch (err) {
      if (!client.active || !mounted.current) return

      setError(errorMessage(err))

      // Nunca repete uma operação conflitante
      // utilizando uma versão mais recente.
      if (
        err instanceof V2ApiError
        && err.status === 409
      ) {
        setRefresh(old => old + 1)
      }

    } finally {
      pending.current = false

      if (mounted.current && client.active) {
        setBusy(false)
      }
    }
  }

  function createAccount(
    event: FormEvent<HTMLFormElement>,
  ) {
    event.preventDefault()

    const form = event.currentTarget
    const values = new FormData(form)

    const password = String(
      values.get('password') ?? ''
    )

    const passwordInput = form.elements.namedItem(
      'password'
    ) as HTMLInputElement

    passwordInput.value = ''

    const global_role = String(
      values.get('global_role') ?? 'member'
    )

    if (
      global_role === 'administrator'
      && !window.confirm(
        'Criar uma conta com privilégios administrativos?'
      )
    ) return

    const body = {
      username: String(values.get('username') ?? ''),
      display_name: String(
        values.get('display_name') ?? ''
      ),
      email: String(values.get('email') ?? '') || null,
      password,
      global_role,
    }

    void run(async () => {
      await sensitiveRequest(
        '/admin/users',
        'POST',
        body,
      )

      form.reset()

    }, 'Conta criada. A troca inicial de senha é obrigatória.')
  }

  function changeAccess(
    account: Account,
    role: GlobalRole,
    status: Account['status'],
  ) {
    if (
      account.id === client.session.principal_id
      || !window.confirm(
        `Alterar o acesso de "${account.username}" `
        + `para ${role}/${status}? `
        + 'As sessões existentes serão revogadas.'
      )
    ) return

    void run(
      () => sensitiveRequest(
        `/admin/users/${enc(account.id)}`,
        'PATCH',
        {
          global_role: role,
          status,
          expected_credential_version:
            account.credential_version,
        },
      ),
      'Acesso atualizado.',
    )
  }

  function resetPassword(
    event: FormEvent<HTMLFormElement>,
    account: Account,
  ) {
    event.preventDefault()

    const form = event.currentTarget

    const password = String(
      new FormData(form).get('password') ?? ''
    )

    form.reset()

    if (
      account.id === client.session.principal_id
      || account.status !== 'active'
      || !window.confirm(
        `Definir senha temporária para "${account.username}"? `
        + 'Todas as sessões da conta serão revogadas.'
      )
    ) return

    void run(
      () => sensitiveRequest(
        `/admin/users/${enc(account.id)}/reset-password`,
        'POST',
        {
          password,
          expected_credential_version:
            account.credential_version,
        },
      ),
      'Senha temporária definida. Novo login obrigatório.',
    )
  }

  function revokeAll(account: Account) {
    if (
      account.id === client.session.principal_id
      || !window.confirm(
        `Revogar todas as sessões de "${account.username}"?`
      )
    ) return

    void run(
      () => sensitiveRequest(
        `/admin/users/${enc(account.id)}/revoke-sessions`,
        'POST',
      ),
      'Sessões da conta revogadas.',
    )
  }

  function revokeSession(
    session: IdentitySessionItem,
  ) {
    if (!window.confirm(
      session.current
        ? 'Revogar a sessão administrativa atual?'
        : `Revogar a sessão de "${session.username}"?`
    )) return

    void run(async () => {
      await sensitiveRequest(
        `/admin/sessions/${enc(session.id)}`,
        'DELETE',
      )

      if (session.current && client.active) {
        onLogout()
      }
    }, 'Sessão revogada.')
  }

  return (
    <ApplicationShell
      mainClassName="notebook-admin"
      header={<NotebookHeader
        identityName={client.session.display_name}
        onAccount={onBack}
        onLogout={onLogout}
        accountDisabled={busy}
        logoutDisabled={false}
        loggingOut={false}
      />}
      sidebar={onOpenKnowledge && (
        <aside aria-label="Navegação administrativa" className="sidebar sidebar-open admin-sidebar">
          <nav className="sidebar-content" aria-label="Administração do Notebook">
            <button type="button" className="workspace-item" onClick={onOpenKnowledge} disabled={busy}>
              <PixelIcon name="home" /> Início
            </button>
            <span className="workspace-item active" aria-current="page">
              <PixelIcon name="settings" /> Administração
            </span>
          </nav>
        </aside>
      )}
      status={<NotebookStatus apiVersion={2}
        environment={runtime?.environment} schemaVersion={runtime?.schema_version} />}
    >
      <header className="notebook-admin-heading">
        <PixelIcon name="settings" size={35} />
        <div>
          <h1>Administração</h1>
          <p className="muted small">
            {client.session.username} · Administrador
          </p>
        </div>
      </header>

      <div className="editor-controls admin-tabs-v2">
        <button
          className={`hud-button ${tab === 'users' ? 'primary' : ''}`}
          aria-pressed={tab === 'users'}
          disabled={busy}
          onClick={() => navigate('users')}
        >
          <PixelIcon name="users" size={16}/> Usuários
        </button>

        <button
          className={`hud-button ${tab === 'sessions' ? 'primary' : ''}`}
          aria-pressed={tab === 'sessions'}
          disabled={busy}
          onClick={() => navigate('sessions')}
        >
          <Monitor size={16}/> Sessões
        </button>

        <button
          className={`hud-button ${tab === 'audit' ? 'primary' : ''}`}
          aria-pressed={tab === 'audit'}
          disabled={busy}
          onClick={() => navigate('audit')}
        >
          <ClipboardList size={16}/> Auditoria
        </button>

        <button
          className="hud-button"
          disabled={busy}
          onClick={() => setRefresh(old => old + 1)}
        >
          <RefreshCw size={16}/> Atualizar
        </button>
      </div>

      {error && (
        <p className="error-panel" role="alert">
          {error}
        </p>
      )}

      {feedback && (
        <p className="success" role="status">
          {feedback}
        </p>
      )}

      {tab !== 'audit' && current?.error && (
        <p className="error-panel" role="alert">
          {current.error}
        </p>
      )}

      {tab !== 'audit' && !current && (
        <p role="status">Carregando registros…</p>
      )}

      {tab === 'users' && (
        <section className="hud-panel">
          <header className="panel-heading">
            Criar conta
          </header>

          <div className="panel-body">
            <form
              className="identity-form-v2"
              onSubmit={createAccount}
            >
              <fieldset
                className="admin-fields-v2"
                disabled={busy}
              >
                <label>
                  Username
                  <input
                    className="editor-input"
                    name="username"
                    required
                    minLength={3}
                    maxLength={64}
                    autoComplete="off"
                  />
                </label>

                <label>
                  Nome de exibição
                  <input
                    className="editor-input"
                    name="display_name"
                    required
                    maxLength={200}
                  />
                </label>

                <label>
                  E-mail opcional
                  <input
                    className="editor-input"
                    name="email"
                    type="email"
                    maxLength={254}
                  />
                </label>

                <label>
                  Papel global
                  <select
                    className="manage-select"
                    name="global_role"
                    defaultValue="member"
                  >
                    <option value="member">
                      Member
                    </option>
                    <option value="administrator">
                      Administrator
                    </option>
                  </select>
                </label>

                <label>
                  Senha temporária
                  <input
                    className="editor-input"
                    name="password"
                    type="password"
                    autoComplete="new-password"
                    required
                    minLength={12}
                    maxLength={1024}
                  />
                </label>

                <button className="hud-button primary">
                  Criar usuário
                </button>
              </fieldset>

              <p className="muted small">
                A senha temporária deve ser entregue
                de forma segura ao usuário.
                Ela não será exibida novamente.
              </p>
            </form>
          </div>
        </section>
      )}

      {data?.kind === 'users' && (
        <section className="hud-panel">
          <header className="panel-heading">
            Gerenciamento de usuários
          </header>

          <div className="panel-body">
            {data.result.items.map(account => {
              const self =
                account.id === client.session.principal_id

              return (
                <article
                  className="admin-card-v2"
                  key={account.id}
                >
                  <div className="identity-row-v2">
                    <div>
                      <strong>{account.username}</strong>

                      <p>{account.display_name}</p>

                      {account.email && (
                        <p className="muted small">
                          {account.email}
                        </p>
                      )}

                      <p className="muted small">
                        {account.global_role}
                        {self ? ' · Conta atual' : ''}
                      </p>
                    </div>

                    <strong className={
                      account.status === 'active'
                        ? 'success' : 'muted'
                    }>
                      {account.status === 'active'
                        ? 'Ativo' : 'Desativado'}
                    </strong>
                  </div>

                  {Boolean(account.must_change_password) && (
                    <p className="muted small">
                      Troca de senha pendente
                    </p>
                  )}

                  <div className="editor-controls">
                    <button
                      className="hud-button"
                      disabled={busy || self}
                      onClick={() => changeAccess(
                        account,
                        account.global_role === 'member'
                          ? 'administrator'
                          : 'member',
                        account.status,
                      )}
                    >
                      {account.global_role === 'member'
                        ? 'Promover a Administrator'
                        : 'Alterar para Member'}
                    </button>

                    <button
                      className="hud-button"
                      disabled={busy || self}
                      onClick={() => changeAccess(
                        account,
                        account.global_role,
                        account.status === 'active'
                          ? 'disabled'
                          : 'active',
                      )}
                    >
                      {account.status === 'active'
                        ? 'Desativar conta'
                        : 'Reativar conta'}
                    </button>

                    <button
                      className="hud-button"
                      disabled={busy}
                      onClick={() => navigate(
                        'sessions',
                        {
                          id: account.id,
                          username: account.username,
                        },
                      )}
                    >
                      Ver sessões
                    </button>

                    <button
                      className="hud-button danger"
                      disabled={busy || self}
                      onClick={() => revokeAll(account)}
                    >
                      Revogar todas as sessões
                    </button>
                  </div>

                  {!self && account.status === 'active' && (
                    <details>
                      <summary>
                        Resetar senha
                      </summary>

                      <form
                        className="identity-form-v2"
                        onSubmit={event =>
                          resetPassword(event, account)
                        }
                      >
                        <label>
                          Nova senha temporária de {account.username}
                          <input
                            className="editor-input"
                            name="password"
                            type="password"
                            autoComplete="new-password"
                            minLength={12}
                            maxLength={1024}
                            required
                            disabled={busy}
                          />
                        </label>

                        <button
                          className="hud-button danger"
                          disabled={busy}
                        >
                          Confirmar reset
                        </button>
                      </form>
                    </details>
                  )}
                </article>
              )
            })}
          </div>
        </section>
      )}

      {data?.kind === 'sessions' && (
        <section className="hud-panel">
          <header className="panel-heading">
            Sessões ativas
          </header>

          <div className="panel-body">
            {filter && (
              <div className="identity-row-v2">
                <span>Conta: {filter.username}</span>

                <button
                  className="hud-button"
                  disabled={busy}
                  onClick={() => navigate('sessions')}
                >
                  Todas as contas
                </button>
              </div>
            )}

            {data.result.items.map(session => (
              <article
                className="identity-row-v2"
                key={session.id}
              >
                <div>
                  <strong>{session.username}</strong>

                  <p className="muted small">
                    {session.current
                      ? 'Sessão atual'
                      : 'Sessão ativa'}
                  </p>

                  <p className="muted small">
                    Início: {date(session.created_at)}
                  </p>

                  <p className="muted small">
                    Expiração: {date(session.absolute_expires)}
                  </p>

                  <p className="muted small">
                    Inatividade: {date(session.idle_expires)}
                  </p>
                </div>

                <button
                  className="hud-button danger"
                  disabled={busy}
                  onClick={() => revokeSession(session)}
                >
                  Revogar sessão
                </button>
              </article>
            ))}
          </div>
        </section>
      )}

      {tab === 'audit' && <AuditPanelV2 client={client} path="/admin/audit" administrative refresh={refresh}/>}

      {tab !== 'audit' && data && (
        <footer className="editor-controls">
          <span className="muted small">
            {data.result.total === 0
              ? 'Nenhum registro'
              : `${offset + 1}–${
                  offset + data.result.items.length
                } de ${data.result.total} registros`}
          </span>

          <button
            className="hud-button"
            disabled={busy || offset === 0}
            onClick={() => setOffset(old =>
              Math.max(0, old - PAGE_SIZE)
            )}
          >
            Anterior
          </button>

          <button
            className="hud-button"
            disabled={
              busy
              || offset + PAGE_SIZE >= data.result.total
            }
            onClick={() => setOffset(old =>
              old + PAGE_SIZE
            )}
          >
            Próxima
          </button>
        </footer>
      )}

    </ApplicationShell>
  )
}
