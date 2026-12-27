import clsx from 'clsx'
import { useEffect, useRef, useState } from 'react'
import type { CSSProperties, KeyboardEvent } from 'react'
import { Button } from '@/components/ui/Button'
import type { ButtonSize, ButtonTone, ButtonVariant } from '@/components/ui/Button'

export interface MenuItem {
  label: string
  onSelect: () => void
  disabled?: boolean
  /** Marks a destructive action; rendered in red. */
  danger?: boolean
}

interface Props {
  /** Trigger text; also names the menu for assistive tech. */
  label: string
  items: MenuItem[]
  variant?: ButtonVariant
  tone?: ButtonTone
  size?: ButtonSize
  /** Applied to the trigger button, so it can match its neighbours' width. */
  className?: string
  /** Show only the arrow on the trigger (a split button); `label` still names it. */
  iconOnly?: boolean
  /**
   * Position the list against the window instead of the parent, so a scrolling
   * container such as a wide table can't clip it.
   */
  floating?: boolean
}

// Rough heights used to decide, before the list renders, whether it fits below.
const ITEM_HEIGHT = 28
const LIST_PADDING = 10
const GAP = 4

/** Fixed position under the trigger, or above it when there is no room below. */
function floatingStyle(trigger: DOMRect, itemCount: number): CSSProperties {
  const height = itemCount * ITEM_HEIGHT + LIST_PADDING
  // Not window.innerWidth/Height: those include the scrollbars, which the
  // trigger's rect and fixed positioning don't.
  const { clientWidth, clientHeight } = document.documentElement
  const below = trigger.bottom + GAP + height <= clientHeight
  return {
    position: 'fixed',
    right: clientWidth - trigger.right,
    marginTop: 0,
    ...(below ? { top: trigger.bottom + GAP } : { bottom: clientHeight - trigger.top + GAP }),
  }
}

/**
 * A small action menu (WAI-ARIA menu button pattern): a trigger that opens a
 * list of actions. Arrow keys / Home / End move between enabled items, Escape
 * closes and returns focus to the trigger, and clicking outside or tabbing
 * away closes it. Exists to fold the less common actions into one control
 * where a column of buttons would be cluttered. A floating list also closes
 * when a scroll moves its trigger or the window resizes, since it would no longer sit by its trigger.
 */
export function Menu({ label, items, variant = 'secondary', tone, size = 'sm', className, iconOnly, floating }: Props) {
  const [open, setOpen] = useState(false)
  const [position, setPosition] = useState<CSSProperties>()
  const rootRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const itemRefs = useRef<(HTMLButtonElement | null)[]>([])
  // Where the trigger was when a floating list was placed against it.
  const placedAt = useRef<DOMRect>(undefined)

  const enabled = items.map((item, i) => (item.disabled ? -1 : i)).filter((i) => i >= 0)

  function focusItem(index: number | undefined) {
    if (index !== undefined) itemRefs.current[index]?.focus()
  }

  // Focus the first enabled item as the menu opens, per the menu button pattern.
  useEffect(() => {
    if (open) focusItem(enabled[0])
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])

  useEffect(() => {
    if (!open) return
    function onPointerDown(event: PointerEvent) {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false)
    }
    document.addEventListener('pointerdown', onPointerDown)
    return () => document.removeEventListener('pointerdown', onPointerDown)
  }, [open])

  useEffect(() => {
    if (!open || !floating) return
    const close = () => setOpen(false)
    // A scroll event arrives after the scrolling, so one caused by bringing the
    // clicked trigger into view can land once the list is open. Only a scroll
    // that moved the trigger from where the list was placed leaves it stranded.
    function onScroll() {
      const now = triggerRef.current?.getBoundingClientRect()
      if (now?.top !== placedAt.current?.top || now?.right !== placedAt.current?.right) close()
    }
    window.addEventListener('scroll', onScroll, true)
    window.addEventListener('resize', close)
    return () => {
      window.removeEventListener('scroll', onScroll, true)
      window.removeEventListener('resize', close)
    }
  }, [open, floating])

  function show() {
    const trigger = triggerRef.current
    if (floating && trigger) {
      placedAt.current = trigger.getBoundingClientRect()
      setPosition(floatingStyle(placedAt.current, items.length))
    }
    setOpen(true)
  }

  function move(delta: 1 | -1) {
    if (enabled.length === 0) return
    const current = enabled.indexOf(itemRefs.current.findIndex((el) => el === document.activeElement))
    const next = current === -1 ? 0 : (current + delta + enabled.length) % enabled.length
    focusItem(enabled[next])
  }

  function onMenuKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    switch (event.key) {
      case 'ArrowDown':
        event.preventDefault()
        move(1)
        break
      case 'ArrowUp':
        event.preventDefault()
        move(-1)
        break
      case 'Home':
        event.preventDefault()
        focusItem(enabled[0])
        break
      case 'End':
        event.preventDefault()
        focusItem(enabled[enabled.length - 1])
        break
      case 'Escape':
        event.preventDefault()
        setOpen(false)
        triggerRef.current?.focus()
        break
      case 'Tab':
        setOpen(false)
        break
    }
  }

  function onTriggerKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
    if (event.key === 'ArrowDown' && !open) {
      event.preventDefault()
      show()
    }
  }

  function select(item: MenuItem) {
    // Close first so a modal the action opens takes focus from a clean state.
    setOpen(false)
    item.onSelect()
  }

  return (
    <div ref={rootRef} className="relative">
      <Button
        ref={triggerRef}
        type="button"
        variant={variant}
        tone={tone}
        size={size}
        className={className}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={iconOnly ? label : undefined}
        onClick={() => (open ? setOpen(false) : show())}
        onKeyDown={onTriggerKeyDown}
      >
        {!iconOnly && <>{label} </>}
        <span aria-hidden="true">▾</span>
      </Button>
      {open && (
        <div
          role="menu"
          aria-label={label}
          style={position}
          onKeyDown={onMenuKeyDown}
          className="absolute right-0 z-20 mt-1 min-w-[11rem] rounded border border-gray-200 bg-white py-1 shadow-lg dark:border-gray-700 dark:bg-gray-900"
        >
          {items.map((item, i) => (
            <button
              key={item.label}
              ref={(el) => {
                itemRefs.current[i] = el
              }}
              type="button"
              role="menuitem"
              tabIndex={-1}
              disabled={item.disabled}
              onClick={() => select(item)}
              // Focus follows the pointer, so the highlight (a focus style) tracks
              // the hovered item instead of staying on the one focused on open.
              onMouseEnter={() => itemRefs.current[i]?.focus()}
              className={clsx(
                'block w-full whitespace-nowrap px-3 py-1.5 text-left text-xs',
                item.danger
                  ? 'text-[var(--color-ember-600)] dark:text-[var(--color-ember-400)]'
                  : 'text-gray-700 dark:text-gray-200',
                'focus:bg-gray-100 focus:outline-none dark:focus:bg-gray-800',
                'disabled:cursor-not-allowed disabled:opacity-50',
              )}
            >
              {item.label}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
