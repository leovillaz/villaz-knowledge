import { useCallback, useEffect, useRef } from 'react'
import { type IdentityClient, V2ApiError, StaleIdentityError } from './apiV2'

export function needsReauthentication(error: unknown) {
  return error instanceof V2ApiError && error.status === 403
    && !error.sessionInvalid && error.message === 'Reautenticação obrigatória.'
}

export function confirmIdentity(client: IdentityClient, signal: AbortSignal): Promise<void> {
  if (signal.aborted || !client.active) return Promise.reject(new StaleIdentityError())
  return new Promise((resolve, reject) => {
    const dialog = document.createElement('dialog')
    dialog.className = 'hud-panel identity-confirmation'
    dialog.setAttribute('aria-label', 'Confirmar identidade')
    dialog.innerHTML = `<header class="panel-heading">Confirmar identidade</header>
      <form class="identity-form-v2 panel-body">
        <p>Por segurança, confirme a senha atual para continuar a operação.</p>
        <label>Senha atual<input class="editor-input" name="password" type="password" autocomplete="current-password" maxlength="1024" required /></label>
        <p role="alert" class="error-panel" hidden></p>
        <p role="status" class="muted small" data-progress hidden>Confirmando identidade…</p>
        <div class="identity-dialog-actions"><button class="hud-button" type="button" data-cancel>Cancelar</button>
        <button class="hud-button primary" type="submit">Confirmar identidade</button></div>
      </form>`
    const form = dialog.querySelector('form')!
    const input = dialog.querySelector('input')!
    const submit = dialog.querySelector<HTMLButtonElement>('button[type=submit]')!
    const cancel = dialog.querySelector<HTMLButtonElement>('[data-cancel]')!
    const feedback = dialog.querySelector<HTMLElement>('[role=alert]')!
    const progress = form.querySelector<HTMLElement>('[data-progress]')!
    let settled = false
    let pending = false
    function finish(error?: Error) {
      if (settled) return
      settled = true
      signal.removeEventListener('abort', aborted)
      form.reset()
      if (dialog.open) dialog.close()
      dialog.remove()
      if (error) reject(error)
      else resolve()
    }
    function aborted() { finish(new StaleIdentityError()) }
    signal.addEventListener('abort', aborted, { once: true })
    cancel.onclick = () => finish(new Error('Operação cancelada.'))
    dialog.addEventListener('cancel', event => {
      event.preventDefault()
      finish(new Error('Operação cancelada.'))
    })
    dialog.addEventListener('close', () => finish(new Error('Operação cancelada.')))
    form.onsubmit = async event => {
      event.preventDefault()
      if (pending || settled || !input.value) return
      const password = input.value
      form.reset()
      pending = true
      submit.disabled = input.disabled = true
      feedback.hidden = true
      progress.hidden = false
      try {
        await client.request('/auth/reauthenticate', 'POST', { password })
        if (signal.aborted || !client.active) return aborted()
        finish()
      } catch (error) {
        if (settled) return
        if (!client.active || signal.aborted) return aborted()
        feedback.textContent = error instanceof Error ? error.message : 'Não foi possível confirmar a identidade.'
        feedback.hidden = false
      } finally {
        pending = false
        if (!settled) {
          progress.hidden = true
          submit.disabled = input.disabled = false
          input.focus()
        }
      }
    }
    document.body.appendChild(dialog)
    try { dialog.showModal(); input.focus() }
    catch (error) { finish(error instanceof Error ? error : new Error('Não foi possível abrir a confirmação.')) }
  })
}

// Only retry a single captured request after an explicit server challenge.
// Never retry network failures, stale ACL/version conflicts or other 403s.
export async function contextualRequest<T>(client: IdentityClient, signal: AbortSignal,
  path: string, method = 'GET', body?: unknown): Promise<T> {
  if (signal.aborted || !client.active) throw new StaleIdentityError()
  try { return await client.request<T>(path, method, body) }
  catch (error) {
    if (!needsReauthentication(error)) throw error
    await confirmIdentity(client, signal)
    if (signal.aborted || !client.active) throw new StaleIdentityError()
    return client.request<T>(path, method, body)
  }
}

export function useContextualRequest(client: IdentityClient) {
  const lifetime = useRef<AbortController | null>(null)
  useEffect(() => {
    const controller = new AbortController()
    lifetime.current = controller
    return () => { controller.abort(); lifetime.current = null }
  }, [client])
  return useCallback(<T,>(path: string, method = 'GET', body?: unknown): Promise<T> => {
    const signal = lifetime.current?.signal
    if (!signal) return Promise.reject(new StaleIdentityError())
    return contextualRequest<T>(client, signal, path, method, body)
  }, [client])
}
