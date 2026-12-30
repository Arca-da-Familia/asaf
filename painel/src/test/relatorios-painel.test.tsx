import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { axe } from 'jest-axe'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import {
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from 'vitest'

import * as api from '@/lib/api'
import type { PainelFinanceiro } from '@/lib/api'
import { MES_DE_CADA_VALOR, reaisNoEixo } from '@/lib/graficos-do-financeiro'
import { limitesDoMes, mesDeHoje, somarMeses } from '@/lib/meses'
import { RelatoriosPainelPage } from '@/pages/RelatoriosPainel'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  me: vi.fn(),
  obterPainelFinanceiro: vi.fn(),
  obterBalancete: vi.fn(),
  obterRelatorioInadimplencia: vi.fn(),
  obterPadroesSuspeitos: vi.fn(),
  listarPrestacoesDeContas: vi.fn(),
}))

const CHAVE = 'asaf.graficos-financeiro.7'
const HOJE = mesDeHoje()

function painelFinanceiro(
  sobrescrever: Partial<PainelFinanceiro> = {},
): PainelFinanceiro {
  const meses = Array.from({ length: 6 }, (_, i) => somarMeses(HOJE, i - 5))
  return {
    hoje: `${HOJE}-15`,
    periodo: { de: meses[0]!, ate: HOJE, meses: 6 },
    filtros: { id_conta_financeira: null, id_centro_custo: null },
    filtros_disponiveis: {
      contas_financeiras: [
        { id: 2, nome: 'Banco do Brasil' },
        { id: 3, nome: 'Caixa da tesouraria' },
      ],
      centros_de_custo: [
        { id: 5, nome: 'Projeto Despertai' },
        { id: 6, nome: 'Manutenção' },
      ],
    },
    numeros: {
      saldo: 12345.67,
      entrou: 8000,
      saiu: 5500.5,
      resultado: 2499.5,
      em_atraso: { valor: 1234, associados: 9, titulos: 15 },
    },
    por_mes: meses.map((mes, i) => ({
      mes,
      entradas: 1000 + i * 100,
      saidas: 800 + i * 50,
      saldo_no_fim: 10000 + i * 300,
    })),
    despesas_por_categoria: [
      { nome: 'Energia elétrica', valor: 3000 },
      { nome: 'Material de limpeza', valor: 2500.5 },
    ],
    receitas_por_origem: [
      { nome: 'Mensalidades', valor: 6000 },
      { nome: 'Doações', valor: 2000 },
    ],
    atraso_por_faixa: [
      { faixa: '1 mês', associados: 4, valor: 240 },
      { faixa: '2 a 3 meses', associados: 3, valor: 450 },
      { faixa: '4 meses ou mais', associados: 2, valor: 544 },
    ],
    projetos: [
      { nome: 'Despertai', entradas: 3000, saidas: 1000, saldo: 2000 },
      { nome: 'Reforma da sede', entradas: 500, saidas: 800, saldo: -300 },
    ],
    ...sobrescrever,
  }
}

function Endereco() {
  const local = useLocation()
  return <p data-testid="endereco">{`${local.pathname}${local.search}`}</p>
}

