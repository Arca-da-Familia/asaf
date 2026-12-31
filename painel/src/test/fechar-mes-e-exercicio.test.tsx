import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { axe } from 'jest-axe'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import * as api from '@/lib/api'
import { ConciliacaoPage } from '@/pages/Conciliacao'
import { ExerciciosPage } from '@/pages/Exercicios'

// Fechar o mês e fechar o exercício travam lançamentos e hoje não têm volta pelo sistema: só fecham depois de acabar (decisão do Presidente,
// 30/12/2026). A tela propõe o mês que já acabou, e o ano que corre nem tem o botão.
vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  listarExercicios: vi.fn(),
  abrirExercicio: vi.fn(),
  fecharExercicio: vi.fn(),
  listarContasFinanceiras: vi.fn(),
  listarFechamentosMensais: vi.fn(),
  fecharMes: vi.fn(),
  prazoDoFechamento: vi.fn(),
}))

function montar(tela: React.ReactNode) {
  const cliente = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={cliente}>
      <MemoryRouter>{tela}</MemoryRouter>
    </QueryClientProvider>,
  )
}

function hojeE(iso: string) {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date(`${iso}T12:00:00`))
}

beforeEach(() => {
  vi.clearAllMocks()
  hojeE('2027-01-05')
})
afterEach(() => vi.useRealTimers())

describe('Conciliação: fechar o mês', () => {
  beforeEach(() => {
    vi.mocked(api.listarContasFinanceiras).mockResolvedValue([
      {
        id_conta_financeira: 7,
        codigo_contabil: '1.1.02',
        descricao_conta: 'Banco de teste',
      },
    ] as never)
    vi.mocked(api.listarFechamentosMensais).mockResolvedValue([])
    vi.mocked(api.fecharMes).mockResolvedValue({} as never)
    vi.mocked(api.prazoDoFechamento).mockResolvedValue({ dia: 15 })
  })

  it('diz a partir de quando o mês fecha, também na virada do ano', async () => {
    montar(<ConciliacaoPage />)
    expect(
      await screen.findByText(/a partir do dia 15 do mês seguinte/),
    ).toHaveTextContent('12/2026 fecha a partir de 15/01/2027')
  })

  async function preencher(competencia?: string) {
    const u = userEvent.setup()
    montar(<ConciliacaoPage />)
    await screen.findByRole('option', { name: /Banco de teste/ })
    await u.selectOptions(screen.getByRole('combobox'), '7')
    const campo = screen.getByPlaceholderText('AAAA-MM')
    if (competencia) {
      await u.clear(campo)
      await u.type(campo, competencia)
    }
    await u.click(screen.getByRole('button', { name: 'Fechar mês' }))
    return u
  }

  it('propõe o último mês encerrado, também na virada do ano, e ele fecha sem pergunta', async () => {
    await preencher()
    await waitFor(() =>
      expect(api.fecharMes).toHaveBeenCalledWith({
        competencia: '2026-12',
        id_conta_financeira: 7,
        saldo_extrato_bancario: 0,
      }),
    )
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
  })

  it('a recusa do servidor (o mês que ainda não acabou) aparece no formulário, sem pergunta no meio', async () => {
    vi.mocked(api.fecharMes).mockRejectedValue(
      new api.ApiError(400, 'A competência 2027-01 ainda não acabou'),
    )
    await preencher('2027-01')
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'A competência 2027-01 ainda não acabou',
    )
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
  })
})

describe('Exercícios contábeis', () => {
  const exercicio = (id: number, ano: number, status = 'Aberto') => ({
    id_exercicio: id,
    ano,
    status,
    data_abertura: `${ano}-01-01T12:00:00`,
    data_fechamento: status === 'Aberto' ? null : `${ano + 1}-01-20T12:00:00`,
  })
  const cartao = (ano: number) =>
    screen.getByText(new RegExp(`Exercício ${ano}`)).closest('div.border')!
  const clicarFechar = async (ano: number) => {
    const u = userEvent.setup()
    montar(<ExerciciosPage />)
    await screen.findByText(new RegExp(`Exercício ${ano}`))
    await u.click(
      within(cartao(ano) as HTMLElement).getByRole('button', {
        name: 'Fechar',
      }),
    )
    return u
  }

  beforeEach(() => {
    vi.mocked(api.listarExercicios).mockResolvedValue([
      exercicio(3, 2027),
      exercicio(2, 2026),
      exercicio(1, 2025, 'Fechado'),
    ])
    vi.mocked(api.fecharExercicio).mockResolvedValue({} as never)
  })

  it('só o aberto de um ano que já acabou tem o botão de fechar; o do ano que corre diz quando', async () => {
    montar(<ExerciciosPage />)
    await screen.findByText(/Exercício 2025/)
    expect(screen.getAllByRole('button', { name: 'Fechar' })).toHaveLength(1)
    expect(
      within(cartao(2026) as HTMLElement).getByRole('button', {
        name: 'Fechar',
      }),
    ).toBeEnabled()
    expect(cartao(2027)).toHaveTextContent('Fecha depois de 31/12/2027')
    expect(cartao(2025)).not.toHaveTextContent('Fecha depois')
  })

  it('pergunta com o ano e a consequência; cancelar não fecha; confirmar fecha o exercício daquele cartão', async () => {
    const u = await clicarFechar(2026)
    const janela = await screen.findByRole('alertdialog', {
      name: 'Fechar o exercício de 2026?',
    })
    expect(janela).toHaveTextContent(
      'Nenhum lançamento com data de 2026 será mais aceito',
    )
    expect(janela).toHaveTextContent('não dá para reabrir')
    expect(await axe(janela)).toHaveNoViolations()
    await u.click(within(janela).getByRole('button', { name: 'Cancelar' }))
    expect(api.fecharExercicio).not.toHaveBeenCalled()

    await u.click(
      within(cartao(2026) as HTMLElement).getByRole('button', {
        name: 'Fechar',
      }),
    )
    await u.click(
      await screen.findByRole('button', { name: 'Fechar o exercício de 2026' }),
    )
    await waitFor(() => expect(api.fecharExercicio).toHaveBeenCalledWith(2))
    await waitFor(() =>
      expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument(),
    )
  })

  it('a recusa do servidor aparece na tela, com a pergunta fechada', async () => {
    vi.mocked(api.fecharExercicio).mockRejectedValue(
      new api.ApiError(400, 'Este exercício já está fechado.'),
    )
    const u = await clicarFechar(2026)
    await u.click(
      await screen.findByRole('button', { name: 'Fechar o exercício de 2026' }),
    )
    expect(
      await screen.findByText('Este exercício já está fechado.'),
    ).toBeInTheDocument()
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
  })
})
