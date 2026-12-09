import PixelIcon from './design-system/PixelIcon'
import { pagePrecondition } from './KnowledgeContext'
import { useKnowledgeApi } from './KnowledgeContext'
import { LifecycleConfirm } from './ContentLifecycle'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import PageSources from './PageSources'
import { confirmRevisionRestore, restorePageRevision } from './mutations'
import {
  Settings2, X, Trash2, History,
  Tag, Link2, ArrowUp, ArrowDown,
} from 'lucide-react'

import { type Page, type PageNode, type Tag as PageTag,
  type References, type Revision,
} from './api'

type ManagedNode = PageNode & {
  revision: number
  generation?: number
}

type Management = {
  acl_version?: number
  pages: ManagedNode[]
  tags: PageTag[]
}

export type Tab = 'move' | 'order' | 'tags' | 'links' | 'history' | 'trash' | 'project' | 'sources' | 'discard'

type Props = {
  active: boolean
  tab: Tab
  onPreview: (revision: Revision) => void
  onTagsChanged: (tags: PageTag[], available: PageTag[]) => void
  workspace: string
  page: Page | null
  tags: PageTag[]
  relations: References
  revisions: Revision[]
  onClose: () => void
  onChanged: (preferred?: string) => Promise<void>
}

export default function ManageDialog(props: Props) {
  const { api, request, v2, canOwn } = useKnowledgeApi()
  const tab = props.tab
  const [data, setData] = useState<Management | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [tagFeedback, setTagFeedback] = useState('')
  const [tagNeedsRefresh, setTagNeedsRefresh] = useState(false)
  const [newTag, setNewTag] = useState('')
  const [tagId, setTagId] = useState('')
  const [targetId, setTargetId] = useState('')
  const [parent, setParent] = useState(
    props.page?.parent_id || ''
  )
  const [completed, setCompleted] = useState(false)
  const [trashAction, setTrashAction] = useState<{
    operation: 'page-restore' | 'page-purge' | 'trash-empty'
    pageId?: string
  } | null>(null)

  const modal = useRef<HTMLDialogElement>(null)
  const pending = useRef(false)

  const workspacePath =
    `/workspaces/${encodeURIComponent(props.workspace)}`

  const page = props.page
  const pageId = page?.document_id || ''
  const pagePath = `/pages/${encodeURIComponent(pageId)}`

  useLayoutEffect(() => {
    const element = modal.current
    if (props.active && element && !element.open) element.showModal()

    return () => {
      if (element?.open) element.close()
    }
  }, [props.active])

  useEffect(() => {
    if (!props.active) return
    let cancelled = false

    request<Management>(`${workspacePath}/management`)
      .then(value => {
        if (!cancelled) setData(value)
      })
      .catch(err => {
        if (!cancelled) setError(err.message)
      })

    return () => { cancelled = true }
  }, [props.active, workspacePath])

  const nodes = data?.pages || []

  const active = nodes.filter(n => n.status === 'active')

  const descendants = new Set<string>([pageId])

  for (let i = 0; i < nodes.length; i++) {
    for (const node of nodes) {
      if (
        node.parent_id &&
        descendants.has(node.parent_id)
      ) descendants.add(node.id)
    }
  }

  const parents = active.filter(
    node => !descendants.has(node.id)
  )

  const orderedSiblings = (parentId: string | null) =>
    nodes
      .filter(n => n.parent_id === parentId)
      .sort((a, b) =>
        a.position - b.position || a.id.localeCompare(b.id)
      )

  const siblings = orderedSiblings(page?.parent_id ?? null)

  const currentPosition = siblings.findIndex(
    n => n.id === pageId
  )

  async function run(
    operation: () => Promise<unknown>,
    preferred?: string,
  ) {
    if (pending.current || completed) return

    pending.current = true
    setBusy(true)
    setError('')

    try {
      await operation()
      setCompleted(true)
      await props.onChanged(preferred)
      props.onClose()

    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : 'Não foi possível concluir a operação.'
      )
    } finally {
      pending.current = false
      setBusy(false)
    }
  }

  function move(
    destination: string | null,
    position: number,
  ) {
    const current = nodes.find(node => node.id === pageId)
    if (!current) return
    return run(() => request(
      `${pagePath}/move`,
      'POST',
      {
        parent_id: destination,
        position,
        expected_workspace_id: props.workspace,
        expected_parent_id: current.parent_id,
        expected_position: current.position,
        ...(v2 ? pagePrecondition({
          workspace_id: props.workspace,
          revision: current.revision,
          generation: current.generation,
          acl_version: data?.acl_version,
        }) : {}),
      },
    ), pageId)
  }

  function moveRelative(direction: -1 | 1) {
    if (!page || currentPosition < 0) return

    let target = currentPosition + direction

    while (
      target >= 0 &&
      target < siblings.length &&
      siblings[target].status !== 'active'
    ) target += direction

    if (target < 0 || target >= siblings.length) return

    void move(page.parent_id, target)
  }

  function close() {
    if (!pending.current) props.onClose()
  }

  const titles: Record<Tab, string> = {
    move: 'Mover página', order: 'Ordenar página', tags: 'Gerenciar tags',
    links: 'Gerenciar referências', history: 'Histórico de revisões', trash: 'Lixeira',
    project: 'Associar projeto', sources: 'Gerenciar conversas de origem', discard: 'Enviar à lixeira',
  }

  async function updateTags(operation?: () => Promise<unknown>, message?: string) {
    if (pending.current) return
    pending.current = true
    setBusy(true)
    setError('')
    setTagFeedback('')
    try {
      if (operation) {
        await operation()
        setNewTag('')
        setTagId('')
        setTagNeedsRefresh(true)
      }
      const [available, linked] = await Promise.all([
        api.workspaceTags(props.workspace), api.tags(pageId),
      ])
      setData(previous => previous && { ...previous, tags: available })
      props.onTagsChanged(linked, available)
      setTagNeedsRefresh(false)
      setTagFeedback(message || 'Tags atualizadas.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Não foi possível atualizar as tags.')
    } finally {
      setBusy(false)
      pending.current = false
    }
  }

  return (
    <dialog
      ref={modal}
      className="create-dialog manage-dialog"
      aria-labelledby="manage-title"
      onCancel={event => {
        event.preventDefault()
        close()
      }}
    >
      <header className="panel-heading">
        <Settings2 size={18} />
        <span id="manage-title">{titles[tab]}</span>

        <button
          className="dialog-close"
          aria-label="Fechar gerenciamento"
          disabled={busy}
          onClick={close}
        >
          <X size={18} />
        </button>
      </header>

      <div className="create-body">
        {page && (
          <div className="muted small">{page.title}</div>
        )}

        {error && (
          <div className="error-panel" role="alert">
            {error}
            {tagNeedsRefresh && (
              <p>Alteração salva. <button className="hud-button" disabled={busy}
                onClick={() => void updateTags()}>Atualizar tags</button></p>
            )}
            {completed && (
              <p>
                A operação foi concluída.
                Feche o painel e atualize a aplicação.
              </p>
            )}
          </div>
        )}

        {!data && !error && (
          <p className="muted">Carregando gerenciamento...</p>
        )}

        {data && (
          <fieldset
            className="manage-content"
            disabled={busy || completed || tagNeedsRefresh}
          >

            {tab === 'move' && page && (
              <>
                <h3>Mover página</h3>

                <label htmlFor="move-parent">
                  Nova localização
                </label>

                <select
                  id="move-parent"
                  className="manage-select"
                  value={parent}
                  onChange={e => setParent(e.target.value)}
                >
                  <option value="">Raiz do workspace</option>

                  {parents.map(n => (
                    <option key={n.id} value={n.id}>
                      {n.title}
                    </option>
                  ))}
                </select>

                <button
                  className="hud-button primary"
                  disabled={parent === (page.parent_id || '')}
                  onClick={() => void move(
                    parent || null,
                    orderedSiblings(parent || null)
                      .filter(n => n.id !== pageId).length,
                  )}
                >
                  Mover página
                </button>

              </>
            )}

            {tab === 'order' && page && (
              <>

                <div className="editor-controls">
                  <button
                    className="hud-button"
                    disabled={!siblings.slice(
                      0, Math.max(0, currentPosition)
                    ).some(n => n.status === 'active')}
                    onClick={() => moveRelative(-1)}
                  >
                    <ArrowUp size={16} /> Subir
                  </button>

                  <button
                    className="hud-button"
                    disabled={
                      currentPosition < 0 ||
                      !siblings.slice(currentPosition + 1)
                        .some(n => n.status === 'active')
                    }
                    onClick={() => moveRelative(1)}
                  >
                    <ArrowDown size={16} /> Descer
                  </button>
                </div>

                <p className="muted small">
                  A página mantém suas subpáginas.
                  Destinos que causariam ciclos não são exibidos.
                </p>
              </>
            )}

            {tab === 'tags' && page && (
              <>
                <h3><Tag size={16} /> Tags associadas</h3>

                {props.tags.map(tag => (
                  <div className="manage-item" key={tag.id}>
                    <span>{tag.name}</span>

                    <button
                      className="hud-button"
                      aria-label={`Remover tag ${tag.name}`}
                      onClick={() => void updateTags(() => request(
                        `${pagePath}/tags/${encodeURIComponent(tag.id)}`,
                        'DELETE',
                      ), 'Associação removida.')}
                    >
                      <X size={15} />
                    </button>
                  </div>
                ))}

                {!props.tags.length && (
                  <p className="muted">Nenhuma tag associada.</p>
                )}

                <h3>Associar tag existente</h3>

                <select
                  className="manage-select"
                  aria-label="Tag disponível"
                  value={tagId}
                  onChange={e => setTagId(e.target.value)}
                >
                  <option value="">Selecionar tag</option>

                  {data.tags
                    .filter(t => !props.tags.some(
                      linked => linked.id === t.id
                    ))
                    .map(t => (
                      <option key={t.id} value={t.id}>
                        {t.name}
                      </option>
                    ))
                  }
                </select>

                <button
                  className="hud-button"
                  disabled={!tagId}
                  onClick={() => void updateTags(() => request(
                    `${pagePath}/tags/${encodeURIComponent(tagId)}`,
                    'POST',
                  ), 'Tag associada.')}
                >
                  Associar tag
                </button>

                <h3>Criar nova tag</h3>

                <input
                  className="editor-input"
                  aria-label="Nome da tag"
                  placeholder="Ex.: Linux"
                  maxLength={200}
                  value={newTag}
                  onChange={e => setNewTag(e.target.value)}
                />

                <button
                  className="hud-button primary"
                  disabled={!newTag.trim()}
                  onClick={() => void updateTags(() => request(
                    `${workspacePath}/tags`,
                    'POST',
                    { name: newTag.trim() },
                  ), 'Tag criada.')}
                >
                  Criar tag
                </button>

                <p className="muted small">
                  A nova tag ficará disponível no workspace
                  para associação às páginas.
                </p>
              </>
            )}

            {tab === 'links' && page && (
              <>
                <h3><Link2 size={16} /> Referências</h3>

                {props.relations.references.map(ref => (
                  <div className="manage-item" key={ref.id}>
                    <span>{ref.title}</span>

                    <button
                      className="hud-button"
                      aria-label={`Remover referência ${ref.title}`}
                      onClick={() => void run(() => request(
                        `${pagePath}/references/${encodeURIComponent(ref.id)}`,
                        'DELETE',
                      ), pageId)}
                    >
                      <X size={15} />
                    </button>
                  </div>
                ))}

                <select
                  className="manage-select"
                  aria-label="Página de referência"
                  value={targetId}
                  onChange={e => setTargetId(e.target.value)}
                >
                  <option value="">Selecionar página</option>

                  {active
                    .filter(n =>
                      n.id !== pageId &&
                      !props.relations.references.some(
                        ref => ref.id === n.id
                      )
                    )
                    .map(n => (
                      <option key={n.id} value={n.id}>
                        {n.title}
                      </option>
                    ))
                  }
                </select>

                <button
                  className="hud-button primary"
                  disabled={!targetId}
                  onClick={() => void run(() => request(
                    `${pagePath}/references/${encodeURIComponent(targetId)}`,
                    'POST',
                  ), pageId)}
                >
                  Adicionar referência
                </button>

                <h3>Backlinks</h3>

                {props.relations.backlinks.map(ref => (
                  <div className="manage-item" key={ref.id}>
                    {ref.title}
                  </div>
                ))}

                {!props.relations.backlinks.length && (
                  <p className="muted">Nenhum backlink.</p>
                )}

                <p className="muted small">
                  Os backlinks são gerados automaticamente
                  pelas referências de outras páginas.
                </p>
              </>
            )}

            {tab === 'history' && page && (
              <>
                <h3><History size={16} /> Revisões</h3>

                {[...props.revisions].reverse().map(revision => (
                  <div
                    key={revision.revision}
                    className="manage-item"
                  >
                    <button className="text-button" onClick={() => {
                      props.onPreview(revision)
                      props.onClose()
                    }}>Visualizar revisão {revision.revision}</button>

                    {revision.revision === page.revision ? (
                      <small className="success">ATUAL</small>
                    ) : (
                      <button
                        className="hud-button"
                        disabled={!canOwn}
                        onClick={() => {
                          if (!confirmRevisionRestore(page, revision)) return
                          void run(() => restorePageRevision(
                            page, revision, v2 ? request : undefined
                          ), pageId)
                        }}
                      >
                        Restaurar conteúdo
                      </button>
                    )}
                  </div>
                ))}

                <p className="muted small">
                  {page.generation === undefined
                    ? 'A restauração cria uma nova revisão quando o conteúdo é diferente.'
                    : 'Restaurar uma revisão exclui todas as posteriores e não cria uma nova versão.'}
                </p>
              </>
            )}

            {(tab === 'sources' || tab === 'project') && page && (
              <PageSources
                key={pageId}
                section={tab}
                page={page}
                active={props.active}
                onChanged={async () => {
                  await props.onChanged(pageId)
                  props.onClose()
                }}
              />
            )}

            {tab === 'trash' && trashAction && (
              <LifecycleConfirm workspace={props.workspace} {...trashAction}
                onPending={value => { pending.current = value }}
                onCancel={() => setTrashAction(null)}
                onDone={async () => {
                  await props.onChanged(trashAction.operation === 'page-restore' ? trashAction.pageId : undefined)
                  props.onClose()
                }} />
            )}

            {tab === 'trash' && !trashAction && (
              <>
                <h3><Trash2 size={16} /> Lixeira</h3>

                {nodes.filter(n => n.status === 'trashed')
                  .map(n => (
                    <div className="manage-item" key={n.id}>
                      <span>{n.title}</span>

                      <button
                        className="hud-button"
                        onClick={() => {
                          if (v2) {
                            setTrashAction({ operation: 'page-restore', pageId: n.id })
                            return
                          }
                          const original = active.find(
                            a => a.id === n.parent_id
                          )

                          const destination =
                            original?.id || null

                          const message = original
                            ? `Recuperar em "${original.title}"?`
                            : 'Recuperar na raiz do workspace?'

                          if (!window.confirm(message)) return

                          void run(() => request(
                            `/pages/${encodeURIComponent(n.id)}/restore`,
                            'POST',
                            {
                              parent_id: destination,
                              expected_revision: n.revision,
                              expected_generation: n.generation,
                              ...(v2 ? pagePrecondition({
                                workspace_id: props.workspace,
                                revision: n.revision,
                                generation: n.generation,
                                acl_version: data?.acl_version,
                              }) : {}),
                            },
                          ), n.id)
                        }}
                      >
                        Recuperar
                      </button>
                      {v2 && canOwn && <button className="hud-button danger"
                        onClick={() => setTrashAction({ operation: 'page-purge', pageId: n.id })}>
                        <PixelIcon name="caution" /> Excluir permanentemente
                      </button>}
                    </div>
                  ))
                }

                {!nodes.some(n => n.status === 'trashed') && (
                  <p className="muted">Lixeira vazia.</p>
                )}
                {v2 && canOwn && nodes.some(n => n.status === 'trashed') && (
                  <button className="hud-button danger"
                    onClick={() => setTrashAction({ operation: 'trash-empty' })}><PixelIcon name="caution" /> Esvaziar lixeira</button>
                )}

              </>
            )}

            {tab === 'discard' && page && v2 && (
              <LifecycleConfirm workspace={props.workspace} pageId={pageId} operation="page-trash"
                onPending={value => { pending.current = value }}
                onCancel={props.onClose}
                onDone={async () => {
                  await props.onChanged()
                  props.onClose()
                }} />
            )}

            {tab === 'discard' && page && !v2 && (
                  <>

                    <button
                      className="hud-button danger"
                      disabled={active.some(
                        n => n.parent_id === pageId
                      )}
                      onClick={() => {
                        if (!window.confirm(
                          `Enviar "${page.title}" à lixeira?`
                        )) return

                        void run(() => request(
                          `${pagePath}/trash`,
                          'POST',
                          {
                            expected_revision: page.revision,
                            expected_generation: page.generation,
                            ...(v2 ? pagePrecondition(page) : {}),
                          },
                        ))
                      }}
                    >
                      <Trash2 size={16} />
                      <PixelIcon name="caution" /> Enviar página atual à lixeira
                    </button>

                    {active.some(n => n.parent_id === pageId) && (
                      <p className="muted small">
                        Páginas com subpáginas ativas não
                        podem ser enviadas diretamente à lixeira.
                      </p>
                    )}
                  </>
            )}

          </fieldset>
        )}

        <footer className="editor-actions">
          <span role="status" className="muted small">
            {busy ? 'Processando...' : tagFeedback}
          </span>

          <button
            className="hud-button"
            disabled={busy}
            onClick={close}
          >
            Fechar
          </button>
        </footer>
      </div>
    </dialog>
  )
}
