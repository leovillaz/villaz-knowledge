import {
  afterEach,
  describe,
  expect,
  it,
  vi,
} from 'vitest'

import {
  cleanup,
  render,
  screen,
} from '@testing-library/react'

import { fetchRuntime } from './apiV2'

import {
  RuntimeLabel,
  RuntimeProvider,
  useRuntime,
} from './RuntimeMetadata'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

function response(value: unknown) {
  return new Response(JSON.stringify(value), {
    status: 200,
    headers: {'Content-Type': 'application/json'},
  })
}

function MetadataView() {
  const runtime = useRuntime()

  return (
    <>
      <RuntimeLabel/>
      <span>
        {runtime?.environment ?? 'indisponível'}
        {' / '}
        {runtime?.schema_version ?? '—'}
      </span>
    </>
  )
}

describe('Runtime metadata v2', () => {
  it('identifica PRD e schema definitivo', async () => {
    const fetch = vi.fn().mockResolvedValue(
      response({
        environment: 'prd',
        schema_version: 6,
      }),
    )

    vi.stubGlobal('fetch', fetch)

    render(
      <RuntimeProvider>
        <MetadataView/>
      </RuntimeProvider>
    )

    await screen.findByText('prd / 6')
    await screen.findByText('API v2 · Ambiente de produção')

    expect(fetch.mock.calls[0][0])
      .toBe('/api/v2/runtime')

    expect(fetch.mock.calls[0][1].cache)
      .toBe('no-store')

    expect(fetch.mock.calls[0][1].method)
      .toBe('GET')
  })

  it('preserva identificacao real do DEV', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        response({
          environment: 'dev',
          schema_version: 6005,
        }),
      ),
    )

    render(
      <RuntimeProvider>
        <MetadataView/>
      </RuntimeProvider>
    )

    await screen.findByText('dev / 6005')
    await screen.findByText(
      'API v2 · Ambiente de desenvolvimento'
    )
  })

  it('rejeita identidade PRD incompatível', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        response({
          environment: 'prd',
          schema_version: 6005,
        }),
      ),
    )

    await expect(fetchRuntime()).rejects.toThrow(
      'Metadados de ambiente inválidos.'
    )
  })

  it('não inventa um ambiente sem metadados', () => {
    render(<MetadataView/>)

    expect(
      screen.getByText('indisponível / —')
    ).toBeTruthy()

    expect(
      screen.getByText('API v2 · Ambiente não identificado')
    ).toBeTruthy()
  })
})
