// @vitest-environment jsdom

import {
  afterEach, beforeEach, describe,
  expect, it, vi,
} from 'vitest'

import {
  confirmRevisionIdentity,
} from './RevisionReauthentication'

import type { request } from './api'

beforeEach(() => {
  Object.assign(HTMLDialogElement.prototype, {
    showModal(this: HTMLDialogElement) {
      this.open = true
    },
    close(this: HTMLDialogElement) {
      this.open = false
    },
  })
})

afterEach(() => {
  document.querySelectorAll('dialog')
    .forEach(dialog => dialog.remove())

  vi.restoreAllMocks()
})

function fields() {
  const dialog = document.querySelector('dialog')!
  return {
    dialog,
    form: dialog.querySelector('form')!,
    password: dialog.querySelector('input')!,
    cancel: dialog.querySelector<HTMLButtonElement>(
      '[data-cancel]'
    )!,
  }
}

function submit(form: HTMLFormElement) {
  form.dispatchEvent(new Event('submit', {
    bubbles: true,
    cancelable: true,
  }))
}

describe('CP04-E5 - Revision reauthentication', () => {

  it('confirma identidade e remove o dialogo', async () => {
    const mock = vi.fn().mockResolvedValue({})
    const transport = mock as unknown as typeof request

    const result = confirmRevisionIdentity(
      transport, 1, 3,
    )

    const { form, password } = fields()

    password.value = 'senha-sintetica'
    submit(form)

    await result

    expect(mock).toHaveBeenCalledWith(
      '/auth/reauthenticate',
      'POST',
      { password: 'senha-sintetica' },
    )

    expect(document.querySelector('dialog')).toBeNull()
  })

  it('permite cancelar sem autenticar', async () => {
    const mock = vi.fn()
    const transport = mock as unknown as typeof request

    const result = confirmRevisionIdentity(
      transport, 1, 3,
    )

    const rejected = expect(result).rejects.toThrow(
      'Restauração cancelada.'
    )

    fields().cancel.click()

    await rejected

    expect(mock).not.toHaveBeenCalled()
    expect(document.querySelector('dialog')).toBeNull()
  })

  it('recusa senha invalida e permite nova tentativa', async () => {
    const mock = vi.fn()
      .mockRejectedValueOnce(new Error('Senha inválida.'))
      .mockResolvedValueOnce({})

    const transport = mock as unknown as typeof request

    const result = confirmRevisionIdentity(
      transport, 1, 3,
    )

    const { dialog, form, password } = fields()

    password.value = 'senha-incorreta'
    submit(form)

    await vi.waitFor(() => {
      expect(dialog.querySelector('[role="alert"]')
        ?.textContent).toBe('Senha inválida.')
      expect(password.disabled).toBe(false)
    })

    expect(password.value).toBe('')
    expect(dialog.open).toBe(true)

    password.value = 'senha-correta'
    submit(form)

    await result

    expect(mock).toHaveBeenCalledTimes(2)
    expect(document.querySelector('dialog')).toBeNull()
  })

  it('impede autenticacao duplicada', async () => {
    let release!: (value: unknown) => void

    const mock = vi.fn(() => new Promise(resolve => {
      release = resolve
    }))

    const transport = mock as unknown as typeof request

    const result = confirmRevisionIdentity(
      transport, 1, 3,
    )

    const { form, password } = fields()

    password.value = 'senha-sintetica'
    submit(form)
    submit(form)

    expect(mock).toHaveBeenCalledTimes(1)

    release({})
    await result
  })
})
