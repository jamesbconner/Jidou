import { render, screen, fireEvent } from '@testing-library/react'
import { describe, test, expect, vi } from 'vitest'
import { RememberFolderOption } from '@/components/resolveFile/RememberFolderOption'

describe('RememberFolderOption', () => {
  test('is a labelled checkbox that reports changes', () => {
    const onChange = vi.fn()
    render(<RememberFolderOption folderName="Harbor Lights" checked={false} onChange={onChange} disabled={false} />)

    const box = screen.getByRole('checkbox', { name: /Remember the folder “Harbor Lights” for this show/ })
    expect(box).not.toBeChecked()
    fireEvent.click(box)

    expect(onChange).toHaveBeenCalledWith(true)
  })

  test('is disabled while a decision is being submitted', () => {
    render(<RememberFolderOption folderName="Harbor Lights" checked onChange={() => {}} disabled />)
    expect(screen.getByRole('checkbox')).toBeDisabled()
  })
})
