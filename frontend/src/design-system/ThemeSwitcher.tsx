import PixelIcon, { type PixelIconName } from './PixelIcon'
import { isTheme, THEMES, useTheme, type Theme } from './ThemeProvider'

const options: Record<Theme, { label: string; icon: PixelIconName }> = {
  'notebook-light': { label: 'Notebook Light', icon: 'light' },
  'notebook-dark': { label: 'Notebook Dark', icon: 'dark' },
  'villaz-cyber': { label: 'VillaZ Cyber', icon: 'cyber' },
}

export default function ThemeSwitcher() {
  const context = useTheme()

  if (!context) return null

  return (
    <label className="theme-switcher">
      <PixelIcon name={options[context.theme].icon} />
      <select
        aria-label="Tema visual"
        value={context.theme}
        onChange={event => {
          const value = event.target.value
          if (isTheme(value)) context.setTheme(value)
        }}
      >
        {THEMES.map(theme => (
          <option key={theme} value={theme}>{options[theme].label}</option>
        ))}
      </select>
    </label>
  )
}
