/// <reference types="vite/client" />

import Authentication from './Authentication'
import AuthenticationV2 from './AuthenticationV2'

export default function AuthenticationEntry() {
  return import.meta.env.VITE_VILLAZ_API_VERSION === '2'
    ? <AuthenticationV2/>
    : <Authentication/>
}
