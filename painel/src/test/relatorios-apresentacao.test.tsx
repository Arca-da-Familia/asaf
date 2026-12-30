import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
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
import { mesDeHoje, nomeDoMes, somarMeses } from '@/lib/meses'
import { RelatoriosApresentacaoPage } from '@/pages/RelatoriosApresentacao'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  obterPainelFinanceiro: vi.fn(),
}))

const HOJE = mesDeHoje()
const minusculo = (mes: string) => {
  const nome = nomeDoMes(mes)
  return nome.charAt(0).toLowerCase() + nome.slice(1)
}
const soOMes = (mes: string) => minusculo(mes).split(' de ')[0]

// as somas dos números são as do período, como vêm do servidor (a tela não soma dinheiro)
function painel(de: string, ate: string): PainelFinanceiro {
  const meses: string[] = []
  for (let m = de; m <= ate; m = somarMeses(m, 1)) meses.push(m)
  const seis = meses.length === 6
  return {
    hoje: '2026-11-21',
    periodo: { de, ate, meses: meses.length },
    filtros: { id_conta_financeira: null, id_centro_custo: null },
    filtros_disponiveis: {
      contas_financeiras: [{ id: 2, nome: 'Banco do Brasil' }],
      centros_de_custo: [],
    },
    numeros: {
      saldo: 12000,
      entrou: seis ? 10000 : 1500,
      saiu: seis ? 4200 : 900,
      resultado: seis ? 5800 : 600,
      em_atraso: { valor: 1234, associados: 9, titulos: 15 },
    },
    por_mes: meses.map((mes, i) => ({
      mes,
      entradas: i === 2 ? 5000 : 1000,
      saidas: 700,
      saldo_no_fim: 10000 + i,
    })),
    despesas_por_categoria: [
      { nome: 'Energia elétrica', valor: 450 },
      { nome: 'Material de limpeza', valor: 450 },
    ],
    receitas_por_origem: [{ nome: 'Mensalidades', valor: 1500 }],
    atraso_por_faixa: [
      { faixa: '1 mês', associados: 4, valor: 240 },
      { faixa: '2 a 3 meses', associados: 3, valor: 450 },
      { faixa: '4 meses ou mais', associados: 2, valor: 544 },
    ],
    projetos: [],
  }
}

function Endereco() {
  const local = useLocation()
  return <p data-testid="endereco">{`${local.pathname}${local.search}`}</p>
}

