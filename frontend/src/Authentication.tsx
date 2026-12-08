import ThemeSwitcher from './design-system/ThemeSwitcher'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { LockKeyhole } from 'lucide-react'
import App from './App'
import { api, ApiError, observeSessionLoss, setSession, type Session } from './api'

function message(error: unknown) {
  return error instanceof ApiError ? error.message : 'A API está indisponível.'
}

export default function Authentication() {
  const [session, updateSession] = useState<Session | null>(null)
  const [opened, setOpened] = useState(false)
  const [checking, setChecking] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const pending = useRef(false)

  function open(current: Session) {
    setSession(current)
    updateSession(current)
    setOpened(true)
    setError('')
  }

  useEffect(() => {
    const controller = new AbortController()
    const unsubscribe = observeSessionLoss(() => {
      updateSession(null)
      setError('Entre novamente para continuar.')
    })
    api.session(controller.signal).then(current => {
      if (!controller.signal.aborted) open(current)
    }).catch(err => {
      if (!controller.signal.aborted && !(err instanceof ApiError && err.status === 401)) {
        setError(message(err))
      }
    }).finally(() => {
      if (!controller.signal.aborted) setChecking(false)
    })
    return () => {
      controller.abort()
      unsubscribe()
    }
  }, [])

  async function login(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending.current) return
    const form = event.currentTarget
    const password = new FormData(form).get('password')
    if (typeof password !== 'string' || !password) return
    form.reset()
    pending.current = true
    setBusy(true)
    setError('')
    try {
      open(await api.login(password))
    } catch (err) {
      setError(message(err))
    } finally {
      pending.current = false
      setBusy(false)
    }
  }

  async function logout() {
    if (pending.current) return
    pending.current = true
    setBusy(true)
    setError('')
    try {
      await api.logout()
    } catch (err) {
      if (!(err instanceof ApiError && err.status === 401)) {
        setError(message(err))
        return
      }
    } finally {
      pending.current = false
      setBusy(false)
    }
    setSession(null)
    updateSession(null)
    setOpened(false)
    setError('')
  }

  return (
    <>
      {opened && (
        <div hidden={!session}>
          <App session={session} onLogout={logout} loggingOut={busy} logoutError={error} />
        </div>
      )}
      {!session && (
        <main className="login-screen">
          <section className="hud-panel login-panel" aria-labelledby="login-title">
            <ThemeSwitcher />
            <div className="brand">
              <img src="/branding/villaz-logo.png" alt="Logo oficial VillaZ" />
              <div><strong>VillaZ</strong><span>KNOWLEDGE</span></div>
            </div>
            <div className="hud-divider" />
            <h1 id="login-title">Acesso do administrador</h1>
            {checking ? (
              <p role="status">Verificando sessão…</p>
            ) : (
              <form onSubmit={login}>
                <label htmlFor="login-password">Senha</label>
                <input
                  id="login-password"
                  className="editor-input"
                  name="password"
                  type="password"
                  autoComplete="current-password"
                  maxLength={1024}
                  readOnly={busy}
                  required
                  autoFocus
                />
                {error && <p className="error-panel" role="alert">{error}</p>}
                <button className="hud-button primary" disabled={busy}>
                  <LockKeyhole size={16} /> {busy ? 'Entrando…' : 'Entrar'}
                </button>
              </form>
            )}
          </section>
        </main>
      )}
    </>
  )
}
