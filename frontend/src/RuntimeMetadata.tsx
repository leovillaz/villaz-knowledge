import {
  createContext,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from 'react'

import {
  fetchRuntime,
  type RuntimeMetadata,
} from './apiV2'

const RuntimeContext =
  createContext<RuntimeMetadata | null>(null)

export function RuntimeProvider({
  children,
}: {
  children: ReactNode
}) {
  const [runtime, setRuntime] =
    useState<RuntimeMetadata | null>(null)

  useEffect(() => {
    const controller = new AbortController()

    fetchRuntime(controller.signal)
      .then(value => {
        if (!controller.signal.aborted) {
          setRuntime(value)
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setRuntime(null)
        }
      })

    return () => controller.abort()
  }, [])

  return (
    <RuntimeContext.Provider value={runtime}>
      {children}
    </RuntimeContext.Provider>
  )
}

export function useRuntime() {
  return useContext(RuntimeContext)
}

export function RuntimeLabel() {
  const runtime = useRuntime()

  const label = runtime?.environment === 'prd'
    ? 'Ambiente de produção'
    : runtime?.environment === 'dev'
      ? 'Ambiente de desenvolvimento'
      : 'Ambiente não identificado'

  return <>{'API v2 · ' + label}</>
}