function desenhar(endereco = '/financeiro/relatorios/apresentar') {
  const cliente = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(
    <QueryClientProvider client={cliente}>
      <MemoryRouter initialEntries={[endereco]}>
        <Routes>
          <Route
            path="/financeiro/relatorios/apresentar"
            element={
              <>
                <RelatoriosApresentacaoPage />
                <Endereco />
              </>
            }
          />
          <Route path="*" element={<Endereco />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

function simularCelular(celular: boolean) {
  vi.stubGlobal(
    'matchMedia',
    vi.fn((consulta: string) => ({ matches: celular, media: consulta })),
  )
}

// a frase do assunto, inteira (os valores ficam em negrito, em elementos à parte)
const frase = (texto: string) => (_: string, el: Element | null) =>
  el?.tagName === 'P' && el.textContent?.replace(/\s/g, ' ') === texto

const tituloDoAssunto = () =>
  screen.getByRole('heading', { level: 1 }).textContent

beforeAll(() => {
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver
})

beforeEach(() => {
  vi.resetAllMocks()
  simularCelular(false)
  vi.mocked(api.obterPainelFinanceiro).mockImplementation(async (f = {}) =>
    painel(f.de ?? HOJE, f.ate ?? HOJE),
  )
})

afterEach(() => {
  vi.unstubAllGlobals()
  Reflect.deleteProperty(document, 'fullscreenElement')
})

describe('Modo apresentação dos Relatórios (v9.6c)', () => {
  it('abre no primeiro assunto, com o mês e a data no alto, os quatro números do desenho e a frase, sem erro de acessibilidade', async () => {
    const { container } = desenhar()
    expect(
      await screen.findByText(
        frase(
          `Em ${minusculo(HOJE)} sobraram R$ 600,00: entrou mais do que saiu.`,
        ),
      ),
    ).toBeInTheDocument()
    expect(screen.getByText(/^sobraram R/)).toHaveProperty('tagName', 'STRONG')
    // o desenho aprovado: Saldo, Entrou (verde), Saiu e Em atraso (vermelho, sem nomes)
    const cartoes = within(screen.getByRole('main')).getAllByRole('listitem')
    expect(cartoes).toHaveLength(4)
    expect(cartoes[0]).toHaveTextContent(/^Saldo nas contasR\$\s12\.000,00/)
    expect(cartoes[1]).toHaveTextContent(
      new RegExp(`^Entrou em ${soOMes(HOJE)}R\\$\\s1\\.500,00Mensalidades$`),
    )
    expect(within(cartoes[1]!).getByText('R$ 1.500,00')).toHaveClass(
      'text-verde-texto',
    )
    expect(cartoes[2]).toHaveTextContent(
      new RegExp(
        `^Saiu em ${soOMes(HOJE)}R\\$\\s900,00Energia elétrica, Material de limpeza$`,
      ),
    )
    expect(within(cartoes[3]!).getByText('R$ 1.234,00')).toHaveClass(
      'text-destructive',
    )
    expect(cartoes[3]).toHaveTextContent('hoje, 9 associados (sem os nomes)')
    expect(
      screen.getByText(`Financeiro · ${minusculo(HOJE)}`),
    ).toBeInTheDocument()
    expect(screen.getByText('Apresentado em 21/11/2026')).toBeInTheDocument()
    expect(tituloDoAssunto()).toBe('O mês em quatro números')
    expect(screen.getByText('1 de 4')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Anterior' })).toBeDisabled()
    // o mês sozinho e os 6 meses até ele
    expect(api.obterPainelFinanceiro).toHaveBeenCalledWith({
      de: HOJE,
      ate: HOJE,
      idContaFinanceira: undefined,
      idCentroCusto: undefined,
    })
    expect(api.obterPainelFinanceiro).toHaveBeenCalledWith({
      de: somarMeses(HOJE, -5),
      ate: HOJE,
      idContaFinanceira: undefined,
      idCentroCusto: undefined,
    })
    // sem o menu do painel: nada de navegação além dos assuntos
    expect(screen.getAllByRole('navigation')).toHaveLength(1)
    expect(await axe(container)).toHaveNoViolations()
  })

  it('as setas do teclado, Início e Fim trocam o assunto; as frases mudam com ele', async () => {
    desenhar()
    await screen.findByText('1 de 4')
    fireEvent.keyDown(window, { key: 'ArrowRight' })
    expect(tituloDoAssunto()).toBe('Entradas e saídas, mês a mês')
    expect(
      screen.getByText(
        frase(
          `De ${minusculo(somarMeses(HOJE, -5))} a ${minusculo(HOJE)} entraram R$ 10.000,00 e saíram R$ 4.200,00. O mês com mais entradas foi ${soOMes(somarMeses(HOJE, -3))} (R$ 5.000,00).`,
        ),
      ),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('table', {
        name: 'Entradas e saídas, mês a mês',
      }),
    ).toBeInTheDocument()
    fireEvent.keyDown(window, { key: 'PageDown' })
    expect(tituloDoAssunto()).toBe(
      `Para onde foi o dinheiro em ${soOMes(HOJE)}`,
    )
    expect(
      screen.getByText(
        frase(
          `A maior despesa de ${soOMes(HOJE)} foi Energia elétrica: R$ 450,00, 50% do que saiu.`,
        ),
      ),
    ).toBeInTheDocument()
    fireEvent.keyDown(window, { key: 'End' })
    expect(tituloDoAssunto()).toBe('Quem está em atraso (só números)')
    expect(screen.getByText('4 de 4')).toBeInTheDocument()
    fireEvent.keyDown(window, { key: 'ArrowRight' })
    expect(screen.getByText('4 de 4')).toBeInTheDocument()
    fireEvent.keyDown(window, { key: 'ArrowLeft' })
    expect(screen.getByText('3 de 4')).toBeInTheDocument()
    fireEvent.keyDown(window, { key: 'Home' })
    expect(tituloDoAssunto()).toBe('O mês em quatro números')
    // quem usa leitor de tela ouve a troca
    expect(
      screen.getByText('Assunto 1 de 4: O mês em quatro números'),
    ).toHaveAttribute('aria-live', 'polite')
  })

  it('o atraso aparece só em números por tempo de atraso, sem nenhum nome', async () => {
    desenhar()
    await screen.findByText('1 de 4')
    fireEvent.keyDown(window, { key: 'End' })
    expect(
      screen.getByText(
        frase(
          'Hoje 9 associados têm mensalidade em atraso, somando R$ 1.234,00. 2 deles há 4 meses ou mais.',
        ),
      ),
    ).toBeInTheDocument()
    // a rosca do desenho, com o total no centro; ao lado, cada tempo de atraso
    const longo = screen.getByText('4 meses ou mais').closest('li')!
    expect(within(longo).getByText('2 associados')).toBeInTheDocument()
    expect(within(longo).getByText('R$ 544,00')).toBeInTheDocument()
    expect(screen.getByText('1 mês')).toBeInTheDocument()
    expect(screen.getByText('2 a 3 meses')).toBeInTheDocument()
    expect(screen.getByText('9', { selector: 'strong' })).toBeInTheDocument()
    expect(
      screen.getByText(/^Na apresentação os nomes não aparecem/),
    ).toBeInTheDocument()
  })

  it('os pontos e os botões levam a cada assunto; no último, "Voltar ao começo"', async () => {
    const u = userEvent.setup()
    desenhar()
    await screen.findByText('1 de 4')
    await u.click(
      screen.getByRole('button', {
        name: 'Assunto 3: Para onde foi o dinheiro em ' + soOMes(HOJE),
      }),
    )
    expect(screen.getByRole('button', { name: /^Assunto 3:/ })).toHaveAttribute(
      'aria-current',
      'step',
    )
    expect(
      screen.getByRole('button', { name: /^Assunto 1:/ }),
    ).not.toHaveAttribute('aria-current')
    await u.click(screen.getByRole('button', { name: 'Próximo' }))
    expect(tituloDoAssunto()).toBe('Quem está em atraso (só números)')
    await u.click(screen.getByRole('button', { name: 'Voltar ao começo' }))
    expect(tituloDoAssunto()).toBe('O mês em quatro números')
    await u.click(screen.getByRole('button', { name: 'Próximo' }))
    await u.click(screen.getByRole('button', { name: 'Anterior' }))
    expect(tituloDoAssunto()).toBe('O mês em quatro números')
  })

  it('com o foco na lista (mês, conta), as setas para os lados trocam o assunto e as outras teclas são da lista; trocar o mês pede os números dele', async () => {
    const u = userEvent.setup()
    desenhar()
    await screen.findByText('1 de 4')
    const mes = screen.getByLabelText('Mês da apresentação')
    for (const key of ['ArrowDown', 'ArrowUp', ' ', 'End']) {
      // fireEvent devolve false quando a tela tomou a tecla para si
      expect(fireEvent.keyDown(mes, { key })).toBe(true)
      expect(screen.getByText('1 de 4')).toBeInTheDocument()
    }
    // depois de escolher, o foco fica na lista: a seta passa o assunto e o mês não muda
    expect(fireEvent.keyDown(mes, { key: 'ArrowRight' })).toBe(false)
    expect(screen.getByText('2 de 4')).toBeInTheDocument()
    expect(mes).toHaveValue(HOJE)
    expect(fireEvent.keyDown(mes, { key: 'PageUp' })).toBe(false)
    expect(screen.getByText('1 de 4')).toBeInTheDocument()
    const anterior = somarMeses(HOJE, -1)
    await u.selectOptions(mes, anterior)
    expect(api.obterPainelFinanceiro).toHaveBeenCalledWith({
      de: anterior,
      ate: anterior,
      idContaFinanceira: undefined,
      idCentroCusto: undefined,
    })
    expect(
      await screen.findByText(`Financeiro · ${minusculo(anterior)}`),
    ).toBeInTheDocument()
    await u.selectOptions(screen.getByLabelText('Conta financeira'), '2')
    expect(api.obterPainelFinanceiro).toHaveBeenCalledWith({
      de: anterior,
      ate: anterior,
      idContaFinanceira: 2,
      idCentroCusto: undefined,
    })
  })

  it('a conta e a destinação dos Relatórios valem na apresentação, e o Esc volta com os mesmos filtros', async () => {
    vi.mocked(api.obterPainelFinanceiro).mockImplementation(async (f = {}) => {
      const p = painel(f.de ?? HOJE, f.ate ?? HOJE)
      p.filtros_disponiveis.centros_de_custo = [
        { id: 5, nome: 'Projeto Despertai' },
      ]
      return p
    })
    desenhar(
      '/financeiro/relatorios/apresentar?periodo=ano-passado&conta=2&centro=5&mes=2025-12',
    )
    await screen.findByText('1 de 4')
    expect(api.obterPainelFinanceiro).toHaveBeenCalledWith({
      de: '2025-12',
      ate: '2025-12',
      idContaFinanceira: 2,
      idCentroCusto: 5,
    })
    // quem assiste vê que os números são só daquela destinação
    expect(await screen.findByLabelText('Destinação')).toHaveValue('5')
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(screen.getByTestId('endereco')).toHaveTextContent(
      '/financeiro/relatorios?periodo=ano-passado&conta=2&centro=5',
    )
  })

  it('o assunto fica no endereço: recarregar a página volta no mesmo', async () => {
    desenhar('/financeiro/relatorios/apresentar?assunto=3')
    expect(await screen.findByText('3 de 4')).toBeInTheDocument()
    fireEvent.keyDown(window, { key: 'ArrowRight' })
    await waitFor(() =>
      expect(screen.getByTestId('endereco')).toHaveTextContent('?assunto=4'),
    )
    fireEvent.keyDown(window, { key: 'Home' })
    await waitFor(() =>
      expect(screen.getByTestId('endereco')).toHaveTextContent(
        /^\/financeiro\/relatorios\/apresentar$/,
      ),
    )
  })

  it('no mês em que os estornos passaram das entradas, a frase explica e não sai porcentagem sem sentido', async () => {
    vi.mocked(api.obterPainelFinanceiro).mockImplementation(async (f = {}) => ({
      ...painel(f.de ?? HOJE, f.ate ?? HOJE),
      numeros: {
        saldo: -1250.4,
        entrou: -500,
        saiu: 230.05,
        resultado: -730.05,
        em_atraso: { valor: 0, associados: 0, titulos: 0 },
      },
      despesas_por_categoria: [
        { nome: 'Aluguel', valor: 380.05 },
        { nome: 'Energia elétrica', valor: -150 },
      ],
      receitas_por_origem: [{ nome: 'Mensalidades', valor: -500 }],
    }))
    desenhar()
    expect(
      await screen.findByText(
        frase(
          `Em ${minusculo(HOJE)} faltaram R$ 730,05: os estornos passaram das entradas.`,
        ),
      ),
    ).toBeInTheDocument()
    expect(
      screen.getByText('os estornos passaram das entradas'),
    ).toBeInTheDocument()
    expect(screen.getByText('-R$ 500,00')).not.toHaveClass('text-verde-texto')
    fireEvent.keyDown(window, { key: 'ArrowRight' })
    expect(screen.getByRole('main')).toHaveTextContent(
      'os estornos passaram das entradas em R$ 500,00 e saíram R$ 230,05.',
    )
    fireEvent.keyDown(window, { key: 'ArrowRight' })
    expect(screen.getByRole('main')).toHaveTextContent(
      `A maior despesa de ${soOMes(HOJE)} foi Aluguel: R$ 380,05.`,
    )
    expect(screen.getByRole('main')).not.toHaveTextContent('%')
  })

  it('no mês só com estorno de despesa, não diz que "não houve despesas"', async () => {
    vi.mocked(api.obterPainelFinanceiro).mockImplementation(async (f = {}) => ({
      ...painel(f.de ?? HOJE, f.ate ?? HOJE),
      numeros: {
        saldo: 0,
        entrou: 0,
        saiu: -150,
        resultado: 150,
        em_atraso: { valor: 0, associados: 0, titulos: 0 },
      },
      despesas_por_categoria: [{ nome: 'Energia elétrica', valor: -150 }],
    }))
    desenhar('/financeiro/relatorios/apresentar?assunto=3')
    const palco = await screen.findByRole('main')
    await waitFor(() =>
      expect(palco).toHaveTextContent(
        `Em ${minusculo(HOJE)} os estornos passaram das saídas em R$ 150,00.`,
      ),
    )
    expect(palco).not.toHaveTextContent('não houve despesas')
  })

  it('o botão "Sair da apresentação (Esc)" também sai', async () => {
    const u = userEvent.setup()
    desenhar()
    await screen.findByText('1 de 4')
    await u.click(
      screen.getByRole('button', { name: 'Sair da apresentação (Esc)' }),
    )
    expect(screen.getByTestId('endereco')).toHaveTextContent(
      /^\/financeiro\/relatorios$/,
    )
  })

  it('na tela cheia, o Esc do navegador (que só tira a tela cheia) também sai da apresentação', async () => {
    Object.defineProperty(document, 'fullscreenElement', {
      configurable: true,
      get: () => document.body,
    })
    desenhar()
    await screen.findByText('1 de 4')
    Object.defineProperty(document, 'fullscreenElement', {
      configurable: true,
      get: () => null,
    })
    act(() => {
      document.dispatchEvent(new Event('fullscreenchange'))
    })
    expect(screen.getByTestId('endereco')).toHaveTextContent(
      /^\/financeiro\/relatorios$/,
    )
  })

  it('no celular, explica que é para o notebook ou o telão e leva de volta aos Relatórios', async () => {
    simularCelular(true)
    const { container } = desenhar()
    expect(
      screen.getByText(
        /O modo apresentação é para a tela do notebook ou do telão/,
      ),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('link', { name: 'Voltar aos Relatórios' }),
    ).toHaveAttribute('href', '/financeiro/relatorios')
    expect(api.obterPainelFinanceiro).not.toHaveBeenCalled()
    expect(await axe(container)).toHaveNoViolations()
  })

  it('a recusa do servidor aparece no lugar do assunto', async () => {
    vi.mocked(api.obterPainelFinanceiro).mockRejectedValue(
      new Error('Conta financeira não encontrada.'),
    )
    desenhar('/financeiro/relatorios/apresentar?conta=99')
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Conta financeira não encontrada.',
    )
  })
})
