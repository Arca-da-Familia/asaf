import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { axe } from 'jest-axe'
import { MemoryRouter, useLocation } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import * as api from '@/lib/api'
import { nomeDoMes, somarMeses } from '@/lib/meses'
import { TitulosPage } from '@/pages/Titulos'

import { tituloDetalhado } from './fabricas-titulos'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  listarTitulosDoMes: vi.fn(),
  resumirTitulos: vi.fn(),
  listarPlanoContas: vi.fn(),
  listarCentrosCusto: vi.fn(),
  obterTitulo: vi.fn(),
}))

function mesAtual() {
  const h = new Date()
  return `${h.getFullYear()}-${String(h.getMonth() + 1).padStart(2, '0')}`
}

function desenhar(tipoFixo?: 'A Receber' | 'A Pagar', endereco = '/') {
  const cliente = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(
    <QueryClientProvider client={cliente}>
      <MemoryRouter initialEntries={[endereco]}>
        <TitulosPage tipoFixo={tipoFixo} />
        <Endereco />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

function Endereco() {
  const local = useLocation()
  return (
    <p data-testid="endereco">
      {local.pathname}
      {local.search}
    </p>
  )
}

function ontem() {
  const d = new Date(Date.now() - 24 * 3600 * 1000)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

const titulo = (id: number): api.TituloDaLista =>
  ({
    id_titulo: id,
    tipo_titulo: 'A Receber',
    id_associado: 1,
    id_fornecedor: null,
    descricao: `Mensalidade ${id}`,
    conta_contabil: 'Mensalidades',
    beneficiario: 'Joana',
    valor_original: 60,
    saldo_devedor: 60,
    data_vencimento: '2061-10-10',
    status: 'Pendente',
    em_atraso: false,
    competencia: null,
    competencia_fim: null,
  }) as unknown as api.TituloDaLista

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(api.listarTitulosDoMes).mockResolvedValue([titulo(1), titulo(2)])
  vi.mocked(api.resumirTitulos).mockResolvedValue({
    total: 60,
    soma_original: 3600,
    soma_saldo: 3000,
  })
  vi.mocked(api.listarPlanoContas).mockResolvedValue([
    {
      id_conta: 1,
      codigo_contabil: '4.1',
      descricao_conta: 'Mensalidades',
      tipo: 'Receita',
    },
    {
      id_conta: 2,
      codigo_contabil: '5.1',
      descricao_conta: 'Despesas gerais',
      tipo: 'Despesa',
    },
    {
      id_conta: 3,
      codigo_contabil: '1.1',
      descricao_conta: 'Caixa',
      tipo: 'Ativo',
    },
  ] as Awaited<ReturnType<typeof api.listarPlanoContas>>)
  vi.mocked(api.listarCentrosCusto).mockResolvedValue([])
})

describe('Títulos: filtros por mês, categoria, texto e paginação', () => {
  it('começa no mês atual, na primeira página, com o resumo do que filtrou; passa no axe', async () => {
    const { container } = desenhar()
    expect(
      await screen.findByRole('link', { name: 'Mensalidade 1' }),
    ).toHaveAttribute('href', '/financeiro/titulos/1')
    expect(api.listarTitulosDoMes).toHaveBeenLastCalledWith(
      expect.objectContaining({ mes: mesAtual(), pagina: 1, por_pagina: 25 }),
    )
    // o Intl separa o R$ do número com um espaço que não quebra
    expect(
      await screen.findByText(
        /^60 títulos · Original R\$\s3\.600,00 · Saldo em aberto R\$\s3\.000,00$/,
      ),
    ).toBeInTheDocument()
    expect(screen.getByRole('group', { name: 'Mês' })).toHaveTextContent(
      nomeDoMes(mesAtual()),
    )
    expect(screen.getAllByText('10/10')).toHaveLength(2)
    expect(await axe(container)).toHaveNoViolations()
  })

  it('as setas do mês trocam o mês da consulta e o guardam no endereço', async () => {
    const u = userEvent.setup()
    desenhar()
    await screen.findByRole('link', { name: 'Mensalidade 1' })
    await u.click(screen.getByRole('button', { name: 'Mês anterior' }))
    const anterior = somarMeses(mesAtual(), -1)
    await waitFor(() =>
      expect(api.listarTitulosDoMes).toHaveBeenLastCalledWith(
        expect.objectContaining({ mes: anterior, pagina: 1 }),
      ),
    )
    expect(screen.getByTestId('endereco')).toHaveTextContent(`?mes=${anterior}`)
    expect(screen.getByRole('group', { name: 'Mês' })).toHaveTextContent(
      nomeDoMes(anterior),
    )
  })

  it('"Todo o período" tira o mês do filtro e dá para voltar ao mês atual', async () => {
    const u = userEvent.setup()
    desenhar()
    await screen.findByRole('link', { name: 'Mensalidade 1' })
    await u.click(screen.getByRole('button', { name: 'Todo o período' }))
    await waitFor(() =>
      expect(
        vi.mocked(api.listarTitulosDoMes).mock.lastCall?.[0]?.mes,
      ).toBeUndefined(),
    )
    expect(screen.queryByRole('group', { name: 'Mês' })).not.toBeInTheDocument()
    // na lista de todo o período o vencimento leva o ano (no mês escolhido, só dia e mês)
    expect(await screen.findAllByText('10/10/2061')).toHaveLength(2)
    await u.click(screen.getByRole('button', { name: 'Voltar ao mês atual' }))
    await waitFor(() =>
      expect(vi.mocked(api.listarTitulosDoMes).mock.lastCall?.[0]?.mes).toBe(
        mesAtual(),
      ),
    )
  })

  it('situação e categoria mudam a consulta e voltam para a página 1', async () => {
    const u = userEvent.setup()
    desenhar()
    await screen.findByRole('link', { name: 'Mensalidade 1' })
    await u.selectOptions(screen.getByLabelText('Situação'), 'Pago')
    await waitFor(() =>
      expect(api.listarTitulosDoMes).toHaveBeenLastCalledWith(
        expect.objectContaining({ status: 'Pago', pagina: 1 }),
      ),
    )
    await u.selectOptions(screen.getByLabelText('Categoria'), '2')
    await waitFor(() =>
      expect(api.listarTitulosDoMes).toHaveBeenLastCalledWith(
        expect.objectContaining({ status: 'Pago', id_conta_contabil: 2 }),
      ),
    )
  })

  it('a busca por texto vai ao servidor depois de uma pausa', async () => {
    const u = userEvent.setup()
    desenhar()
    await screen.findByRole('link', { name: 'Mensalidade 1' })
    await u.type(
      screen.getByLabelText('Buscar por descrição, nome ou fornecedor'),
      'luz',
    )
    await waitFor(
      () =>
        expect(api.listarTitulosDoMes).toHaveBeenLastCalledWith(
          expect.objectContaining({ busca: 'luz' }),
        ),
      { timeout: 3000 },
    )
  })

  it('com 60 títulos são 3 páginas de 25; "Próxima página" pede a página 2 e a anterior volta', async () => {
    const u = userEvent.setup()
    desenhar()
    await screen.findByText('Página 1 de 3')
    expect(
      screen.getByText('Mostrando 2 de 60 · 25 por página'),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Página anterior' }),
    ).toBeDisabled()
    await u.click(screen.getByRole('button', { name: 'Próxima página' }))
    await screen.findByText('Página 2 de 3')
    expect(api.listarTitulosDoMes).toHaveBeenLastCalledWith(
      expect.objectContaining({ pagina: 2 }),
    )
    await u.click(screen.getByRole('button', { name: 'Página anterior' }))
    await screen.findByText('Página 1 de 3')
  })

  it('sem títulos para o filtro, diz isso e não mostra paginação', async () => {
    vi.mocked(api.listarTitulosDoMes).mockResolvedValue([])
    vi.mocked(api.resumirTitulos).mockResolvedValue({
      total: 0,
      soma_original: 0,
      soma_saldo: 0,
    })
    desenhar()
    expect(
      await screen.findByText('Nenhum título encontrado.'),
    ).toBeInTheDocument()
    expect(screen.queryByText(/Página 1 de/)).not.toBeInTheDocument()
  })

  it('"Em atraso" vem do servidor (o dia de Belém) e o valor tem o sinal de quem entra', async () => {
    vi.mocked(api.listarTitulosDoMes).mockResolvedValue([
      { ...titulo(1), em_atraso: true },
      { ...titulo(2), status: 'Pago', saldo_devedor: 0 },
    ])
    desenhar()
    const linhas = await screen.findAllByRole('row')
    expect(within(linhas[1]!).getByText('Em atraso')).toBeInTheDocument()
    expect(linhas[1]).toHaveTextContent(/entra\s*R\$\s60,00/)
    expect(within(linhas[2]!).getByText('Pago')).toBeInTheDocument()
    // o pago não tem baixa a dar
    expect(
      within(linhas[2]!).queryByRole('button', { name: /Baixar/ }),
    ).not.toBeInTheDocument()
  })
})

describe('Entradas, Saídas e Todos: na mesma tela, com as três rotas (v9.6d)', () => {
  it('os três botões do alto levam às três rotas, marcam onde se está e levam o mês junto', async () => {
    desenhar('A Pagar', `/?mes=2061-03`)
    const nav = await screen.findByRole('navigation', {
      name: 'Entradas, saídas ou todos',
    })
    const links = within(nav).getAllByRole('link')
    expect(links.map((l) => l.textContent)).toEqual([
      'Entradas',
      'Saídas',
      'Todos',
    ])
    expect(links.map((l) => l.getAttribute('href'))).toEqual([
      '/financeiro/entradas?mes=2061-03',
      '/financeiro/saidas?mes=2061-03',
      '/financeiro/titulos?mes=2061-03',
    ])
    expect(within(nav).getByRole('link', { name: 'Saídas' })).toHaveAttribute(
      'aria-current',
      'page',
    )
    expect(
      within(nav).getByRole('link', { name: 'Entradas' }),
    ).not.toHaveAttribute('aria-current')
  })

  it('Entradas só pede a receber, só oferece categorias de receita e não tem o filtro de tipo', async () => {
    desenhar('A Receber')
    expect(
      await screen.findByRole('heading', { name: 'Entradas', level: 1 }),
    ).toBeInTheDocument()
    expect(api.listarTitulosDoMes).toHaveBeenLastCalledWith(
      expect.objectContaining({ tipo_titulo: 'A Receber' }),
    )
    expect(screen.queryByLabelText('Tipo')).not.toBeInTheDocument()
    const categoria = screen.getByLabelText('Categoria')
    await waitFor(() => expect(categoria).toHaveTextContent('Mensalidades'))
    expect(categoria).not.toHaveTextContent('Despesas gerais')
    // nas entradas, o Pix ao lado da baixa (depois do "Baixar", como no desenho)
    const pix = await screen.findByRole('button', {
      name: 'Pix de Mensalidade 1',
    })
    const baixar = screen.getByRole('button', { name: 'Baixar: Mensalidade 1' })
    expect(
      baixar.compareDocumentPosition(pix) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy()
    expect(screen.getByRole('link', { name: 'Novo título' })).toHaveAttribute(
      'href',
      '/financeiro/titulos/novo?tipo=entrada',
    )
  })

  it('Saídas só pede a pagar, só oferece categorias de despesa e tem "Registrar saída (já paga)"', async () => {
    desenhar('A Pagar')
    expect(
      await screen.findByRole('heading', { name: 'Saídas', level: 1 }),
    ).toBeInTheDocument()
    expect(api.listarTitulosDoMes).toHaveBeenLastCalledWith(
      expect.objectContaining({ tipo_titulo: 'A Pagar' }),
    )
    const categoria = screen.getByLabelText('Categoria')
    await waitFor(() => expect(categoria).toHaveTextContent('Despesas gerais'))
    expect(categoria).not.toHaveTextContent('Mensalidades')
    const registrar = screen.getByRole('link', {
      name: 'Registrar saída (já paga)',
    })
    expect(registrar).toHaveAttribute('href', '/financeiro/registrar-saida')
    const novo = screen.getByRole('link', { name: 'Novo título' })
    expect(novo).toHaveAttribute('href', '/financeiro/titulos/novo?tipo=saida')
    // como no desenho: "Novo título" vem antes, e o principal é "Registrar saída (já paga)"
    expect(
      novo.compareDocumentPosition(registrar) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy()
  })

  it('Todos tem o filtro de tipo e a coluna Tipo', async () => {
    desenhar()
    expect(
      await screen.findByRole('heading', {
        name: 'Todos os títulos',
        level: 1,
      }),
    ).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent(
      'Carregando os títulos…',
    )
    await screen.findByRole('link', { name: 'Mensalidade 1' })
    expect(screen.getByLabelText('Tipo')).toBeInTheDocument()
    expect(
      screen.getByRole('columnheader', { name: 'Tipo' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Novo título' })).toHaveAttribute(
      'href',
      '/financeiro/titulos/novo',
    )
  })
})

// v9.6b: a Visão geral do Financeiro abre esta tela com `?vencidos=1` ("Ver quem", "Dar baixa") e com `?novo=1` ("Novo título"); v9.6d: com
// `?baixar=<título>` quando há uma conta só
describe('Títulos: o que vem da Visão geral (v9.6b e v9.6d)', () => {
  it('`?vencidos=1` mostra só o que venceu e não foi pago, de qualquer mês, e dá para voltar ao mês atual', async () => {
    const { container } = desenhar('A Receber', '/?vencidos=1')
    expect(
      await screen.findByRole('link', { name: 'Mensalidade 1' }),
    ).toBeInTheDocument()
    const [dia, mes, ano] = ontem().split('-').reverse()
    expect(screen.getByRole('status')).toHaveTextContent(
      `Só o que já venceu e não foi pago, de qualquer mês (até ${dia}/${mes}/${ano}).`,
    )
    const consulta = vi.mocked(api.listarTitulosDoMes).mock.lastCall?.[0]
    expect(consulta).toEqual(
      expect.objectContaining({
        status: 'Pendente',
        tipo_titulo: 'A Receber',
        data_ate: ontem(),
        pagina: 1,
      }),
    )
    expect(consulta?.mes).toBeUndefined()
    expect(api.resumirTitulos).toHaveBeenLastCalledWith(
      expect.objectContaining({ status: 'Pendente', data_ate: ontem() }),
    )
    // a situação fica presa em "Pendente" e o "Todo o período" sai (o filtro já é de qualquer mês)
    expect(screen.getByLabelText('Situação')).toBeDisabled()
    expect(
      screen.queryByRole('button', { name: 'Todo o período' }),
    ).not.toBeInTheDocument()
    expect(await axe(container)).toHaveNoViolations()

    await userEvent.click(
      screen.getByRole('button', { name: 'Ver o mês atual' }),
    )
    expect(screen.getByTestId('endereco')).toHaveTextContent(/^\/$/)
    await waitFor(() =>
      expect(api.listarTitulosDoMes).toHaveBeenLastCalledWith(
        expect.objectContaining({ mes: mesAtual(), data_ate: undefined }),
      ),
    )
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
    expect(screen.getByLabelText('Situação')).toBeEnabled()
  })

  it('`?novo=1` leva à página do novo título, já com o tipo da lista', async () => {
    desenhar('A Pagar', '/?novo=1')
    await waitFor(() =>
      expect(screen.getByTestId('endereco')).toHaveTextContent(
        '/financeiro/titulos/novo?tipo=saida',
      ),
    )
  })

  it('`?vencidos=1&baixar=<título>` abre a janela da baixa daquele título, por cima da lista', async () => {
    vi.mocked(api.obterTitulo).mockResolvedValue({
      ...tituloDetalhado(),
      id_titulo: 9,
      tipo_titulo: 'A Pagar',
      descricao: 'Conta de energia',
    })
    desenhar('A Pagar', '/?vencidos=1&baixar=9')
    const janela = await screen.findByRole('alertdialog', {
      name: 'Pagar: dar baixa',
    })
    expect(api.obterTitulo).toHaveBeenCalledWith(9)
    expect(
      await within(janela).findByText(/Conta de energia/),
    ).toBeInTheDocument()
    expect(
      within(janela).getByRole('tab', { name: 'Dar baixa' }),
    ).toHaveAttribute('aria-selected', 'true')
    // saída não tem Pix
    expect(
      within(janela).queryByRole('tab', { name: 'Pix' }),
    ).not.toBeInTheDocument()
  })
})
