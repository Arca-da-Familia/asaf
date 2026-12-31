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
  'Devolução de R$ 80,00 pedida: o Financeiro foi avisado e confirma ao registrar o pagamento. Quem pediu não registra: tem de ser outra pessoa.'

const foiCancelado = () =>
  waitFor(() =>
    expect(api.atualizarStatusInscricao).toHaveBeenCalledWith(7, 'Cancelado'),
  )

async function cancelarInscrito(opcao = 'Cancelado') {
  const user = userEvent.setup()
  renderizar(<EventosPage />, '/eventos?evento=1&aba=inscritos')
  await screen.findByText('Pessoa Inventada')
  const situacao = screen
    .getAllByRole('combobox')
    .find((c) => c.textContent?.includes('Mudar a situação…'))
  await user.selectOptions(situacao!, opcao)
  return user
}

describe('o que a tela diz sobre o dinheiro do evento', () => {
  it('cancelar quem já pagou mostra o valor que entrou', async () => {
    api.atualizarStatusInscricao.mockResolvedValue({
      mensagem: 'Status atualizado.',
      status: 'Cancelado',
      aviso: AVISO,
    })
    await cancelarInscrito()
    await foiCancelado()
    expect(await screen.findByText(AVISO)).toHaveAttribute('role', 'status')
  })

  it('foi a ASAF que cancelou: a tela confirma, pede o motivo e só então manda', async () => {
    api.atualizarStatusInscricao.mockResolvedValue({
      mensagem: 'Status atualizado.',
      status: 'Cancelado',
      aviso: AVISO,
    })
    const user = await cancelarInscrito('Cancelado pela ASAF (devolve tudo)')
    const janela = await screen.findByRole('alertdialog')
    expect(janela).toHaveTextContent('Pessoa Inventada')
    expect(janela).toHaveTextContent('recebe de volta tudo o que já pagou')
    const confirmar = screen.getByRole('button', {
      name: 'Cancelar e devolver tudo',
    })
    await user.click(confirmar)
    expect(await screen.findByText(/Diga o motivo/)).toBeInTheDocument()
    expect(api.atualizarStatusInscricao).not.toHaveBeenCalled()
    await user.type(screen.getByLabelText('Motivo'), 'A sala alagou')
    await user.click(confirmar)
    await waitFor(() =>
      expect(api.atualizarStatusInscricao).toHaveBeenCalledWith(
        7,
        'Cancelado',
        'A sala alagou',
      ),
    )
    expect(await screen.findByText(AVISO)).toBeInTheDocument()
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
  })

  it('voltar atrás na pergunta não cancela nada', async () => {
    const user = await cancelarInscrito('Cancelado pela ASAF (devolve tudo)')
    await user.click(await screen.findByRole('button', { name: 'Voltar' }))
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(api.atualizarStatusInscricao).not.toHaveBeenCalled()
  })

  it('cancelar quem não pagou não mostra aviso nenhum', async () => {
    api.atualizarStatusInscricao.mockResolvedValue({
      mensagem: 'Status atualizado.',
      status: 'Cancelado',
      aviso: null,
    })
    await cancelarInscrito()
    await foiCancelado()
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
