import { useId, useLayoutEffect, useRef, type ReactNode } from 'react'
import PixelIcon, { type PixelIconName } from './design-system/PixelIcon'

export default function IdentityDialog({ title, icon, busy, onClose, children }: {
  title: string
  icon: PixelIconName
  busy: boolean
  onClose: () => void
  children: ReactNode
}) {
  const titleId = useId()
  const dialog = useRef<HTMLDialogElement>(null)

  useLayoutEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => { if (element?.open) element.close() }
  }, [])

  return (
    <dialog ref={dialog} className="hud-panel identity-confirmation"
      aria-labelledby={titleId} onCancel={event => {
        event.preventDefault()
        if (!busy) onClose()
      }}>
      <header className="panel-heading" id={titleId}><PixelIcon name={icon} /> {title}</header>
      {children}
    </dialog>
  )
}
