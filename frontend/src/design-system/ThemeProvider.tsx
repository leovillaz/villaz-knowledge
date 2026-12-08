import {
  createContext,
  useContext,
  useLayoutEffect,
  useState,
  type ReactNode,
} from 'react'

export const THEMES = [
  'notebook-light',
  'notebook-dark',
  'villaz-cyber',
] as const

export type Theme = typeof THEMES[number]

export const DEFAULT_THEME: Theme = 'notebook-light'
export const THEME_STORAGE_KEY = 'villaz.knowledge.theme'

export function isTheme(value: unknown): value is Theme {
  return THEMES.some(theme => theme === value)
}

export function readTheme(): Theme {
  try {
    const value = window.localStorage.getItem(
      THEME_STORAGE_KEY
    )
    return isTheme(value) ? value : DEFAULT_THEME
  } catch {
    return DEFAULT_THEME
  }
}

export function applyTheme(theme: Theme) {
  document.documentElement.dataset.theme = theme
}

type ThemeContextValue = {
  theme: Theme
  setTheme: (theme: Theme) => void
}

const ThemeContext = createContext<ThemeContextValue | null>(
  null
)

export function ThemeProvider({
  children,
}: {
  children: ReactNode
}) {
  const [theme, setTheme] = useState<Theme>(readTheme)

  useLayoutEffect(() => {
    applyTheme(theme)

    try {
      window.localStorage.setItem(
        THEME_STORAGE_KEY, theme
      )
    } catch {
      // O tema continua funcional sem armazenamento.
    }
  }, [theme])

  return (
    <ThemeContext.Provider value={{theme, setTheme}}>
      {children}
    </ThemeContext.Provider>
  )
}

export function useTheme() {
  return useContext(ThemeContext)
}
