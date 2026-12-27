import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, test, expect, vi } from 'vitest'
import { Menu } from '@/components/ui/Menu'

function setup(overrides: Partial<Parameters<typeof Menu>[0]> = {}) {
  const onFirst = vi.fn()
  const onSecond = vi.fn()
  const onThird = vi.fn()
  render(
    <div>
      <button>outside</button>
      <Menu
        label="More"
        items={[
          { label: 'First', onSelect: onFirst },
          { label: 'Second', onSelect: onSecond, disabled: true },
          { label: 'Third', onSelect: onThird },
        ]}
        {...overrides}
      />
    </div>,
  )
  return { onFirst, onSecond, onThird, user: userEvent.setup() }
}

const trigger = () => screen.getByRole('button', { name: /more/i })

describe('Menu', () => {
  test('is closed by default and exposes menu semantics on the trigger', () => {
    setup()
    expect(screen.queryByRole('menu')).toBeNull()
    expect(trigger()).toHaveAttribute('aria-haspopup', 'menu')
    expect(trigger()).toHaveAttribute('aria-expanded', 'false')
  })

  test('clicking the trigger opens the menu and focuses the first enabled item', async () => {
    const { user } = setup()
    await user.click(trigger())
    expect(screen.getByRole('menu')).toBeInTheDocument()
    expect(trigger()).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByRole('menuitem', { name: 'First' })).toHaveFocus()
  })

  test('clicking the trigger again closes the menu', async () => {
    const { user } = setup()
    await user.click(trigger())
    await user.click(trigger())
    expect(screen.queryByRole('menu')).toBeNull()
  })

  test('selecting an item calls its handler once and closes the menu', async () => {
    const { user, onFirst } = setup()
    await user.click(trigger())
    await user.click(screen.getByRole('menuitem', { name: 'First' }))
    expect(onFirst).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('menu')).toBeNull()
  })

  test('a disabled item is not selectable', async () => {
    const { user, onSecond } = setup()
    await user.click(trigger())
    const second = screen.getByRole('menuitem', { name: 'Second' })
    expect(second).toBeDisabled()
    await user.click(second)
    expect(onSecond).not.toHaveBeenCalled()
  })

  test('Escape closes the menu and returns focus to the trigger', async () => {
    const { user } = setup()
    await user.click(trigger())
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('menu')).toBeNull()
    expect(trigger()).toHaveFocus()
  })

  test('clicking outside closes the menu', async () => {
    const { user } = setup()
    await user.click(trigger())
    await user.click(screen.getByRole('button', { name: 'outside' }))
    expect(screen.queryByRole('menu')).toBeNull()
  })

  test('Tab closes the menu', async () => {
    const { user } = setup()
    await user.click(trigger())
    await user.keyboard('{Tab}')
    expect(screen.queryByRole('menu')).toBeNull()
  })

  test('ArrowDown/ArrowUp move between enabled items, skipping disabled ones and wrapping', async () => {
    const { user } = setup()
    await user.click(trigger())
    expect(screen.getByRole('menuitem', { name: 'First' })).toHaveFocus()
    await user.keyboard('{ArrowDown}')
    expect(screen.getByRole('menuitem', { name: 'Third' })).toHaveFocus()
    await user.keyboard('{ArrowDown}')
    expect(screen.getByRole('menuitem', { name: 'First' })).toHaveFocus()
    await user.keyboard('{ArrowUp}')
    expect(screen.getByRole('menuitem', { name: 'Third' })).toHaveFocus()
  })

  test('Home and End jump to the first and last enabled item', async () => {
    const { user } = setup()
    await user.click(trigger())
    await user.keyboard('{End}')
    expect(screen.getByRole('menuitem', { name: 'Third' })).toHaveFocus()
    await user.keyboard('{Home}')
    expect(screen.getByRole('menuitem', { name: 'First' })).toHaveFocus()
  })

  test('ArrowDown on the closed trigger opens the menu', async () => {
    const { user } = setup()
    trigger().focus()
    await user.keyboard('{ArrowDown}')
    expect(screen.getByRole('menu')).toBeInTheDocument()
    expect(screen.getByRole('menuitem', { name: 'First' })).toHaveFocus()
  })

  test('Enter on the focused item selects it', async () => {
    const { user, onFirst } = setup()
    await user.click(trigger())
    await user.keyboard('{Enter}')
    expect(onFirst).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('menu')).toBeNull()
  })

  test('hovering an item moves focus to it, so only one item is highlighted at a time', async () => {
    const { user } = setup()
    await user.click(trigger())
    // The first enabled item takes focus on open; it must not stay highlighted
    // once the pointer is over a different item.
    expect(screen.getByRole('menuitem', { name: 'First' })).toHaveFocus()

    await user.hover(screen.getByRole('menuitem', { name: 'Third' }))

    expect(screen.getByRole('menuitem', { name: 'Third' })).toHaveFocus()
    expect(screen.getByRole('menuitem', { name: 'First' })).not.toHaveFocus()
  })

  test('hovering a disabled item does not take focus', async () => {
    const { user } = setup()
    await user.click(trigger())

    await user.hover(screen.getByRole('menuitem', { name: 'Second' }))

    expect(screen.getByRole('menuitem', { name: 'First' })).toHaveFocus()
  })

  test('keyboard navigation continues from the hovered item', async () => {
    const { user } = setup()
    await user.click(trigger())
    await user.hover(screen.getByRole('menuitem', { name: 'Third' }))

    await user.keyboard('{ArrowDown}')

    expect(screen.getByRole('menuitem', { name: 'First' })).toHaveFocus()
  })

  test('the menu is named after the trigger label', async () => {
    const { user } = setup()
    await user.click(trigger())
    expect(screen.getByRole('menu', { name: 'More' })).toBeInTheDocument()
  })
})

