import { render, screen } from '@testing-library/react'
import { TaskProgressBar } from '@/components/TaskProgressBar'
import { describe, test, expect, vi } from 'vitest'
import type { TaskList } from '@/types/api'

const baseTask: TaskList = {
  id: 1,
  task_type: 'scan',
  status: 'running',
  progress_current: 5,
  progress_total: 20,
  progress_message: 'Scanning remote…',
  result_summary: null,
  dry_run: false,
  created_at: new Date().toISOString(),
  completed_at: null,
}

describe('TaskProgressBar', () => {
  test('renders task type and status', () => {
    render(<TaskProgressBar task={baseTask} />)
    expect(screen.getByText('Scan')).toBeInTheDocument()
    expect(screen.getByText('running')).toBeInTheDocument()
  })

  test('shows progress message', () => {
    render(<TaskProgressBar task={baseTask} />)
    expect(screen.getByText('Scanning remote…')).toBeInTheDocument()
  })

  test('a failed task draws its progress bar in ember, not red', () => {
    const { container } = render(<TaskProgressBar task={{ ...baseTask, status: 'failed' }} />)
    const bar = container.querySelector('div[style*="width"]') as HTMLElement
    expect(bar.className).toContain('--color-ember-500')
    expect(bar.className).not.toContain('bg-red')
  })

  test('renders cancel button when onCancel provided and task is running', () => {
    const onCancel = vi.fn()
    render(<TaskProgressBar task={baseTask} onCancel={onCancel} />)
    expect(screen.getByText('Cancel')).toBeInTheDocument()
  })

  test('does not render cancel button for completed task', () => {
    render(<TaskProgressBar task={{ ...baseTask, status: 'completed' }} onCancel={vi.fn()} />)
    expect(screen.queryByText('Cancel')).not.toBeInTheDocument()
  })

  test('renders delete button for completed task when onDelete provided', () => {
    render(<TaskProgressBar task={{ ...baseTask, status: 'completed' }} onDelete={vi.fn()} />)
    expect(screen.getByText('Delete')).toBeInTheDocument()
  })

  test('does not render delete button while task is running', () => {
    render(<TaskProgressBar task={baseTask} onDelete={vi.fn()} />)
    expect(screen.queryByText('Delete')).not.toBeInTheDocument()
  })
})
