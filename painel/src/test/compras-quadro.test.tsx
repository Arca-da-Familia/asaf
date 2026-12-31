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
import { Link, MemoryRouter, useLocation } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import * as api from '@/lib/api'
import type { SolicitacaoCompra } from '@/lib/api'
import { mesDeHoje } from '@/lib/meses'
import { ComprasPage } from '@/pages/Compras'

// v9.6f (escolhas do Presidente: `fin-compras-2` opção 1 no computador, `fin-compras` opção 2 no celular): o quadro por etapa do mês, com os filtros, a
// faixa amarela dos meses anteriores e "Arquivadas"; no celular, só o que espera a assinatura da pessoa, com "Aprovar" no cartão.
vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  me: vi.fn(),
  listarSolicitacoesCompra: vi.fn(),
  obterQuadroDeCompras: vi.fn(),
  listarAlcadasAprovacao: vi.fn(),
  listarFornecedores: vi.fn(),
  listarPlanoContas: vi.fn(),
  criarSolicitacaoCompra: vi.fn(),
  aprovarSolicitacaoCompra: vi.fn(),
  reprovarSolicitacaoCompra: vi.fn(),
  registrarCotacaoCompra: vi.fn(),
}))

const EU = 9
const MES = mesDeHoje()

const pedido = (
  id: number,
  descricao: string,
  mudancas: Partial<SolicitacaoCompra> = {},
): SolicitacaoCompra => ({
  id_solicitacao: id,
  descricao,
  justificativa: null,
  id_fornecedor: null,
  valor_estimado: 850,
  id_conta_contabil: 1,
  id_centro_custo: null,
  status: 'Aguardando Aprovação',
  id_usuario_solicitante: 1,
  motivo_reprovacao: null,
  id_titulo_gerado: null,
  data_solicitacao: '2026-10-06T15:00:00',
  nome_solicitante: 'Bruno de Teste',
  fornecedor: null,
  etapa: 'esperando',
  aprovacoes: [],
  exigidas: 1,
  alcada: {
    valor_minimo: 0,
    valor_maximo: 1000,
    exige_dupla_assinatura: false,
    cargos: ['Presidente', '1º Tesoureiro'],
  },
  posso_aprovar: false,
  faltam_cotacoes: 0,
  cotacoes: [],
  titulo: null,
  ...mudancas,
})

const cadeiras = pedido(1, 'Cadeiras de plástico', { posso_aprovar: true })
const som = pedido(2, 'Caixa de som', {
  valor_estimado: 2400,
  exigidas: 2,
  aprovacoes: [
    {
      nome: 'Fábio de Teste',
      data: '2026-10-06T15:10:00',
      por_delegacao: true,
    },
  ],
})
const tinta = pedido(3, 'Tinta', {
  status: 'Aprovada',
  etapa: 'aprovada',
  aprovacoes: [{ nome: 'Ana de Teste', data: null, por_delegacao: false }],
  titulo: {
    id_titulo: 77,
    situacao: 'Pendente',
    vencimento: '2026-11-05',
    pago_em: null,
  },
})
const papel = pedido(4, 'Papel', {
  status: 'Aprovada',
  etapa: 'paga',
  titulo: {
    id_titulo: 78,
    situacao: 'Pago',
    vencimento: '2026-11-05',
    pago_em: '2026-10-20T15:00:00',
  },
})
const viagem = pedido(5, 'Viagem', {
  status: 'Reprovada',
  etapa: 'reprovada',
  motivo_reprovacao: 'Fora do orçamento',
  exigidas: null,
  alcada: null,
})

function Espia() {
  return (
    <span hidden data-testid="endereco">
      {useLocation().search}
    </span>
  )
}
const noEndereco = () =>
  new URLSearchParams(screen.getByTestId('endereco').textContent ?? '')

