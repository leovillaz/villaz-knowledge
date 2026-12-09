import {
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
} from 'vitest'

import {
  cleanup,
  fireEvent,
  render,
  screen,
} from '@testing-library/react'

import {
  DEFAULT_THEME,
  THEME_STORAGE_KEY,
  ThemeProvider,
  readTheme,
} from './ThemeProvider'

import ThemeSwitcher from './ThemeSwitcher'

function mount() {
  return render(
    <ThemeProvider>
      <ThemeSwitcher />
    </ThemeProvider>
  )
}

describe('VillaZ theme engine', () => {
  beforeEach(() => {
    window.localStorage.clear()
    delete document.documentElement.dataset.theme
  })

  afterEach(() => {
    cleanup()
    window.localStorage.clear()
    delete document.documentElement.dataset.theme
  })

  it('defaults to Notebook Light', () => {
    mount()

    expect(
      document.documentElement.dataset.theme
    ).toBe(DEFAULT_THEME)
  })

  it('changes to Notebook Dark and persists', () => {
    mount()

    fireEvent.change(
      screen.getByLabelText('Tema visual'),
      { target: { value: 'notebook-dark' } },
    )

    expect(
      document.documentElement.dataset.theme
    ).toBe('notebook-dark')

    expect(
      window.localStorage.getItem(THEME_STORAGE_KEY)
    ).toBe('notebook-dark')
  })

  it('changes to VillaZ Cyber', () => {
    mount()

    fireEvent.change(
      screen.getByLabelText('Tema visual'),
      { target: { value: 'villaz-cyber' } },
    )

    expect(
      document.documentElement.dataset.theme
    ).toBe('villaz-cyber')
  })

  it('restores the previous theme', () => {
    window.localStorage.setItem(
      THEME_STORAGE_KEY, 'villaz-cyber'
    )

    mount()

    expect(
      document.documentElement.dataset.theme
    ).toBe('villaz-cyber')
  })

  it('rejects an invalid stored theme', () => {
    window.localStorage.setItem(
      THEME_STORAGE_KEY, 'unknown-theme'
    )

    expect(readTheme()).toBe(DEFAULT_THEME)
  })

  it('keeps the selector synchronized', () => {
    render(
      <ThemeProvider>
        <ThemeSwitcher />
        <ThemeSwitcher />
      </ThemeProvider>
    )

    const controls = screen.getAllByLabelText(
      'Tema visual'
    )

    fireEvent.change(controls[0], {
      target: { value: 'notebook-dark' },
    })

    expect(
      (controls[1] as HTMLSelectElement).value
    ).toBe('notebook-dark')
  })
})
