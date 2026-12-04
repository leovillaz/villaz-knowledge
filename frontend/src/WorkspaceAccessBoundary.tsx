import {
  Fragment,
  useEffect,
  useState,
  type ReactNode,
} from 'react'

import type {
  IdentityClient,
  IdentityWorkspace,
} from './apiV2'

export function accessSignature(
  workspaces: IdentityWorkspace[],
) {
  return JSON.stringify(
    workspaces.map(item => [
      item.id,
      item.role,
      item.acl_version,
    ]).sort((a, b) =>
      String(a[0]).localeCompare(String(b[0]))
    )
  )
}

export default function WorkspaceAccessBoundary({
  client,
  children,
  onLogout,
}: {
  client: IdentityClient
  children: ReactNode
  onLogout: () => void
}) {
  const [signature, setSignature] =
    useState<string | null>(null)

  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)

  useEffect(() => {
    let cancelled = false
    let pending = false

    async function verify() {
      if (
        cancelled
        || pending
        || !client.active
      ) return

      pending = true

      try {
        const result = await client.request<{
          workspaces: IdentityWorkspace[]
        }>('/me/access-state')

        if (!Array.isArray(result.workspaces)) {
          throw new Error(
            'Contrato de permissões inválido.'
          )
        }

        if (!cancelled && client.active) {
          setSignature(
            accessSignature(result.workspaces)
          )

          setError('')
        }

      } catch {
        if (!cancelled && client.active) {
          // Não mantém conhecimento privado montado
          // quando não consegue verificar permissões.
          setSignature(null)

          setError(
            'Não foi possível verificar suas permissões.'
          )
        }

      } finally {
        pending = false
      }
    }

    function visibleVerify() {
      if (
        document.visibilityState === 'visible'
      ) {
        void verify()
      }
    }

    void verify()

    const timer = window.setInterval(
      visibleVerify, 15000
    )

    window.addEventListener('focus', visibleVerify)

    document.addEventListener(
      'visibilitychange', visibleVerify
    )

    return () => {
      cancelled = true

      window.clearInterval(timer)

      window.removeEventListener(
        'focus', visibleVerify
      )

      document.removeEventListener(
        'visibilitychange', visibleVerify
      )
    }

  }, [client, retry])

  if (signature === null || !client.active) {
    return (
      <main className="login-screen">
        <section className="hud-panel login-panel">
          <h2>VillaZ Knowledge</h2>

          <p role={error ? 'alert' : 'status'}>
            {error || 'Verificando permissões…'}
          </p>

          {error && (
            <button
              className="hud-button primary"
              onClick={() => setRetry(old => old + 1)}
            >
              Tentar novamente
            </button>
          )}

          <button
            className="hud-button"
            onClick={onLogout}
          >
            Sair
          </button>
        </section>
      </main>
    )
  }

  // Uma alteração de ACL desmonta todos os estados
  // de conhecimento da árvore anterior.
  return (
    <Fragment key={signature}>
      {children}
    </Fragment>
  )
}