function desenhar(inicio = '/financeiro/compras') {
  const cliente = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(
    <QueryClientProvider client={cliente}>
      <MemoryRouter initialEntries={[inicio]}>
        <Espia />
        <Link to="/financeiro/compras">Compras pelo menu</Link>
        <ComprasPage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

function simularCelular() {
  vi.stubGlobal(
    'matchMedia',
    vi.fn((consulta: string) => ({ matches: true, media: consulta })),
  )
}

const coluna = (nome: string) => screen.findByRole('region', { name: nome })
const ultimosFiltros = () =>
  vi.mocked(api.obterQuadroDeCompras).mock.calls.at(-1)

function comQuadro(mudancas: Partial<api.QuadroDeCompras> = {}) {
  vi.mocked(api.obterQuadroDeCompras).mockResolvedValue({
    mes: MES,
    itens: [cadeiras, som, tinta, papel, viagem],
    de_outros_meses: [],
    solicitantes: [{ id_usuario: 1, nome: 'Bruno de Teste' }],
    meses: [
      { mes: MES, total: 5 },
      { mes: '2026-01', total: 2 },
    ],
    ...mudancas,
  })
}

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(api.me).mockResolvedValue({ id_usuario: EU } as Awaited<
    ReturnType<typeof api.me>
  >)
  vi.mocked(api.listarFornecedores).mockResolvedValue([])
  vi.mocked(api.listarPlanoContas).mockResolvedValue([])
  vi.mocked(api.listarAlcadasAprovacao).mockResolvedValue([
    {
      id_alcada: 1,
      valor_minimo: 0,
      valor_maximo: 1000,
      cargos_autorizados: ['PRESIDENTE'],
      exige_dupla_assinatura: false,
      ativo: true,
    },
    {
      id_alcada: 2,
      valor_minimo: 1000.01,
      valor_maximo: null,
      cargos_autorizados: ['PRESIDENTE'],
      exige_dupla_assinatura: true,
      ativo: false,
    },
  ])
  vi.mocked(api.listarSolicitacoesCompra).mockResolvedValue([])
  comQuadro()
})
afterEach(() => vi.unstubAllGlobals())

