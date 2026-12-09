/** Silhuetas ortogonais desenhadas na mesma grade de 16 × 16. */
const paths = {
  knowledge: 'M4 2h3v1h2V2h3v2h2v3h1v4h-2v2h-2v2H9v-2H7v2H5v-2H3v-2H1V7h1V4h2z M5 4v2H3v2h3v2H3v1h2v2h1v-2h1V4z M9 4v7h1v2h1v-2h2v-1h-3V8h3V6h-2V4z',
  home: 'M7 1h2v2h2v2h2v2h2v2h-2v6H3V9H1V7h2V5h2V3h2z M7 5v2H5v6h2v-3h2v3h2V7H9V5z',
  workspace: 'M1 3h6v2h8v9H1z M3 5v2h10v5H3z',
  page: 'M3 1h7v2h2v2h1v10H3z M5 3v10h6V7H8V3z M6 8h4v1H6z M6 10h4v1H6z',
  conversation: 'M1 2h14v10H7v2H5v1H3v-3H1z M3 4v6h2v2h1v-2h7V4z M5 6h6v2H5z',
  projects: 'M1 2h14v12H1z M3 4v8h10V4z M4 5h2v5H4z M7 5h2v3H7z M10 5h2v5h-2z',
  search: 'M3 1h7v2h2v7h-1v1h2v2h2v2h-3v-2h-2v-2H3V9H1V3h2z M4 3v2H3v3h1v1h5V8h1V5H9V3z',
  tag: 'M7 1h8v8h-2v2h-2v2H9v2H7v-2H5v-2H3V9H1V7h2V5h2V3h2z M8 3v2H6v2H4v2h2v2h2v2h1v-2h2V9h2V3z M10 4h2v2h-2z',
  history: 'M5 1h7v2h2v3h1v5h-2v2h-2v2H5v-2h6v-2h2V6h-1V3H5v2H3v1h3v2H1V3h2v1h2z M7 4h2v4h3v2H7z',
  reference: 'M9 1h5v1h1v5h-2v2h-2V7h2V3H9v2H7V3h2z M7 6h3v2H8v2H6V8h1z M3 7h2v2H3v4h4v-2h2v2H7v2H2v-1H1V9h2z',
  archive: 'M1 2h14v5h-1v8H2V7H1z M3 4v1h10V4z M4 7v6h8V7z M6 8h4v2H6z',
  trash: 'M6 1h4v2h5v2h-2v10H3V5H1V3h5z M5 5v8h6V5z M6 6h1v6H6z M9 6h1v6H9z',
  users: 'M3 2h5v6H3z M5 4v2h1V4z M9 3h4v5H9z M11 5v1h1V5z M2 9h7v2h1v4H1v-4h1z M4 11v2h4v-2z M10 9h4v2h1v4h-4v-2h2v-2h-3z',
  admin: 'M1 2h14v4H1z M3 4h2v1H3z M1 7h14v4H1z M3 9h2v1H3z M1 12h14v3H1z M3 13h2v1H3z',
  security: 'M6 1h4v1h3v1h2v7h-2v2h-2v2H9v1H7v-1H5v-2H3v-2H1V3h2V2h3z M6 3v1H3v6h2v2h2v1h2v-1h2v-2h2V4h-3V3z M5 7h2v2h2V7h2v2H9v2H7V9H5z',
  caution: 'M7 1h2v2h1v2h1v2h1v2h1v2h1v2h1v2H1v-2h1v-2h1V9h1V7h1V5h1V3h1z M7 6v4h2V6z M7 11v2h2v-2z',
  settings: 'M6 1h4v2h2v1h2v2h1v4h-1v2h-2v1h-2v2H6v-2H4v-1H2v-2H1V6h1V4h2V3h2z M6 5v1H5v4h1v1h4v-1h1V6h-1V5z',
  light: 'M7 0h2v3H7z M7 13h2v3H7z M0 7h3v2H0z M13 7h3v2h-3z M2 2h2v2H2z M12 2h2v2h-2z M2 12h2v2H2z M12 12h2v2h-2z M5 4h6v1h1v6h-1v1H5v-1H4V5h1z M6 6v4h4V6z',
  dark: 'M6 1h4v2H8v2H7v4h2v2h4V9h2v3h-2v2h-2v1H5v-1H3v-2H1V6h1V4h2V2h2z M5 4v2H3v6h2v1h6v-1H8v-1H6V9H5z',
  cyber: 'M6 1h6v3h-2v3h4v2h-2v2h-2v2H8v2H5v-3h1V9H2V7h2V4h2z',
  expand: 'M3 5h2v2h2v2h2V7h2V5h2v2h-2v2H9v2H7V9H5V7H3z',
  expandRight: 'M5 3h2v2h2v2h2v2H9v2H7v2H5v-2h2V9h2V7H7V5H5z',
  sidebar: 'M1 2h14v12H1z M3 4v8h3V4z M8 4v8h5V4z',
  add: 'M7 2h2v5h5v2H9v5H7V9H2V7h5z',
} as const

