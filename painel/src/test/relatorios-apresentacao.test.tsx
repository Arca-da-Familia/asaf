import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, within } from '@testing-library/react'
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

function painel(de: string, ate: string): PainelFinanceiro {
  const meses: string[] = []
  for (let m = de; m <= ate; m = somarMeses(m, 1)) meses.push(m)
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
      entrou: 1500,
      saiu: 900,
      resultado: 600,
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
            element={<RelatoriosApresentacaoPage />}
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
  it('abre no primeiro assunto, com o mês e a data no alto e a frase calculada dos números, sem erro de acessibilidade', async () => {
    const { container } = desenhar()
    expect(
      await screen.findByText(
        `Em ${minusculo(HOJE)} entraram R$ 1.500,00 e saíram R$ 900,00: sobraram R$ 600,00.`,
      ),
    ).toBeInTheDocument()
    expect(
      screen.getByText(`Financeiro · ${minusculo(HOJE)}`),
    ).toBeInTheDocument()
    expect(screen.getByText('Apresentado em 21/11/2026')).toBeInTheDocument()
    expect(tituloDoAssunto()).toBe('O mês em números')
    expect(screen.getByText('1 de 4')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Anterior' })).toBeDisabled()
    // o mês sozinho e os 6 meses até ele
    expect(api.obterPainelFinanceiro).toHaveBeenCalledWith({
      de: HOJE,
      ate: HOJE,
      idContaFinanceira: undefined,
    })
    expect(api.obterPainelFinanceiro).toHaveBeenCalledWith({
      de: somarMeses(HOJE, -5),
      ate: HOJE,
      idContaFinanceira: undefined,
    })
    // sem o menu do painel: nada de navegação além dos assuntos
    expect(screen.getAllByRole('navigation')).toHaveLength(1)
    expect(await axe(container)).toHaveNoViolations()
  })

  it('as setas do teclado, Início e Fim trocam o assunto; as frases mudam com ele', async () => {
    desenhar()
    await screen.findByText('1 de 4')
    fireEvent.keyDown(window, { key: 'ArrowRight' })
    expect(tituloDoAssunto()).toBe('Entradas e saídas nos últimos 6 meses')
    expect(
      screen.getByText(
        `De ${minusculo(somarMeses(HOJE, -5))} a ${minusculo(HOJE)} entraram R$ 10.000,00 e saíram R$ 4.200,00. O mês com mais entradas foi ${soOMes(somarMeses(HOJE, -3))} (R$ 5.000,00).`,
      ),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('table', {
        name: 'Entradas e saídas nos últimos 6 meses',
      }),
    ).toBeInTheDocument()
    fireEvent.keyDown(window, { key: 'PageDown' })
    expect(tituloDoAssunto()).toBe(
      `Para onde foi o dinheiro em ${soOMes(HOJE)}`,
    )
    expect(
      screen.getByText(
        `A maior despesa de ${soOMes(HOJE)} foi Energia elétrica: R$ 450,00, 50% do que saiu.`,
      ),
    ).toBeInTheDocument()
    fireEvent.keyDown(window, { key: 'End' })
    expect(tituloDoAssunto()).toBe('Mensalidades em atraso')
    expect(screen.getByText('4 de 4')).toBeInTheDocument()
    fireEvent.keyDown(window, { key: 'ArrowRight' })
    expect(screen.getByText('4 de 4')).toBeInTheDocument()
    fireEvent.keyDown(window, { key: 'ArrowLeft' })
    expect(screen.getByText('3 de 4')).toBeInTheDocument()
    fireEvent.keyDown(window, { key: 'Home' })
    expect(tituloDoAssunto()).toBe('O mês em números')
    // quem usa leitor de tela ouve a troca
    expect(
      screen.getByText('Assunto 1 de 4: O mês em números'),
    ).toHaveAttribute('aria-live', 'polite')
  })

  it('o atraso aparece só em números por tempo de atraso, sem nenhum nome', async () => {
    desenhar()
    await screen.findByText('1 de 4')
    fireEvent.keyDown(window, { key: 'End' })
    expect(
      screen.getByText(
        'Hoje 9 associados têm mensalidade em atraso, somando R$ 1.234,00. 2 deles há 4 meses ou mais.',
      ),
    ).toBeInTheDocument()
    const longo = screen.getByText('Há 4 meses ou mais').closest('li')!
    expect(within(longo).getByText('2 associados')).toHaveClass(
      'text-destructive',
    )
    expect(within(longo).getByText('R$ 544,00')).toBeInTheDocument()
    expect(screen.getByText('Há 1 mês')).toBeInTheDocument()
    expect(screen.getByText('Há 2 a 3 meses')).toBeInTheDocument()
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
    expect(tituloDoAssunto()).toBe('Mensalidades em atraso')
    await u.click(screen.getByRole('button', { name: 'Voltar ao começo' }))
    expect(tituloDoAssunto()).toBe('O mês em números')
    await u.click(screen.getByRole('button', { name: 'Próximo' }))
    await u.click(screen.getByRole('button', { name: 'Anterior' }))
    expect(tituloDoAssunto()).toBe('O mês em números')
  })

  it('nas listas de escolha (mês, conta), as setas são da lista, não trocam o assunto; trocar o mês pede os números dele', async () => {
    const u = userEvent.setup()
    desenhar()
    await screen.findByText('1 de 4')
    const mes = screen.getByLabelText('Mês da apresentação')
    fireEvent.keyDown(mes, { key: 'ArrowRight' })
    expect(screen.getByText('1 de 4')).toBeInTheDocument()
    const anterior = somarMeses(HOJE, -1)
    await u.selectOptions(mes, anterior)
    expect(api.obterPainelFinanceiro).toHaveBeenCalledWith({
      de: anterior,
      ate: anterior,
      idContaFinanceira: undefined,
    })
    expect(
      await screen.findByText(`Financeiro · ${minusculo(anterior)}`),
    ).toBeInTheDocument()
    await u.selectOptions(screen.getByLabelText('Conta financeira'), '2')
    expect(api.obterPainelFinanceiro).toHaveBeenCalledWith({
      de: anterior,
      ate: anterior,
      idContaFinanceira: 2,
    })
  })

  it('Esc sai da apresentação e volta aos Relatórios, com a conta escolhida', async () => {
    desenhar('/financeiro/relatorios/apresentar?conta=2')
    await screen.findByText('1 de 4')
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(screen.getByTestId('endereco')).toHaveTextContent(
      '/financeiro/relatorios?conta=2',
    )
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
