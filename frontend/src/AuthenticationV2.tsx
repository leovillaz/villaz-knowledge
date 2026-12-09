import PixelIcon from './design-system/PixelIcon'
import { NotebookLoginBrand } from './design-system/ApplicationShell'
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from 'react'

import { LockKeyhole, LogOut } from 'lucide-react'

import KnowledgeHomeV2 from './KnowledgeHomeV2'
import { RuntimeLabel } from './RuntimeMetadata'

import {
  IdentityClient,
  type IdentitySession,
  V2ApiError,
  loginIdentity,
  restoreIdentity,
  logoutIdentity,
} from './apiV2'

import './identityV2.css'

function message(error: unknown) {
  return error instanceof Error
    ? error.message
    : 'A API está indisponível.'
}

export default function AuthenticationV2() {
  const [client, setClient] =
    useState<IdentityClient | null>(null)

  const [checking, setChecking] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const current = useRef<IdentityClient | null>(null)
  const attempt = useRef<AbortController | null>(null)
  const pending = useRef(false)
  const channel = useRef<BroadcastChannel | null>(null)
  const mounted = useRef(false)

  const drop = useCallback((noticeText = '') => {
    attempt.current?.abort()
    current.current?.close()

    attempt.current = null
    current.current = null

    setClient(null)
    setChecking(false)
    setNotice(noticeText)
    setError('')
  }, [])

  const adopt = useCallback((session: IdentitySession) => {
    current.current?.close()

    const instance = new IdentityClient(
      session,
      () => {
        if (current.current === instance) {
          drop('Entre novamente para continuar.')
        }
      },
    )

    current.current = instance
    setClient(instance)
    setError('')
    setNotice('')
  }, [drop])

  useEffect(() => {
    mounted.current = true

    const controller = new AbortController()
    attempt.current = controller

    if (typeof BroadcastChannel !== 'undefined') {
      const notifications =
        new BroadcastChannel('villaz-identity-v2')

      channel.current = notifications

      notifications.onmessage = event => {
        if (event.data === 'identity-changed') {
          drop('A sessão mudou em outra aba.')
        }
      }
    }

    restoreIdentity(controller.signal)
      .then(session => {
        if (!controller.signal.aborted) adopt(session)
      })
      .catch(err => {
        if (
          !controller.signal.aborted
          && !(err instanceof V2ApiError && err.status === 401)
        ) {
          setError(message(err))
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setChecking(false)
        }
      })

    return () => {
      mounted.current = false
      controller.abort()
      attempt.current?.abort()
      current.current?.close()
      channel.current?.close()

      channel.current = null
      current.current = null
      attempt.current = null
    }
  }, [adopt, drop])

  function notify() {
    channel.current?.postMessage('identity-changed')
  }

  async function login(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()

    if (pending.current) return

    const form = event.currentTarget
    const values = new FormData(form)

    const username = String(
      values.get('username') ?? ''
    )

    const password = String(
      values.get('password') ?? ''
    )

    form.reset()

    const controller = new AbortController()

    attempt.current?.abort()
    attempt.current = controller

    pending.current = true
    setBusy(true)
    setError('')
    setNotice('')

    try {
      const session = await loginIdentity(
        username,
        password,
        controller.signal,
      )

      if (!controller.signal.aborted) {
        adopt(session)
        notify()
      }

    } catch (err) {
      if (!controller.signal.aborted) {
        setError(message(err))
      }
    } finally {
      pending.current = false

      if (mounted.current) {
        setBusy(false)
      }
    }
  }

  async function logout() {
    if (pending.current) return

    const previous = current.current
    if (!previous) return

    pending.current = true
    setBusy(true)

    // Desmonta a área privada antes da resposta HTTP.
    drop()
    notify()

    try {
      await logoutIdentity(previous)

      if (mounted.current) {
        setNotice('Sessão encerrada.')
      }

    } catch (err) {
      if (
        mounted.current
        && !(err instanceof V2ApiError && err.status === 401)
      ) {
        setError(
          'A interface foi bloqueada, mas não foi possível '
          + 'confirmar o encerramento da sessão no servidor.'
        )
      }
    } finally {
      pending.current = false

      if (mounted.current) {
        setBusy(false)
      }
    }
  }

  function passwordChanged() {
    drop('Senha alterada. Entre novamente.')
    notify()
  }

  async function changeTemporaryPassword(
    event: FormEvent<HTMLFormElement>
  ) {
    event.preventDefault()

    const identity = current.current

    if (!identity || pending.current) return

    const form = event.currentTarget
    const values = new FormData(form)

    const previous = String(
      values.get('current_password') ?? ''
    )

    const next = String(
      values.get('new_password') ?? ''
    )

    const confirmation = String(
      values.get('confirm_password') ?? ''
    )

    form.reset()

    if (next !== confirmation) {
      setError('As senhas informadas não coincidem.')
      return
    }

    pending.current = true
    setBusy(true)
    setError('')

    try {
      await identity.changePassword(previous, next)

      if (current.current === identity) {
        passwordChanged()
      }

    } catch (err) {
      if (identity.active) setError(message(err))
    } finally {
      pending.current = false

      if (mounted.current) {
        setBusy(false)
      }
    }
  }

  if (client && !client.session.must_change_password) {
    return (
      <KnowledgeHomeV2
        key={client.session.principal_id
          + ':' + client.session.csrf_token}
        client={client}
        onLogout={logout}
        onPasswordChanged={passwordChanged}
      />
    )
  }

  const restricted =
    Boolean(client?.session.must_change_password)

  return (
    <main className="login-screen notebook-auth">
      <section
        className="hud-panel login-panel notebook-login"
        aria-labelledby="login-title"
      >
        <NotebookLoginBrand wordmark />

        <h1 id="login-title">
          {restricted
            ? 'Alteração obrigatória de senha'
            : 'Acesso à plataforma'}
        </h1>

        {checking ? (
          <p role="status">Verificando sessão…</p>
        ) : restricted ? (
          <form
            key="password-change"
            className="identity-form-v2"
            onSubmit={changeTemporaryPassword}
            aria-busy={busy}
          >
            <p className="muted small">
              Defina uma senha pessoal para continuar.
            </p>

            <label>
              Senha temporária
              <input
                className="editor-input"
                name="current_password"
                type="password"
                autoComplete="current-password"
                maxLength={1024}
                required
                disabled={busy}
              />
            </label>

            <label>
              Nova senha
              <input
                className="editor-input"
                name="new_password"
                type="password"
                autoComplete="new-password"
                minLength={12}
                maxLength={1024}
                required
                disabled={busy}
              />
            </label>

            <label>
              Confirmar nova senha
              <input
                className="editor-input"
                name="confirm_password"
                type="password"
                autoComplete="new-password"
                minLength={12}
                maxLength={1024}
                required
                disabled={busy}
              />
            </label>

            {error && (
              <p className="error-panel" role="alert">
                {error}
              </p>
            )}

            <button
              className="hud-button primary"
              disabled={busy}
            >
              <LockKeyhole size={16}/>
              {busy ? 'Processando…' : 'Alterar senha'}
            </button>

            <button
              type="button"
              className="hud-button"
              disabled={busy}
              onClick={logout}
            >
              <LogOut size={16}/> Sair
            </button>
          </form>
        ) : (
          <form
            key="identity-login"
            className="identity-form-v2"
            onSubmit={login}
            aria-busy={busy}
          >
            <label>
              <span className="notebook-field-label"><PixelIcon name="users" /> Usuário</span>
              <input
                className="editor-input"
                placeholder="Digite seu usuário"
                name="username"
                autoComplete="username"
                autoCapitalize="none"
                spellCheck={false}
                minLength={3}
                maxLength={64}
                required
                disabled={busy}
                autoFocus
              />
            </label>

            <label>
              <span className="notebook-field-label"><PixelIcon name="security" /> Senha</span>
              <input
                className="editor-input"
                placeholder="Digite sua senha"
                name="password"
                type="password"
                autoComplete="current-password"
                maxLength={1024}
                required
                disabled={busy}
              />
            </label>

            {notice && <p role="status">{notice}</p>}

            {error && (
              <p className="error-panel" role="alert">
                {error}
              </p>
            )}

            <button
              className="hud-button primary"
              disabled={busy}
            >
              <LockKeyhole size={16}/>
              {busy ? 'Processando…' : 'Entrar'}
            </button>
          </form>
        )}

        <footer className="notebook-auth-runtime muted small">
          <PixelIcon name="security" /> <RuntimeLabel/>
        </footer>
      </section>
    </main>
  )
}
