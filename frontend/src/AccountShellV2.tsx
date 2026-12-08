import PixelIcon from './design-system/PixelIcon'
import ThemeSwitcher from './design-system/ThemeSwitcher'
import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from 'react'

import {
  LogOut,
  Monitor,
  Folder,
  LockKeyhole,
} from 'lucide-react'

import {
  type IdentityClient,
  type IdentityProfile,
  type IdentityWorkspace,
  type IdentitySessionItem,
} from './apiV2'

import { RuntimeLabel } from './RuntimeMetadata'

function formatDate(value: number) {
  return new Date(value * 1000)
    .toLocaleString('pt-BR')
}

const roles = {
  owner: 'Owner',
  editor: 'Editor',
  viewer: 'Viewer',
}

export default function AccountShellV2({
  client,
  onLogout,
  onPasswordChanged,
  onOpenKnowledge,
  onOpenAdmin,
  onOpenSharing,
}: {
  client: IdentityClient
  onLogout: () => void
  onPasswordChanged: () => void
  onOpenKnowledge?: () => void
  onOpenAdmin?: () => void
  onOpenSharing?: () => void
}) {
  const [profile, setProfile] =
    useState<IdentityProfile | null>(null)

  const [spaces, setSpaces] =
    useState<IdentityWorkspace[]>([])

  const [sessions, setSessions] =
    useState<IdentitySessionItem[]>([])

  const [sessionCount, setSessionCount] = useState(0)
  const [error, setError] = useState('')
  const [feedback, setFeedback] = useState('')
  const [busy, setBusy] = useState(false)
  const [loaded, setLoaded] = useState(false)
  const pending = useRef(false)

  async function refresh() {
    const [account, workspaces, activeSessions] =
      await Promise.all([
        client.profile(),
        client.workspaces(),
        client.sessions(),
      ])

    if (!client.active) return

    setProfile(account)
    setSpaces(workspaces)
    setSessions(activeSessions.items)
    setSessionCount(activeSessions.total)
    setLoaded(true)
  }

  useEffect(() => {
    let cancelled = false

    refresh().catch(err => {
      if (!cancelled && client.active) {
        setError(err.message)
      }
    })

    function verify() {
      if (
        document.visibilityState === 'visible'
        && client.active
      ) {
        client.verify().catch(err => {
          if (!cancelled && client.active) {
            setError(err.message)
          }
        })
      }
    }

    window.addEventListener('focus', verify)
    document.addEventListener('visibilitychange', verify)

    return () => {
      cancelled = true
      window.removeEventListener('focus', verify)
      document.removeEventListener(
        'visibilitychange', verify
      )
    }
  }, [client])

  async function execute(
    operation: () => Promise<void>
  ) {
    if (pending.current || !client.active) return

    pending.current = true
    setBusy(true)
    setError('')
    setFeedback('')

    try {
      await operation()
    } catch (err) {
      if (client.active) {
        setError(
          err instanceof Error
            ? err.message
            : 'Não foi possível concluir a operação.'
        )
      }
    } finally {
      pending.current = false
      if (client.active) setBusy(false)
    }
  }

  function saveProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()

    const values = new FormData(event.currentTarget)

    void execute(async () => {
      const updated = await client.updateProfile(
        String(values.get('display_name') ?? ''),
        String(values.get('email') ?? '') || null,
      )

      if (!client.active) return
      setProfile(updated)
      setFeedback('Perfil atualizado.')
    })
  }

  function changePassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()

    const form = event.currentTarget
    const values = new FormData(form)

    const password = String(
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

    void execute(async () => {
      await client.changePassword(password, next)
      onPasswordChanged()
    })
  }

  function reauthenticate(
    event: FormEvent<HTMLFormElement>
  ) {
    event.preventDefault()

    const form = event.currentTarget
    const password = String(
      new FormData(form).get('password') ?? ''
    )

    form.reset()

    void execute(async () => {
      await client.request(
        '/auth/reauthenticate',
        'POST',
        { password },
      )

      if (client.active) {
        setFeedback(
          'Identidade confirmada. Operações sensíveis '
          + 'autorizadas por até cinco minutos.'
        )
      }
    })
  }

  function revoke(session: IdentitySessionItem) {
    if (!window.confirm(
      session.current
        ? 'Encerrar a sessão atual?'
        : 'Revogar esta sessão?'
    )) return

    void execute(async () => {
      await client.revokeSession(session.id)

      if (session.current) {
        onLogout()
        return
      }

      await refresh()
      setFeedback('Sessão revogada.')
    })
  }

  return (
    <main className="identity-shell-v2">
      <header className="hud-panel identity-header-v2">
        <ThemeSwitcher />
        <div className="brand">
          <img
            src="/branding/villaz-logo.png"
            alt="Logo oficial VillaZ"
          />
          <div>
            <strong>VillaZ</strong>
            <span>KNOWLEDGE</span>
          </div>
        </div>

        <div>
          <strong>
            {profile?.display_name
              ?? client.session.display_name}
          </strong>
          <p className="muted small">
            {client.session.global_role === 'administrator'
              ? 'Administrator' : 'Member'}
          </p>
        </div>

        <button
          className="hud-button"
          disabled={busy}
          onClick={onLogout}
        >
          <LogOut size={16} /> Sair
        </button>
      </header>

      <p className="muted small">
        <RuntimeLabel/>
      </p>

      {onOpenAdmin
        && client.session.global_role === 'administrator'
        && (
        <button
          className="hud-button primary"
          disabled={busy}
          onClick={onOpenAdmin}
        >
          <PixelIcon name="admin" size={16}/>
          Administração
        </button>
      )}

      {onOpenSharing && (
        <button className="hud-button"
          disabled={busy}
          onClick={onOpenSharing}>
          <Folder size={16}/>
          Compartilhamento
        </button>
      )}

      {onOpenKnowledge && (
        <button className="hud-button"
          disabled={busy}
          onClick={onOpenKnowledge}>
          Voltar ao conhecimento
        </button>
      )}

      {error && (
        <p className="error-panel" role="alert">
          {error}
        </p>
      )}

      {feedback && (
        <p role="status">{feedback}</p>
      )}

      {!loaded && !error && (
        <p role="status">Carregando conta…</p>
      )}

      <div className="identity-grid-v2">
        {profile && (
          <section className="hud-panel">
            <header className="panel-heading">
              <PixelIcon name="settings" size={16}/> Meu perfil
            </header>

            <div className="panel-body">
              <form
                className="identity-form-v2"
                onSubmit={saveProfile}
              >
                <label>
                  Username
                  <input
                    className="editor-input"
                    value={profile.username}
                    readOnly
                  />
                </label>

                <label>
                  Nome de exibição
                  <input
                    className="editor-input"
                    name="display_name"
                    defaultValue={profile.display_name}
                    required
                    maxLength={200}
                    disabled={busy}
                  />
                </label>

                <label>
                  E-mail opcional
                  <input
                    className="editor-input"
                    name="email"
                    type="email"
                    defaultValue={profile.email ?? ''}
                    maxLength={254}
                    disabled={busy}
                  />
                </label>

                <button
                  className="hud-button primary"
                  disabled={busy}
                >
                  Salvar perfil
                </button>
              </form>
            </div>
          </section>
        )}

        <section className="hud-panel">
          <header className="panel-heading">
            <LockKeyhole size={16}/> Alterar senha
          </header>

          <div className="panel-body">
            <form
              className="identity-form-v2"
              onSubmit={changePassword}
            >
              <label>
                Senha atual
                <input
                  name="current_password"
                  className="editor-input"
                  type="password"
                  autoComplete="current-password"
                  required
                  maxLength={1024}
                  disabled={busy}
                />
              </label>

              <label>
                Nova senha
                <input
                  name="new_password"
                  className="editor-input"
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
                  name="confirm_password"
                  className="editor-input"
                  type="password"
                  autoComplete="new-password"
                  minLength={12}
                  maxLength={1024}
                  required
                  disabled={busy}
                />
              </label>

              <p className="muted small">
                A troca encerra todas as sessões da conta.
              </p>

              <button
                className="hud-button primary"
                disabled={busy}
              >
                Alterar senha
              </button>
            </form>
          </div>
        </section>

        <section className="hud-panel">
          <header className="panel-heading">
            <Folder size={16}/> Meus workspaces
          </header>

          <div className="panel-body">
            {loaded && spaces.length === 0 && (
              <p>Nenhum workspace autorizado.</p>
            )}

            {spaces.map(space => (
              <div
                className="identity-row-v2"
                key={space.id}
              >
                <span>{space.name}</span>
                <span className="muted">
                  {roles[space.role]}
                </span>
              </div>
            ))}

            <p className="muted small">
              Selecione o workspace na interface principal.
            </p>
          </div>
        </section>

        <section className="hud-panel">
          <header className="panel-heading">
            <Monitor size={16}/> Sessões ativas
          </header>

          <div className="panel-body">
            <p className="muted small">
              {sessionCount} sessões ·
              exibindo {sessions.length}
            </p>

            {sessions.map(session => (
              <div
                className="identity-row-v2"
                key={session.id}
              >
                <div>
                  <strong>
                    {session.current
                      ? 'Sessão atual'
                      : 'Outra sessão'}
                  </strong>
                  <p className="muted small">
                    Início: {formatDate(session.created_at)}
                  </p>
                  <p className="muted small">
                    Inatividade: {formatDate(session.idle_expires)}
                  </p>
                </div>

                <button
                  className="hud-button"
                  disabled={busy}
                  onClick={() => revoke(session)}
                >
                  Revogar
                </button>
              </div>
            ))}
          </div>
        </section>
      </div>

      <section className="hud-panel">
        <header className="panel-heading">
          <PixelIcon name="security" size={16}/> Confirmar identidade
        </header>
        <div className="panel-body">
          <form className="identity-form-v2"
            onSubmit={reauthenticate}>
            <label>
              Senha atual
              <input className="editor-input"
                name="password" type="password"
                autoComplete="current-password"
                maxLength={1024} required disabled={busy}/>
            </label>
            <button className="hud-button primary"
              disabled={busy}>Confirmar identidade</button>
          </form>
        </div>
      </section>

      <footer className="identity-footer-v2">
        <PixelIcon name="security" size={16}/>
        <span>Identidade individual · API v2</span>
      </footer>
    </main>
  )
}
