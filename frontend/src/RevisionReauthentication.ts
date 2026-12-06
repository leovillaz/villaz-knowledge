
import type { request } from './api'

export function confirmRevisionIdentity(
  transport: typeof request,
  targetRevision: number,
  currentRevision: number,
): Promise<void> {
  return new Promise((resolve, reject) => {
    const dialog = document.createElement('dialog')

    dialog.className = 'hud-panel'
    dialog.setAttribute(
      'aria-label', 'Confirmar restauração'
    )

    Object.assign(dialog.style, {
      width: 'min(460px, 92vw)',
      padding: '0',
      maxHeight: '90vh',
      overflow: 'auto',
    })

    dialog.innerHTML = `
      <header class="panel-heading">
        Confirmar restauração
      </header>

      <form class="identity-form-v2 panel-body">
        <h3 data-revision></h3>

        <p class="muted" data-warning></p>

        <p>
          Confirme sua identidade para continuar.
        </p>

        <label>
          Senha atual
          <input
            class="editor-input"
            name="password"
            type="password"
            autocomplete="current-password"
            maxlength="1024"
            required
          />
        </label>

        <p class="error-panel"
           role="alert"
           hidden></p>

        <div style="
          display:flex;
          justify-content:flex-end;
          gap:8px;
          margin-top:16px;
        ">
          <button type="button"
                  class="hud-button"
                  data-cancel>
            Cancelar
          </button>

          <button type="submit"
                  class="hud-button primary">
            Restaurar revisão
          </button>
        </div>
      </form>
    `

    dialog.querySelector('[data-revision]')!
      .textContent =
        `Restaurar revisão ${targetRevision}`

    dialog.querySelector('[data-warning]')!
      .textContent =
        `As revisões posteriores à revisão ` +
        `${targetRevision}, até a revisão ` +
        `${currentRevision}, serão excluídas ` +
        `definitivamente.`

    const form = dialog.querySelector('form')!
    const password = form.querySelector('input')!
    const submit = form.querySelector<HTMLButtonElement>(
      'button[type="submit"]'
    )!
    const cancel = form.querySelector<HTMLButtonElement>(
      '[data-cancel]'
    )!
    const feedback = form.querySelector<HTMLElement>(
      '[role="alert"]'
    )!

    let pending = false
    let settled = false

    function finish(success: boolean) {
      if (settled) return
      settled = true

      form.reset()

      if (dialog.open) dialog.close()
      dialog.remove()

      if (success) {
        resolve()
      } else {
        reject(new Error(
          'Restauração cancelada.'
        ))
      }
    }

    cancel.addEventListener('click', () => {
      if (!pending) finish(false)
    })

    dialog.addEventListener('cancel', event => {
      event.preventDefault()
      if (!pending) finish(false)
    })

    dialog.addEventListener('close', () => {
      if (!settled) finish(false)
    })

    form.addEventListener('submit', async event => {
      event.preventDefault()

      if (pending || settled) return

      const value = password.value
      if (!value) return

      form.reset()

      pending = true
      password.disabled = true
      submit.disabled = true
      cancel.disabled = true
      feedback.hidden = true

      submit.textContent = 'Confirmando…'

      try {
        await transport(
          '/auth/reauthenticate',
          'POST',
          { password: value },
        )

        finish(true)

      } catch (error) {
        if (settled) return

        feedback.textContent =
          error instanceof Error
            ? error.message
            : 'Não foi possível confirmar a identidade.'

        feedback.hidden = false

      } finally {
        pending = false

        if (!settled) {
          password.disabled = false
          submit.disabled = false
          cancel.disabled = false

          submit.textContent = 'Restaurar revisão'
          password.focus()
        }
      }
    })

    document.body.appendChild(dialog)

    try {
      dialog.showModal()
      password.focus()
    } catch (error) {
      settled = true
      dialog.remove()
      reject(error)
    }
  })
}
