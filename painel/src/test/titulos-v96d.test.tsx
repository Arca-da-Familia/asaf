import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { axe } from 'jest-axe'
import type { ReactNode } from 'react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import * as api from '@/lib/api'
import { MenuRecolhidoContext } from '@/lib/menu-do-modulo'
import { TituloBaixaPage } from '@/pages/TituloBaixa'
import { TituloDetalhePage } from '@/pages/TituloDetalhe'
import { TituloNovoPage } from '@/pages/TituloNovo'
import { TitulosPage } from '@/pages/Titulos'

import { PLANO_DE_CONTAS, tituloDetalhado } from './fabricas-titulos'

// v9.6d - as telas de Títulos do Financeiro (escolhas do Presidente na rodada 7): a lista com o título ao lado, os cartões do celular, a página do
// título, a janela da baixa com as abas, a tela da baixa no celular e o novo título (com e sem "já foi pago"). Nenhum valor é calculado no painel:
// os testes conferem que o que vai ao servidor é o que a pessoa escreveu ("60,00" vira "60.00") e que o clique duplo não manda duas vezes.

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  listarTitulosDoMes: vi.fn(),
  resumirTitulos: vi.fn(),
  listarPlanoContas: vi.fn(),
  listarCentrosCusto: vi.fn(),
  listarAssociadosParaSelecao: vi.fn(),
  listarFornecedores: vi.fn(),
  obterTitulo: vi.fn(),
  obterPixTitulo: vi.fn(),
  listarCreditosAssociado: vi.fn(),
  aplicarCredito: vi.fn(),
  darBaixaComChave: vi.fn(),
  criarTituloNovo: vi.fn(),
  registrarEntrada: vi.fn(),
  registrarSaidaComChave: vi.fn(),
  enviarComprovante: vi.fn(),
  anexarNotaFiscal: vi.fn(),
}))

const linhaDaLista = (
  id: number,
  extra: Partial<api.TituloDaLista> = {},
): api.TituloDaLista =>
  ({
    id_titulo: id,
    tipo_titulo: 'A Receber',
    id_associado: 3,
    id_fornecedor: null,
    descricao: `Mensalidade ${id}`,
    conta_contabil: 'Mensalidades',
    beneficiario: 'Joana Teste',
    valor_original: 60,
    saldo_devedor: 60,
    data_vencimento: '2061-03-10',
    status: 'Pendente',
    em_atraso: false,
    competencia: null,
    competencia_fim: null,
    nota_fiscal: null,
    ...extra,
  }) as unknown as api.TituloDaLista

// --- o tamanho da tela: o celular pelo matchMedia, a largura do bloco pelo ResizeObserver ---
let ehCelular = false
let largura = 0

class ObservadorFalso {
  private avisar: ResizeObserverCallback
  constructor(avisar: ResizeObserverCallback) {
    this.avisar = avisar
  }
  observe() {
    this.avisar(
      [{ contentRect: { width: largura } } as ResizeObserverEntry],
      this as unknown as ResizeObserver,
    )
  }
  unobserve() {}
  disconnect() {}
}

function Endereco() {
  const local = useLocation()
  const aviso = (local.state as { aviso?: string } | null)?.aviso
  return (
    <>
      <p data-testid="endereco">
        {local.pathname}
        {local.search}
      </p>
      {aviso && <p data-testid="aviso-do-endereco">{aviso}</p>}
    </>
  )
}

