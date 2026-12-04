import React from 'react'
import { createRoot } from 'react-dom/client'

import '@fontsource/josefin-sans/500.css'
import '@fontsource/josefin-sans/700.css'
import '@fontsource/quicksand/400.css'
import '@fontsource/quicksand/600.css'
import '@fontsource/quicksand/700.css'
import '@fontsource/jetbrains-mono/400.css'

import Authentication from './AuthenticationEntry'
import './styles.css'

createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <Authentication />
  </React.StrictMode>,
)
