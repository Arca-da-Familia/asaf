import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { axe } from 'jest-axe'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import * as api from '@/lib/api'
import type { PainelFinanceiro } from '@/lib/api'
import { MES_DE_CADA_VALOR } from '@/lib/graficos-do-financeiro'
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
  obterPainelFinanceiro: vi.fn(),
}))

const PAINEL: PainelFinanceiro = {
  hoje: '2026-11-25',
  periodo: { de: '2026-11', ate: '2026-11', meses: 1 },
  filtros: { id_conta_financeira: null, id_centro_custo: null },
  filtros_disponiveis: {
    contas_financeiras: [{ id: 3, nome: 'Caixa da sede' }],
    centros_de_custo: [{ id: 5, nome: 'Projeto Despertai' }],
  },
  numeros: {
    saldo: 0,
    entrou: 0,
    saiu: 0,
    resultado: 0,
    em_atraso: { valor: 120, associados: 3, titulos: 4 },
  },
  por_mes: [],
  despesas_por_categoria: [],
  receitas_por_origem: [],
  atraso_por_faixa: [
    { faixa: '1 mês', associados: 2, valor: 60 },
    { faixa: '2 a 3 meses', associados: 1, valor: 60 },
    { faixa: '4 meses ou mais', associados: 0, valor: 0 },
  ],
  projetos: [],
}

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
  vi.mocked(api.obterPainelFinanceiro).mockResolvedValue(PAINEL)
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

  it('"Por projeto" diz o recorte dela (só o período) e por que o gráfico pode ter outro número', async () => {
    vi.mocked(api.obterRelatorioPorProjeto).mockResolvedValue([
      {
        id_projeto: 1,
        nome_projeto: 'Despertai',
        id_centro_custo: 5,
        receitas: 0,
        despesas: 40.05,
        resultado: -40.05,
      },
    ])
    desenhar(
      '/financeiro/relatorios/tabela/por-projeto?de=2026-11-01&ate=2026-11-30',
    )
    expect(await screen.findByText('Despertai')).toBeInTheDocument()
    expect(screen.getByRole('tabpanel')).toHaveTextContent(
      'Só o que entrou e saiu nestas datas. O gráfico "Projetos · saldo" soma desde o começo de cada projeto; por isso o número dele pode ser outro.',
    )
  })

  it('"Receitas x despesas" diz por qual mês cada valor conta', async () => {
    desenhar('/financeiro/relatorios/tabela/receitas-despesas')
    expect(await screen.findByText(MES_DE_CADA_VALOR)).toBeVisible()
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

  it('a conta e a destinação do gráfico filtram "Receitas x despesas" e "Por projeto"; a faixa diz o que vale e tira o filtro', async () => {
    const u = userEvent.setup()
    const { container } = desenhar(
      '/financeiro/relatorios/tabela/receitas-despesas?de=2026-06-01&ate=2026-11-30&conta=3&centro=5',
    )
    const filtros = {
      dataInicio: '2026-06-01T00:00:00',
      dataFim: '2026-11-30T23:59:59',
      idContaFinanceira: 3,
      idCentroCusto: 5,
    }
    await waitFor(() =>
      expect(api.obterReceitasDespesas).toHaveBeenCalledWith(filtros),
    )
    expect(api.obterRelatorioPorProjeto).toHaveBeenCalledWith(filtros)
    expect(
      await screen.findByText('Caixa da sede · Projeto Despertai'),
    ).toBeInTheDocument()
    expect(screen.getByText(/^Só os lançamentos de/)).toBeInTheDocument()
    expect(await axe(container)).toHaveNoViolations()
    await u.click(
      screen.getByRole('button', { name: 'Ver por centro de custo' }),
    )
    await waitFor(() =>
      expect(api.obterReceitasDespesasPorCentroCusto).toHaveBeenCalledWith(
        filtros,
      ),
    )

    // no Balancete, a faixa diz que o filtro não vale ali
    await u.click(screen.getByRole('tab', { name: 'Balancete' }))
    expect(
      screen.getByText(/os outros relatórios mostram tudo/),
    ).toBeInTheDocument()

    await u.click(screen.getByRole('button', { name: 'Tirar o filtro' }))
    expect(screen.getByTestId('endereco')).toHaveTextContent(
      /\?de=2026-06-01&ate=2026-11-30$/,
    )
    await waitFor(() =>
      expect(api.obterRelatorioPorProjeto).toHaveBeenLastCalledWith({
        ...filtros,
        idContaFinanceira: undefined,
        idCentroCusto: undefined,
      }),
    )
    expect(screen.queryByText('Caixa da sede · Projeto Despertai')).toBeNull()
  })

  it('a Inadimplência traz no alto os mesmos números do gráfico "Atraso por tempo" e explica por que a lista soma diferente', async () => {
    vi.mocked(api.obterRelatorioInadimplencia).mockResolvedValue([
      {
        id_associado: 9,
        nome_completo: 'Fulana de Teste',
        quantidade_titulos_vencidos: 2,
        total_devido: 219,
        dias_atraso_maximo: 70,
      },
    ])
    const { container } = desenhar(
      '/financeiro/relatorios/tabela/inadimplencia',
    )
    const tabela = await screen.findByRole('table', {
      name: /^Atraso por tempo, hoje/,
    })
    expect(
      within(tabela)
        .getAllByRole('row')
        .map((l) => l.textContent?.replace(/\s/g, ' ')),
    ).toEqual([
      'Tempo de atrasoAssociadosValor',
      '1 mês2R$ 60,00',
      '2 a 3 meses1R$ 60,00',
      '4 meses ou mais0R$ 0,00',
      'Total3R$ 120,00',
    ])
    expect(await screen.findByText('Fulana de Teste')).toBeInTheDocument()
    expect(screen.getByText(/também os títulos avulsos/)).toBeInTheDocument()
    expect(await axe(container)).toHaveNoViolations()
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
