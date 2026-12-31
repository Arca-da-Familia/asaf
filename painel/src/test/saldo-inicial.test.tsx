import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { axe } from 'jest-axe'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import * as api from '@/lib/api'
import type { ContaFinanceira, PlanoDeContas } from '@/lib/api'
import { ContasFinanceirasPage } from '@/pages/ContasFinanceiras'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  listarContasFinanceiras: vi.fn(),
  listarPlanoContas: vi.fn(),
  lancarSaldoInicial: vi.fn(),
  estornarLancamento: vi.fn(),
}))

const ANO = new Date().getFullYear()
const CONTA: ContaFinanceira = {
  id_conta_financeira: 7,
  id_conta: 107,
  codigo_contabil: '1.1.2',
  descricao_conta: 'Banco de teste',
  tipo_conta_financeira: 'Conta Corrente',
  banco: null,
  agencia: null,
  numero_conta: null,
  ativo: true,
  saldo: 0,
  saldo_inicial: null,
}
const LANCADA: ContaFinanceira = {
  ...CONTA,
  saldo: 1250.4,
  saldo_inicial: {
    valor: 1250.4,
    data: `${ANO}-01-01`,
    id_lancamento: 33,
    numero_sequencial: 1,
  },
}
const doPlano = (
  id_conta: number,
  codigo_contabil: string,
  descricao_conta: string,
  tipo: string,
): PlanoDeContas => ({
  id_conta,
  codigo_contabil,
  descricao_conta,
  tipo,
  codigo_contabil_pai: null,
  sintetica: false,
})
let contas: ContaFinanceira[]

function desenhar() {
  return render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <MemoryRouter>
        <ContasFinanceirasPage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}
const abrir = async (u: ReturnType<typeof userEvent.setup>) =>
  u.click(
    await screen.findByRole('button', { name: /^Lançar saldo inicial: 1.1.2/ }),
  )
const janela = () => within(screen.getByRole('alertdialog'))

beforeEach(() => {
  vi.resetAllMocks()
  contas = [CONTA]
  vi.mocked(api.listarContasFinanceiras).mockImplementation(() =>
    Promise.resolve([...contas]),
  )
  vi.mocked(api.listarPlanoContas).mockResolvedValue([
    doPlano(1, '3.1', 'Patrimônio social', 'Patrimônio Líquido'),
    doPlano(2, '4.1', 'Doações', 'Receita'),
  ])
})

describe('Contas financeiras: saldo inicial', () => {
  it('confere antes de gravar, grava uma vez e passa a mostrar o saldo inicial', async () => {
    const u = userEvent.setup()
    vi.mocked(api.lancarSaldoInicial).mockImplementation(() => {
      contas = [LANCADA]
      return Promise.resolve({
        mensagem: 'ok',
        id_lancamento: 33,
        numero_sequencial: 1,
      })
    })
    desenhar()
    await abrir(u)
    await u.type(
      await janela().findByLabelText('Saldo inicial (R$)'),
      '1.250,40',
    )
    expect(
      janela().getByLabelText('Data de início dos lançamentos'),
    ).toHaveValue(`${ANO}-01-01`)
    expect(janela().getByLabelText('Conta de patrimônio')).toHaveValue('1')
    expect(
      janela().queryByRole('option', { name: /Doações/ }),
    ).not.toBeInTheDocument()
    await u.type(
      janela().getByLabelText('De onde vem este valor'),
      'Relatório de dezembro',
    )
    await u.click(janela().getByRole('button', { name: 'Conferir' }))
    expect(await janela().findByText('Confira antes de lançar')).toBeVisible()
    expect(janela().getByText(/1\.250,40/)).toBeVisible()
    expect(janela().getByText(`01/01/${ANO}`)).toBeVisible()
    expect(api.lancarSaldoInicial).not.toHaveBeenCalled()
    expect(await axe(document.body)).toHaveNoViolations()

    await u.click(
      janela().getByRole('button', { name: 'Lançar saldo inicial' }),
    )
    expect(api.lancarSaldoInicial).toHaveBeenCalledExactlyOnceWith(7, {
      valor: '1250.40',
      data: `${ANO}-01-01`,
      id_conta_patrimonio: 1,
      origem: 'Relatório de dezembro',
    })
    expect(await screen.findByText(/Saldo inicial: .*1\.250,40/)).toBeVisible()
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: /^Lançar saldo inicial/ }),
    ).not.toBeInTheDocument()
  })

  it('recusa valor negativo e data no futuro antes de conferir', async () => {
    const u = userEvent.setup()
    desenhar()
    await abrir(u)
    await u.type(await janela().findByLabelText('Saldo inicial (R$)'), '-10')
    const data = janela().getByLabelText('Data de início dos lançamentos')
    await u.clear(data)
    await u.type(data, `${ANO + 1}-01-01`)
    await u.click(janela().getByRole('button', { name: 'Conferir' }))
    expect(await janela().findByText(/maior que zero/)).toBeVisible()
    expect(janela().getByText('A data não pode estar no futuro.')).toBeVisible()
  })

  it('mostra a recusa do servidor e deixa voltar com o que foi digitado', async () => {
    const u = userEvent.setup()
    vi.mocked(api.lancarSaldoInicial).mockRejectedValue(
      new api.ApiError(409, 'Esta conta já tem saldo inicial.'),
    )
    desenhar()
    await abrir(u)
    await u.type(await janela().findByLabelText('Saldo inicial (R$)'), '50')
    await u.type(janela().getByLabelText('De onde vem este valor'), 'Extrato')
    await u.click(janela().getByRole('button', { name: 'Conferir' }))
    await u.click(
      await janela().findByRole('button', { name: 'Lançar saldo inicial' }),
    )
    expect(await janela().findByRole('alert')).toHaveTextContent(
      'já tem saldo inicial',
    )
    await u.click(janela().getByRole('button', { name: 'Voltar e corrigir' }))
    expect(janela().getByLabelText('Saldo inicial (R$)')).toHaveValue('50')
  })

  it('sem conta de patrimônio, diz onde cadastrar', async () => {
    const u = userEvent.setup()
    vi.mocked(api.listarPlanoContas).mockResolvedValue([
      doPlano(2, '4.1', 'Doações', 'Receita'),
    ])
    desenhar()
    await abrir(u)
    expect(
      await janela().findByRole('link', { name: 'Plano de contas' }),
    ).toHaveAttribute('href', '/financeiro/plano-contas')
  })

  it('corrige pelo estorno, com o motivo, e a conta volta a aceitar o saldo inicial', async () => {
    const u = userEvent.setup()
    contas = [LANCADA]
    vi.mocked(api.estornarLancamento).mockImplementation(() => {
      contas = [CONTA]
      return Promise.resolve({
        mensagem: 'ok',
        id_lancamento_estorno: 34,
        numero_sequencial: 2,
      })
    })
    desenhar()
    await u.click(
      await screen.findByRole('button', { name: /^Corrigir saldo inicial/ }),
    )
    expect(
      janela().getByText(
        /Só dá enquanto o primeiro mês desta conta não foi fechado na Conciliação/,
      ),
    ).toBeVisible()
    await u.type(janela().getByLabelText('Motivo da correção'), 'Valor trocado')
    await u.click(
      janela().getByRole('button', { name: 'Estornar para corrigir' }),
    )
    await waitFor(() =>
      expect(api.estornarLancamento).toHaveBeenCalledWith(33, 'Valor trocado'),
    )
    expect(
      await screen.findByRole('button', { name: /^Lançar saldo inicial/ }),
    ).toBeVisible()
  })
})
