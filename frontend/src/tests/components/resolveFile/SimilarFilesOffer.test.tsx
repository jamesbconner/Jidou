import { render, screen, fireEvent } from '@testing-library/react'
import { describe, test, expect, vi } from 'vitest'
import { SimilarFilesOffer, folderGroup, parsedNameGroup } from '@/components/resolveFile/SimilarFilesOffer'
import type { FileRead } from '@/types/api'

const file = (id: number, name: string) =>
  ({ id, original_filename: name, status: 'unmatched' }) as unknown as FileRead

const files = [file(2, 'Harbor.Lights.S01E02.mkv'), file(3, 'Harbor.Lights.S01E03.mkv')]

function renderOffer(overrides: Partial<React.ComponentProps<typeof SimilarFilesOffer>> = {}) {
  const onChange = vi.fn()
  render(
    <SimilarFilesOffer
      group={parsedNameGroup('Harbor Lights')}
      files={files}
      total={files.length}
      checkedIds={new Set([2, 3])}
      onChange={onChange}
      disabled={false}
      {...overrides}
    />,
  )
  return { onChange }
}

describe('SimilarFilesOffer', () => {
  test('states the count and the parsed name', () => {
    renderOffer()
    expect(screen.getByText(/Also assign 2 other files parsed as/)).toBeInTheDocument()
    expect(screen.getByText(/“Harbor Lights”/)).toBeInTheDocument()
  })

  test('uses the singular for one file', () => {
    renderOffer({ files: [files[0]], total: 1, checkedIds: new Set([2]) })
    expect(screen.getByText(/Also assign 1 other file parsed as/)).toBeInTheDocument()
  })

  test('review toggle reveals one labelled checkbox per filename', () => {
    renderOffer({ checkedIds: new Set([2]) })
    const toggle = screen.getByRole('button', { name: 'Review the 2 files' })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByLabelText('Harbor.Lights.S01E02.mkv')).not.toBeInTheDocument()

    fireEvent.click(toggle)

    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByLabelText('Harbor.Lights.S01E02.mkv')).toBeChecked()
    expect(screen.getByLabelText('Harbor.Lights.S01E03.mkv')).not.toBeChecked()
  })

  test('toggling one file reports the new checked set', () => {
    const { onChange } = renderOffer()
    fireEvent.click(screen.getByRole('button', { name: 'Review the 2 files' }))

    fireEvent.click(screen.getByLabelText('Harbor.Lights.S01E03.mkv'))

    expect(onChange).toHaveBeenCalledWith(new Set([2]))
  })

  test('parent checkbox is indeterminate when some are checked and toggles all', () => {
    const { onChange } = renderOffer({ checkedIds: new Set([2]) })
    const parent = screen.getByRole('checkbox', { name: /Also assign 2 other files/ })
    expect((parent as HTMLInputElement).indeterminate).toBe(true)

    fireEvent.click(parent)
    expect(onChange).toHaveBeenLastCalledWith(new Set([2, 3]))
  })

  test('parent checkbox clears everything when all are checked', () => {
    const { onChange } = renderOffer()
    const parent = screen.getByRole('checkbox', { name: /Also assign 2 other files/ })
    expect(parent).toBeChecked()

    fireEvent.click(parent)
    expect(onChange).toHaveBeenLastCalledWith(new Set())
  })

  test('says how many of the total are listed when the list is capped', () => {
    renderOffer({ total: 340 })
    expect(screen.getByText(/2 of 340/)).toBeInTheDocument()
  })

  test('disables every checkbox while disabled', () => {
    renderOffer({ disabled: true })
    fireEvent.click(screen.getByRole('button', { name: 'Review the 2 files' }))
    for (const box of screen.getAllByRole('checkbox')) expect(box).toBeDisabled()
  })
})

describe('SimilarFilesOffer folder group', () => {
  test('says unmatched files in the folder, with the plural', () => {
    renderOffer({ group: folderGroup('Harbor Lights') })
    expect(
      screen.getByText(/Also assign 2 other unmatched files in the folder “Harbor Lights”/),
    ).toBeInTheDocument()
    expect(screen.queryByText(/parsed as/)).not.toBeInTheDocument()
  })

  test('uses the singular for one file', () => {
    renderOffer({
      group: folderGroup('Harbor Lights'),
      files: [files[0]],
      total: 1,
      checkedIds: new Set([2]),
    })
    expect(
      screen.getByText(/Also assign 1 other unmatched file in the folder “Harbor Lights”/),
    ).toBeInTheDocument()
  })
})
