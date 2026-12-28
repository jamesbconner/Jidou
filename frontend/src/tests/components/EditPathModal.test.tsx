import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { EditPathModal } from '@/components/EditPathModal'

const renderModal = (error: string | null) =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <EditPathModal
        current={null}
        onSave={() => {}}
        onClose={() => {}}
        isPending={false}
        error={error}
      />
    </QueryClientProvider>,
  )

describe('EditPathModal', () => {
  it('shows why a save was refused', () => {
    renderModal('local_path must be inside a configured library folder')
    expect(screen.getByRole('alert')).toHaveTextContent('configured library folder')
  })

  it('shows no alert without an error', () => {
    renderModal(null)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })
})