describe('Compras no computador: o quadro por etapa do mês', () => {
  it('as três colunas, com a contagem, a soma do que espera e o que falta em cada pedido', async () => {
    desenhar()
    const esperando = await coluna('Esperando assinatura')
    expect(ultimosFiltros()?.[0]).toBe(MES)
    expect(esperando).toHaveTextContent(/2 · R\$\s3\.250,00/)
    expect(within(esperando).getByText('Caixa de som')).toBeInTheDocument()
    expect(
      within(esperando).getByText('1 de 2 assinaturas'),
    ).toBeInTheDocument()
    expect(
      within(esperando).getByText('Falta assinar: Presidente ou 1º Tesoureiro'),
    ).toBeInTheDocument()
    expect(
      within(esperando).getByText('Pode ser você: Presidente ou 1º Tesoureiro'),
    ).toBeInTheDocument()

    const aprovadas = await coluna('Aprovadas')
    expect(
      within(aprovadas).getByText('Virou título a pagar · vence 05/11'),
    ).toBeInTheDocument()
    expect(within(aprovadas).getByText('Paga em 20/10')).toBeInTheDocument()
    expect(
      within(await coluna('Reprovadas')).getByText('Motivo: Fora do orçamento'),
    ).toBeInTheDocument()
  })

  it('quem pediu e quem assinou aparecem com nome e cargo', async () => {
    const u = userEvent.setup()
    comQuadro({
      itens: [
        pedido(9, 'Lona', {
          cargo_solicitante: '1º Secretário',
          exigidas: 2,
          aprovacoes: [
            {
              nome: 'Gisele de Teste',
              cargo: '2º Tesoureiro',
              data: '2026-10-06T15:10:00',
              por_delegacao: true,
            },
          ],
        }),
      ],
    })
    desenhar()
    expect(
      await screen.findByText('Bruno de Teste (1º Secretário) · 06/10'),
    ).toBeInTheDocument()
    await u.click(screen.getByRole('button', { name: 'Abrir Lona' }))
    const janela = await screen.findByRole('alertdialog', { name: 'Lona' })
    expect(janela).toHaveTextContent(
      /Gisele de Teste \(2º Tesoureiro\) aprovou em 06\/10\/2026.* \(por delegação\)/,
    )
    expect(janela).toHaveTextContent(
      'Pedido por Bruno de Teste (1º Secretário)',
    )
    expect(janela).toHaveTextContent(
      'Bruno de Teste (1º Secretário) pediu a compra, por isso não pode aprovar',
    )
  })

  it('"Aprovar" só existe no pedido que o servidor diz que esta pessoa pode assinar', async () => {
    desenhar()
    expect(
      await screen.findByRole('button', {
        name: 'Aprovar Cadeiras de plástico',
      }),
    ).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: /^Aprovar / })).toHaveLength(1)
    expect(screen.getAllByRole('button', { name: /^Reprovar… / })).toHaveLength(
      1,
    )
  })

  it('faltando cotação, quem pode assinar vê o que falta e não vê "Aprovar"', async () => {
    comQuadro({
      itens: [pedido(6, 'Bancos', { posso_aprovar: true, faltam_cotacoes: 2 })],
    })
    desenhar()
    expect(
      await screen.findByText('Faltam 2 cotações de fornecedores diferentes'),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Aprovar Bancos' }),
    ).not.toBeInTheDocument()
  })

  it('aprovar diz o que aconteceu, pede o quadro de novo e leva o foco ao aviso', async () => {
    const u = userEvent.setup()
    vi.mocked(api.aprovarSolicitacaoCompra).mockResolvedValue({
      mensagem: 'Compra aprovada: virou o título nº 90.',
    })
    desenhar()
    const botao = await screen.findByRole('button', {
      name: 'Aprovar Cadeiras de plástico',
    })
    const antes = vi.mocked(api.obterQuadroDeCompras).mock.calls.length
    await u.click(botao)
    const aviso = await screen.findByText(
      'Cadeiras de plástico: Compra aprovada: virou o título nº 90.',
    )
    expect(api.aprovarSolicitacaoCompra).toHaveBeenCalledWith(1)
    expect(aviso).toHaveFocus()
    expect(
      vi.mocked(api.obterQuadroDeCompras).mock.calls.length,
    ).toBeGreaterThan(antes)
  })

  it('a recusa do servidor aparece no próprio pedido', async () => {
    const u = userEvent.setup()
    vi.mocked(api.aprovarSolicitacaoCompra).mockRejectedValue(
      new api.ApiError(403, 'O seu mandato terminou.'),
    )
    desenhar()
    await u.click(
      await screen.findByRole('button', {
        name: 'Aprovar Cadeiras de plástico',
      }),
    )
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'O seu mandato terminou.',
    )
    expect(
      screen.getByRole('alert').closest('[data-pedido="1"]'),
    ).not.toBeNull()
  })

  it('reprovar pede o motivo e só envia com ele', async () => {
    const u = userEvent.setup()
    vi.mocked(api.reprovarSolicitacaoCompra).mockResolvedValue({
      mensagem: 'Solicitação reprovada.',
    })
    desenhar()
    await u.click(
      await screen.findByRole('button', {
        name: 'Reprovar… Cadeiras de plástico',
      }),
    )
    const janela = await screen.findByRole('alertdialog', {
      name: 'Reprovar o pedido',
    })
    await u.click(
      within(janela).getByRole('button', { name: 'Confirmar reprovação' }),
    )
    expect(
      await within(janela).findByText('Informe o motivo.'),
    ).toBeInTheDocument()
    expect(api.reprovarSolicitacaoCompra).not.toHaveBeenCalled()
    await u.type(
      within(janela).getByLabelText('Motivo da reprovação'),
      'Preço acima do mercado',
    )
    await u.click(
      within(janela).getByRole('button', { name: 'Confirmar reprovação' }),
    )
    expect(
      await screen.findByText('Cadeiras de plástico: Solicitação reprovada.'),
    ).toBeInTheDocument()
    expect(api.reprovarSolicitacaoCompra).toHaveBeenCalledWith(
      1,
      'Preço acima do mercado',
    )
  })

  it('"Abrir" mostra quem assinou (pelo nome, e se foi por delegação) e quem falta', async () => {
    const u = userEvent.setup()
    desenhar()
    await u.click(
      await screen.findByRole('button', { name: 'Abrir Caixa de som' }),
    )
    const janela = await screen.findByRole('alertdialog', {
      name: 'Caixa de som',
    })
    const assinaturas = within(janela).getByRole('region', {
      name: 'Assinaturas',
    })
    expect(assinaturas).toHaveTextContent(
      /Fábio de Teste aprovou em 06\/10\/2026.*\(por delegação\)/,
    )
    expect(assinaturas).toHaveTextContent(
      'Presidente ou 1º Tesoureiro falta aprovar',
    )
    expect(assinaturas).toHaveTextContent(
      'Bruno de Teste pediu a compra, por isso não pode aprovar',
    )
    expect(
      within(janela).queryByRole('button', { name: 'Aprovar' }),
    ).not.toBeInTheDocument()
  })

  it('o pedido já decidido não tem botões, como no desenho: tocar no nome mostra quem aprovou', async () => {
    const u = userEvent.setup()
    desenhar()
    const aprovadas = await coluna('Aprovadas')
    expect(within(aprovadas).queryByText('Abrir')).not.toBeInTheDocument()
    await u.click(within(aprovadas).getByText('Tinta'))
    const janela = await screen.findByRole('alertdialog', { name: 'Tinta' })
    expect(
      within(janela).getByRole('region', { name: 'Assinaturas' }),
    ).toHaveTextContent('Ana de Teste aprovou')
    expect(
      within(janela).queryByRole('button', { name: 'Reprovar…' }),
    ).not.toBeInTheDocument()
  })

  it('os filtros vão ao servidor e ficam no endereço', async () => {
    const u = userEvent.setup()
    desenhar()
    await coluna('Aprovadas')
    await u.selectOptions(
      await screen.findByLabelText('Quem pediu'),
      'Bruno de Teste',
    )
    await u.click(screen.getByRole('switch', { name: 'Só a minha assinatura' }))
    // só as faixas em vigor
    const faixas = screen.getByLabelText('Faixa de valor')
    expect(within(faixas).getAllByRole('option')).toHaveLength(2)
    await u.selectOptions(faixas, '0-1000')
    await u.type(screen.getByRole('searchbox'), 'som')
    await waitFor(() =>
      expect(ultimosFiltros()).toEqual([
        MES,
        {
          id_usuario_solicitante: 1,
          so_minha_assinatura: true,
          valor_min: 0,
          valor_max: 1000,
          busca: 'som',
        },
      ]),
    )
    // o endereço muda um instante depois do pedido ao servidor
    await waitFor(() =>
      expect(Object.fromEntries(noEndereco())).toEqual({
        quem: '1',
        minha: '1',
        faixa: '0-1000',
        busca: 'som',
      }),
    )
  })

  it('duas escolhas seguidas, antes de a tela se redesenhar, valem as duas', async () => {
    desenhar('/financeiro/compras?quem=1')
    await coluna('Aprovadas')
    const quem = await screen.findByLabelText('Quem pediu')
    const chave = screen.getByRole('switch', { name: 'Só a minha assinatura' })
    act(() => {
      fireEvent.change(quem, { target: { value: '' } })
      fireEvent.click(chave)
    })
    await waitFor(() => expect(chave).toBeChecked())
    expect(Object.fromEntries(noEndereco())).toEqual({ minha: '1' })
    expect(ultimosFiltros()).toEqual([MES, { so_minha_assinatura: true }])
  })

  it('o endereço que chega de fora (o menu) vale para a escolha seguinte: os filtros de antes não voltam', async () => {
    const u = userEvent.setup()
    desenhar('/financeiro/compras?quem=1')
    await coluna('Aprovadas')
    await u.click(screen.getByRole('switch', { name: 'Só a minha assinatura' }))
    await u.click(screen.getByRole('link', { name: 'Compras pelo menu' }))
    await waitFor(() => expect(noEndereco().size).toBe(0))
    await u.click(screen.getByRole('switch', { name: 'Só a minha assinatura' }))
    await waitFor(() =>
      expect(Object.fromEntries(noEndereco())).toEqual({ minha: '1' }),
    )
  })

  it('a caixa de busca e o que vai ao servidor acompanham o endereço que chega de fora', async () => {
    const u = userEvent.setup()
    desenhar('/financeiro/compras?mes=2026-05&busca=cadeira')
    await coluna('Esperando assinatura')
    expect(screen.getByRole('searchbox')).toHaveValue('cadeira')
    await u.click(screen.getByRole('link', { name: 'Compras pelo menu' }))
    expect(screen.getByRole('searchbox')).toHaveValue('')
    // já no primeiro pedido do mês novo, sem esperar a pausa da digitação
    const doMes = vi
      .mocked(api.obterQuadroDeCompras)
      .mock.calls.filter(([mes]) => mes === MES)
    expect(doMes.length).toBeGreaterThan(0)
    expect(doMes.map(([, filtros]) => filtros?.busca)).toEqual(
      doMes.map(() => undefined),
    )
    // e a busca de antes não volta para o endereço
    await new Promise((pronto) => setTimeout(pronto, 500))
    expect(noEndereco().has('busca')).toBe(false)
    expect(ultimosFiltros()?.[1]?.busca).toBeUndefined()
  })

  it('as assinaturas já bastam (a faixa mudou): quem pode aprovar conclui, e os outros veem quem conclui', async () => {
    const u = userEvent.setup()
    const aprovacoes = [
      { nome: 'Fábio de Teste', data: null, por_delegacao: false },
    ]
    comQuadro({
      itens: [
        pedido(7, 'Mesas', { aprovacoes, posso_aprovar: true }),
        pedido(8, 'Lona', { aprovacoes }),
      ],
    })
    desenhar()
    expect(
      await screen.findByText(
        'Já tem a assinatura que precisa: falta concluir',
      ),
    ).toBeInTheDocument()
    expect(
      screen.getByText(
        'Já tem a assinatura que precisa: conclui Presidente ou 1º Tesoureiro',
      ),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Aprovar Mesas' }),
    ).toBeInTheDocument()
    await u.click(screen.getByRole('button', { name: 'Abrir Lona' }))
    const janela = await screen.findByRole('alertdialog')
    expect(janela).toHaveTextContent(
      'Presidente ou 1º Tesoureiro falta concluir: as assinaturas já bastam para a faixa de agora',
    )
  })

  it.each(['1999-05', '2200-01', '2026-13'])(
    'o mês %s, que o servidor não aceita, vira o mês de hoje',
    async (mes) => {
      desenhar(`/financeiro/compras?mes=${mes}`)
      await coluna('Esperando assinatura')
      expect(ultimosFiltros()?.[0]).toBe(MES)
    },
  )

  it('antes de enviar, avisa quem é um dos dois que assinam a faixa: ninguém concluiria a aprovação', async () => {
    const faixa = {
      cargos_autorizados: ['PRESIDENTE', 'TESOUREIRO'],
      ativo: true,
    }
    vi.mocked(api.listarAlcadasAprovacao).mockResolvedValue([
      {
        ...faixa,
        id_alcada: 1,
        valor_minimo: 0,
        valor_maximo: 1000,
        exige_dupla_assinatura: false,
        falta_quem_assine_se_eu_pedir: false,
      },
      {
        ...faixa,
        id_alcada: 3,
        valor_minimo: 500,
        valor_maximo: 600,
        exige_dupla_assinatura: false,
        falta_quem_assine_se_eu_pedir: true,
      },
      {
        ...faixa,
        id_alcada: 2,
        valor_minimo: 1000.01,
        valor_maximo: null,
        exige_dupla_assinatura: true,
        falta_quem_assine_se_eu_pedir: true,
      },
    ])
    desenhar()
    await userEvent.click(
      await screen.findByRole('button', { name: 'Nova solicitação' }),
    )
    const janela = await screen.findByRole('alertdialog')
    const aviso = within(janela).getByRole('status')
    expect(aviso).toBeEmptyDOMElement()
    const valor = within(janela).getByLabelText('Valor estimado (R$)')
    await userEvent.clear(valor)
    await userEvent.type(valor, '1000.01')
    expect(aviso).toHaveTextContent(
      'Uma das duas assinaturas deste valor seria a sua, e quem pede não assina: ninguém conseguirá concluir a aprovação. Peça a outra pessoa para fazer este pedido.',
    )
    // na faixa de uma assinatura só, quando é a da própria pessoa
    await userEvent.clear(valor)
    await userEvent.type(valor, '550')
    expect(aviso).toHaveTextContent(
      /^A assinatura deste valor seria a sua, e quem pede não assina: ninguém conseguirá concluir a aprovação\. Peça a outra pessoa para fazer este pedido\.$/,
    )
    // é aviso, não trava: o botão continua lá, e onde há quem assine não se avisa nada
    expect(
      within(janela).getByRole('button', { name: 'Criar solicitação' }),
    ).toBeEnabled()
    await userEvent.clear(valor)
    await userEvent.type(valor, '1000')
    expect(aviso).toBeEmptyDOMElement()
  })

  it('o pedido que ninguém consegue concluir diz o motivo, no cartão e aberto', async () => {
    const motivo =
      'Uma das duas assinaturas deste valor seria a de quem pediu, e quem pede não assina: ninguém conseguirá concluir a aprovação. O pedido deve ser feito por outra pessoa.'
    comQuadro({
      itens: [
        {
          ...som,
          alcada: { ...som.alcada!, exige_dupla_assinatura: true },
          posso_aprovar: true,
          falta_quem_assine: true,
        },
        { ...cadeiras, posso_aprovar: false, falta_quem_assine: true },
      ],
    })
    desenhar()
    const esperando = await coluna('Esperando assinatura')
    expect(await within(esperando).findByText(motivo)).toBeInTheDocument()
    expect(
      within(esperando).getByText(
        'A assinatura deste valor seria a de quem pediu, e quem pede não assina: ninguém conseguirá concluir a aprovação. O pedido deve ser feito por outra pessoa.',
      ),
    ).toBeInTheDocument()
    await userEvent.click(
      within(esperando).getByRole('button', { name: 'Abrir Caixa de som' }),
    )
    const janela = await screen.findByRole('alertdialog')
    expect(within(janela).getAllByText(motivo)).toHaveLength(1)
  })

  it('o link com os filtros abre a tela já filtrada; valor estranho no endereço é ignorado', async () => {
    desenhar('/financeiro/compras?mes=2026-01&minha=1&quem=abc&faixa=x')
    await coluna('Aprovadas')
    expect(ultimosFiltros()).toEqual(['2026-01', { so_minha_assinatura: true }])
  })

  it('a faixa amarela lembra o pedido de outro mês que ainda espera, e "Ver" mostra o cartão', async () => {
    const u = userEvent.setup()
    comQuadro({
      de_outros_meses: [
        pedido(8, 'Projetor', {
          data_solicitacao: '2020-02-10T15:00:00',
          valor_estimado: 3000,
        }),
      ],
    })
    desenhar()
    const faixa = await screen.findByRole('region', {
      name: 'Pedidos de meses anteriores que esperam assinatura',
    })
    expect(faixa).toHaveTextContent(
      /1 pedido de fevereiro de 2020 ainda espera assinatura \(Projetor, R\$\s3\.000,00\)/,
    )
    expect(document.querySelector('[data-pedido="8"]')).toBeNull()
    await u.click(within(faixa).getByRole('button', { name: 'Ver' }))
    expect(document.querySelector('[data-pedido="8"]')).not.toBeNull()
  })

  it('"Arquivadas" leva ao mês escolhido', async () => {
    const u = userEvent.setup()
    desenhar()
    await coluna('Aprovadas')
    await u.click(screen.getByRole('button', { name: 'Arquivadas' }))
    const janela = await screen.findByRole('alertdialog', {
      name: 'Arquivadas',
    })
    await u.click(
      within(janela).getByRole('button', { name: /janeiro.*2 pedidos/i }),
    )
    await waitFor(() => expect(ultimosFiltros()?.[0]).toBe('2026-01'))
    expect(noEndereco().get('mes')).toBe('2026-01')
  })

  it('coluna com muitos pedidos mostra 10 e o resto por clique', async () => {
    const u = userEvent.setup()
    comQuadro({
      itens: Array.from({ length: 23 }, (_, i) =>
        pedido(100 + i, `Item ${i + 1}`),
      ),
    })
    desenhar()
    const esperando = await coluna('Esperando assinatura')
    expect(within(esperando).getAllByRole('listitem')).toHaveLength(10)
    await u.click(
      within(esperando).getByRole('button', { name: 'Mostrar mais 10 de 13' }),
    )
    expect(within(esperando).getAllByRole('listitem')).toHaveLength(20)
  })

  it('o erro ao buscar aparece na tela', async () => {
    vi.mocked(api.obterQuadroDeCompras).mockRejectedValue(
      new Error('sem conexão'),
    )
    desenhar()
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Não deu para ver os pedidos agora: sem conexão',
    )
  })

  it('o quadro e o pedido aberto passam no axe', async () => {
    const u = userEvent.setup()
    const { container } = desenhar()
    await coluna('Aprovadas')
    expect(await axe(container)).toHaveNoViolations()
    await u.click(
      screen.getByRole('button', { name: 'Abrir Cadeiras de plástico' }),
    )
    expect(
      await axe(await screen.findByRole('alertdialog')),
    ).toHaveNoViolations()
  })
})

