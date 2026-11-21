import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { axe } from 'jest-axe'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import * as api from '@/lib/api'
import { AJUDA, ajudaDaTela } from '@/lib/ajuda'
import { RelatoriosPage } from '@/pages/Relatorios'

// v9.6c: as 7 tabelas de antes ficam em /financeiro/relatorios/tabela/<relatório>; o "Ver a tabela" de cada gráfico chega com o período e a conta
vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  me: vi.fn(),
  obterBalancete: vi.fn(),
  obterReceitasDespesas: vi.fn(),
  obterReceitasDespesasPorCentroCusto: vi.fn(),
  obterRelatorioInadimplencia: vi.fn(),
  listarContasFinanceiras: vi.fn(),
  obterExtratoContaFinanceira: vi.fn(),
  obterRelatorioPorProjeto: vi.fn(),
  listarPrestacoesDeContas: vi.fn(),
  obterPadroesSuspeitos: vi.fn(),
}))

function Endereco() {
  const local = useLocation()
  return <p data-testid="endereco">{`${local.pathname}${local.search}`}</p>
}

function desenhar(endereco: string) {
  vi.mocked(api.me).mockResolvedValue({
    id_usuario: 7,
    id_associado: 1,
    nome_completo: 'Quem Olha',
    email: 'a@b.c',
    nivel: 'Tesoureiro',
    mfa_ativado: false,
    mfa_obrigatorio: false,
    mfa_pendente: false,
    permissoes: ['financeiro'],
  })
  const cliente = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(
    <QueryClientProvider client={cliente}>
      <MemoryRouter initialEntries={[endereco]}>
        <Routes>
          <Route
            path="/financeiro/relatorios/tabela/:relatorio"
            element={
              <>
                <RelatoriosPage />
                <Endereco />
              </>
            }
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(api.obterBalancete).mockResolvedValue([])
  vi.mocked(api.obterReceitasDespesas).mockResolvedValue([])
  vi.mocked(api.obterReceitasDespesasPorCentroCusto).mockResolvedValue([])
  vi.mocked(api.obterRelatorioInadimplencia).mockResolvedValue([])
  vi.mocked(api.listarContasFinanceiras).mockResolvedValue([])
  vi.mocked(api.obterExtratoContaFinanceira).mockResolvedValue({
    id_conta_financeira: 3,
    saldo_atual: 0,
    movimentos: [],
  })
  vi.mocked(api.obterRelatorioPorProjeto).mockResolvedValue([])
  vi.mocked(api.listarPrestacoesDeContas).mockResolvedValue([])
  vi.mocked(api.obterPadroesSuspeitos).mockResolvedValue([])
})

describe('Relatórios em tabela (v9.6c)', () => {
  it('o relatório vem do endereço e o período do gráfico vira o período da tabela, sem erro de acessibilidade', async () => {
    const { container } = desenhar(
      '/financeiro/relatorios/tabela/por-projeto?de=2026-06-01&ate=2026-11-30',
    )
    expect(
      await screen.findByRole('tab', { name: 'Por projeto', selected: true }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { level: 1, name: 'Relatórios em tabela' }),
    ).toBeInTheDocument()
    // a trilha leva de volta aos gráficos
    expect(screen.getByRole('link', { name: 'Relatórios' })).toHaveAttribute(
      'href',
      '/financeiro/relatorios',
    )
    await waitFor(() =>
      expect(api.obterRelatorioPorProjeto).toHaveBeenCalledWith({
        dataInicio: '2026-06-01T00:00:00',
        dataFim: '2026-11-30T23:59:59',
      }),
    )
    expect(api.obterBalancete).toHaveBeenCalledWith({
      dataInicio: '2026-06-01T00:00:00',
      dataFim: '2026-11-30T23:59:59',
    })
    expect(screen.getAllByLabelText('De')[0]).toHaveValue('2026-06-01')
    expect(await axe(container)).toHaveNoViolations()
  })

  it('trocar de aba troca o endereço e guarda o período', async () => {
    const u = userEvent.setup()
    desenhar(
      '/financeiro/relatorios/tabela/balancete?de=2026-06-01&ate=2026-11-30',
    )
    await u.click(await screen.findByRole('tab', { name: 'Inadimplência' }))
    expect(screen.getByTestId('endereco')).toHaveTextContent(
      '/financeiro/relatorios/tabela/inadimplencia?de=2026-06-01&ate=2026-11-30',
    )
    expect(
      screen.getByRole('tab', { name: 'Inadimplência', selected: true }),
    ).toBeInTheDocument()
    // as 7 tabelas de antes continuam todas lá
    expect(screen.getAllByRole('tab').map((a) => a.textContent)).toEqual([
      'Balancete',
      'Receitas x despesas',
      'Inadimplência',
      'Extrato por conta',
      'Por projeto',
      'Padrões suspeitos',
      'Prestação de contas',
    ])
  })

  it('a conta do painel vira a conta do extrato', async () => {
    desenhar('/financeiro/relatorios/tabela/extrato?conta=3')
    await waitFor(() =>
      expect(api.obterExtratoContaFinanceira).toHaveBeenCalledWith(3),
    )
  })

  it('relatório desconhecido ou data estragada no endereço: vale o balancete do ano, como antes', async () => {
    desenhar('/financeiro/relatorios/tabela/qualquer-coisa?de=ontem')
    expect(
      await screen.findByRole('tab', { name: 'Balancete', selected: true }),
    ).toBeInTheDocument()
    await waitFor(() => expect(api.obterBalancete).toHaveBeenCalled())
    const [{ dataInicio }] = vi.mocked(api.obterBalancete).mock.calls[0]!
    expect(dataInicio).toBe(`${new Date().getFullYear()}-01-01T00:00:00`)
  })

  it('"Como usar esta tela" acha o texto das tabelas pelo nome do relatório no endereço', () => {
    expect(ajudaDaTela('/financeiro/relatorios/tabela/balancete')).toBe(
      AJUDA['/financeiro/relatorios/tabela/:relatorio'],
    )
    expect(ajudaDaTela('/financeiro/relatorios')).toBe(
      AJUDA['/financeiro/relatorios'],
    )
  })
})
