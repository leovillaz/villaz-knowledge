import type { ReactNode } from 'react'
import PixelIcon, { type PixelIconName } from './design-system/PixelIcon'

export default function IdentityHeading({ title, icon, subtitle }: {
  title: string
  icon: PixelIconName
  subtitle?: ReactNode
}) {
  return (
    <header className="identity-page-heading">
      <PixelIcon name={icon} size={32} illustrated />
      <div>
        <h1>{title}</h1>
        {subtitle && <p className="muted">{subtitle}</p>}
      </div>
    </header>
  )
}
