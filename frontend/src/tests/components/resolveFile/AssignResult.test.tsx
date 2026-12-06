import { render, screen, fireEvent } from '@testing-library/react'
import { describe, test, expect, vi } from 'vitest'
import { AssignResult } from '@/components/resolveFile/AssignResult'

describe('AssignResult', () => {
  const outcome = {
    assigned: 2,
    total: 3,
    failures: [{ id: 3, filename: 'Harbor.Lights.S01E03.mkv', message: "Cannot match a file with status 'downloading'" }],
  }

  test('reports the counts and each failed file with its reason', () => {
    render(<AssignResult outcome={outcome} onClose={() => {}} />)

    expect(screen.getByText('Assigned 2 of 3 files.')).toBeInTheDocument()
    expect(screen.getByText('Harbor.Lights.S01E03.mkv')).toBeInTheDocument()
    expect(screen.getByText("Cannot match a file with status 'downloading'")).toBeInTheDocument()
  })

  test('offers only Close', () => {
    const onClose = vi.fn()
    render(<AssignResult outcome={outcome} onClose={onClose} />)

    expect(screen.getAllByRole('button')).toHaveLength(1)
    fireEvent.click(screen.getByRole('button', { name: 'Close' }))
    expect(onClose).toHaveBeenCalledTimes(1)
  })
})
