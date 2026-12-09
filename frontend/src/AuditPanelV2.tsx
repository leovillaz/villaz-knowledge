import { useEffect, useId, useState, type FormEvent } from 'react'
import { Check, MoveHorizontal, RefreshCw, ShieldAlert } from 'lucide-react'
import PixelIcon from './design-system/PixelIcon'
import { type Collection, type IdentityClient } from './apiV2'
import { needsReauthentication, useContextualRequest } from './ContextualReauthentication'

type AuditEvent = {
  id: string; occurred_at: number; actor_id: string | null; target_id: string | null;
  action: string; result: string; correlation_id: string;
  actor_username?: string | null; actor_display_name?: string | null;
  target_username?: string | null; target_display_name?: string | null;
}
const labels: Record<string, string> = {
  LOGIN: 'Login', LOGOUT: 'Saída da conta', REAUTHENTICATION: 'Identidade confirmada',
  PASSWORD_VERIFICATION: 'Verificação de senha', PASSWORD_CHANGED: 'Senha alterada',
  ACCESS_DENIED: 'Acesso negado', REQUEST_DENIED: 'Requisição negada',
  ACCOUNT_CREATED: 'Conta criada', ACCOUNT_ACCESS_CHANGED: 'Acesso da conta alterado',
  ACCOUNT_PASSWORD_RESET: 'Senha temporária definida', ACCOUNT_SESSIONS_REVOKED: 'Sessões da conta revogadas',
  ADMIN_SESSION_REVOKED: 'Sessão revogada pela administração', SESSION_REVOKED: 'Sessão revogada',
  PROFILE_UPDATED: 'Perfil atualizado', WORKSPACE_MEMBER_SET: 'Permissão concedida ou alterada',
  WORKSPACE_MEMBER_REMOVED: 'Compartilhamento removido', WORKSPACE_OWNERSHIP_TRANSFERRED: 'Propriedade transferida',
  WORKSPACE_CREATED: 'Workspace criado', WORKSPACE_RENAMED: 'Workspace renomeado',
  WORKSPACE_DELETED: 'Workspace excluído', WORKSPACE_TRASHED: 'Workspace descartado',
  WORKSPACE_RESTORED: 'Workspace recuperado', PAGE_CREATED: 'Página criada', PAGE_EDITED: 'Página editada',
  PAGE_TRASHED: 'Página descartada', PAGE_MOVED: 'Página movida', PAGE_RECOVERED: 'Página recuperada',
  PAGE_TRANSFERRED_OUT: 'Página transferida para outro workspace', PAGE_TRANSFERRED_IN: 'Página recebida de outro workspace',
  PAGE_PROJECT_CHANGED: 'Projeto da página alterado', REVISION_RESTORED: 'Revisão restaurada',
  PAGE_PURGE: 'Página excluída definitivamente', TRASH_EMPTY: 'Lixeira esvaziada',
  WORKSPACE_TRASH: 'Workspace descartado', WORKSPACE_RESTORE: 'Workspace recuperado',
  PAGE_TRASH: 'Página descartada', PAGE_RESTORE: 'Página recuperada',
  PAGE_TAGS_LINKED: 'Tag vinculada', PAGE_TAGS_UNLINKED: 'Tag desvinculada',
  PAGE_REFERENCES_LINKED: 'Referência vinculada', PAGE_REFERENCES_UNLINKED: 'Referência desvinculada',
  PAGE_CONVERSATIONS_LINKED: 'Conversa vinculada à página', PAGE_CONVERSATIONS_UNLINKED: 'Conversa desvinculada da página',
  PROJECT_CREATED: 'Projeto criado', PROJECT_UPDATED: 'Projeto atualizado',
  PROJECT_CONVERSATION_LINKED: 'Conversa vinculada ao projeto', PROJECT_CONVERSATION_UNLINKED: 'Conversa desvinculada do projeto',
  CONVERSATION_IMPORTED: 'Conversa importada', TAG_CREATED: 'Tag criada', TAG_DELETED: 'Tag excluída',
}
type AuditCollection = Collection<AuditEvent> & { counts?: { success: number; denied: number } }
const PAGE = 25
const defaults = { q: '', result: '', action: '', from: '', to: '' }
function describe(event: AuditEvent) {
  if (event.action === 'LOGIN' && event.result === 'denied') return 'Tentativa de login'
  return labels[event.action] ?? 'Evento registrado'
}
function dateStart(date: string) { return new Date(`${date}T00:00:00`) }
function params(filters: typeof defaults, offset: number) {
  const p = new URLSearchParams({ limit: String(PAGE), offset: String(offset) })
  for (const field of ['q', 'result', 'action'] as const) if (filters[field]) p.set(field, filters[field])
  if (filters.from) p.set('since', String(Math.floor(dateStart(filters.from).getTime()/1000)))
  if (filters.to) {
    const end = dateStart(filters.to); end.setDate(end.getDate()+1)
    p.set('until', String(Math.floor(end.getTime()/1000)))
  }
  return p
}
export default function AuditPanelV2({client, path, administrative = false, refresh = 0}: {
  client: IdentityClient; path: string; administrative?: boolean; refresh?: number;
}) {
  const scrollHintId = useId()
  const request = useContextualRequest(client)
  const [draft, setDraft] = useState(defaults)
  const [filters, setFilters] = useState(defaults)
  const [offset, setOffset] = useState(0)
  const [epoch, setEpoch] = useState(0)
  const [error, setError] = useState('')
  const [formError, setFormError] = useState('')
  const [challenge, setChallenge] = useState(false)
  const [loading, setLoading] = useState(true)
  const [data, setData] = useState<AuditCollection | null>(null)
  const key = `${path}?${params(filters, offset)}`
  useEffect(() => {
    let cancelled = false
    setLoading(true); setError(''); setChallenge(false); setData(null)
    // Authentication is contextual, but passive loads do not open password dialogs.
    client.request<AuditCollection>(key).then(value => {
      if (cancelled || !client.active) return
      if (!value || !Array.isArray(value.items) || !Number.isSafeInteger(value.total) || value.total < 0) throw new Error('Contrato de auditoria inválido.')
      if (offset && offset >= value.total) { setOffset(Math.max(0, Math.floor((value.total-1)/PAGE)*PAGE)); return }
      setData(value)
    }).catch(err => {
      if (cancelled || !client.active) return
      if (needsReauthentication(err)) setChallenge(true)
      else setError(err instanceof Error ? err.message : 'Não foi possível carregar a auditoria.')
    }).finally(() => { if (!cancelled && client.active) setLoading(false) })
    return () => { cancelled = true }
  }, [client, key, offset, epoch, refresh])
  async function authorize() {
    setLoading(true); setError('')
    try {
      const value = await request<AuditCollection>(key)
      if (client.active) {
        if (!value || !Array.isArray(value.items) || !Number.isSafeInteger(value.total) || value.total < 0) throw new Error('Contrato de auditoria inválido.')
        setData(value)
        setChallenge(false)
      }
    } catch (err) { if (client.active) setError(err instanceof Error ? err.message : 'Não foi possível confirmar a identidade.') }
    finally { if (client.active) setLoading(false) }
  }
  function apply(event: FormEvent) {
    event.preventDefault()
    if (draft.from && draft.to && draft.from > draft.to) { setFormError('A data inicial deve ser anterior ou igual à data final.'); return }
    setFormError(''); setFilters({...draft, q:draft.q.trim()}); setOffset(0); setEpoch(old=>old+1)
  }
  return (
    <section className="hud-panel identity-data-panel">
      <header className="panel-heading">
        <PixelIcon name="history" />
        {administrative ? 'Auditoria administrativa' : 'Auditoria do workspace'}
      </header>
      <div className="panel-body audit-panel-v2">
        <p className="muted small">
          {administrative ? 'Eventos administrativos e de segurança.' : 'Histórico de atividades deste workspace.'}
          {' '}Os nomes correspondem ao cadastro atual.
        </p>
        <form className="audit-filters-v2" onSubmit={apply} aria-label="Filtros de auditoria">
          <label>Usuário ou código
            <input className="editor-input" value={draft.q} maxLength={200}
              onChange={event => setDraft({ ...draft, q: event.target.value })} />
          </label>
          <label>Evento
            <select className="manage-select" value={draft.action}
              onChange={event => setDraft({ ...draft, action: event.target.value })}>
              <option value="">Todos</option>
              {Object.entries(labels).map(([code, label]) => <option key={code} value={code}>{label}</option>)}
            </select>
          </label>
          <label>Resultado
            <select className="manage-select" value={draft.result}
              onChange={event => setDraft({ ...draft, result: event.target.value })}>
              <option value="">Todos</option><option value="success">Sucesso</option><option value="denied">Negado</option>
            </select>
          </label>
          <label>De<input type="date" className="editor-input" value={draft.from}
            onChange={event => setDraft({ ...draft, from: event.target.value })}/></label>
          <label>Até<input type="date" className="editor-input" value={draft.to}
            onChange={event => setDraft({ ...draft, to: event.target.value })}/></label>
          <div className="editor-controls">
            <button className="hud-button primary" disabled={loading}>Filtrar</button>
            <button type="button" className="hud-button" disabled={loading} onClick={() => {
              setDraft(defaults)
              setFilters(defaults)
              setOffset(0)
              setFormError('')
              setEpoch(old => old + 1)
            }}>Limpar</button>
          </div>
        </form>
        {formError && <p role="alert" className="error-panel">{formError}</p>}
        {error && <div className="error-panel" role="alert">
          <p>{error}</p>
          {!challenge && <button type="button" className="hud-button" onClick={() => setEpoch(old => old + 1)}>
            Tentar auditoria novamente
          </button>}
        </div>}
        {challenge && <button className="hud-button primary" disabled={loading} onClick={() => void authorize()}>
          <PixelIcon name="security" /> Confirmar identidade para consultar auditoria
        </button>}
        {loading && <p role="status">Carregando auditoria…</p>}
        {data && <>
          <div className="identity-audit-summary">
            <strong>{data.total} {data.total === 1 ? 'evento' : 'eventos'}</strong>
            <span className="muted small">Total dos filtros aplicados</span>
            {data.counts && <>
              <span className="identity-badge identity-badge-success">{data.counts.success} sucesso</span>
              <span className="identity-badge identity-badge-danger">{data.counts.denied} negado(s)</span>
            </>}
          </div>

          {data.items.length ? (
            <div className="audit-results">
              <p className="audit-scroll-hint" id={scrollHintId}>
                <MoveHorizontal size={16} aria-hidden="true" />
                Role para o lado para ver Resultado e Detalhes.
              </p>
              <div className="identity-table-scroll" tabIndex={0} role="region"
                aria-label="Resultados da auditoria" aria-describedby={scrollHintId}>
                <table className="identity-table audit-table-v2" aria-label="Eventos de auditoria">
                  <thead><tr><th scope="col">Data e hora</th><th scope="col">Responsável</th>
                    <th scope="col">Atividade / alvo</th><th scope="col">Resultado</th><th scope="col">Detalhes</th></tr></thead>
                  <tbody>{data.items.map(event => (
                    <tr key={event.id}>
                      <td>{new Date(event.occurred_at * 1000).toLocaleString('pt-BR')}</td>
                      <td>
                        {event.actor_username ?? (event.actor_id ? 'Identidade não resolvida' : 'Não identificado')}
                        {event.actor_display_name && event.actor_display_name !== event.actor_username &&
                          <small>{event.actor_display_name}</small>}
                      </td>
                      <td><strong>{describe(event)}</strong>
                        {event.target_username && <small>{event.target_username}</small>}
                      </td>
                      <td>
                        {event.result === 'success' ? <span className="identity-badge identity-badge-success">
                          <Check size={14} aria-hidden="true" /> Sucesso
                        </span> : event.result === 'denied' ? <span className="identity-badge identity-badge-danger">
                          <ShieldAlert size={14} aria-hidden="true" /> Negado
                        </span> : event.result}
                      </td>
                      <td><details><summary>Ver detalhes</summary><dl>
                        <dt>Evento</dt><dd>{event.action}</dd>
                        <dt>Ator</dt><dd>{event.actor_id ?? '—'}</dd>
                        <dt>Alvo</dt><dd>{event.target_id ?? '—'}</dd>
                        <dt>Correlação</dt><dd>{event.correlation_id}</dd>
                      </dl></details></td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
            </div>
          ) : <p className="identity-empty muted">Nenhum evento encontrado.</p>}
          <div className="editor-controls identity-pagination">
            <span className="muted small">{data.total ? `${offset + 1}–${offset + data.items.length} de ${data.total}` : '0 registros'}</span>
            <button className="hud-button" disabled={offset === 0} onClick={() => setOffset(old => Math.max(0, old - PAGE))}>Anterior</button>
            <button className="hud-button" disabled={offset + PAGE >= data.total} onClick={() => setOffset(old => old + PAGE)}>Próxima</button>
            <button className="hud-button" onClick={() => setEpoch(old => old + 1)}><RefreshCw size={14}/> Atualizar auditoria</button>
          </div>
        </>}
      </div>
    </section>
  )
}
