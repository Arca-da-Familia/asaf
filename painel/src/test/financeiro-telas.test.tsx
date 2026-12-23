import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { axe } from 'jest-axe'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import * as api from '@/lib/api'
import { DocumentosEmitidosPage } from '@/pages/DocumentosEmitidos'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  me: vi.fn(),
  listarDocumentosEmitidosPagina: vi.fn(),
  listarEventos: vi.fn(),
}))

function desenhar(pagina: React.ReactNode) {
  const cliente = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(
    <QueryClientProvider client={cliente}>
      <MemoryRouter>{pagina}</MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
})

describe('Documentos emitidos', () => {
  const documento = {
    id_documento: 7,
    id_template: 2,
    nome_template: 'Certificado de participação',
    numero_sequencial: 12,
    contexto_tipo: 'Evento',
    id_contexto: 5,
    titulo_contexto: 'Oficina de Teste',
    id_pessoa: 9,
    nome_pessoa: 'Maria de Teste',
    caminho_arquivo: '/uploads/documentos/abc123.pdf',
    emitida_em: '2026-10-06T15:20:00',
  }

  beforeEach(() => {
    vi.mocked(api.listarEventos).mockResolvedValue([
      { id_evento: 5, titulo: 'Oficina de Teste' } as Awaited<
        ReturnType<typeof api.listarEventos>
      >[number],
    ])
    // v9.2c: a lista vem paginada do servidor (os itens e o total)
    vi.mocked(api.listarDocumentosEmitidosPagina).mockResolvedValue({
      itens: [documento],
      total: 1,
    })
  })

  it('lista número, modelo, pessoa, evento e abre o PDF; passa no axe', async () => {
    const { container } = desenhar(<DocumentosEmitidosPage />)
    expect(
      await screen.findByText(/Nº 12 · Certificado de participação/),
    ).toBeInTheDocument()
    expect(
      screen.getByText(/Maria de Teste · Oficina de Teste/),
    ).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Abrir o PDF' })).toHaveAttribute(
      'href',
      expect.stringContaining('/uploads/documentos/abc123.pdf'),
    )
    expect(await axe(container)).toHaveNoViolations()
  })

  it('filtra por evento (refaz a consulta com o evento escolhido)', async () => {
    const u = userEvent.setup()
    desenhar(<DocumentosEmitidosPage />)
    await screen.findByText(/Nº 12/)
    await u.selectOptions(screen.getByLabelText('Evento'), '5')
    await waitFor(() =>
      expect(api.listarDocumentosEmitidosPagina).toHaveBeenLastCalledWith(
        { contexto_tipo: 'Evento', id_contexto: 5 },
        1,
        25,
      ),
    )
  })

  it('sem nada emitido, diz isso', async () => {
    vi.mocked(api.listarDocumentosEmitidosPagina).mockResolvedValue({
      itens: [],
      total: 0,
    })
    desenhar(<DocumentosEmitidosPage />)
    expect(
      await screen.findByText('Nenhum documento emitido'),
    ).toBeInTheDocument()
  })
})
