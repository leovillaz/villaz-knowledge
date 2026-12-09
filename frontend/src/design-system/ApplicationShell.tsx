import { useState, type ReactNode } from 'react'
import { LogOut, X } from 'lucide-react'
import PixelIcon from './PixelIcon'
import ThemeSwitcher from './ThemeSwitcher'
import ContextMenu from '../ContextMenu'

function NotebookMarkers() {
  return <span className="notebook-markers" aria-hidden="true"><i /><i /><i /></span>
}

export function NotebookLoginBrand({ wordmark = false }: { wordmark?: boolean } = {}) {
  return (
    <>
      <header className="notebook-login-header">
        <NotebookMarkers />
        {wordmark && <span className="notebook-login-wordmark" aria-hidden="true">VillaZ Knowledge</span>}
        <ThemeSwitcher />
      </header>
      <div className="notebook-login-brand">
        <svg className="notebook-brain" viewBox="0 0 16 16" width="68" height="68"
          aria-hidden="true" focusable="false">
          <path className="brain-outline" d="M4 1h3v1h2V1h3v2h2v2h1v6h-1v2h-2v2H9v-1H7v1H4v-2H2v-2H1V5h1V3h2z" />
          <path className="brain-cyan" d="M4 3h3v10H5v-2H3V6h1z" />
          <path className="brain-blue" d="M9 3h3v3h1v5h-2v2H9z" />
          <path className="brain-outline" d="M4 5h2v2H4z M3 8h2v1H3z M5 10h2v1H5z M10 4h2v1h-2z M9 6h2v2H9z M11 8h2v1h-2z M10 10h2v1h-2z" />
        </svg>
        <strong>VillaZ Knowledge</strong>
        <span>Notebook</span>
      </div>
    </>
  )
}

export function NotebookHeader({
  navigation, search, identityName,
  onAccount, onLogout, loggingOut, accountDisabled, logoutDisabled,
}: {
  navigation?: ReactNode
  search?: { query: string; onChange: (value: string) => void }
  identityName?: string
  onAccount?: () => void
  onLogout?: () => void
  loggingOut: boolean
  accountDisabled: boolean
  logoutDisabled: boolean
}) {
  const [logoFailed, setLogoFailed] = useState(false)
  const initials = identityName?.trim().split(/\s+/).slice(0, 2)
    .map(part => Array.from(part)[0]).join('').toLocaleUpperCase('pt-BR')

  return (
    <header className="notebook-header" aria-label="VillaZ Notebook">
      {navigation}
      <div className="notebook-brand">
        {logoFailed ? <PixelIcon name="knowledge" size={28} /> : (
          <img src="/branding/villaz-logo.png" alt="" onError={() => setLogoFailed(true)} />
        )}
        <div>
          <strong>VillaZ Knowledge</strong>
          <span>Notebook</span>
        </div>
        <NotebookMarkers />
      </div>
      {search && <div className="search-box notebook-search" role="search">
        <PixelIcon name="search" />
        <input
          id="global-search"
          type="search"
          aria-label="Pesquisar páginas no workspace"
          aria-keyshortcuts="Control+K Meta+K"
          placeholder="Pesquisar no conhecimento…"
          value={search.query}
          onChange={event => search.onChange(event.target.value)}
        />
        {search.query ? (
          <button type="button" aria-label="Limpar pesquisa" onClick={() => search.onChange('')}>
            <X size={16} />
          </button>
        ) : <kbd>Ctrl K</kbd>}
      </div>}
      <ThemeSwitcher />
      <div className="notebook-account">
        {onAccount ? (
          <ContextMenu label={identityName ? `Conta de ${identityName}` : 'Conta do usuário'}
            triggerClass="notebook-account-menu"
            icon={<>
              <span className="notebook-avatar" aria-hidden="true">
                {initials || <PixelIcon name="users" />}
              </span>
              <PixelIcon name="expand" size={13} />
            </>}
            actions={[
              { label: 'Minha conta', run: onAccount, disabled: accountDisabled },
              ...(onLogout ? [{ label: loggingOut ? 'Saindo…' : 'Sair', run: onLogout, disabled: loggingOut || logoutDisabled }] : []),
            ]} />
        ) : onLogout && (
          <button type="button" className="hud-button" disabled={loggingOut || logoutDisabled} onClick={onLogout}>
            <LogOut size={15} /> {loggingOut ? 'Saindo…' : 'Sair'}
          </button>
        )}
      </div>
    </header>
  )
}

export function NotebookStatus({
  apiVersion, environment, schemaVersion, workspace,
}: {
  apiVersion: 1 | 2
  environment?: string
  schemaVersion?: number
  workspace?: string
}) {
  return (
    <footer className="notebook-status" aria-label="Metadados da aplicação">
      {workspace && <span><PixelIcon name="workspace" />{workspace}</span>}
      <span>API v{apiVersion}</span>
      {environment && <span>Ambiente {environment.toUpperCase()}</span>}
      {!!schemaVersion && <span>SQLite · Schema {schemaVersion}</span>}
      {!environment && !schemaVersion && <span>Metadados indisponíveis</span>}
    </footer>
  )
}

export default function ApplicationShell({
  header, sidebar, status, collapsed, mainClassName, children,
}: {
  header: ReactNode
  sidebar: ReactNode
  status: ReactNode
  collapsed?: boolean
  mainClassName?: string
  children: ReactNode
}) {
  return (
    <div className={`app-shell${(collapsed || !sidebar) ? ' sidebar-collapsed' : ''}`}>
      {header}
      {sidebar}
      <main className={mainClassName ? `main-area ${mainClassName}` : "main-area"} id="notebook-main">{children}</main>
      {status}
    </div>
  )
}
