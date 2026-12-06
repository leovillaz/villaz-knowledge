import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import Editor from './Editor'

afterEach(cleanup)

it('aplica Lista e Tarefas a várias linhas, restaura a seleção e atualiza a prévia', async () => {
  render(<Editor page={{
    document_id: 'p', workspace_id: 'w', parent_id: null, title: 'Sintética',
    content: 'Primeira\r\nSegunda', status: 'active', revision: 1, project_id: null, updated_at: '',
  }} onSaved={() => {}} onCancel={() => {}} />)
  const input = screen.getByRole<HTMLTextAreaElement>('textbox', { name: 'Conteúdo Markdown' })
  input.focus()
  input.setSelectionRange(1, input.value.length - 1, 'backward')
  fireEvent.click(screen.getByRole('button', { name: 'Lista' }))
  await waitFor(() => expect(input.value.slice(input.selectionStart, input.selectionEnd)).toBe('rimeira\n- Segund'))
  expect(document.activeElement).toBe(input)
  expect(input.selectionDirection).toBe('backward')
  expect(screen.getAllByRole('listitem')).toHaveLength(2)
  fireEvent.click(screen.getByRole('button', { name: 'Tarefas' }))
  await waitFor(() => expect(input.value).toBe('- [ ] Primeira\n- [ ] Segunda'))
  expect(screen.getAllByRole('checkbox')).toHaveLength(2)
})

it('informa rascunho alterado, edição revertida e descarte ao desmontar', () => {
  const onDraftState = vi.fn()
  const editor = render(<Editor page={{
    document_id: 'p', workspace_id: 'w', parent_id: null, title: 'Sintética',
    content: 'Original', status: 'active', revision: 1, project_id: null, updated_at: '',
  }} onSaved={() => {}} onCancel={() => {}} onDraftState={onDraftState} />)
  const input = screen.getByRole('textbox', { name: 'Conteúdo Markdown' })

  expect(onDraftState).toHaveBeenLastCalledWith({ dirty: false, saving: false })
  fireEvent.change(input, { target: { value: 'Alterado' } })
  expect(onDraftState).toHaveBeenLastCalledWith({ dirty: true, saving: false })
  fireEvent.change(input, { target: { value: 'Original' } })
  expect(onDraftState).toHaveBeenLastCalledWith({ dirty: false, saving: false })
  fireEvent.change(input, { target: { value: 'Outro rascunho' } })
  editor.unmount()
  expect(onDraftState).toHaveBeenLastCalledWith({ dirty: false, saving: false })
})
