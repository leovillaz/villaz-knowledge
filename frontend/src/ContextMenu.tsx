import { useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Ellipsis } from 'lucide-react'
import PixelIcon from './design-system/PixelIcon'

export type MenuAction = { label: string; run: () => void; disabled?: boolean; danger?: boolean }

export default function ContextMenu({ label, actions, disabled, icon, triggerClass = 'context-trigger' }: {
  label: string
  actions: MenuAction[]
  disabled?: boolean
  icon?: ReactNode
  triggerClass?: string
}) {
  const trigger = useRef<HTMLButtonElement>(null)
  const menu = useRef<HTMLDivElement>(null)
  const [position, setPosition] = useState<{ top: number; left: number } | null>(null)

  const shown = Boolean(position) && !disabled

  function place() {
    const rect = trigger.current!.getBoundingClientRect()
    const width = Math.min(224, window.innerWidth - 16)
    const height = menu.current?.offsetHeight || 0
    const below = rect.bottom + 4
    const preferredTop = below + height <= window.innerHeight - 8 ? below : rect.top - height - 4
    const top = Math.max(8, Math.min(preferredTop, window.innerHeight - height - 8))
    const left = Math.max(8, Math.min(rect.right - width, window.innerWidth - width - 8))
    setPosition(old => old?.top === top && old.left === left ? old : { top, left })
  }

  function close(restoreFocus = false) {
    setPosition(null)
    if (restoreFocus) trigger.current?.focus({ preventScroll: true })
  }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === 'Escape') {
      event.preventDefault()
      event.stopPropagation()
      close(true)
      return
    }
    if (event.key === 'Tab') {
      close(true)
      return
    }
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return
    event.preventDefault()
    const buttons = [...event.currentTarget.querySelectorAll<HTMLButtonElement>('button:not(:disabled)')]
    if (!buttons.length) return
    const current = buttons.indexOf(document.activeElement as HTMLButtonElement)
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? buttons.length - 1
      : (current + (event.key === 'ArrowDown' ? 1 : -1) + buttons.length) % buttons.length
    buttons[next]?.focus()
  }

  useLayoutEffect(() => {
    if (!shown) return
    place()
    menu.current?.querySelector<HTMLButtonElement>('button:not(:disabled)')?.focus({ preventScroll: true })
    function outside(event: PointerEvent) {
      const target = event.target as Node
      if (!menu.current?.contains(target) && !trigger.current?.contains(target)) close()
    }
    function moved(event: Event) {
      if (event.target === menu.current) return
      const anchor = trigger.current?.getBoundingClientRect()
      if (!anchor || anchor.bottom <= 0 || anchor.top >= window.innerHeight) close()
      else place()
    }
    document.addEventListener('pointerdown', outside)
    window.addEventListener('scroll', moved, true)
    window.addEventListener('resize', moved)
    return () => {
      document.removeEventListener('pointerdown', outside)
      window.removeEventListener('scroll', moved, true)
      window.removeEventListener('resize', moved)
    }
  }, [shown])

  return (
    <>
      <button type="button" ref={trigger} className={triggerClass} aria-label={label}
        aria-haspopup="menu" aria-expanded={shown} disabled={disabled}
        onClick={() => shown ? close() : place()}
        onKeyDown={event => {
          if (event.key === 'ArrowDown' && !shown) {
            event.preventDefault()
            place()
          }
        }}>
        {icon ?? <Ellipsis size={18} />}
      </button>
      {shown && createPortal(
        <div ref={menu} className="context-menu" role="menu" aria-label={label}
          tabIndex={-1} style={position ?? undefined} onKeyDown={onKeyDown}>
          {actions.map(action => (
            <button key={action.label} type="button" role="menuitem" tabIndex={-1} disabled={action.disabled}
              className={action.danger ? 'context-action-danger' : undefined}
              onClick={() => {
                close(true)
                action.run()
              }}>
              {action.danger && <PixelIcon name="caution" />}
              {action.label}
            </button>
          ))}
        </div>, document.body,
      )}
    </>
  )
}
