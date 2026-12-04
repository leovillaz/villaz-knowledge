import { pagePrecondition } from './KnowledgeContext'
import { useKnowledgeApi } from './KnowledgeContext'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import {
  Bold, Italic, Heading2, List, ListChecks,
  Code, Quote, Table2, Save, X,
} from 'lucide-react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { ApiError, type Page } from './api'
import { formatMarkdownList } from './markdownLists'
import { savePage } from './mutations'

type Mode = 'edit' | 'preview' | 'split'

export type DraftState = { dirty: boolean; saving: boolean }

const tools = [
  { label: 'Negrito', icon: Bold, before: '**', after: '**', text: 'Texto' },
  { label: 'Itálico', icon: Italic, before: '*', after: '*', text: 'Texto' },
  { label: 'Título', icon: Heading2, before: '\n## ', after: '\n', text: 'Título' },
  { label: 'Lista', icon: List, list: 'bullet' },
  { label: 'Tarefas', icon: ListChecks, list: 'task' },
  { label: 'Código', icon: Code, before: '\n```\n', after: '\n```\n', text: 'código' },
  { label: 'Citação', icon: Quote, before: '\n> ', after: '', text: 'Citação' },
  { label: 'Tabela', icon: Table2, before: '\n', after: '\n', text: '| Item | Valor |\n| --- | --- |\n| Exemplo | Valor |' },
] as const

export default function Editor({
  page,
  onSaved,
  onCancel,
  onDraftState,
}: {
  page: Page
  onSaved: (page: Page) => void
  onCancel: () => void
  onDraftState?: (state: DraftState) => void
}) {
  const [title, setTitle] = useState(page.title)
  const { request, v2 } = useKnowledgeApi()
  const [content, setContent] = useState(page.content)
  const [baseline, setBaseline] = useState(page)
  const [mode, setMode] = useState<Mode>('split')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [conflict, setConflict] = useState(false)

  const field = useRef<HTMLTextAreaElement>(null)
  const busy = useRef(false)

  const dirty =
    title !== baseline.title ||
    content !== baseline.content

  useLayoutEffect(() => {
    onDraftState?.({ dirty, saving })
  }, [dirty, saving, onDraftState])

  useLayoutEffect(() => () => {
    onDraftState?.({ dirty: false, saving: false })
  }, [onDraftState])

  useEffect(() => {
    if (!dirty) return

    function warn(event: BeforeUnloadEvent) {
      event.preventDefault()
      event.returnValue = ''
    }

    window.addEventListener('beforeunload', warn)

    return () =>
      window.removeEventListener('beforeunload', warn)
  }, [dirty])

  function insert(
    before: string,
    after: string,
    fallback: string,
  ) {
    const input = field.current
    if (!input) return

    const start = input.selectionStart
    const end = input.selectionEnd
    const selected = content.slice(start, end) || fallback

    setContent(
      content.slice(0, start)
      + before + selected + after
      + content.slice(end)
    )

    requestAnimationFrame(() => {
      input.focus()
      input.setSelectionRange(
        start + before.length,
        start + before.length + selected.length,
      )
    })
  }

  function formatList(task: boolean) {
    const input = field.current
    if (!input) return
    const direction = input.selectionDirection
    const formatted = formatMarkdownList(input.value, input.selectionStart, input.selectionEnd, task)
    setContent(formatted.content)
    requestAnimationFrame(() => {
      input.focus()
      input.setSelectionRange(formatted.start, formatted.end, direction)
    })
  }

  async function save() {
    if (busy.current || !dirty || conflict || !title.trim()) return

    busy.current = true
    setSaving(true)
    setError('')

    try {
      const saved = v2
        ? await request<Page>(
          `/pages/${encodeURIComponent(page.document_id)}`,
          'PATCH',
          { title, content, ...pagePrecondition(baseline) },
        )
        : await savePage(
          page.document_id,
          title,
          content,
          baseline.revision,
          baseline.generation,
        )

      setBaseline(saved)
      setTitle(saved.title)
      setContent(saved.content)
      onSaved(saved)

    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setConflict(true)
      }

      setError(
        err instanceof Error
          ? err.message
          : 'Falha ao salvar a página.'
      )

    } finally {
      busy.current = false
      setSaving(false)
    }
  }

  function close() {
    if (busy.current) return

    if (
      dirty &&
      !window.confirm('Descartar alterações não salvas?')
    ) return

    onCancel()
  }

  return (
    <section className="hud-panel">
      <header className="panel-heading">
        EDITOR MARKDOWN
        <span className="editor-revision">
          REV {baseline.revision}
        </span>
      </header>

      <div className="editor-body">
        <label htmlFor="page-title-editor">
          Título da página
        </label>

        <input
          id="page-title-editor"
          className="editor-input"
          value={title}
          maxLength={300}
          disabled={saving}
          onChange={e => setTitle(e.target.value)}
        />

        <div className="editor-controls">
          {([
            ['edit', 'Editar'],
            ['preview', 'Visualizar'],
            ['split', 'Dividido'],
          ] as const).map(([id, label]) => (
            <button
              key={id}
              className={`hud-button ${mode === id ? 'active' : ''}`}
              onClick={() => setMode(id)}
            >
              {label}
            </button>
          ))}
        </div>

        {mode !== 'preview' && (
          <div className="editor-toolbar">
            {tools.map(tool => (
              <button
                key={tool.label}
                title={tool.label}
                aria-label={tool.label}
                disabled={saving}
                onMouseDown={e => e.preventDefault()}
                onClick={() =>
                  'list' in tool ? formatList(tool.list === 'task') : insert(tool.before, tool.after, tool.text)
                }
              >
                <tool.icon size={18} />
              </button>
            ))}
          </div>
        )}

        <div className={`editor-grid mode-${mode}`}>
          {mode !== 'preview' && (
            <textarea
              ref={field}
              className="markdown-editor"
              aria-label="Conteúdo Markdown"
              spellCheck={false}
              value={content}
              maxLength={2000000}
              disabled={saving}
              onChange={e => setContent(e.target.value)}
            />
          )}

          {mode !== 'edit' && (
            <div className="markdown-content editor-preview">
              <Markdown
                skipHtml
                remarkPlugins={[remarkGfm]}
                components={{
                  img: ({ alt }) =>
                    <span>[Imagem: {alt || 'anexo'}]</span>,
                  a: ({ children }) =>
                    <span className="markdown-link">{children}</span>,
                }}
              >
                {content || '_Página sem conteúdo._'}
              </Markdown>
            </div>
          )}
        </div>

        {error && (
          <div className="error-panel" role="alert">
            {error}
          </div>
        )}

        {conflict && (
          <p className="muted">
            Seu rascunho foi preservado.
            Copie o texto antes de fechar e recarregar a página.
          </p>
        )}

        <footer className="editor-actions">
          <span className="muted small" role="status">
            {saving
              ? 'Salvando...'
              : dirty
                ? 'Alterações não salvas'
                : 'Todas as alterações salvas'}
          </span>

          <button
            className="hud-button"
            disabled={saving}
            onClick={close}
          >
            <X size={15} /> Fechar
          </button>

          <button
            className="hud-button primary"
            disabled={
              saving || !dirty || conflict || !title.trim()
            }
            onClick={save}
          >
            <Save size={15} /> Salvar
          </button>
        </footer>
      </div>
    </section>
  )
}