function desenhar(
  endereco: string,
  { recolhido = false, estado }: { recolhido?: boolean; estado?: unknown } = {},
) {
  const cliente = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  const casca = (filho: ReactNode) => (
    <>
      {filho}
      <Endereco />
    </>
  )
  return render(
    <QueryClientProvider client={cliente}>
      <MenuRecolhidoContext.Provider value={recolhido}>
        <MemoryRouter
          initialEntries={[
            {
              pathname: endereco.split('?')[0]!,
              search: endereco.includes('?')
                ? `?${endereco.split('?')[1]}`
                : '',
              state: estado,
            },
          ]}
        >
          <Routes>
            <Route
              path="/financeiro/titulos"
              element={casca(<TitulosPage />)}
            />
            <Route
              path="/financeiro/entradas"
              element={casca(<TitulosPage tipoFixo="A Receber" />)}
            />
            <Route
              path="/financeiro/saidas"
              element={casca(<TitulosPage tipoFixo="A Pagar" />)}
            />
            <Route
              path="/financeiro/titulos/novo"
              element={casca(<TituloNovoPage />)}
            />
            <Route
              path="/financeiro/titulos/:id"
              element={casca(<TituloDetalhePage />)}
            />
            <Route
              path="/financeiro/titulos/:id/baixa"
              element={casca(<TituloBaixaPage />)}
            />
          </Routes>
        </MemoryRouter>
      </MenuRecolhidoContext.Provider>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  ehCelular = false
  largura = 0
  vi.stubGlobal('ResizeObserver', ObservadorFalso)
  vi.stubGlobal('matchMedia', (consulta: string) => ({
    matches: ehCelular && consulta.includes('max-width'),
    media: consulta,
    onchange: null,
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
    dispatchEvent: () => false,
  }))
  vi.mocked(api.listarTitulosDoMes).mockResolvedValue([
    linhaDaLista(7),
    linhaDaLista(8, {
      tipo_titulo: 'A Pagar',
      descricao: 'Conta de energia',
      beneficiario: 'Equatorial',
      conta_contabil: 'Energia elétrica',
      valor_original: 310,
      saldo_devedor: 310,
      em_atraso: true,
    }),
  ])
  vi.mocked(api.resumirTitulos).mockResolvedValue({
    total: 2,
    soma_original: 370,
    soma_saldo: 370,
  })
  vi.mocked(api.listarPlanoContas).mockResolvedValue(PLANO_DE_CONTAS)
  vi.mocked(api.listarCentrosCusto).mockResolvedValue([])
  vi.mocked(api.listarAssociadosParaSelecao).mockResolvedValue([
    { id_associado: 3, nome_completo: 'Joana Teste', cpf_mascarado: null },
  ])
  vi.mocked(api.listarFornecedores).mockResolvedValue([
    { id_fornecedor: 11, razao_social: 'Equatorial' },
  ] as Awaited<ReturnType<typeof api.listarFornecedores>>)
  vi.mocked(api.obterTitulo).mockImplementation(async (id) =>
    id === 8
      ? tituloDetalhado({
          id_titulo: 8,
          tipo_titulo: 'A Pagar',
          descricao: 'Conta de energia',
          associado: null,
          fornecedor: { id_fornecedor: 11, razao_social: 'Equatorial' },
          categoria: {
            id_conta: 2,
            codigo_contabil: '5.1.1',
            descricao_conta: 'Energia elétrica',
            tipo: 'Despesa',
          },
          valor_original: 310,
          saldo_devedor: 310,
          em_atraso: true,
          exige_comprovante: true,
          origem: {
            tipo: 'conta_fixa',
            rotulo: 'Conta fixa',
            detalhe: 'Energia elétrica, todo dia 5',
          },
        })
      : tituloDetalhado({ id_titulo: id }),
  )
  vi.mocked(api.obterPixTitulo).mockResolvedValue({
    payload: '00020126580014BR.GOV.BCB.PIX0136teste',
    valor: 60,
  })
  vi.mocked(api.enviarComprovante).mockImplementation(async (arquivo) => ({
    comprovante: `/arquivos/${arquivo.name}`,
  }))
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

/** O "hoje" do aparelho num dia de 2061 (o que já foi pago não pode ter data no futuro); só a data é falsa, os temporizadores continuam reais. */
function noDia(quando: string) {
  vi.useFakeTimers({ toFake: ['Date'], now: new Date(quando) })
}

describe('a lista: tabela, lista com o título ao lado e cartões', () => {
  it('com o menu verde aberto e o bloco estreito, a tabela', async () => {
    largura = 1000
    desenhar('/financeiro/titulos')
    expect(await screen.findByRole('table')).toBeInTheDocument()
    expect(api.obterTitulo).not.toHaveBeenCalled()
  })

  it('com o menu verde recolhido, a lista à esquerda e o primeiro título aberto ao lado; clicar noutro troca; passa no axe', async () => {
    largura = 1000
    const u = userEvent.setup()
    const { container } = desenhar('/financeiro/titulos', { recolhido: true })
    const lista = await screen.findByRole('list', { name: 'Títulos do mês' })
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
    expect(
      await screen.findByRole('heading', {
        name: 'Mensalidade de março',
        level: 2,
      }),
    ).toBeInTheDocument()
    expect(screen.getByText('Competência 03/2061')).toBeInTheDocument()
    expect(
      within(lista).getByRole('button', { name: /Mensalidade 7/ }),
    ).toHaveAttribute('aria-pressed', 'true')
    expect(await axe(container)).toHaveNoViolations()

    await u.click(
      within(lista).getByRole('button', { name: /Conta de energia/ }),
    )
    expect(
      await screen.findByRole('heading', {
        name: 'Conta de energia',
        level: 2,
      }),
    ).toBeInTheDocument()
    expect(screen.getByText('Energia elétrica, todo dia 5')).toBeInTheDocument()
    expect(
      screen.getByRole('link', { name: 'Abrir a página do título' }),
    ).toHaveAttribute('href', '/financeiro/titulos/8')
  })

  it('em tela larga, a lista com o título ao lado mesmo com o menu aberto', async () => {
    largura = 1300
    desenhar('/financeiro/titulos')
    expect(
      await screen.findByRole('list', { name: 'Títulos do mês' }),
    ).toBeInTheDocument()
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
  })

  it('no celular, um cartão por título com "Dar baixa" (e o Pix nas entradas); "Dar baixa" vai para a tela da baixa; passa no axe', async () => {
    ehCelular = true
    const u = userEvent.setup()
    const { container } = desenhar('/financeiro/titulos')
    const lista = await screen.findByRole('list', { name: 'Títulos do mês' })
    const cartoes = within(lista).getAllByRole('listitem')
    expect(cartoes).toHaveLength(2)
    expect(
      within(cartoes[0]!).getByRole('button', { name: 'Pix de Mensalidade 7' }),
    ).toBeInTheDocument()
    expect(
      within(cartoes[1]!).queryByRole('button', { name: /^Pix/ }),
    ).not.toBeInTheDocument()
    expect(within(cartoes[1]!).getByText('Em atraso')).toBeInTheDocument()
    // no celular a consulta pede 10 por página
    expect(api.listarTitulosDoMes).toHaveBeenLastCalledWith(
      expect.objectContaining({ por_pagina: 10 }),
    )
    expect(await axe(container)).toHaveNoViolations()
    await u.click(
      within(cartoes[1]!).getByRole('button', {
        name: 'Dar baixa: Conta de energia',
      }),
    )
    expect(screen.getByTestId('endereco')).toHaveTextContent(
      '/financeiro/titulos/8/baixa',
    )
  })

  it('no celular, "Procurar e filtrar" abre no começo da tela, recolhido, e depois do mês vêm logo os cartões', async () => {
    ehCelular = true
    const u = userEvent.setup()
    const { container } = desenhar('/financeiro/entradas')
    const lista = await screen.findByRole('list', { name: 'Títulos do mês' })
    const mes = screen.getByRole('group', { name: 'Mês' })
    const filtros = screen
      .getByText('Procurar e filtrar')
      .closest('details') as HTMLDetailsElement
    const vemDepois = (antes: Element, depois: Element) =>
      Boolean(
        antes.compareDocumentPosition(depois) &
        Node.DOCUMENT_POSITION_FOLLOWING,
      )
    expect(vemDepois(mes, lista)).toBe(true)
    expect(
      vemDepois(
        filtros,
        screen.getByRole('navigation', { name: 'Entradas, saídas ou todos' }),
      ),
    ).toBe(true)
    // nada entre o mês e os cartões: o resumo e os 4 filtros estão dentro da parte recolhida
    expect(filtros.open).toBe(false)
    for (const dentro of [
      screen.getByLabelText('Situação'),
      screen.getByLabelText('Categoria'),
      screen.getByLabelText('Buscar por descrição, nome ou fornecedor'),
      screen.getByText('Todo o período'),
      screen.getByText(/^2 títulos · Original/),
    ])
      expect(filtros).toContainElement(dentro)
    await u.click(screen.getByText('Procurar e filtrar'))
    expect(await axe(container)).toHaveNoViolations()

    // com um filtro ligado, a tela diz isso no alto e deixa tirar
    await u.selectOptions(screen.getByLabelText('Situação'), 'Pago')
    const aviso = await screen.findByText('Lista filtrada.')
    expect(vemDepois(aviso, lista)).toBe(true)
    await u.click(screen.getByRole('button', { name: 'Limpar os filtros' }))
    expect(screen.getByTestId('endereco')).toHaveTextContent(
      /^\/financeiro\/entradas$/,
    )
    expect(screen.queryByText('Lista filtrada.')).not.toBeInTheDocument()
  })

  it('no celular, o cartão do título pago em parte diz quanto falta, e a paginação põe os dois botões lado a lado', async () => {
    ehCelular = true
    vi.mocked(api.listarTitulosDoMes).mockResolvedValue([
      linhaDaLista(7, { valor_original: 60, saldo_devedor: 25 }),
      linhaDaLista(8),
    ])
    vi.mocked(api.resumirTitulos).mockResolvedValue({
      total: 60,
      soma_original: 3600,
      soma_saldo: 3565,
    })
    desenhar('/financeiro/entradas')
    const lista = await screen.findByRole('list', { name: 'Títulos do mês' })
    const [emParte, inteiro] = await within(lista).findAllByRole('listitem')
    expect(emParte).toHaveTextContent(/falta R\$\s25,00/)
    expect(inteiro).not.toHaveTextContent('falta')
    const paginas = await screen.findByRole('navigation', {
      name: 'Páginas de títulos',
    })
    // duas colunas iguais; os dois textos ocupam a linha inteira, acima dos botões
    expect(paginas).toHaveClass('max-sm:grid', 'max-sm:grid-cols-2')
    for (const texto of [/^Mostrando/, /^Página 1 de/])
      expect(within(paginas).getByText(texto)).toHaveClass(
        'max-sm:col-span-2',
        'max-sm:order-first',
      )
  })

  it.each([
    ['a página do título', '/financeiro/titulos/7'],
    ['a tela da baixa', '/financeiro/titulos/7/baixa'],
    ['o novo título', '/financeiro/titulos/novo?tipo=entrada'],
  ])(
    'em %s, a trilha diz "Todos os títulos", o mesmo item que o menu marca',
    async (_nome, endereco) => {
      ehCelular = true
      const { container } = desenhar(endereco)
      const trilha = await screen.findByRole('navigation', {
        name: 'Trilha de navegação',
      })
      await waitFor(() =>
        expect(container).not.toHaveTextContent('Carregando o título…'),
      )
      expect(
        within(trilha).getByRole('link', { name: 'Todos os títulos' }),
      ).toHaveAttribute('href', '/financeiro/titulos')
      expect(
        within(trilha).queryByRole('link', { name: 'Entradas' }),
      ).not.toBeInTheDocument()
    },
  )

  it.each(['Renegociado', 'Cancelado'])(
    'título %s: nem a tabela nem o cartão do celular oferecem baixa ou Pix',
    async (status) => {
      vi.mocked(api.listarTitulosDoMes).mockResolvedValue([
        linhaDaLista(7, { status }),
      ])
      const { unmount } = desenhar('/financeiro/entradas')
      await screen.findByRole('link', { name: 'Mensalidade 7' })
      expect(
        screen.queryByRole('button', { name: /Baixar|Dar baixa|Pix/ }),
      ).not.toBeInTheDocument()
      unmount()
      ehCelular = true
      desenhar('/financeiro/entradas')
      await screen.findByRole('link', { name: 'Mensalidade 7' })
      expect(
        screen.queryByRole('button', { name: /Baixar|Dar baixa|Pix/ }),
      ).not.toBeInTheDocument()
    },
  )

  it('no celular, o `?baixar=` da Visão geral também vai para a tela da baixa', async () => {
    ehCelular = true
    desenhar('/financeiro/saidas?vencidos=1&baixar=8')
    await waitFor(() =>
      expect(screen.getByTestId('endereco')).toHaveTextContent(
        '/financeiro/titulos/8/baixa',
      ),
    )
  })
})

describe('a página do título', () => {
  it('mostra os dados, quem paga, a categoria, a origem, as baixas, a nota, a Auditoria e as perguntas; passa no axe', async () => {
    vi.mocked(api.obterTitulo).mockResolvedValue(
      tituloDetalhado({
        status: 'Pago',
        pode_dar_baixa: false,
        saldo_devedor: 0,
        nota_fiscal: '/arquivos/nota.pdf',
        origem: {
          tipo: 'parcela',
          rotulo: 'Parcela de negociação',
          detalhe: 'Parcela 2 de 3 · negociação nº 4 de 05/01/2061',
          id_negociacao: 4,
        },
        baixas: [
          {
            id_lancamento: 51,
            numero_sequencial: 120,
            tipo: 'baixa',
            valor: 60,
            forma_pagamento: 'Pix',
            data: '2061-03-12T00:00:00',
            lancado_em: '2061-03-12T15:00:00',
            conta: {
              id_conta: 3,
              codigo_contabil: '1.1.1',
              descricao_conta: 'Banco do Brasil',
            },
            destinacao: null,
            comprovante: '/arquivos/comprovante.pdf',
            estornado: false,
            motivo_estorno: null,
          },
        ],
        auditoria: {
          situacao: 'Suspenso',
          aprovacoes: 1,
          quorum: 2,
          votos: [
            {
              conselheiro: 'Conselheira Teste',
              decisao: 'Aprovado',
              observacao: null,
              data: '2061-03-20T10:00:00',
            },
          ],
        },
        perguntas: [
          {
            id_questionamento: 1,
            pergunta: 'Por que pagou em Pix?',
            status: 'Respondido',
            data: '2061-03-21T10:00:00',
            respostas: [{ texto: 'Foi o que a pessoa pediu.', data: null }],
          },
        ],
      }),
    )
    const { container } = desenhar('/financeiro/titulos/7', {
      estado: { aviso: 'Título criado.' },
    })
    expect(
      await screen.findByRole('heading', { name: 'Mensalidade de março' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { name: 'Título nº 7', level: 1 }),
    ).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent('Título criado.')
    expect(screen.getByText('4.1.1 — Mensalidades')).toBeInTheDocument()
    expect(screen.getByText('Joana Teste')).toBeInTheDocument()
    expect(screen.getByText('Parcela de negociação')).toBeInTheDocument()
    expect(
      screen.getByText('Parcela 2 de 3 · negociação nº 4 de 05/01/2061'),
    ).toBeInTheDocument()
    const baixas = screen.getByRole('region', { name: 'Baixas' })
    expect(baixas).toHaveTextContent('12/03/2061 · Pix')
    expect(baixas).toHaveTextContent(/R\$\s60,00/)
    expect(baixas).toHaveTextContent(
      'Entrou em 1.1.1 — Banco do Brasil · lançamento nº 120',
    )
    expect(
      within(baixas).getByRole('link', { name: 'Ver comprovante' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('link', { name: 'Ver nota fiscal' }),
    ).toBeInTheDocument()
    const auditoria = screen.getByRole('region', {
      name: 'Auditoria do Conselho Fiscal',
    })
    expect(auditoria).toHaveTextContent(
      'Suspenso: há pergunta do Conselho sem resposta (1 de 2 aprovações)',
    )
    expect(auditoria).toHaveTextContent('Conselheira Teste: Aprovado')
    const perguntas = screen.getByRole('region', {
      name: 'Perguntas do Conselho Fiscal',
    })
    expect(perguntas).toHaveTextContent('Por que pagou em Pix?')
    expect(perguntas).toHaveTextContent('Foi o que a pessoa pediu.')
    // pago: não há baixa a dar
    expect(
      screen.queryByRole('button', { name: 'Dar baixa' }),
    ).not.toBeInTheDocument()
    expect(await axe(container)).toHaveNoViolations()
  })

  it.each(['Renegociado', 'Cancelado'])(
    'título %s: a página dele, a tela da baixa e a janela aberta pelo endereço não deixam dar baixa',
    async (status) => {
      vi.mocked(api.obterTitulo).mockResolvedValue(
        tituloDetalhado({
          status,
          pode_dar_baixa: false,
          credito_disponivel: 25,
        }),
      )
      const semBaixa = () =>
        expect(
          screen.queryByRole('button', {
            name: /baixa|Pix|crédito/i,
          }),
        ).not.toBeInTheDocument()
      const pagina = desenhar('/financeiro/titulos/7')
      await screen.findByRole('heading', { name: 'Mensalidade de março' })
      semBaixa()
      pagina.unmount()
      const tela = desenhar('/financeiro/titulos/7/baixa')
      await screen.findByText(
        `Este título está ${status.toLowerCase()}: não há baixa a dar.`,
      )
      semBaixa()
      tela.unmount()
      desenhar('/financeiro/entradas?baixar=7')
      const janela = await screen.findByRole('alertdialog')
      await within(janela).findByText(
        `Este título está ${status.toLowerCase()}: não há baixa a dar.`,
      )
      expect(
        within(janela).queryByRole('button', { name: 'Confirmar baixa' }),
      ).not.toBeInTheDocument()
    },
  )

  it('no celular, os botões ficam no fim dos dados, com "Ver Pix (copia e cola)"', async () => {
    ehCelular = true
    desenhar('/financeiro/titulos/7')
    const nota = await screen.findByText('Nota fiscal')
    const baixar = screen.getByRole('button', { name: 'Dar baixa' })
    const pix = screen.getByRole('button', { name: 'Ver Pix (copia e cola)' })
    for (const [antes, depois] of [
      [nota, baixar],
      [baixar, pix],
      [pix, screen.getByRole('region', { name: 'Baixas' })],
    ] as const)
      expect(
        antes.compareDocumentPosition(depois) &
          Node.DOCUMENT_POSITION_FOLLOWING,
      ).toBeTruthy()
  })

  it('a baixa estornada não usa o vermelho, que é só de atraso e de erro', async () => {
    vi.mocked(api.obterTitulo).mockResolvedValue(
      tituloDetalhado({
        baixas: [
          {
            id_lancamento: 51,
            numero_sequencial: 120,
            tipo: 'baixa',
            valor: 60,
            forma_pagamento: 'Pix',
            data: '2061-03-12T00:00:00',
            lancado_em: '2061-03-12T15:00:00',
            conta: null,
            destinacao: null,
            comprovante: null,
            estornado: true,
            motivo_estorno: 'valor errado',
          },
        ],
      }),
    )
    desenhar('/financeiro/titulos/7')
    const estornada = await screen.findByText('Estornada: valor errado')
    expect(estornada).not.toHaveClass('text-destructive')
  })

  it('"Aplicar crédito" só aparece quando o associado tem crédito', async () => {
    const { unmount } = desenhar('/financeiro/titulos/7')
    expect(
      await screen.findByRole('button', { name: 'Dar baixa' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Ver Pix' })).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: /crédito/ }),
    ).not.toBeInTheDocument()
    unmount()

    vi.mocked(api.obterTitulo).mockResolvedValue(
      tituloDetalhado({ credito_disponivel: 25 }),
    )
    desenhar('/financeiro/titulos/7')
    expect(
      await screen.findByRole('button', { name: 'Aplicar crédito' }),
    ).toBeInTheDocument()
  })

  it('o título que não existe diz isso', async () => {
    vi.mocked(api.obterTitulo).mockRejectedValue(
      new api.ApiError(404, 'Título não encontrado.'),
    )
    desenhar('/financeiro/titulos/999')
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Título não encontrado.',
    )
  })
})

describe('a nota fiscal e o histórico no título aberto', () => {
  const notaDe = (nome: string) =>
    new File(['%PDF'], nome, { type: 'application/pdf' })

  it('conta o histórico, com a data e quem fez; "Lançado por" mostra o nome e o cargo', async () => {
    vi.mocked(api.obterTitulo).mockResolvedValue(
      tituloDetalhado({
        historico: [
          {
            data: '2061-03-01',
            texto: 'Lançado por Ana Teste, 1º Tesoureiro (Mensalidade)',
          },
          { data: '2061-03-11', texto: 'Passou do vencimento sem baixa' },
        ],
      }),
    )
    const { container } = desenhar('/financeiro/titulos/7')
    const historico = await screen.findByRole('region', {
      name: 'Histórico deste título',
    })
    const linhas = within(historico).getAllByRole('listitem')
    expect(linhas.map((l) => l.textContent)).toEqual([
      '01/03/2061 · Lançado por Ana Teste, 1º Tesoureiro (Mensalidade)',
      '11/03/2061 · Passou do vencimento sem baixa',
    ])
    expect(
      screen.getByText('Tesoureiro Teste, 1º Tesoureiro · 01/03/2061'),
    ).toBeInTheDocument()
    expect(await axe(container)).toHaveNoViolations()
  })

  it('anexa a nota de um título já lançado: escolhe o arquivo, confere e guarda; passa no axe', async () => {
    const u = userEvent.setup()
    vi.mocked(api.anexarNotaFiscal).mockResolvedValue({
      mensagem: 'Nota fiscal anexada.',
      nota_fiscal: '/uploads/comprovantes/n.pdf',
    })
    const { container } = desenhar('/financeiro/titulos/7')
    expect(
      await screen.findByText('Ainda não anexada · PDF ou foto'),
    ).toBeInTheDocument()
    const guardar = { name: 'Guardar a nota fiscal' }
    // antes de escolher o arquivo não há o que guardar
    expect(screen.queryByRole('button', guardar)).not.toBeInTheDocument()
    await u.upload(screen.getByLabelText('Nota fiscal'), notaDe('nota.pdf'))
    expect(await screen.findByText('nota.pdf')).toBeInTheDocument()
    expect(api.anexarNotaFiscal).not.toHaveBeenCalled()
    expect(await axe(container)).toHaveNoViolations()

    vi.mocked(api.obterTitulo).mockResolvedValue(
      tituloDetalhado({ nota_fiscal: '/uploads/comprovantes/n.pdf' }),
    )
    await u.dblClick(screen.getByRole('button', guardar))
    expect(await screen.findByText('Nota fiscal anexada')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Ver nota fiscal' })).toBeVisible()
    expect(screen.queryByLabelText('Nota fiscal')).not.toBeInTheDocument()
    expect(api.anexarNotaFiscal).toHaveBeenCalledTimes(1)
    expect(vi.mocked(api.anexarNotaFiscal).mock.calls[0]![0]).toBe(7)
  })

  it('dois cliques seguidos em "Guardar a nota fiscal" mandam um pedido só; depois de uma recusa, dá para tentar de novo', async () => {
    const u = userEvent.setup()
    vi.mocked(api.anexarNotaFiscal).mockRejectedValue(new Error('Sem conexão.'))
    desenhar('/financeiro/titulos/7')
    await u.upload(
      await screen.findByLabelText('Nota fiscal'),
      notaDe('nota.pdf'),
    )
    const botao = await screen.findByRole('button', {
      name: 'Guardar a nota fiscal',
    })
    // sem espera entre os cliques: o segundo chega antes de o botão se redesenhar desligado
    fireEvent.click(botao)
    fireEvent.click(botao)
    expect(await screen.findByRole('alert')).toHaveTextContent('Sem conexão.')
    expect(api.anexarNotaFiscal).toHaveBeenCalledTimes(1)
    await u.click(screen.getByRole('button', { name: 'Guardar a nota fiscal' }))
    await waitFor(() => expect(api.anexarNotaFiscal).toHaveBeenCalledTimes(2))
  })

  it('no título que o Conselho Fiscal já aprovou, explica que ele precisa ser reaberto e não oferece anexar; passa no axe', async () => {
    const auditoria = {
      situacao: 'Aprovado',
      aprovacoes: 2,
      quorum: 2,
      votos: [],
    }
    vi.mocked(api.obterTitulo).mockResolvedValue(tituloDetalhado({ auditoria }))
    const { container, unmount } = desenhar('/financeiro/titulos/7')
    expect(
      await screen.findByText(
        'O Conselho Fiscal já aprovou este título, e ele está travado. Para anexar a nota, peça a um conselheiro que reabra a auditoria do título.',
      ),
    ).toBeInTheDocument()
    expect(screen.queryByLabelText('Nota fiscal')).not.toBeInTheDocument()
    expect(await axe(container)).toHaveNoViolations()
    unmount()

    // com a nota já anexada, ela continua à vista
    vi.mocked(api.obterTitulo).mockResolvedValue(
      tituloDetalhado({
        auditoria,
        nota_fiscal: '/uploads/comprovantes/n.pdf',
      }),
    )
    desenhar('/financeiro/titulos/7')
    expect(
      await screen.findByRole('link', { name: 'Ver nota fiscal' }),
    ).toBeVisible()
    expect(screen.queryByText(/ele está travado/)).not.toBeInTheDocument()
  })

  it('a recusa do servidor aparece e o arquivo escolhido continua lá', async () => {
    const u = userEvent.setup()
    vi.mocked(api.anexarNotaFiscal).mockRejectedValue(
      new Error('Este título já tem a nota fiscal.'),
    )
    desenhar('/financeiro/titulos/7')
    await u.upload(
      await screen.findByLabelText('Nota fiscal'),
      notaDe('outra.pdf'),
    )
    await u.click(
      await screen.findByRole('button', { name: 'Guardar a nota fiscal' }),
    )
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Este título já tem a nota fiscal.',
    )
    expect(screen.getByText('outra.pdf')).toBeInTheDocument()
  })
})

describe('a janela da baixa (computador)', () => {
  it('entrada sem crédito: abas Dar baixa e Pix, com papel de abas; Esc fecha e o foco volta ao botão; passa no axe', async () => {
    const u = userEvent.setup()
    desenhar('/financeiro/titulos/7')
    const botao = await screen.findByRole('button', { name: 'Dar baixa' })
    await u.click(botao)
    const janela = await screen.findByRole('alertdialog', {
      name: 'Receber: dar baixa',
    })
    const abas = within(janela).getByRole('tablist', {
      name: 'Como receber ou pagar',
    })
    expect(
      within(abas)
        .getAllByRole('tab')
        .map((a) => a.textContent),
    ).toEqual(['Dar baixa', 'Pix'])
    expect(within(janela).getByLabelText('Valor pago (R$) *')).toHaveValue(
      '60,00',
    )
    expect(await axe(document.body)).toHaveNoViolations()
    await u.click(within(abas).getByRole('tab', { name: 'Pix' }))
    expect(
      await within(janela).findByRole('button', { name: 'Copiar código Pix' }),
    ).toBeInTheDocument()
    expect(
      within(janela).getByText(/para a associação\. Mostre o QR/),
    ).toBeVisible()
    expect(
      within(janela).getByText(
        'O Pix não dá baixa sozinho: quando o dinheiro aparecer no extrato, volte e use "Dar baixa".',
      ),
    ).toBeVisible()
    await u.keyboard('{Escape}')
    await waitFor(() =>
      expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument(),
    )
    expect(botao).toHaveFocus()
  })

  it('entrada com crédito: a aba "Usar crédito" com o valor', async () => {
    const u = userEvent.setup()
    vi.mocked(api.obterTitulo).mockResolvedValue(
      tituloDetalhado({ credito_disponivel: 25 }),
    )
    vi.mocked(api.listarCreditosAssociado).mockResolvedValue([
      { id_credito: 2, valor: 25, origem: 'Pagou a mais em fevereiro' },
    ] as Awaited<ReturnType<typeof api.listarCreditosAssociado>>)
    desenhar('/financeiro/titulos/7')
    await u.click(
      await screen.findByRole('button', { name: 'Aplicar crédito' }),
    )
    const janela = await screen.findByRole('alertdialog')
    const aba = within(janela).getByRole('tab', {
      name: /^Usar crédito · R\$\s25,00$/,
    })
    expect(aba).toHaveAttribute('aria-selected', 'true')
    // como no desenho: "Aplicar crédito" (só com o crédito e a conta escolhidos) e "Cancelar", que fecha a janela
    expect(
      await within(janela).findByRole('button', { name: 'Aplicar crédito' }),
    ).toBeDisabled()
    await u.click(within(janela).getByRole('button', { name: 'Cancelar' }))
    await waitFor(() =>
      expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument(),
    )
  })

  it('saída: só a aba "Dar baixa" (sem Pix nem crédito)', async () => {
    const u = userEvent.setup()
    desenhar('/financeiro/titulos/8')
    await u.click(await screen.findByRole('button', { name: 'Dar baixa' }))
    const janelaDaSaida = await screen.findByRole('alertdialog', {
      name: 'Pagar: dar baixa',
    })
    expect(
      within(janelaDaSaida)
        .getAllByRole('tab')
        .map((a) => a.textContent),
    ).toEqual(['Dar baixa'])
    expect(
      within(janelaDaSaida).getByLabelText('De onde saiu o dinheiro *'),
    ).toBeInTheDocument()
    // o alto da janela, como no desenho: a saída em atraso "venceu" e o saldo devedor à direita
    expect(
      within(janelaDaSaida).getByText(/^Venceu em 10\/03\/2061/),
    ).toBeVisible()
    expect(within(janelaDaSaida).getByText('Saldo devedor')).toBeVisible()
  })

  it('"Confirmar baixa" manda o que foi escrito ("45,50" vira "45.50") com a chave de envio; o clique duplo manda uma vez só', async () => {
    const u = userEvent.setup()
    let responder: (
      v: Awaited<ReturnType<typeof api.darBaixaComChave>>,
    ) => void = () => {}
    vi.mocked(api.darBaixaComChave).mockImplementation(
      () => new Promise((resolve) => (responder = resolve)),
    )
    desenhar('/financeiro/titulos/7')
    await u.click(await screen.findByRole('button', { name: 'Dar baixa' }))
    const janela = await screen.findByRole('alertdialog')
    const valor = within(janela).getByLabelText('Valor pago (R$) *')
    await u.clear(valor)
    await u.type(valor, '45,50')
    await u.selectOptions(
      within(janela).getByLabelText('Forma de pagamento *'),
      'Pix',
    )
    await waitFor(() =>
      expect(
        within(janela).getByRole('option', { name: '1.1.1 — Banco do Brasil' }),
      ).toBeInTheDocument(),
    )
    await u.selectOptions(
      within(janela).getByLabelText('Conta que recebeu *'),
      '3',
    )
    const confirmar = within(janela).getByRole('button', {
      name: 'Confirmar baixa',
    })
    fireEvent.click(confirmar)
    fireEvent.click(confirmar)
    await waitFor(() => expect(api.darBaixaComChave).toHaveBeenCalledTimes(1))
    expect(
      within(janela).getByRole('button', { name: 'Registrando…' }),
    ).toBeDisabled()
    // enquanto espera, o Esc não fecha a janela
    await u.keyboard('{Escape}')
    expect(screen.getByRole('alertdialog')).toBeInTheDocument()
    const enviado = vi.mocked(api.darBaixaComChave).mock.calls[0]![0]
    expect(enviado).toMatchObject({
      id_titulo: 7,
      valor_pago: '45.50',
      forma_pagamento: 'Pix',
      id_conta_contabil_contrapartida: 3,
    })
    expect(enviado.chave_idempotencia).toMatch(/^[A-Za-z0-9-]{16,64}$/)
    responder({
      mensagem: 'ok',
      saldo_restante: 14.5,
      id_lancamento: 1,
      numero_sequencial: 121,
      id_credito_gerado: null,
    })
    await waitFor(() =>
      expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument(),
    )
    expect(screen.getByRole('status')).toHaveTextContent(
      /Baixa registrada \(lançamento nº 121\)\. Saldo do título: R\$\s14,50\./,
    )
    expect(api.darBaixaComChave).toHaveBeenCalledTimes(1)
  })

  it('se o mesmo envio chegar duas vezes (409 do servidor), a tela diz que já estava registrada', async () => {
    const u = userEvent.setup()
    vi.mocked(api.darBaixaComChave).mockRejectedValue(
      new api.ApiError(409, 'Este envio já foi registrado.', [], undefined, {
        mensagem: 'Este envio já foi registrado.',
        id_titulo: 7,
      }),
    )
    desenhar('/financeiro/titulos/7')
    await u.click(await screen.findByRole('button', { name: 'Dar baixa' }))
    const janela = await screen.findByRole('alertdialog')
    await u.selectOptions(
      within(janela).getByLabelText('Forma de pagamento *'),
      'Pix',
    )
    await waitFor(() =>
      expect(
        within(janela).getByRole('option', { name: '1.1.1 — Banco do Brasil' }),
      ).toBeInTheDocument(),
    )
    await u.selectOptions(
      within(janela).getByLabelText('Conta que recebeu *'),
      '3',
    )
    await u.click(
      within(janela).getByRole('button', { name: 'Confirmar baixa' }),
    )
    expect(await screen.findByRole('status')).toHaveTextContent(
      'Esta baixa já tinha sido registrada',
    )
  })

  it('a saída cuja categoria exige o comprovante não sai sem ele', async () => {
    const u = userEvent.setup()
    desenhar('/financeiro/titulos/8')
    await u.click(await screen.findByRole('button', { name: 'Dar baixa' }))
    const janela = await screen.findByRole('alertdialog')
    await u.selectOptions(
      within(janela).getByLabelText('Forma de pagamento *'),
      'Pix',
    )
    await waitFor(() =>
      expect(
        within(janela).getByRole('option', { name: '1.1.1 — Banco do Brasil' }),
      ).toBeInTheDocument(),
    )
    await u.selectOptions(
      within(janela).getByLabelText('De onde saiu o dinheiro *'),
      '3',
    )
    await u.click(
      within(janela).getByRole('button', { name: 'Confirmar baixa' }),
    )
    expect(
      await within(janela).findAllByText(
        'Anexe o comprovante: a categoria deste título exige.',
      ),
    ).not.toHaveLength(0)
    expect(api.darBaixaComChave).not.toHaveBeenCalled()
  })
})

// Correções do portão (30/12/2026): a data, o anexo e as abas da baixa.
describe('a baixa não perde nem aceita o que não deve', () => {
  type Usuario = ReturnType<typeof userEvent.setup>

  async function abrirPreenchida(u: Usuario) {
    desenhar('/financeiro/titulos/7')
    await u.click(await screen.findByRole('button', { name: 'Dar baixa' }))
    const janela = within(await screen.findByRole('alertdialog'))
    await janela.findByRole('option', { name: '1.1.1 — Banco do Brasil' })
    await u.selectOptions(janela.getByLabelText('Forma de pagamento *'), 'Pix')
    await u.selectOptions(janela.getByLabelText('Conta que recebeu *'), '3')
    return janela
  }
  const recibo = (nome = 'recibo.pdf') =>
    new File(['x'], nome, { type: 'application/pdf' })
  const baixaCerta = {
    mensagem: 'ok',
    saldo_restante: 0,
    id_lancamento: 1,
    numero_sequencial: 140,
    id_credito_gerado: null,
  }

  it('data no futuro é recusada na tela; hoje vale', async () => {
    noDia('2061-03-15T12:00:00')
    const u = userEvent.setup()
    vi.mocked(api.darBaixaComChave).mockResolvedValue(baixaCerta)
    const janela = await abrirPreenchida(u)
    const data = janela.getByLabelText('Data (vazia = hoje)')
    expect(data).toHaveAttribute('max', '2061-03-15')
    fireEvent.change(data, { target: { value: '2061-03-16' } })
    await u.click(janela.getByRole('button', { name: 'Confirmar baixa' }))
    expect(
      await janela.findByText(
        'A data não pode estar no futuro: aqui só se registra o que já aconteceu.',
      ),
    ).toBeVisible()
    expect(api.darBaixaComChave).not.toHaveBeenCalled()
    fireEvent.change(data, { target: { value: '2061-03-15' } })
    await u.click(janela.getByRole('button', { name: 'Confirmar baixa' }))
    await waitFor(() => expect(api.darBaixaComChave).toHaveBeenCalledTimes(1))
  })

  it('enquanto o comprovante sobe, não dá para confirmar (nem com Enter) e a tela diz por quê; depois ele vai junto', async () => {
    const u = userEvent.setup()
    let terminar: (v: { comprovante: string }) => void = () => {}
    vi.mocked(api.enviarComprovante).mockImplementation(
      () => new Promise((resolve) => (terminar = resolve)),
    )
    vi.mocked(api.darBaixaComChave).mockResolvedValue(baixaCerta)
    const janela = await abrirPreenchida(u)
    await u.upload(janela.getByLabelText('Comprovante (opcional)'), recibo())
    const esperando = janela.getByRole('button', {
      name: 'Espere o arquivo subir…',
    })
    expect(esperando).toBeDisabled()
    expect(janela.getByText(/Enviando o arquivo/)).toBeVisible()
    await u.type(janela.getByLabelText('Valor pago (R$) *'), '{Enter}')
    expect(api.darBaixaComChave).not.toHaveBeenCalled()

    terminar({ comprovante: '/arquivos/recibo.pdf' })
    await u.click(
      await janela.findByRole('button', { name: 'Confirmar baixa' }),
    )
    await waitFor(() => expect(api.darBaixaComChave).toHaveBeenCalledTimes(1))
    expect(vi.mocked(api.darBaixaComChave).mock.calls[0]![0]).toMatchObject({
      comprovante: '/arquivos/recibo.pdf',
    })
  })

  it('se o arquivo não sobe, a tela avisa, o botão volta e o mesmo arquivo pode ser escolhido de novo', async () => {
    const u = userEvent.setup()
    vi.mocked(api.enviarComprovante).mockRejectedValueOnce(
      new Error('O arquivo não subiu.'),
    )
    const janela = await abrirPreenchida(u)
    const campo = janela.getByLabelText<HTMLInputElement>(
      'Comprovante (opcional)',
    )
    await u.upload(campo, recibo())
    expect(await janela.findByText('O arquivo não subiu.')).toBeVisible()
    expect(campo.files).toHaveLength(0)
    expect(
      janela.getByRole('button', { name: 'Confirmar baixa' }),
    ).toBeEnabled()
    await u.upload(campo, recibo())
    expect(await janela.findByText('Comprovante: anexado.')).toBeVisible()
    expect(janela.queryByText('O arquivo não subiu.')).not.toBeInTheDocument()
  })

  it('o anexo mostra o nome do arquivo e dá para tirar', async () => {
    const u = userEvent.setup()
    vi.mocked(api.darBaixaComChave).mockResolvedValue(baixaCerta)
    const janela = await abrirPreenchida(u)
    const campo = janela.getByLabelText<HTMLInputElement>(
      'Comprovante (opcional)',
    )
    await u.upload(campo, recibo('conta errada.pdf'))
    expect(await janela.findByText('conta errada.pdf')).toBeVisible()
    await u.click(
      janela.getByRole('button', { name: 'Tirar o arquivo: Comprovante' }),
    )
    expect(janela.queryByText('Comprovante: anexado.')).not.toBeInTheDocument()
    expect(campo.files).toHaveLength(0)
    expect(campo).toHaveFocus()
    await u.click(janela.getByRole('button', { name: 'Confirmar baixa' }))
    await waitFor(() => expect(api.darBaixaComChave).toHaveBeenCalledTimes(1))
    expect(
      vi.mocked(api.darBaixaComChave).mock.calls[0]![0].comprovante,
    ).toBeUndefined()
  })

  it('ir ao Pix e voltar não apaga o que já foi preenchido; o Pix só é pedido quando a aba é aberta', async () => {
    const u = userEvent.setup()
    const janela = await abrirPreenchida(u)
    const valor = janela.getByLabelText('Valor pago (R$) *')
    await u.clear(valor)
    await u.type(valor, '12,34')
    await u.upload(janela.getByLabelText('Comprovante (opcional)'), recibo())
    await janela.findByText('recibo.pdf')
    expect(api.obterPixTitulo).not.toHaveBeenCalled()

    await u.click(janela.getByRole('tab', { name: 'Pix' }))
    await janela.findByRole('button', { name: 'Copiar código Pix' })
    expect(janela.getAllByRole('tabpanel')).toHaveLength(1)
    await u.click(janela.getByRole('tab', { name: 'Dar baixa' }))
    expect(janela.getByLabelText('Valor pago (R$) *')).toHaveValue('12,34')
    expect(janela.getByLabelText('Forma de pagamento *')).toHaveValue('Pix')
    expect(janela.getByLabelText('Conta que recebeu *')).toHaveValue('3')
    expect(janela.getByText('recibo.pdf')).toBeVisible()
  })
})

describe('pagou a mais', () => {
  it('num título de associado, a sobra vira crédito: a janela pede a conta de adiantamento', async () => {
    const u = userEvent.setup()
    desenhar('/financeiro/titulos/7')
    await u.click(await screen.findByRole('button', { name: 'Dar baixa' }))
    const janela = await screen.findByRole('alertdialog')
    const valor = within(janela).getByLabelText('Valor pago (R$) *')
    await u.clear(valor)
    await u.type(valor, '70,00')
    expect(
      await within(janela).findByLabelText('Conta de adiantamento (Passivo) *'),
    ).toBeInTheDocument()
  })

  it('num título sem associado (a conta do fornecedor), o valor não pode passar do saldo e nada vai ao servidor', async () => {
    const u = userEvent.setup()
    desenhar('/financeiro/titulos/8')
    await u.click(await screen.findByRole('button', { name: 'Dar baixa' }))
    const janela = await screen.findByRole('alertdialog')
    const valor = within(janela).getByLabelText('Valor pago (R$) *')
    await u.clear(valor)
    await u.type(valor, '311,00')
    expect(
      within(janela).queryByLabelText('Conta de adiantamento (Passivo) *'),
    ).not.toBeInTheDocument()
    await u.click(
      within(janela).getByRole('button', { name: 'Confirmar baixa' }),
    )
    expect(
      (
        await within(janela).findAllByText(
          /^O valor passa do saldo \(R\$\s310,00\): só num título de associado a sobra vira crédito\.$/,
        )
      ).length,
    ).toBeGreaterThan(0)
    expect(api.darBaixaComChave).not.toHaveBeenCalled()
  })
})

describe('a tela da baixa (celular)', () => {
  it('o título no alto, "Ver Pix", os campos e "Confirmar baixa" no fim; ao terminar volta à página do título com o aviso; passa no axe', async () => {
    ehCelular = true
    const u = userEvent.setup()
    vi.mocked(api.darBaixaComChave).mockResolvedValue({
      mensagem: 'ok',
      saldo_restante: 0,
      id_lancamento: 1,
      numero_sequencial: 130,
      id_credito_gerado: null,
    })
    const { container } = desenhar('/financeiro/titulos/7/baixa')
    expect(
      await screen.findByRole('heading', { name: 'Dar baixa', level: 1 }),
    ).toBeInTheDocument()
    expect(
      await screen.findByText('Mensalidade de março · Joana Teste'),
    ).toBeInTheDocument()
    const verPix = screen.getByRole('button', { name: 'Ver Pix' })
    expect(verPix).toHaveAttribute('aria-expanded', 'false')
    expect(
      screen.queryByRole('button', { name: 'Usar crédito' }),
    ).not.toBeInTheDocument()
    // os campos na ordem do desenho do celular: valor, forma, conta, data e, por último, o comprovante
    const campos = [
      'Valor pago (R$) *',
      'Forma de pagamento *',
      'Conta que recebeu *',
      'Data (vazia = hoje)',
      'Destinação (centro de custo)',
      'Comprovante (opcional)',
    ].map((rotulo) => screen.getByLabelText(rotulo))
    expect(
      Array.from(container.querySelectorAll('form input, form select')),
    ).toEqual(campos)
    // o botão de confirmar é o último campo do formulário (no fim, longe da borda de baixo)
    const botoes = screen.getAllByRole('button')
    const confirmar = screen.getByRole('button', { name: 'Confirmar baixa' })
    expect(botoes.indexOf(confirmar)).toBeGreaterThan(botoes.indexOf(verPix))
    expect(await axe(container)).toHaveNoViolations()

    await u.click(verPix)
    expect(screen.getByTestId('endereco')).toHaveTextContent('?aba=pix')
    expect(
      await screen.findByRole('button', { name: 'Copiar código Pix' }),
    ).toBeInTheDocument()

    await u.selectOptions(screen.getByLabelText('Forma de pagamento *'), 'Pix')
    await waitFor(() =>
      expect(
        screen.getByRole('option', { name: '1.1.1 — Banco do Brasil' }),
      ).toBeInTheDocument(),
    )
    await u.selectOptions(screen.getByLabelText('Conta que recebeu *'), '3')
    await u.click(confirmar)
    await waitFor(() =>
      expect(screen.getByTestId('endereco')).toHaveTextContent(
        /^\/financeiro\/titulos\/7$/,
      ),
    )
    expect(
      await screen.findByText(/lançamento nº 130/, {
        selector: '[role="status"]',
      }),
    ).toBeInTheDocument()
  })
})

async function preencherOQueE(
  u: ReturnType<typeof userEvent.setup>,
  {
    tipo,
    descricao,
    categoria,
  }: { tipo: 'A receber' | 'A pagar'; descricao: string; categoria: string },
) {
  await u.click(screen.getByRole('radio', { name: new RegExp(`^${tipo}`) }))
  await u.type(screen.getByLabelText('Descrição *'), descricao)
  await waitFor(() =>
    expect(screen.getByRole('option', { name: categoria })).toBeInTheDocument(),
  )
  await u.selectOptions(
    screen.getByLabelText('Categoria (conta contábil) *'),
    screen.getByRole('option', { name: categoria }),
  )
}

describe('o novo título', () => {
  it('no computador, tudo numa tela; sem "já foi pago", cria o título em aberto com a chave e vai para a página dele; passa no axe', async () => {
    const u = userEvent.setup()
    vi.mocked(api.criarTituloNovo).mockResolvedValue({
      mensagem: 'Título registrado.',
      id_titulo: 40,
    })
    const { container } = desenhar('/financeiro/titulos/novo?tipo=entrada')
    expect(
      await screen.findByRole('heading', { name: 'Novo título', level: 1 }),
    ).toBeInTheDocument()
    // as duas colunas aparecem juntas, sem passos
    expect(screen.queryByText(/Passo 1 de 3/)).not.toBeInTheDocument()
    expect(screen.getByLabelText('Valor (R$) *')).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: /^A receber/ })).toBeChecked()
    // como no desenho: no fim, "Cancelar" e depois "Criar título"
    expect(
      screen
        .getByRole('button', { name: 'Cancelar' })
        .compareDocumentPosition(
          screen.getByRole('button', { name: 'Criar título' }),
        ) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy()
    // a categoria sintética (só de agrupar) não aparece
    await waitFor(() =>
      expect(
        screen.getByRole('option', { name: '4.1.1 — Mensalidades' }),
      ).toBeInTheDocument(),
    )
    expect(
      screen.queryByRole('option', { name: /Receitas sociais/ }),
    ).not.toBeInTheDocument()
    expect(await axe(container)).toHaveNoViolations()

    await preencherOQueE(u, {
      tipo: 'A receber',
      descricao: 'Inscrições do bazar',
      categoria: '4.1.1 — Mensalidades',
    })
    await u.type(screen.getByLabelText('Valor (R$) *'), '1.234,50')
    fireEvent.change(screen.getByLabelText('Vencimento *'), {
      target: { value: '2061-12-10' },
    })
    await u.click(screen.getByRole('radio', { name: 'Associado' }))
    await u.selectOptions(screen.getByLabelText('Associado *'), '3')
    await u.click(screen.getByRole('button', { name: 'Criar título' }))
    await waitFor(() =>
      expect(screen.getByTestId('endereco')).toHaveTextContent(
        /^\/financeiro\/titulos\/40$/,
      ),
    )
    const enviado = vi.mocked(api.criarTituloNovo).mock.calls[0]![0]
    expect(enviado).toEqual({
      tipo_titulo: 'A Receber',
      id_conta_contabil: 1,
      id_associado: 3,
      id_fornecedor: undefined,
      descricao: 'Inscrições do bazar',
      valor_original: '1234.50',
      data_vencimento: '2061-12-10',
      chave_idempotencia: expect.stringMatching(/^[A-Za-z0-9-]{16,64}$/),
    })
    expect(api.registrarEntrada).not.toHaveBeenCalled()
  })

  it('entrada "Sim, já entrou": cria e dá a baixa de uma vez (uma chamada só, mesmo com clique duplo)', async () => {
    noDia('2061-03-15T12:00:00')
    const u = userEvent.setup()
    let responder: (v: api.EntradaRegistrada) => void = () => {}
    vi.mocked(api.registrarEntrada).mockImplementation(
      () => new Promise((resolve) => (responder = resolve)),
    )
    desenhar('/financeiro/titulos/novo?tipo=entrada')
    await screen.findByRole('heading', { name: 'Novo título', level: 1 })
    await preencherOQueE(u, {
      tipo: 'A receber',
      descricao: 'Doação do bazar',
      categoria: '4.1.1 — Mensalidades',
    })
    await u.type(screen.getByLabelText('Valor (R$) *'), '80')
    fireEvent.change(screen.getByLabelText('Vencimento *'), {
      target: { value: '2061-03-10' },
    })
    await u.click(screen.getByRole('radio', { name: 'Sim, já entrou' }))
    fireEvent.change(screen.getByLabelText('Data em que entrou *'), {
      target: { value: '2061-03-10' },
    })
    await u.selectOptions(screen.getByLabelText('Forma de pagamento *'), 'Pix')
    await u.selectOptions(screen.getByLabelText('Conta que recebeu *'), '3')
    const botao = screen.getByRole('button', { name: 'Registrar entrada' })
    fireEvent.click(botao)
    fireEvent.click(botao)
    await waitFor(() => expect(api.registrarEntrada).toHaveBeenCalledTimes(1))
    expect(api.criarTituloNovo).not.toHaveBeenCalled()
    expect(vi.mocked(api.registrarEntrada).mock.calls[0]![0]).toMatchObject({
      id_conta_contabil: 1,
      descricao: 'Doação do bazar',
      valor: '80.00',
      data_vencimento: '2061-03-10',
      data_recebimento: '2061-03-10',
      forma_pagamento: 'Pix',
      id_conta_contabil_contrapartida: 3,
    })
    responder({
      mensagem: 'Entrada registrada.',
      id_titulo: 41,
      id_lancamento: 5,
      numero_sequencial: 140,
    })
    await waitFor(() =>
      expect(screen.getByTestId('endereco')).toHaveTextContent(
        /^\/financeiro\/titulos\/41$/,
      ),
    )
    expect(api.registrarEntrada).toHaveBeenCalledTimes(1)
  })

  it('saída "Sim, já paguei": segue o Registrar saída (nota fiscal, comprovante e quem recebeu obrigatórios) e avisa o lançamento tardio', async () => {
    noDia('2061-03-17T12:00:00')
    const u = userEvent.setup()
    vi.mocked(api.registrarSaidaComChave).mockResolvedValue({
      mensagem: 'Saída registrada.',
      id_titulo: 42,
      id_lancamento: 6,
      numero_sequencial: 141,
      dias_ate_o_lancamento: 12,
      lancamento_tardio: true,
    })
    desenhar('/financeiro/titulos/novo?tipo=saida')
    await screen.findByRole('heading', { name: 'Novo título', level: 1 })
    expect(screen.getByRole('radio', { name: /^A pagar/ })).toBeChecked()
    await preencherOQueE(u, {
      tipo: 'A pagar',
      descricao: 'Conta de energia de março',
      categoria: '5.1.1 — Energia elétrica',
    })
    await u.type(screen.getByLabelText('Valor (R$) *'), '310,00')
    fireEvent.change(screen.getByLabelText('Vencimento *'), {
      target: { value: '2061-03-05' },
    })
    await u.click(screen.getByRole('radio', { name: 'Sim, já paguei' }))
    expect(screen.getByLabelText('Data da despesa *')).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Data do pagamento *'), {
      target: { value: '2061-03-05' },
    })
    await u.selectOptions(screen.getByLabelText('Forma de pagamento *'), 'Pix')
    await u.selectOptions(
      screen.getByLabelText('De onde saiu o dinheiro *'),
      '3',
    )
    await u.click(screen.getByRole('button', { name: 'Registrar saída' }))
    // recusado na tela: sem quem recebeu, sem nota fiscal, sem comprovante
    expect(
      await screen.findAllByText(
        'Numa saída já paga, diga quem recebeu: um fornecedor ou um associado.',
      ),
    ).not.toHaveLength(0)
    expect(screen.getAllByText('Anexe a nota fiscal.')).not.toHaveLength(0)
    expect(
      screen.getAllByText('Anexe o comprovante do pagamento.'),
    ).not.toHaveLength(0)
    expect(api.registrarSaidaComChave).not.toHaveBeenCalled()

    await u.click(screen.getByRole('radio', { name: 'Fornecedor' }))
    await u.selectOptions(screen.getByLabelText('Fornecedor *'), '11')
    await u.upload(
      screen.getByLabelText('Nota fiscal *'),
      new File(['nf'], 'nota.pdf', { type: 'application/pdf' }),
    )
    await u.upload(
      screen.getByLabelText('Comprovante do pagamento *'),
      new File(['pix'], 'pix.pdf', { type: 'application/pdf' }),
    )
    await screen.findByText('Comprovante do pagamento: anexado.')
    await u.click(screen.getByRole('button', { name: 'Registrar saída' }))
    await waitFor(() =>
      expect(screen.getByTestId('endereco')).toHaveTextContent(
        /^\/financeiro\/titulos\/42$/,
      ),
    )
    expect(
      vi.mocked(api.registrarSaidaComChave).mock.calls[0]![0],
    ).toMatchObject({
      id_conta_contabil: 2,
      descricao: 'Conta de energia de março',
      valor: '310.00',
      data_despesa: '2061-03-05',
      data_pagamento: '2061-03-05',
      forma_pagamento: 'Pix',
      id_conta_contabil_contrapartida: 3,
      id_fornecedor: 11,
      nota_fiscal: '/arquivos/nota.pdf',
      comprovante: '/arquivos/pix.pdf',
    })
    expect(
      await screen.findByText(/lançamento tardio/, {
        selector: '[role="status"]',
      }),
    ).toHaveTextContent('lançada 12 dias depois do pagamento')
  })

  it('na saída já paga, o botão espera a nota fiscal e o comprovante terminarem de subir', async () => {
    const u = userEvent.setup()
    const terminar: (() => void)[] = []
    vi.mocked(api.enviarComprovante).mockImplementation(
      (arquivo) =>
        new Promise((resolve) =>
          terminar.push(() =>
            resolve({ comprovante: `/arquivos/${arquivo.name}` }),
          ),
        ),
    )
    desenhar('/financeiro/titulos/novo?tipo=saida')
    await u.click(await screen.findByText('Sim, já paguei'))
    const arquivo = (nome: string) =>
      new File(['x'], nome, { type: 'application/pdf' })
    await u.upload(screen.getByLabelText('Nota fiscal *'), arquivo('nota.pdf'))
    await u.upload(
      screen.getByLabelText('Comprovante do pagamento *'),
      arquivo('pix.pdf'),
    )
    const esperando = { name: 'Espere o arquivo subir…' }
    expect(screen.getByRole('button', esperando)).toBeDisabled()
    terminar[0]!()
    await screen.findByText('Nota fiscal: anexado.')
    expect(screen.getByRole('button', esperando)).toBeDisabled()
    terminar[1]!()
    expect(
      await screen.findByRole('button', { name: 'Registrar saída' }),
    ).toBeEnabled()
  })

  it('se o servidor diz que o envio já chegou (409), vai para o título que o primeiro envio criou', async () => {
    const u = userEvent.setup()
    vi.mocked(api.criarTituloNovo).mockRejectedValue(
      new api.ApiError(409, 'Este envio já foi registrado.', [], undefined, {
        mensagem: 'Este envio já foi registrado.',
        id_titulo: 33,
      }),
    )
    desenhar('/financeiro/titulos/novo?tipo=entrada')
    await screen.findByRole('heading', { name: 'Novo título', level: 1 })
    await preencherOQueE(u, {
      tipo: 'A receber',
      descricao: 'Inscrições',
      categoria: '4.1.1 — Mensalidades',
    })
    await u.type(screen.getByLabelText('Valor (R$) *'), '10')
    fireEvent.change(screen.getByLabelText('Vencimento *'), {
      target: { value: '2061-12-10' },
    })
    await u.click(screen.getByRole('button', { name: 'Criar título' }))
    await waitFor(() =>
      expect(screen.getByTestId('endereco')).toHaveTextContent(
        /^\/financeiro\/titulos\/33$/,
      ),
    )
    expect(
      await screen.findByText(/já tinha sido registrado/, {
        selector: '[role="status"]',
      }),
    ).toBeInTheDocument()
  })

  it('no celular, passo a passo: "Continuar" só passa com o passo certo e o 3º pergunta se já foi pago; passa no axe', async () => {
    ehCelular = true
    const u = userEvent.setup()
    const { container } = desenhar('/financeiro/titulos/novo?tipo=entrada')
    expect(
      await screen.findByRole('heading', { name: 'Passo 1 de 3 · O que é' }),
    ).toBeInTheDocument()
    expect(screen.getByText('Depois: Valor e de quem')).toBeInTheDocument()
    expect(screen.queryByLabelText('Valor (R$) *')).not.toBeInTheDocument()
    expect(await axe(container)).toHaveNoViolations()
    await u.click(screen.getByRole('button', { name: 'Continuar' }))
    expect(
      await screen.findAllByText('Descreva o título (pelo menos 3 letras).'),
    ).not.toHaveLength(0)
    expect(
      screen.getByRole('heading', { name: 'Passo 1 de 3 · O que é' }),
    ).toBeInTheDocument()

    await preencherOQueE(u, {
      tipo: 'A receber',
      descricao: 'Rifa',
      categoria: '4.1.1 — Mensalidades',
    })
    await u.click(screen.getByRole('button', { name: 'Continuar' }))
    // o foco vai para o título do passo (no quadro seguinte ao desenho), para o leitor de tela anunciar onde está
    const passo2 = await screen.findByRole('heading', {
      name: 'Passo 2 de 3 · Valor e de quem',
    })
    await waitFor(() => expect(passo2).toHaveFocus())
    expect(screen.getByText('Depois: Já foi recebido?')).toBeInTheDocument()
    await u.type(screen.getByLabelText('Valor (R$) *'), '15')
    fireEvent.change(screen.getByLabelText('Vencimento *'), {
      target: { value: '2061-12-10' },
    })
    await u.click(screen.getByRole('button', { name: 'Continuar' }))
    expect(
      await screen.findByRole('heading', {
        name: 'Passo 3 de 3 · Já foi recebido?',
      }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('radiogroup', { name: 'Já foi recebido?' }),
    ).toBeInTheDocument()
    // nada vem marcado, e o botão espera a resposta
    for (const resposta of ['Não, vai vencer', 'Sim, já entrou'])
      expect(screen.getByRole('radio', { name: resposta })).not.toBeChecked()
    expect(
      screen.getByText('Escolha uma das respostas para terminar.'),
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Criar título' })).toBeDisabled()
    await u.click(screen.getByRole('radio', { name: 'Não, vai vencer' }))
    expect(screen.getByRole('button', { name: 'Criar título' })).toBeEnabled()
    await u.click(screen.getByRole('button', { name: 'Voltar' }))
    expect(
      screen.getByRole('heading', { name: 'Passo 2 de 3 · Valor e de quem' }),
    ).toBeInTheDocument()
    expect(screen.getByLabelText('Valor (R$) *')).toHaveValue('15')
  })
})

// As fotos do construído ao lado do aprovado mostraram estes desvios. O jsdom não mede a tela: o que se confere aqui é a classe que cada regra usa
// (no celular, `index.css` quebra a linha de todo `.flex` que não diz `flex-nowrap`).
describe('igual ao desenho aprovado', () => {
  it('no celular, o valor fica na linha da descrição, os cartões não ficam dentro de outro quadro e "Procurar e filtrar" mostra que abre', async () => {
    ehCelular = true
    desenhar('/financeiro/entradas')
    const lista = await screen.findByRole('list', { name: 'Títulos do mês' })
    const cartao = (await within(lista).findAllByRole('listitem'))[0]!
    expect(cartao.firstElementChild).toHaveClass('flex-nowrap')
    // o valor grande não encolhe (senão sairia do cartão): quem quebra a linha é a descrição
    expect(cartao.firstElementChild!.lastElementChild).toHaveClass('shrink-0')
    expect(lista.closest('section')).toHaveClass(
      'max-sm:border-0',
      'max-sm:p-0',
    )
    expect(
      screen.getByText('Procurar e filtrar').querySelector('svg'),
    ).toBeInTheDocument()
  })

  it('na tela da baixa do celular, o saldo fica ao lado do título e o valor ao lado da forma', async () => {
    ehCelular = true
    desenhar('/financeiro/titulos/7/baixa')
    const saldo = await screen.findByText('Saldo devedor')
    expect(saldo.parentElement!.parentElement).toHaveClass('flex-nowrap')
    const valor = screen.getByLabelText('Valor pago (R$) *')
    expect(valor.closest('form')).toHaveClass('grid-cols-2', 'v3-space-y-0')
    for (const largo of ['Conta que recebeu *', 'Data (vazia = hoje)'])
      expect(screen.getByLabelText(largo).parentElement).toHaveClass(
        'col-span-2',
      )
    expect(valor.parentElement).not.toHaveClass('col-span-2')
  })

  it('no computador, a janela da baixa é larga, o título dela é o do lançamento e os campos ficam alinhados', async () => {
    desenhar('/financeiro/entradas?baixar=7')
    const janela = await screen.findByRole('alertdialog', {
      name: 'Receber: dar baixa',
    })
    expect(janela).toHaveClass('max-w-[40rem]')
    expect(within(janela).getByText('Receber: dar baixa')).toHaveClass(
      'sr-only',
    )
    expect(
      (await within(janela).findByLabelText('Valor pago (R$) *')).closest(
        'form',
      ),
    ).toHaveClass('v3-space-y-0')
  })

  it('o anexo usa o botão do sistema; a forma e a conta começam sem nada escolhido', async () => {
    desenhar('/financeiro/entradas?baixar=7')
    const arquivo = await screen.findByLabelText('Comprovante (opcional)')
    expect(arquivo).toHaveClass('sr-only')
    expect(screen.getByText('Anexar PDF ou foto')).toHaveAttribute(
      'for',
      arquivo.id,
    )
    expect(screen.getByLabelText('Forma de pagamento *')).toHaveValue('')
    expect(screen.getByLabelText('Conta que recebeu *')).toHaveValue('')
  })

  it('no celular, o anexo oferece a câmera ou um arquivo', async () => {
    ehCelular = true
    desenhar('/financeiro/titulos/7/baixa')
    expect(
      await screen.findByText('Tirar foto ou escolher arquivo'),
    ).toBeInTheDocument()
    // o tipo da imagem (e não só a extensão) é o que faz o aparelho oferecer a câmera
    expect(screen.getByLabelText('Comprovante (opcional)')).toHaveAttribute(
      'accept',
      expect.stringContaining('image/jpeg'),
    )
  })

  it('no novo título, o ícone de "A receber" e de "A pagar" fica ao lado do nome também no celular', async () => {
    ehCelular = true
    desenhar('/financeiro/titulos/novo')
    for (const nome of [/^A receber/, /^A pagar/])
      expect(
        (await screen.findByRole('radio', { name: nome })).closest('label'),
      ).toHaveClass('flex-nowrap')
  })
})
