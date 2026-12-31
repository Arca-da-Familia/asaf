import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { TrocaDoPresidente } from '@/components/mandatos/TrocaDoPresidente'
import * as api from '@/lib/api'

// Resposta do Presidente (30/12/2026): a troca do Presidente é feita por duas pessoas, e a segunda confirma com a senha dela.
vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  obterTrocaDoPresidente: vi.fn(),
  confirmarTrocaDoPresidente: vi.fn(),
  recusarTrocaDoPresidente: vi.fn(),
  cancelarTrocaDoPresidente: vi.fn(),
}))

const TROCA: api.TrocaDoPresidente = {
  id_troca: 7,
  motivo: 'Renúncia',
  forma: 'INTERINO',
  referencia_ato: 'Ata nº 9',
  pedida_em: '2026-12-31T13:00:00',
  quem_sai: 'Ana de Teste',
  quem_assume: 'Bruno de Teste',
  quem_pediu: 'Carla de Teste',
  data_inicio: null,
  data_fim_previsto: null,
  id_mandato_da_declaracao: null,
  confirmam: [{ nome: 'Daniel de Teste', a_partir_de: null }],
  confirmar_ate: '2027-01-30',
  pode_confirmar: true,
  pode_recusar: true,
  pode_cancelar: false,
}

function abrir(troca: Partial<api.TrocaDoPresidente> | null = {}) {
  vi.mocked(api.obterTrocaDoPresidente).mockResolvedValueOnce({
    troca: troca && { ...TROCA, ...troca },
  })
  vi.mocked(api.obterTrocaDoPresidente).mockResolvedValue({ troca: null })
  render(
    <QueryClientProvider client={new QueryClient()}>
      <TrocaDoPresidente />
    </QueryClientProvider>,
  )
}
const botoes = async () =>
  within(
    await screen.findByRole('region', { name: 'Troca do Presidente à espera' }),
  )
    .getAllByRole('button')
    .map((b) => b.textContent)

beforeEach(() => vi.resetAllMocks())

describe('a troca do Presidente em duas pessoas', () => {
  it('diz quem pode confirmar, desde quando e até que dia', async () => {
    abrir({
      confirmam: [
        { nome: 'Daniel de Teste', a_partir_de: null },
        { nome: 'Elisa de Teste', a_partir_de: '2027-01-20T13:00:00' },
      ],
    })
    expect(
      await screen.findByText(
        'Daniel de Teste, Elisa de Teste (a partir de 20/01/2027)',
      ),
    ).toBeInTheDocument()
    expect(screen.getByText('30/01/2027')).toBeInTheDocument()
  })

  it('sem ninguém que possa confirmar, diz o que fazer', async () => {
    abrir({ confirmam: [], pode_cancelar: true })
    expect(
      await screen.findByText('Ninguém agora: cancele e peça de novo'),
    ).toBeInTheDocument()
  })

  it('sem troca à espera, ou para quem não pode vê-la, nada aparece', async () => {
    abrir(null)
    await waitFor(() => expect(api.obterTrocaDoPresidente).toHaveBeenCalled())
    expect(screen.queryByRole('region')).toBeNull()
  })

  it('cada um só vê os botões do que pode fazer', async () => {
    abrir()
    expect(await botoes()).toEqual(['Confirmar a troca', 'Recusar'])
  })

  it('quem pediu só vê o cancelamento', async () => {
    abrir({ pode_confirmar: false, pode_recusar: false, pode_cancelar: true })
    expect(await botoes()).toEqual(['Cancelar o pedido'])
  })

  it('confirma com a senha e diz quem é o Presidente', async () => {
    vi.mocked(api.confirmarTrocaDoPresidente).mockResolvedValue({
      foto_apagada: false,
      quem_assumiu: {
        nome: 'Bruno de Teste',
        data_inicio: '2026-12-31T00:00:00',
        data_fim_previsto: '2030-01-15T00:00:00',
      } as api.Mandato & { nome: string },
    })
    const usuario = userEvent.setup()
    abrir()
    await usuario.click(
      await screen.findByRole('button', { name: 'Confirmar a troca' }),
    )
    const dialogo = within(screen.getByRole('alertdialog'))
    await usuario.click(
      dialogo.getByRole('button', { name: 'Confirmar a troca' }),
    )
    expect(await dialogo.findByText('Digite a sua senha.')).toBeVisible()
    expect(api.confirmarTrocaDoPresidente).not.toHaveBeenCalled()
    await usuario.type(dialogo.getByLabelText('A sua senha'), 'SenhaDeTeste1')
    await usuario.click(
      dialogo.getByRole('button', { name: 'Confirmar a troca' }),
    )
    expect(
      await screen.findByText(
        'Troca confirmada: Bruno de Teste é Presidente a partir de 31/12/2026, com mandato até 15/01/2030.',
      ),
    ).toBeVisible()
    expect(api.confirmarTrocaDoPresidente).toHaveBeenCalledWith(
      7,
      'SenhaDeTeste1',
    )
    await waitFor(() => expect(screen.queryByRole('region')).toBeNull())
  })

  it('a senha errada fica no diálogo, com a mensagem do servidor', async () => {
    vi.mocked(api.confirmarTrocaDoPresidente).mockRejectedValue(
      new Error('Senha incorreta.'),
    )
    const usuario = userEvent.setup()
    abrir()
    await usuario.click(
      await screen.findByRole('button', { name: 'Confirmar a troca' }),
    )
    const dialogo = within(screen.getByRole('alertdialog'))
    await usuario.type(dialogo.getByLabelText('A sua senha'), 'errada{Enter}')
    expect(await dialogo.findByText('Senha incorreta.')).toBeVisible()
  })

  it('a recusa pede o motivo', async () => {
    vi.mocked(api.recusarTrocaDoPresidente).mockResolvedValue({
      mensagem: 'Troca recusada. Nada mudou nos mandatos.',
    })
    const usuario = userEvent.setup()
    abrir()
    await usuario.click(await screen.findByRole('button', { name: 'Recusar' }))
    const dialogo = within(screen.getByRole('alertdialog'))
    await usuario.type(
      dialogo.getByLabelText('Motivo da recusa'),
      'Falta a ata assinada',
    )
    await usuario.click(
      dialogo.getByRole('button', { name: 'Recusar a troca' }),
    )
    expect(await screen.findByText(/Troca recusada/)).toBeVisible()
    expect(api.recusarTrocaDoPresidente).toHaveBeenCalledWith(
      7,
      'Falta a ata assinada',
    )
  })
})