export type PixelIconName = keyof typeof paths

const illustrations: Partial<Record<PixelIconName, [string, string, string]>> = {
  knowledge: [
    'M4 1h3v1h2V1h3v2h2v2h1v6h-1v2h-2v2H9v-1H7v1H4v-2H2v-2H1V5h1V3h2z',
    'M4 3h3v2H5v2H3V6h1z M3 8h3v1H5v1h2v3H5v-2H3z',
    'M9 3h3v3h1v2h-2V6H9z M9 8h1v2h2V9h1v2h-2v2H9z',
  ],
  home: [paths.home, 'M5 8h2v2H5z M9 8h2v2H9z', 'M7 11h2v3H7z'],
  workspace: [paths.workspace, 'M3 7h10v2H3z', 'M3 9h10v3H3z'],
  projects: [
    'M2 1h12v2h1v10h-2v2H1V3h1z',
    'M3 4h2v7H3z M6 6h2v5H6z M9 4h3v7H9z',
    'M3 12h9v1H3z M10 5h1v2h-1z',
  ],
  page: [paths.page, 'M5 3h3v4h3v1H5z', 'M6 8h4v1H6z M6 10h4v1H6z'],
  conversation: [paths.conversation, 'M3 4h10v2H3z M5 8h5v1H5z', 'M5 6h6v2H5z'],
  admin: [
    'M1 1h14v4H1z M1 6h14v4H1z M1 11h14v4H1z',
    'M3 2h2v2H3z M3 7h2v2H3z M3 12h2v2H3z',
    'M8 2h5v1H8z M8 7h5v1H8z M8 12h5v1H8z',
  ],
  settings: [paths.settings, 'M6 3h4v1H6z M3 6h1v4H3z', 'M12 6h1v4h-1z M6 12h4v1H6z'],
  reference: [paths.reference, 'M9 1h5v1h1v5h-2V3H9z', 'M2 12h5v2H2z'],
  history: [paths.history, 'M5 1h7v2H5z M11 12h2v1h-2z', 'M7 4h2v4h3v2H7z'],
  users: [paths.users, 'M5 4h1v2H5z M4 11h4v2H4z', 'M11 5h1v1h-1z M11 11h2v2h-2z'],
}

export default function PixelIcon({
  name,
  size = 16,
  illustrated = false,
}: {
  name: PixelIconName
  size?: number
  illustrated?: boolean
}) {
  const layers = illustrated ? illustrations[name] : undefined
  return (
    <svg className="pixel-icon" viewBox="0 0 16 16" width={size} height={size}
      aria-hidden="true" focusable="false" fill="currentColor">
      <path d={layers?.[0] ?? paths[name]} fillRule="evenodd" />
      {layers && <>
        <path className="pixel-cyan" d={layers[1]} />
        <path className="pixel-blue" d={layers[2]} />
      </>}
    </svg>
  )
}
