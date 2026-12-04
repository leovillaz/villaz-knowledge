import { useKnowledgeApi } from './KnowledgeContext'
import { useEffect, useState } from 'react'
import { Search, X } from 'lucide-react'

export type Conversation = {
  id: string
  title: string | null
  excerpt?: string
  node_id?: string
}

type Results = { total: number; items: Conversation[]; contract?: string }
type Mode = 'title' | 'content'
const pageSize = 50

export function useConversationResults({
  active, refresh = 0, excludePage = '', excludeProject = '', messages = false,
}: {
  active: boolean
  refresh?: number
  excludePage?: string
  excludeProject?: string
  messages?: boolean
}) {
  const [filters, setFilters] = useState({ q: '', mode: 'title' as Mode, offset: 0, attempt: 0 })
  const { request, v2, workspace } = useKnowledgeApi()
  const { q, mode, offset, attempt } = filters
  const params = new URLSearchParams({ q, mode, offset: String(offset), limit: String(pageSize) })
  if (excludePage) params.set('exclude_page_id', excludePage)
  if (excludeProject) params.set('exclude_project_id', excludeProject)
  const messageSearch = messages && q && mode === 'content'
  if (messageSearch) params.set('paginated', 'true')
  else params.set('contract', 'catalog-v1')
  const url = (messageSearch ? '/conversations/search?' : '/conversations?') + params
  const key = JSON.stringify([
    url, refresh, attempt,
    v2 ? workspace?.id : undefined,
  ])
  const [state, setState] = useState<{ key: string; result?: Results; error?: string }>()

  useEffect(() => {
    if (!active || (v2 && !workspace?.id)) return
    const controller = new AbortController()
    request<Results>(url, 'GET', undefined, controller.signal).then(result => {
      if (controller.signal.aborted) return
      if (!Array.isArray(result.items) || !Number.isSafeInteger(result.total)
          || (!v2 && !messageSearch && result.contract !== 'catalog-v1')) {
        throw new Error('Pesquisa incompatível com a API em execução. Atualize e reinicie a API e o frontend DEV.')
      }
      if (offset > 0 && offset >= result.total) {
        const lastOffset = Math.max(0, Math.floor((result.total - 1) / pageSize) * pageSize)
        setFilters(current => ({ ...current, offset: lastOffset, attempt: current.attempt + 1 }))
      } else {
        setState({ key, result })
      }
    }).catch(error => {
      if (!controller.signal.aborted) setState({ key, error: error.message })
    })
    return () => controller.abort()
  }, [active, key, messageSearch, offset, url, request, v2, workspace?.id])

  const current = active && state?.key === key ? state : undefined
  return {
    items: current?.result?.items ?? [],
    total: current?.result?.total ?? 0,
    error: current?.error,
    loading: active && !current,
    offset,
    search: (query: string, nextMode: Mode) =>
      setFilters(old => ({ q: query.trim(), mode: nextMode, offset: 0, attempt: old.attempt + 1 })),
    go: (direction: number) =>
      setFilters(old => ({ ...old, offset: Math.max(0, old.offset + direction * pageSize), attempt: old.attempt + 1 })),
    retry: () => setFilters(old => ({ ...old, attempt: old.attempt + 1 })),
  }
}

type Catalog = ReturnType<typeof useConversationResults>

export function ConversationSearch({
  disabled, onSearch,
}: { disabled?: boolean; onSearch: Catalog['search'] }) {
  const [query, setQuery] = useState('')
  const [mode, setMode] = useState<Mode>('title')
  return (
    <div
      className="conversation-search"
      role="search"
      aria-label="Pesquisar conversas"
      onKeyDown={event => {
        if (event.key === 'Enter' && event.target instanceof HTMLInputElement) {
          event.preventDefault()
          if (!disabled) onSearch(query, mode)
        }
      }}
    >
      <select
        className="manage-select"
        aria-label="Campo da pesquisa de conversas"
        disabled={disabled}
        value={mode}
        onChange={event => {
          const next = event.target.value as Mode
          setMode(next)
          onSearch(query, next)
        }}
      >
        <option value="title">Título</option>
        <option value="content">Conteúdo</option>
      </select>
      <div className="search-box">
        <Search size={16} />
        <input
          aria-label="Pesquisar conversas"
          placeholder="Pesquisar conversas..."
          maxLength={500}
          disabled={disabled}
          value={query}
          onChange={event => setQuery(event.target.value)}
        />
        <button type="button" className="hud-button" disabled={disabled}
          onClick={() => onSearch(query, mode)}>
          Pesquisar
        </button>
        {query && (
          <button type="button" aria-label="Limpar pesquisa" disabled={disabled} onClick={() => {
            setQuery('')
            onSearch('', mode)
          }}>
            <X size={16} />
          </button>
        )}
      </div>
    </div>
  )
}

export function ConversationResultsStatus({ catalog, disabled, onNavigate }: {
  catalog: Catalog
  disabled?: boolean
  onNavigate?: () => void
}) {
  function go(direction: number) {
    onNavigate?.()
    catalog.go(direction)
  }
  if (catalog.loading) return <p role="status" className="muted">Carregando conversas…</p>
  if (catalog.error) return (
    <div className="error-panel" role="alert">
      {catalog.error}
      <button type="button" disabled={disabled} onClick={catalog.retry}>Tentar novamente</button>
    </div>
  )
  if (!catalog.total) return <p role="status" className="muted">Nenhum resultado encontrado.</p>
  return (
    <div className="editor-controls">
      <button type="button" className="hud-button" disabled={disabled || catalog.offset === 0}
        onClick={() => go(-1)}>Anterior</button>
      <span className="muted small">{catalog.offset + 1}–{Math.min(catalog.offset + pageSize, catalog.total)} de {catalog.total}</span>
      <button type="button" className="hud-button" disabled={disabled || catalog.offset + pageSize >= catalog.total}
        onClick={() => go(1)}>Próxima</button>
    </div>
  )
}

export function ConversationPicker({
  active, disabled, refresh, excludePage, excludeProject, label, action, onSelect,
}: {
  active: boolean
  disabled: boolean
  refresh?: number
  excludePage?: string
  excludeProject?: string
  label: string
  action: string
  onSelect: (id: string) => void
}) {
  const catalog = useConversationResults({ active, refresh, excludePage, excludeProject })
  const [selected, setSelected] = useState('')
  const current = catalog.items.some(item => item.id === selected) ? selected : ''

  return (
    <div className="conversation-picker">
      <ConversationSearch disabled={disabled} onSearch={(q, mode) => {
        setSelected('')
        catalog.search(q, mode)
      }} />
      <select className="manage-select" aria-label={label} value={current}
        disabled={disabled || catalog.loading || catalog.items.length === 0}
        onChange={event => setSelected(event.target.value)}>
        <option value="">Selecionar conversa</option>
        {catalog.items.map(item => (
          <option key={item.id} value={item.id}>{item.title || 'Sem título'}</option>
        ))}
      </select>
      <ConversationResultsStatus catalog={catalog} disabled={disabled} onNavigate={() => setSelected('')} />
      <button type="button" className="hud-button primary" disabled={disabled || !current}
        onClick={() => {
          onSelect(current)
          setSelected('')
        }}>
        {action}
      </button>
    </div>
  )
}
