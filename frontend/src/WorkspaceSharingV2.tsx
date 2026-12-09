import PixelIcon from './design-system/PixelIcon'
import IdentityFrame from './IdentityFrame'
import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from 'react'

import {
  type IdentityClient,
  type IdentityWorkspace,
  V2ApiError,
} from './apiV2'

import AuditPanelV2 from './AuditPanelV2'
import { useContextualRequest } from './ContextualReauthentication'

type MemberRole = 'owner' | 'editor' | 'viewer'

type Candidate = {
  principal_id: string
  username: string
  display_name: string
}

type Member = Candidate & {
  status: 'active' | 'disabled'
  role: MemberRole
}

type Snapshot = {
  workspace_id: string
  acl_version: number
  items: Member[]
}

const enc = encodeURIComponent

function message(error: unknown) {
  return error instanceof Error
    ? error.message
    : 'Não foi possível concluir a operação.'
}

export default function WorkspaceSharingV2({
  client,
  onBack,
  onLogout,
}: {
  client: IdentityClient
  onBack: () => void
  onLogout?: () => void
}) {
  const [epoch, setEpoch] = useState(0)
  const [selected, setSelected] = useState('')
  const [feedback, setFeedback] = useState('')

  const [state, setState] = useState<{
    epoch: number
    items?: IdentityWorkspace[]
    error?: string
  }>()

  useEffect(() => {
    let cancelled = false

    client.workspaces().then(items => {
      if (cancelled || !client.active) return

      const owned = items.filter(
        item => item.role === 'owner'
      )

      setState({ epoch, items: owned })

      setSelected(old =>
        owned.some(item => item.id === old)
          ? old : owned[0]?.id || ''
      )

    }).catch(error => {
      if (!cancelled && client.active) {
        setState({
          epoch,
          error: message(error),
        })
      }
    })

    return () => {
      cancelled = true
    }

  }, [client, epoch])

  const current = state?.epoch === epoch
    ? state : undefined

  const workspace = current?.items?.find(
    item => item.id === selected
  )

  function changed(text: string) {
    if (!client.active) return

    setFeedback(text)
    setEpoch(old => old + 1)
  }

  return (
    <IdentityFrame className="notebook-sharing" title="Compartilhamento" icon="workspace"
      subtitle="Permissões e auditoria dos workspaces de sua propriedade."
      identityName={client.session.display_name} onAccount={onBack} onLogout={onLogout}
      workspace={workspace?.name}
    >
      {feedback && (
        <p role="status">{feedback}</p>
      )}

      {!current && (
        <p role="status">Carregando workspaces…</p>
      )}

      {current?.error && (
        <p role="alert" className="error-panel">
          {current.error}
        </p>
      )}

      {current?.items?.length === 0 && (
        <p className="identity-empty muted">
          Você não é proprietário de nenhum workspace.
        </p>
      )}

      {Boolean(current?.items?.length) && (
        <section className="hud-panel identity-data-panel">
          <div className="panel-body identity-form-v2">
            <label>
              Workspace de sua propriedade
              <select
                className="manage-select"
                value={selected}
                onChange={event => {
                  setSelected(event.target.value)
                  setFeedback('')
                }}
              >
                {current?.items?.map(item => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </section>
      )}

      {workspace && (
        <MembersPanel
          key={`${workspace.id}:${epoch}`}
          client={client}
          workspace={workspace}
          onChanged={changed}
        />
      )}
    </IdentityFrame>
  )
}

function MembersPanel({
  client,
  workspace,
  onChanged,
}: {
  client: IdentityClient
  workspace: IdentityWorkspace
  onChanged: (message: string) => void
}) {
  const [snapshot, setSnapshot] =
    useState<Snapshot | null>(null)

  const [candidate, setCandidate] =
    useState<Candidate | null>(null)

  const [role, setRole] =
    useState<'editor' | 'viewer'>('viewer')

  const sensitiveRequest = useContextualRequest(client)

  const [error, setError] = useState('')
  const [feedback, setFeedback] = useState('')
  const [busy, setBusy] = useState(false)

  const pending = useRef(false)
  const mounted = useRef(false)

  const path =
    `/workspaces/${enc(workspace.id)}`

  useEffect(() => {
    mounted.current = true

    client.request<Snapshot>(
      `${path}/members`
    ).then(value => {
      if (
        mounted.current
        && client.active
        && value.workspace_id === workspace.id
      ) {
        setSnapshot(value)
      }
    }).catch(error => {
      if (mounted.current && client.active) {
        setError(message(error))
      }
    })

    return () => {
      mounted.current = false
    }

  }, [client, path, workspace.id])

  async function run(
    operation: () => Promise<unknown>,
    success = '',
    reload = false,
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

      if (!mounted.current || !client.active) return

      if (reload) {
        onChanged(success)
      } else {
        setFeedback(success)
      }

    } catch (error) {
      if (!mounted.current || !client.active) return

      if (
        error instanceof V2ApiError
        && error.status === 409
      ) {
        onChanged(
          'Operação não concluída. Dados recarregados.'
        )
      } else {
        setError(message(error))
      }

    } finally {
      pending.current = false

      if (mounted.current && client.active) {
        setBusy(false)
      }
    }
  }

  function lookup(
    event: FormEvent<HTMLFormElement>,
  ) {
    event.preventDefault()

    const username = String(
      new FormData(event.currentTarget)
        .get('username') ?? ''
    ).trim()

    setCandidate(null)

    void run(async () => {
      const result = await sensitiveRequest<Candidate>(
        `${path}/member-lookup?`
          + new URLSearchParams({ username })
      )

      if (mounted.current && client.active) {
        setCandidate(result)
      }
    })
  }

  function updateMember(
    principal: Candidate,
    nextRole: 'editor' | 'viewer',
  ) {
    if (!snapshot) return

    if (!window.confirm(
      `Conceder acesso ${nextRole} a "${principal.username}" `
      + `no workspace "${workspace.name}"?`
    )) return

    void run(
      () => sensitiveRequest(
        `${path}/members/${enc(principal.principal_id)}`,
        'PUT',
        {
          role: nextRole,
          expected_acl_version:
            snapshot.acl_version,
        },
      ),
      'Permissão atualizada.',
      true,
    )
  }

  function removeMember(member: Member) {
    if (!snapshot) return

    if (!window.confirm(
      `Remover o acesso de "${member.username}"?`
    )) return

    void run(
      () => sensitiveRequest(
        `${path}/members/${enc(member.principal_id)}`,
        'DELETE',
        {
          expected_acl_version:
            snapshot.acl_version,
        },
      ),
      'Acesso removido.',
      true,
    )
  }

  function transfer(member: Member) {
    if (!snapshot) return

    const confirmation = window.prompt(
      `Transferir a propriedade de "${workspace.name}" `
      + `para "${member.username}"?\n\n`
      + 'Você passará a ser Editor e perderá o controle '
      + 'administrativo deste workspace.\n\n'
      + `Digite ${member.username} para confirmar.`
    )

    if (confirmation !== member.username) return

    void run(
      () => sensitiveRequest(
        `${path}/ownership`,
        'POST',
        {
          new_owner_id: member.principal_id,
          confirmation: member.principal_id,
          expected_acl_version:
            snapshot.acl_version,
        },
      ),
      'Propriedade transferida. Você agora é Editor.',
      true,
    )
  }

  const existing = snapshot?.items.some(
    item =>
      item.principal_id === candidate?.principal_id
  )

  return (
    <>
      {error && (
        <p role="alert" className="error-panel">
          {error}
        </p>
      )}

      {feedback && (
        <p role="status">{feedback}</p>
      )}

      <div className="sharing-grid-v2">
        <section className="hud-panel">
          <header className="panel-heading">
            Adicionar membro
          </header>

          <div className="panel-body">
            <form
              className="identity-form-v2"
              onSubmit={lookup}
            >
              <label>
                Username para compartilhar
                <input
                  name="username"
                  className="editor-input"
                  required
                  minLength={3}
                  maxLength={64}
                  disabled={busy}
                  onChange={() => setCandidate(null)}
                />
              </label>

              <button
                className="hud-button"
                disabled={busy || !snapshot}
              >
                Localizar usuário
              </button>
            </form>

            {candidate && (
              <div className="admin-card-v2">
                <strong>{candidate.display_name}</strong>
                <p>{candidate.username}</p>

                {existing ? (
                  <p>Este usuário já possui acesso.</p>
                ) : (
                  <>
                    <label>
                      Permissão
                      <select
                        className="manage-select"
                        value={role}
                        disabled={busy}
                        onChange={event =>
                          setRole(
                            event.target.value as
                              'editor' | 'viewer'
                          )
                        }
                      >
                        <option value="viewer">Viewer</option>
                        <option value="editor">Editor</option>
                      </select>
                    </label>

                    <button
                      className="hud-button primary"
                      disabled={busy || !snapshot}
                      onClick={() =>
                        updateMember(candidate, role)
                      }
                    >
                      Compartilhar workspace
                    </button>
                  </>
                )}
              </div>
            )}
          </div>
        </section>

        <section className="hud-panel">
          <header className="panel-heading">
            <PixelIcon name="users" size={16}/> Membros
          </header>

          <div className="panel-body">
            {!snapshot && (
              <p role="status">Carregando membros…</p>
            )}

            {snapshot?.items.map(member => (
              <article
                className="admin-card-v2"
                key={member.principal_id}
              >
                <div className="identity-row-v2">
                  <div>
                    <strong>{member.username}</strong>

                    <p className="muted small">{member.display_name}</p>

                    <p className="muted small">
                      {member.status === 'active'
                        ? 'Ativo' : 'Desativado'}
                    </p>
                  </div>

                  <span className="identity-badge identity-badge-accent">
                    {{ owner: 'Proprietário', editor: 'Editor', viewer: 'Leitor' }[member.role]}
                  </span>
                </div>

                {member.role !== 'owner' && (
                  <div className="editor-controls">
                    <button
                      className="hud-button"
                      disabled={
                        busy || member.status !== 'active'
                      }
                      onClick={() => updateMember(
                        member,
                        member.role === 'viewer'
                          ? 'editor' : 'viewer',
                      )}
                    >
                      {member.role === 'viewer'
                        ? 'Alterar para Editor'
                        : 'Alterar para Viewer'}
                    </button>

                    <button
                      className="hud-button danger"
                      disabled={busy}
                      onClick={() => removeMember(member)}
                    >
                      <PixelIcon name="caution" /> Remover acesso
                    </button>

                    <button
                      className="hud-button danger"
                      disabled={
                        busy || member.status !== 'active'
                      }
                      onClick={() => transfer(member)}
                    >
                      <PixelIcon name="caution" /> Transferir propriedade
                    </button>
                  </div>
                )}
              </article>
            ))}

            {snapshot && (
              <p className="muted small">
                ACL version: {snapshot.acl_version}
              </p>
            )}
          </div>
        </section>
      </div>

      <AuditPanelV2 client={client} path={`${path}/audit`}/>
    </>
  )
}
