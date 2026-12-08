import {
  isTheme,
  useTheme,
} from './ThemeProvider'

export default function ThemeSwitcher() {
  const context = useTheme()

  if (!context) return null

  return (
    <label className="theme-switcher">
      <span>Tema</span>
      <select
        aria-label="Tema visual"
        value={context.theme}
        onChange={event => {
          const value = event.target.value
          if (isTheme(value)) {
            context.setTheme(value)
          }
        }}
      >
        <option value="notebook-light">
          Notebook Light
        </option>
        <option value="notebook-dark">
          Notebook Dark
        </option>
        <option value="villaz-cyber">
          VillaZ Cyber
        </option>
      </select>
    </label>
  )
}
