import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { EventosPage } from '@/pages/Eventos'

import {
  evento,
  renderizar,
  simularRedeSemResposta,
} from './fabricas-despertai'

// Correções de 12/2026 no dinheiro dos eventos: a tela repassa o que o servidor avisa sobre a cobrança (o valor já pago por quem é cancelado aqui,
// a cobrança que mudou com a isenção e o preço que a edição nova herdou).

vi.mock('@/lib/use-me', () => ({
  useMe: () => ({ data: { permissoes: ['projetos'] }, isLoading: false }),
}))

const api = vi.hoisted(() => ({
  listarEventos: vi.fn(),
  listarProjetos: vi.fn(),
  listarOpcoesCatalogo: vi.fn(),
  listarEspacos: vi.fn(),
  listarAssociados: vi.fn(),
  listarFotosDoEvento: vi.fn(),
  listarInscricoesDoContexto: vi.fn(),
  atualizarStatusInscricao: vi.fn(),
  criarIsencaoTaxaEvento: vi.fn(),
  apiFetchBlob: vi.fn(),
}))
vi.mock('@/lib/api', async (original) => ({
  ...(await original<typeof import('@/lib/api')>()),
  ...api,
}))

beforeEach(() => {
  vi.clearAllMocks()
  simularRedeSemResposta()
  api.listarEventos.mockResolvedValue([evento({ id_evento: 1 })])
  api.listarProjetos.mockResolvedValue([])
  api.listarOpcoesCatalogo.mockResolvedValue([
    { codigo: 'OUTRO', rotulo: 'Outro motivo' },
  ])
  api.listarEspacos.mockResolvedValue([])
  api.listarAssociados.mockResolvedValue([])
  api.listarFotosDoEvento.mockResolvedValue([])
  api.listarInscricoesDoContexto.mockResolvedValue([
    {
      id_inscricao: 7,
      id_pessoa: 3,
      nome_pessoa: 'Pessoa Inventada',
      status: 'Confirmado',
      id_titulo_cobranca: 9,
      data_inscricao: '2026-12-01T12:00:00',
    },
  ])
})

const AVISO =
  'Devolução de R$ 80,00 pedida: o Financeiro foi avisado e confirma ao registrar o pagamento.'

async function cancelarInscrito(opcao = 'Cancelado') {
  const user = userEvent.setup()
  renderizar(<EventosPage />, '/eventos?evento=1&aba=inscritos')
  await screen.findByText('Pessoa Inventada')
  const situacao = screen
    .getAllByRole('combobox')
    .find((c) => c.textContent?.includes('Mudar a situação…'))
  await user.selectOptions(situacao!, opcao)
  await waitFor(() =>
    expect(api.atualizarStatusInscricao).toHaveBeenCalledWith(
      7,
      'Cancelado',
      ...(opcao === 'Cancelado' ? [] : [true]),
    ),
  )
}

describe('o que a tela diz sobre o dinheiro do evento', () => {
  it('cancelar quem já pagou mostra o valor que entrou', async () => {
    api.atualizarStatusInscricao.mockResolvedValue({
      mensagem: 'Status atualizado.',
      status: 'Cancelado',
      aviso: AVISO,
    })
    await cancelarInscrito()
    expect(await screen.findByText(AVISO)).toHaveAttribute('role', 'status')
  })

  it('foi a ASAF que cancelou: o servidor recebe a marca para devolver tudo', async () => {
    api.atualizarStatusInscricao.mockResolvedValue({
      mensagem: 'Status atualizado.',
      status: 'Cancelado',
      aviso: AVISO,
    })
    await cancelarInscrito('Cancelado pela ASAF (devolve tudo)')
  })

  it('cancelar quem não pagou não mostra aviso nenhum', async () => {
    api.atualizarStatusInscricao.mockResolvedValue({
      mensagem: 'Status atualizado.',
      status: 'Cancelado',
      aviso: null,
    })
    await cancelarInscrito()
    expect(screen.queryByText(/já pagou/)).not.toBeInTheDocument()
  })

  it('a isenção mostra o que mudou na cobrança', async () => {
    const mensagem =
      'Isenção concedida. A cobrança desta pessoa passou para R$ 40,00.'
    api.criarIsencaoTaxaEvento.mockResolvedValue({ mensagem, id_isencao: 1 })
    const user = userEvent.setup()
    renderizar(<EventosPage />, '/eventos?evento=1&aba=pagamento')
    await user.type(
      await screen.findByPlaceholderText('ou número da pessoa (avançado)'),
      '3',
    )
    await screen.findAllByRole('option', { name: 'Outro motivo' })
    const motivo = screen
      .getAllByRole('combobox')
      .find((c) => c.textContent?.includes('Motivo…'))
    await user.selectOptions(motivo!, 'OUTRO')
    await user.click(screen.getByRole('button', { name: 'Conceder isenção' }))
    expect(await screen.findByText(mensagem)).toBeInTheDocument()
  })
})