describe('Compras no celular: os cartões que esperam a assinatura', () => {
  beforeEach(() => {
    simularCelular()
    vi.mocked(api.listarSolicitacoesCompra).mockResolvedValue([cadeiras])
  })

  it('abre só no que espera a pessoa, com Reprovar e Aprovar no cartão, sem buscar o quadro', async () => {
    const { container } = desenhar()
    expect(
      await screen.findByRole('heading', {
        name: 'Esperando a sua assinatura · 1',
      }),
    ).toBeInTheDocument()
    expect(api.listarSolicitacoesCompra).toHaveBeenCalledWith({
      so_minha_assinatura: true,
    })
    expect(
      screen.getByRole('button', { name: 'Reprovar Cadeiras de plástico' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Aprovar Cadeiras de plástico' }),
    ).toBeInTheDocument()
    expect(api.obterQuadroDeCompras).not.toHaveBeenCalled()
    expect(await axe(container)).toHaveNoViolations()
  })

  it('o cartão com "Aprovar" também diz quando ninguém consegue concluir', async () => {
    vi.mocked(api.listarSolicitacoesCompra).mockResolvedValue([
      { ...som, posso_aprovar: true, falta_quem_assine: true },
    ])
    desenhar()
    expect(
      await screen.findByText(/ninguém conseguirá concluir a aprovação/),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Aprovar Caixa de som' }),
    ).toBeInTheDocument()
  })

  it('"Ver todos os pedidos" abre o quadro, e dá para voltar', async () => {
    const u = userEvent.setup()
    desenhar()
    await u.click(
      await screen.findByRole('button', { name: 'Ver todos os pedidos' }),
    )
    expect(await coluna('Aprovadas')).toBeInTheDocument()
    await u.click(
      screen.getByRole('button', {
        name: 'Só o que espera a minha assinatura',
      }),
    )
    expect(
      await screen.findByRole('button', { name: 'Ver todos os pedidos' }),
    ).toBeInTheDocument()
  })

  it('sem nada para assinar, diz isso', async () => {
    vi.mocked(api.listarSolicitacoesCompra).mockResolvedValue([])
    desenhar()
    expect(
      await screen.findByText('Nenhum pedido espera a sua assinatura.'),
    ).toBeInTheDocument()
  })
})
