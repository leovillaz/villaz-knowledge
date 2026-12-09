import type { ReactNode } from 'react'
import ApplicationShell, { NotebookHeader, NotebookStatus } from './design-system/ApplicationShell'
import PixelIcon, { type PixelIconName } from './design-system/PixelIcon'
import { useRuntime } from './RuntimeMetadata'

export default function IdentityFrame({
  title, icon, subtitle, identityName, onAccount, onLogout, busy,
  allowLogoutWhileBusy, navigation, workspace, className, children,
}: {
  title: string
  icon: PixelIconName
  subtitle?: ReactNode
  identityName: string
  onAccount?: () => void
  onLogout?: () => void
  busy?: boolean
  allowLogoutWhileBusy?: boolean
  navigation?: ReactNode
  workspace?: string
  className: string
  children: ReactNode
}) {
  const runtime = useRuntime()

  return (
    <ApplicationShell
      mainClassName={`notebook-identity ${className}`}
      header={<NotebookHeader identityName={identityName} onAccount={onAccount} onLogout={onLogout}
        accountDisabled={Boolean(busy)} logoutDisabled={Boolean(busy && !allowLogoutWhileBusy)}
        loggingOut={false} />}
      sidebar={navigation && (
        <aside className="sidebar sidebar-open identity-sidebar">
          {navigation}
        </aside>
      )}
      status={<NotebookStatus apiVersion={2} environment={runtime?.environment}
        schemaVersion={runtime?.schema_version} workspace={workspace} />}
    >
      <header className="identity-page-heading">
        <PixelIcon name={icon} size={32} illustrated />
        <div>
          <h1>{title}</h1>
          {subtitle && <p className="muted">{subtitle}</p>}
        </div>
      </header>
      {children}
    </ApplicationShell>
  )
}
