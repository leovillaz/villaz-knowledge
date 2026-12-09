import { useEffect } from 'react'

import App from './App'
import { useRuntime } from './RuntimeMetadata'
import WorkspaceAccessBoundary from './WorkspaceAccessBoundary'

import { KnowledgeIdentity } from './KnowledgeContext'
import type { IdentityClient } from './apiV2'

function KnowledgeHome({
  client,
  onLogout,
  onPasswordChanged,
}: {
  client: IdentityClient
  onLogout: () => void
  onPasswordChanged: () => void
}) {
  const runtime = useRuntime()
  useEffect(() => {
    function verify() {
      if (
        document.visibilityState === 'visible'
        && client.active
      ) {
        // O cliente encerra a sessão se a identidade
        // ou o vínculo CSRF tiver sido alterado.
        void client.verify().catch(() => {})
      }
    }

    window.addEventListener('focus', verify)

    document.addEventListener(
      'visibilitychange', verify
    )

    return () => {
      window.removeEventListener('focus', verify)

      document.removeEventListener(
        'visibilitychange', verify
      )
    }
  }, [client])

  return (
    <KnowledgeIdentity client={client}>
      <App
        session={{
          environment: runtime?.environment ?? 'indisponível',
          schema_version: runtime?.schema_version ?? 0,
          csrf_token: client.session.csrf_token,
        }}
        onLogout={onLogout}
        loggingOut={false}
        logoutError=""
        identityName={client.session.display_name}
        onPasswordChanged={onPasswordChanged}
      />
    </KnowledgeIdentity>
  )
}


export default function KnowledgeHomeV2(
  props: Parameters<typeof KnowledgeHome>[0],
) {
  return (
    <WorkspaceAccessBoundary
      client={props.client}
      onLogout={props.onLogout}
    >
      <KnowledgeHome {...props}/>
    </WorkspaceAccessBoundary>
  )
}
