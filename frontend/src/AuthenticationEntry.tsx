/// <reference types="vite/client" />

import Authentication from './Authentication'
import AuthenticationV2 from './AuthenticationV2'
import { RuntimeProvider } from './RuntimeMetadata'

export default function AuthenticationEntry() {
  return import.meta.env.VITE_VILLAZ_API_VERSION === '2'
    ? (
      <RuntimeProvider>
        <AuthenticationV2/>
      </RuntimeProvider>
    )
    : <Authentication/>
}
