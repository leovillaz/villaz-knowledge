import { useEffect, useState } from 'react'

import App from './App'
import { useRuntime } from './RuntimeMetadata'
import AccountShellV2 from './AccountShellV2'
import AdminPanelV2 from './AdminPanelV2'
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
  const [account, setAccount] = useState(false)
  const [admin, setAdmin] = useState(false)
  const [sharing, setSharing] = useState(false)
  const [lastWorkspace, setLastWorkspace] = useState('')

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

  if (admin) {
    return (
      <AdminPanelV2
        client={client}
        onBack={() => setAdmin(false)}
        onOpenKnowledge={() => {
          setAdmin(false)
          setAccount(false)
        }}
        onLogout={onLogout}
      />
    )
  }

  if (account) {
    return (
      <AccountShellV2
        client={client}
        onLogout={onLogout}
        onPasswordChanged={onPasswordChanged}
        onOpenKnowledge={() => setAccount(false)}
        onOpenSharing={() => {
          setSharing(true)
          setAccount(false)
        }}
        onOpenAdmin={
          client.session.global_role === 'administrator'
            ? () => setAdmin(true)
            : undefined
        }
      />
    )
  }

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
        initialWorkspace={lastWorkspace}
        onWorkspaceSelected={setLastWorkspace}
        initialSharing={sharing}
        onAccount={() => {
          setSharing(false)
          setAccount(true)
        }}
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
