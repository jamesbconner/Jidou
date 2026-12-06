import { render, screen } from '@testing-library/react'
import { describe, test, expect } from 'vitest'
import { TaskStatusBadge } from '@/components/TaskStatusBadge'

describe('TaskStatusBadge', () => {
  test('a failed task uses the ember attention color, like a file in error', () => {
    render(<TaskStatusBadge status="failed" />)
    const badge = screen.getByText('failed')
    expect(badge.className).toContain('--color-ember-700')
    expect(badge.className).not.toMatch(/\bred-/)
  })

  test.each(['pending', 'running', 'completed', 'cancelled'] as const)('%s keeps its own hue', (status) => {
    render(<TaskStatusBadge status={status} />)
    expect(screen.getByText(status).className).not.toContain('ember')
  })
})