describe('Menu iconOnly and floating', () => {
  // A 1024 x 768 window whose vertical scrollbar takes 10px; jsdom has no layout.
  beforeEach(() => {
    Object.defineProperty(document.documentElement, 'clientWidth', { configurable: true, value: 1014 })
    Object.defineProperty(document.documentElement, 'clientHeight', { configurable: true, value: 768 })
  })
  afterEach(() => {
    Reflect.deleteProperty(document.documentElement, 'clientWidth')
    Reflect.deleteProperty(document.documentElement, 'clientHeight')
  })

  function placeTrigger(top: number) {
    trigger().getBoundingClientRect = () => ({ top, bottom: top + 20, right: 1000 }) as DOMRect
  }

  test('an icon-only trigger shows no text but keeps its accessible name', () => {
    setup({ iconOnly: true })
    expect(trigger()).toHaveTextContent(/^▾$/)
    expect(trigger()).toHaveAccessibleName('More')
  })

  test.each([
    ['below the trigger', 100, { top: '124px', bottom: '' }],
    ['above a trigger near the bottom of the window', 740, { top: '', bottom: '32px' }],
  ])('a floating menu opens %s', async (_, top, expected) => {
    const { user } = setup({ floating: true })
    placeTrigger(top)
    await user.click(trigger())

    const menu = screen.getByRole('menu')
    expect(menu.style.position).toBe('fixed')
    expect(menu.style.right).toBe('14px')
    expect({ top: menu.style.top, bottom: menu.style.bottom }).toEqual(expected)
  })

  test('a floating menu closes when a scroll moves its trigger', async () => {
    const { user } = setup({ floating: true })
    placeTrigger(100)
    await user.click(trigger())
    placeTrigger(60)
    fireEvent.scroll(window)
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  })

  // Scrolling the clicked trigger into view reports its scroll after the menu has opened.
  test('a floating menu stays open through a scroll that leaves its trigger in place', async () => {
    const { user } = setup({ floating: true })
    placeTrigger(100)
    await user.click(trigger())
    fireEvent.scroll(window)
    expect(screen.getByRole('menu')).toBeInTheDocument()
  })

  test('a floating menu closes on resize', async () => {
    const { user } = setup({ floating: true })
    await user.click(trigger())
    fireEvent(window, new Event('resize'))
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  })
})