function desenhar(
  endereco = '/financeiro/relatorios',
  permissoes: string[] = ['financeiro'],
) {
  vi.mocked(api.me).mockResolvedValue({
    id_usuario: 7,
    id_associado: 1,
    nome_completo: 'Quem Olha',
    email: 'a@b.c',
    nivel: 'Tesoureiro',
    mfa_ativado: false,
    mfa_obrigatorio: false,
    mfa_pendente: false,
    permissoes,
  })
  const cliente = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(
    <QueryClientProvider client={cliente}>
      <MemoryRouter initialEntries={[endereco]}>
        <Routes>
          <Route
            path="/financeiro/relatorios"
            element={
              <main>
                <RelatoriosPainelPage />
                <Endereco />
              </main>
            }
          />
          <Route path="*" element={<Endereco />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const titulos = () =>
  screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)

function simularCelular(celular: boolean) {
  vi.stubGlobal(
    'matchMedia',
    vi.fn((consulta: string) => ({ matches: celular, media: consulta })),
  )
}

beforeAll(() => {
  // os gráficos medem o tamanho da caixa; o navegador de teste não mede nada
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver
})

beforeEach(() => {
  vi.resetAllMocks()
  window.localStorage.clear()
  simularCelular(false)
  vi.mocked(api.obterPainelFinanceiro).mockResolvedValue(painelFinanceiro())
  vi.mocked(api.obterBalancete).mockResolvedValue([
    {
      id_conta: 1,
      codigo_contabil: '1.1.01',
      descricao_conta: 'Banco do Brasil',
      tipo: 'Ativo',
      saldo_anterior: 100,
      debitos_periodo: 50,
      creditos_periodo: 20,
      saldo_atual: 130,
    },
  ])
  vi.mocked(api.obterRelatorioInadimplencia).mockResolvedValue([])
  vi.mocked(api.obterPadroesSuspeitos).mockResolvedValue([])
  vi.mocked(api.listarPrestacoesDeContas).mockResolvedValue([])
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('Relatórios do Financeiro: o painel de gráficos (v9.6c)', () => {
  it('mostra os 4 números e os 4 gráficos do painel padrão (últimos 6 meses), sem erro de acessibilidade', async () => {
    const { container } = desenhar()
    const numeros = await screen.findByRole('region', {
      name: 'Números principais',
    })
    expect(within(numeros).getByText('R$ 8.000,00')).toHaveClass(
      'text-verde-texto',
    )
    expect(within(numeros).getByText('R$ 5.500,50')).toBeInTheDocument()
    expect(
      screen.getByText(/^Entraram R\$\s8\.000,00 e saíram R\$\s5\.500,50 /),
    ).toBeInTheDocument()
    expect(within(numeros).getByText('Sobrou')).toBeInTheDocument()
    expect(within(numeros).getByText('R$ 2.499,50')).toBeInTheDocument()
    expect(within(numeros).getByText('R$ 1.234,00')).toHaveClass(
      'text-destructive',
    )
    expect(within(numeros).getByText('9 associados')).toBeInTheDocument()
    expect(within(numeros).getByText('R$ 12.345,67')).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { level: 1, name: 'Relatórios' }),
    ).toBeInTheDocument()
    expect(titulos()).toEqual([
      'Entradas e saídas por mês',
      'Para onde foi o dinheiro',
      'Atraso por tempo',
      'Projetos · saldo',
    ])
    expect(api.obterPainelFinanceiro).toHaveBeenCalledWith({
      de: somarMeses(HOJE, -5),
      ate: HOJE,
      idContaFinanceira: undefined,
      idCentroCusto: undefined,
    })
    // o atraso só em números por tempo de atraso: nenhum nome
    const atraso = screen.getByRole('region', { name: 'Atraso por tempo' })
    expect(
      within(atraso).getByRole('table', { name: 'Atraso por tempo' }),
    ).toHaveTextContent('4 meses ou mais2R$ 544,00')
    expect(await axe(container)).toHaveNoViolations()
  })

  it('a tabela só do leitor de tela fica dentro de uma caixa escondida (solta, ela tem a largura do texto e a página rola de lado no notebook)', async () => {
    desenhar()
    await screen.findByRole('region', { name: 'Números principais' })
    const tabelas = screen.getAllByRole('table')
    expect(tabelas).toHaveLength(4)
    for (const tabela of tabelas) {
      expect(tabela).not.toHaveClass('sr-only')
      expect(tabela.parentElement).toHaveClass('sr-only')
    }
  })

  it('com mais estorno do que entrada, a frase diz isso e a lista fica sem porcentagem', async () => {
    const base = painelFinanceiro()
    vi.mocked(api.obterPainelFinanceiro).mockResolvedValue({
      ...base,
      numeros: { ...base.numeros, entrou: -500, saiu: 1000, resultado: -1500 },
      despesas_por_categoria: [
        { nome: 'Energia elétrica', valor: 1650 },
        { nome: 'Material de limpeza', valor: -650 },
      ],
    })
    desenhar()
    expect(
      await screen.findByText(
        /^Os estornos passaram das entradas em R\$\s500,00 e saíram R\$\s1\.000,00 /,
      ),
    ).toBeInTheDocument()
    const despesas = screen.getByRole('region', {
      name: 'Para onde foi o dinheiro',
    })
    expect(despesas).toHaveTextContent('Material de limpeza')
    expect(despesas).not.toHaveTextContent('%')
  })

  it('no celular, os links dos cartões têm altura de toque (44 px)', async () => {
    simularCelular(true)
    desenhar('/financeiro/relatorios?ver=graficos')
    expect(
      await screen.findByRole('link', {
        name: 'Ver a tabela: Entradas e saídas por mês',
      }),
    ).toHaveClass('min-h-11')
  })

  it('os filtros (período, conta, destinação) pedem ao servidor só aquela parte, e "Limpar filtros" volta ao padrão', async () => {
    const u = userEvent.setup()
    desenhar()
    await screen.findByRole('region', { name: 'Números principais' })
    await u.selectOptions(screen.getByLabelText('Período'), '12')
    await u.selectOptions(
      screen.getByLabelText('Conta financeira'),
      'Banco do Brasil',
    )
    await u.selectOptions(
      screen.getByLabelText('Destinação'),
      'Projeto Despertai',
    )
    await waitFor(() =>
      expect(api.obterPainelFinanceiro).toHaveBeenLastCalledWith({
        de: somarMeses(HOJE, -11),
        ate: HOJE,
        idContaFinanceira: 2,
        idCentroCusto: 5,
      }),
    )
    expect(screen.getByTestId('endereco')).toHaveTextContent(
      '/financeiro/relatorios?periodo=12&conta=2&centro=5',
    )
    await u.selectOptions(screen.getByLabelText('Período'), 'ano-passado')
    const ano = Number(HOJE.slice(0, 4)) - 1
    await waitFor(() =>
      expect(api.obterPainelFinanceiro).toHaveBeenLastCalledWith(
        expect.objectContaining({ de: `${ano}-01`, ate: `${ano}-12` }),
      ),
    )
    await u.click(screen.getByRole('button', { name: 'Limpar filtros' }))
    await waitFor(() =>
      expect(api.obterPainelFinanceiro).toHaveBeenLastCalledWith({
        de: somarMeses(HOJE, -5),
        ate: HOJE,
        idContaFinanceira: undefined,
        idCentroCusto: undefined,
      }),
    )
    expect(screen.getByTestId('endereco')).toHaveTextContent(
      /^\/financeiro\/relatorios$/,
    )
  })

  it('"Ver a tabela" de cada gráfico leva ao relatório completo com o mesmo período, a conta e a destinação', async () => {
    desenhar('/financeiro/relatorios?conta=3&centro=5')
    await screen.findByRole('region', { name: 'Números principais' })
    const de = limitesDoMes(somarMeses(HOJE, -5)).inicio
    const ate = limitesDoMes(HOJE).fim
    const esperado = (relatorio: string) =>
      `/financeiro/relatorios/tabela/${relatorio}?de=${de}&ate=${ate}&conta=3&centro=5`
    expect(
      screen.getByRole('link', {
        name: 'Ver a tabela: Entradas e saídas por mês',
      }),
    ).toHaveAttribute('href', esperado('receitas-despesas'))
    expect(
      screen.getByRole('link', {
        name: 'Ver a tabela: Para onde foi o dinheiro',
      }),
    ).toHaveAttribute('href', esperado('receitas-despesas'))
    expect(
      screen.getByRole('link', { name: 'Ver a tabela: Atraso por tempo' }),
    ).toHaveAttribute('href', esperado('inadimplencia'))
    expect(
      screen.getByRole('link', { name: 'Ver a tabela: Projetos · saldo' }),
    ).toHaveAttribute('href', esperado('por-projeto'))
    expect(
      screen.getByRole('link', { name: 'Ver as tabelas' }),
    ).toHaveAttribute('href', esperado('balancete'))
  })

  it('Personalizar: liga o saldo, esconde os projetos, guarda para a pessoa (numa chave do Financeiro) e volta ao padrão', async () => {
    const u = userEvent.setup()
    desenhar()
    await screen.findByRole('region', { name: 'Números principais' })
    await u.click(screen.getByRole('button', { name: 'Personalizar' }))
    const janela = screen.getByRole('dialog', { name: 'Personalizar o painel' })
    await u.click(
      within(janela).getByRole('checkbox', { name: /Projetos · saldo/ }),
    )
    await u.click(
      within(janela).getByRole('checkbox', {
        name: /Saldo no fim de cada mês/,
      }),
    )
    await u.click(
      within(janela).getByRole('button', { name: 'Guardar para mim' }),
    )
    expect(screen.getByRole('status')).toHaveTextContent(
      'Painel guardado para você.',
    )
    expect(titulos()).toEqual([
      'Entradas e saídas por mês',
      'Para onde foi o dinheiro',
      'Atraso por tempo',
      'Saldo no fim de cada mês',
    ])
    const guardado = JSON.parse(window.localStorage.getItem(CHAVE) ?? '{}')
    expect(
      guardado.graficos.filter((g: { visivel: boolean }) => g.visivel).length,
    ).toBe(4)
    // o painel dos Associados não muda
    expect(window.localStorage.getItem('asaf.graficos-associados.7')).toBeNull()
    expect(
      screen.getByText(/Você está vendo o seu painel personalizado/),
    ).toBeInTheDocument()
    await u.click(
      screen.getByRole('button', { name: 'Voltar ao painel padrão' }),
    )
    expect(window.localStorage.getItem(CHAVE)).toBeNull()
    expect(titulos()).toContain('Projetos · saldo')
  })

  it('quem guardou "abrir com os filtros de agora" abre com a mesma conta e o mesmo período', async () => {
    const u = userEvent.setup()
    const { unmount } = desenhar('/financeiro/relatorios?periodo=3&conta=2')
    await screen.findByRole('region', { name: 'Números principais' })
    await u.click(screen.getByRole('button', { name: 'Personalizar' }))
    await u.click(
      screen.getByRole('checkbox', {
        name: /Abrir sempre com os filtros de agora/,
      }),
    )
    await u.click(screen.getByRole('button', { name: 'Guardar para mim' }))
    unmount()

    vi.mocked(api.obterPainelFinanceiro).mockClear()
    desenhar()
    await waitFor(() =>
      expect(api.obterPainelFinanceiro).toHaveBeenLastCalledWith({
        de: somarMeses(HOJE, -2),
        ate: HOJE,
        idContaFinanceira: 2,
        idCentroCusto: undefined,
      }),
    )
    expect(screen.getByLabelText('Conta financeira')).toHaveValue('2')
  })

  it('no celular abrem e fecham os RELATÓRIOS do desenho: Receitas x despesas chega aberta, e só a aberta mostra o conteúdo', async () => {
    simularCelular(true)
    const u = userEvent.setup()
    const { container } = desenhar('/financeiro/relatorios?conta=2')
    const receitas = await screen.findByRole('button', {
      name: 'Receitas x despesas',
    })
    expect(titulos()).toEqual([
      'Receitas x despesas',
      'Balancete',
      'Inadimplência',
      'Padrões suspeitos',
      'Prestação de contas',
    ])
    expect(receitas).toHaveAttribute('aria-expanded', 'true')
    expect(
      screen.getByRole('region', { name: 'Receitas x despesas' }),
    ).toHaveTextContent(/Entrou R\$\s8\.000,00 · saiu R\$\s5\.500,50/)
    // os números e os gráficos do painel ficam atrás do botão "Gráficos"
    expect(
      screen.queryByRole('region', { name: 'Números principais' }),
    ).toBeNull()

    // fechada, a parte nem pede os dados; aberta, usa o período do alto da tela
    expect(api.obterBalancete).not.toHaveBeenCalled()
    const balancete = screen.getByRole('button', { name: 'Balancete' })
    expect(balancete).toHaveAttribute('aria-expanded', 'false')
    await u.click(balancete)
    expect(
      await screen.findByRole('list', { name: 'Contas do balancete' }),
    ).toHaveTextContent('1.1.01 — Banco do Brasil')
    expect(api.obterBalancete).toHaveBeenCalledWith({
      dataInicio: `${limitesDoMes(somarMeses(HOJE, -5)).inicio}T00:00:00`,
      dataFim: `${limitesDoMes(HOJE).fim}T23:59:59`,
    })
    // a conta escolhida não vale no balancete, e a parte diz isso
    expect(screen.getByRole('region', { name: 'Balancete' })).toHaveTextContent(
      'Este relatório mostra todas as contas e destinações.',
    )
    await u.click(receitas)
    expect(receitas).toHaveAttribute('aria-expanded', 'false')

    await u.click(screen.getByRole('button', { name: 'Inadimplência' }))
    expect(
      await screen.findByText('Nenhum associado inadimplente no momento.'),
    ).toBeVisible()
    await u.click(screen.getByRole('button', { name: 'Padrões suspeitos' }))
    expect(await screen.findByLabelText('Competência')).toHaveValue(HOJE)
    await u.click(screen.getByRole('button', { name: 'Prestação de contas' }))
    expect(
      await screen.findByText('Nenhuma prestação de contas gerada ainda.'),
    ).toBeVisible()
    expect(await axe(container)).toHaveNoViolations()
  })

  it('no celular, os outros relatórios e os gráficos continuam a um toque, com os mesmos filtros', async () => {
    simularCelular(true)
    const u = userEvent.setup()
    desenhar('/financeiro/relatorios?periodo=3&conta=2')
    await screen.findByRole('button', { name: 'Receitas x despesas' })
    // o período é o que o servidor devolveu (o simulado tem sempre 6 meses)
    const query = `?de=${limitesDoMes(somarMeses(HOJE, -5)).inicio}&ate=${limitesDoMes(HOJE).fim}&conta=2`
    expect(
      screen.getByRole('link', { name: 'Extrato por conta' }),
    ).toHaveAttribute('href', `/financeiro/relatorios/tabela/extrato${query}`)
    expect(screen.getByRole('link', { name: 'Por projeto' })).toHaveAttribute(
      'href',
      `/financeiro/relatorios/tabela/por-projeto${query}`,
    )
    // "Personalizar" escolhe os gráficos: só aparece com eles
    expect(screen.queryByRole('button', { name: 'Personalizar' })).toBeNull()
    await u.click(screen.getByRole('link', { name: 'Gráficos' }))
    expect(screen.getByTestId('endereco')).toHaveTextContent(
      '/financeiro/relatorios?periodo=3&conta=2&ver=graficos',
    )
    expect(
      screen.getByRole('region', { name: 'Números principais' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Personalizar' }),
    ).toBeInTheDocument()
    // limpar os filtros não tira a pessoa dos gráficos
    await u.click(screen.getByRole('button', { name: 'Limpar filtros' }))
    expect(screen.getByTestId('endereco')).toHaveTextContent(
      /^\/financeiro\/relatorios\?ver=graficos$/,
    )
    await u.click(
      within(screen.getByRole('main')).getByRole('link', {
        name: 'Relatórios',
      }),
    )
    expect(screen.getByTestId('endereco')).toHaveTextContent(
      /^\/financeiro\/relatorios$/,
    )
  })

  it('no celular, em "Gráficos", cada gráfico abre e fecha (o primeiro chega aberto), sem erro de acessibilidade', async () => {
    simularCelular(true)
    const u = userEvent.setup()
    const { container } = desenhar('/financeiro/relatorios?ver=graficos')
    await screen.findByRole('region', { name: 'Números principais' })
    const mes = screen.getByRole('button', {
      name: 'Entradas e saídas por mês',
    })
    const despesas = screen.getByRole('button', {
      name: 'Para onde foi o dinheiro',
    })
    expect(mes).toHaveAttribute('aria-expanded', 'true')
    expect(despesas).toHaveAttribute('aria-expanded', 'false')
    expect(
      screen.queryByRole('link', {
        name: 'Ver a tabela: Para onde foi o dinheiro',
      }),
    ).toBeNull()
    await u.click(despesas)
    expect(despesas).toHaveAttribute('aria-expanded', 'true')
    expect(
      screen.getByRole('link', {
        name: 'Ver a tabela: Para onde foi o dinheiro',
      }),
    ).toBeVisible()
    await u.click(mes)
    expect(mes).toHaveAttribute('aria-expanded', 'false')
    expect(
      screen.queryByRole('link', {
        name: 'Ver a tabela: Entradas e saídas por mês',
      }),
    ).toBeNull()
    expect(await axe(container)).toHaveNoViolations()
  })

  it('quem só audita (Conselho Fiscal) lê o mesmo painel, sem nenhum botão que mexa em dinheiro', async () => {
    desenhar('/financeiro/relatorios', ['financeiro_auditar'])
    await screen.findByRole('region', { name: 'Números principais' })
    expect(titulos()).toHaveLength(4)
    const botoes = screen
      .getAllByRole('button')
      .map((b) => b.textContent?.trim() ?? '')
    expect(
      botoes.filter((b) => /Gerar|Registrar|Lançar|Pagar|Excluir/.test(b)),
    ).toEqual([])
    expect(
      screen.getByRole('button', { name: 'Apresentar' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('link', { name: 'Ver as tabelas' }),
    ).toBeInTheDocument()
  })

  it('"Apresentar" abre o Modo apresentação com os mesmos filtros, no último mês do período', async () => {
    const u = userEvent.setup()
    desenhar('/financeiro/relatorios?periodo=ano-passado&conta=2&centro=5')
    await screen.findByRole('region', { name: 'Números principais' })
    await u.click(screen.getByRole('button', { name: 'Apresentar' }))
    expect(screen.getByTestId('endereco')).toHaveTextContent(
      `/financeiro/relatorios/apresentar?periodo=ano-passado&conta=2&centro=5&mes=${Number(HOJE.slice(0, 4)) - 1}-12`,
    )
  })

  it('saiu mais do que entrou: o terceiro número é "Faltou"; listas vazias explicam', async () => {
    vi.mocked(api.obterPainelFinanceiro).mockResolvedValue(
      painelFinanceiro({
        numeros: {
          saldo: 100,
          entrou: 100,
          saiu: 350,
          resultado: -250,
          em_atraso: { valor: 0, associados: 0, titulos: 0 },
        },
        despesas_por_categoria: [],
        projetos: [],
        atraso_por_faixa: [
          { faixa: '1 mês', associados: 0, valor: 0 },
          { faixa: '2 a 3 meses', associados: 0, valor: 0 },
          { faixa: '4 meses ou mais', associados: 0, valor: 0 },
        ],
      }),
    )
    desenhar()
    const numeros = await screen.findByRole('region', {
      name: 'Números principais',
    })
    expect(within(numeros).getByText('Faltou')).toBeInTheDocument()
    expect(within(numeros).getByText('R$ 250,00')).toBeInTheDocument()
    expect(within(numeros).getByText('nenhum associado')).toBeInTheDocument()
    expect(screen.getByText('Nenhuma despesa no período.')).toBeInTheDocument()
    expect(
      screen.getByText('Nenhuma mensalidade em atraso.'),
    ).toBeInTheDocument()
    expect(
      screen.getByText('Nenhum projeto com movimento.'),
    ).toBeInTheDocument()
  })

  it('o estorno maior que as entradas não vira "saiu mais do que entrou" nem aparece em verde', async () => {
    const base = painelFinanceiro()
    vi.mocked(api.obterPainelFinanceiro).mockResolvedValue({
      ...base,
      numeros: { ...base.numeros, entrou: -100.1, saiu: 0, resultado: -100.1 },
    })
    desenhar()
    const numeros = await screen.findByRole('region', {
      name: 'Números principais',
    })
    expect(within(numeros).getByText('Faltou')).toBeInTheDocument()
    expect(numeros).not.toHaveTextContent('saiu mais do que entrou')
    expect(
      within(numeros).getAllByText('os estornos passaram das entradas'),
    ).toHaveLength(2)
    expect(within(numeros).getByText('-R$ 100,10')).not.toHaveClass(
      'text-verde-texto',
    )
  })

  it('a tela diz por qual mês cada valor conta', async () => {
    desenhar()
    expect(await screen.findByText(MES_DE_CADA_VALOR)).toBeInTheDocument()
  })

  it('no papel vão as datas do período, a conta e a destinação escolhidas', async () => {
    const { container } = desenhar('/financeiro/relatorios?conta=3&centro=5')
    await screen.findByRole('region', { name: 'Números principais' })
    const noPapel = container.querySelector('.print\\:block')!
    expect(noPapel).toHaveClass('hidden')
    const dia = (iso: string) => iso.split('-').reverse().join('/')
    expect(noPapel).toHaveTextContent(
      `De ${dia(limitesDoMes(somarMeses(HOJE, -5)).inicio)} a ${dia(limitesDoMes(HOJE).fim)} · Conta financeira: Caixa da tesouraria · Destinação: Projeto Despertai`,
    )
  })

  it('o gráfico dos projetos diz que o saldo vem desde o começo de cada projeto', async () => {
    desenhar()
    expect(
      await screen.findByRole('region', { name: 'Projetos · saldo' }),
    ).toHaveTextContent(
      `O que sobrou em cada projeto, desde o começo dele até o fim de`,
    )
  })

  it('o número do eixo não quebra em duas linhas', () => {
    for (const valor of [800, 10500, -10500, 3_400_000])
      expect(reaisNoEixo(valor)).not.toMatch(/ /)
  })

  it('a recusa do servidor aparece no lugar do painel', async () => {
    vi.mocked(api.obterPainelFinanceiro).mockRejectedValue(
      new Error('Conta financeira não encontrada.'),
    )
    desenhar('/financeiro/relatorios?conta=99')
    expect(
      await screen.findByText('Conta financeira não encontrada.'),
    ).toBeInTheDocument()
    // o da barra dos filtros e o do aviso
    expect(
      screen.getAllByRole('button', { name: 'Limpar filtros' }),
    ).toHaveLength(2)
  })

  it('o endereço de antes (?relatorio=) leva à tabela daquele relatório', async () => {
    desenhar('/financeiro/relatorios?relatorio=inadimplencia&de=2026-01-01')
    expect(await screen.findByTestId('endereco')).toHaveTextContent(
      '/financeiro/relatorios/tabela/inadimplencia?de=2026-01-01',
    )
    expect(api.obterPainelFinanceiro).not.toHaveBeenCalled()
  })
})
