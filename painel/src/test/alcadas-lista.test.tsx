import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { axe } from 'jest-axe'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import * as api from '@/lib/api'
import type { AlcadaAprovacao, DelegacaoAprovacao } from '@/lib/api'
import { AlcadasAprovacaoPage } from '@/pages/AlcadasAprovacao'

// v9.6f (escolha do Presidente, `fin-alcadas`: "Régua de valores"): as faixas em vigor da menor à maior, com o que falta e o que se repete; "Editar" abre a
// faixa, de onde ela também é inativada; as inativas ficam no fim, recolhidas; as delegações numa tabela, 10 por página (v9.3s).
vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  listarAlcadasAprovacao: vi.fn(),
  listarDelegacoesAprovacao: vi.fn(),
  listarOpcoesCatalogo: vi.fn(),
  listarAssociadosParaSelecao: vi.fn(),
  criarAlcadaAprovacao: vi.fn(),
  alternarAlcadaAprovacao: vi.fn(),
  editarAlcadaAprovacao: vi.fn(),
}))

function faixa(
  id: number,
  minimo: number,
  maximo: number | null,
  ativo = true,
): AlcadaAprovacao {
  return {
    id_alcada: id,
    valor_minimo: minimo,
    valor_maximo: maximo,
    cargos_autorizados: ['PRESIDENTE'],
    exige_dupla_assinatura: false,
    ativo,
  }
}

function delegacao(id: number): DelegacaoAprovacao {
  return {
    id_delegacao: id,
    id_associado_delegante: 1,
    id_associado_delegado: 2,
    nome_delegante: 'Ana Lúcia',
    nome_delegado: 'Gisele Moraes',
    data_inicio: '2026-11-01T00:00:00',
    data_fim: '2026-11-20T00:00:00',
    motivo: `Férias ${id}`,
  } as DelegacaoAprovacao
}

let base: AlcadaAprovacao[] = []

function desenhar(endereco = '/financeiro/alcadas-aprovacao') {
  const cliente = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(
    <QueryClientProvider client={cliente}>
      <MemoryRouter initialEntries={[endereco]}>
        <AlcadasAprovacaoPage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const faixasNaTela = () =>
  [...document.querySelectorAll('[data-alcada]')].map(
    (c) =>
      c.querySelector('h2, strong')?.textContent?.replace(/\s/g, ' ') ?? '',
  )

beforeEach(() => {
  vi.resetAllMocks()
  // como a API devolve: por valor mínimo
  base = [
    faixa(1, 0, 1000),
    faixa(5, 1, 50, false),
    faixa(2, 1000.01, 5000),
    faixa(6, 2000, 3000, false),
    faixa(3, 5000.01, null),
  ]
  vi.mocked(api.listarAlcadasAprovacao).mockImplementation(() =>
    Promise.resolve([...base].sort((a, b) => a.valor_minimo - b.valor_minimo)),
  )
  vi.mocked(api.listarDelegacoesAprovacao).mockResolvedValue([])
  vi.mocked(api.listarAssociadosParaSelecao).mockResolvedValue([])
  vi.mocked(api.listarOpcoesCatalogo).mockResolvedValue([
    {
      id_opcao: 1,
      id_pai: null,
      codigo: 'PRESIDENTE',
      rotulo: 'Presidente',
      ordem: 1,
      ativo: true,
      cor: null,
      icone: null,
    },
  ])
  vi.mocked(api.alternarAlcadaAprovacao).mockImplementation((id, ativo) => {
    base = base.map((a) => (a.id_alcada === id ? { ...a, ativo } : a))
    return Promise.resolve(
      {} as Awaited<ReturnType<typeof api.alternarAlcadaAprovacao>>,
    )
  })
})

const semEspacoDuro = {
  normalizer: (texto: string) => texto.replace(/\s/g, ' '),
}

afterEach(() => vi.unstubAllGlobals())

describe('Alçadas: a régua de valores', () => {
  it('as faixas em vigor da menor à maior, com quem assina e quantas assinaturas', async () => {
    base[2] = {
      ...base[2]!,
      exige_dupla_assinatura: true,
      cargos_autorizados: ['PRESIDENTE'],
    }
    desenhar()
    await waitFor(() => expect(faixasNaTela()).toHaveLength(3))
    expect(faixasNaTela()).toEqual([
      'R$ 0,00 a R$ 1.000,00',
      'R$ 1.000,01 a R$ 5.000,00',
      'R$ 5.000,01 a sem teto',
    ])
    const meio = document.querySelector('[data-alcada="2"]') as HTMLElement
    expect(await within(meio).findByText('Presidente')).toBeInTheDocument()
    expect(within(meio).getByText('dupla assinatura')).toBeInTheDocument()
    expect(document.querySelector('[data-buraco]')).toBeNull()
  })

  it('diz os valores que nenhuma faixa cobre e a faixa que se repete', async () => {
    base = [faixa(1, 0, 1000), faixa(2, 500, 800), faixa(3, 2000, 3000)]
    desenhar()
    expect(
      await screen.findByText(
        'De R$ 1.000,01 a R$ 1.999,99: ninguém pode aprovar.',
        semEspacoDuro,
      ),
    ).toBeInTheDocument()
    expect(
      screen.getByText(
        'Acima de R$ 3.000,00: ninguém pode aprovar.',
        semEspacoDuro,
      ),
    ).toBeInTheDocument()
    expect(screen.getAllByText(/Cobre valores de outra faixa/)).toHaveLength(1)
  })

  it('sem nenhuma faixa em vigor, avisa que nenhuma compra pode ser aprovada', async () => {
    base = []
    desenhar()
    expect(
      await screen.findByText(/Nenhuma alçada em vigor/),
    ).toBeInTheDocument()
  })

  it('"Editar" abre a faixa preenchida e salva a mudança', async () => {
    const u = userEvent.setup()
    vi.mocked(api.editarAlcadaAprovacao).mockResolvedValue({ mensagem: 'ok' })
    desenhar()
    await u.click(
      await screen.findByRole('button', {
        name: /^Editar a faixa de R\$\s1\.000,01/,
      }),
    )
    const janela = await screen.findByRole('alertdialog', {
      name: 'Editar alçada',
    })
    expect(within(janela).getByLabelText('Valor mínimo (R$)')).toHaveValue(
      1000.01,
    )
    const teto = within(janela).getByLabelText('Valor máximo (R$)')
    expect(teto).toHaveValue('5000,00')
    expect(
      await within(janela).findByRole('checkbox', { name: 'Presidente' }),
    ).toBeChecked()
    await u.clear(teto)
    await u.type(teto, '6.500,50')
    await u.click(within(janela).getByLabelText(/Exige dupla assinatura/))
    await u.click(within(janela).getByRole('button', { name: 'Salvar alçada' }))
    expect(
      await screen.findByText(
        'Faixa de R$ 1.000,01 a R$ 6.500,50 atualizada.',
        semEspacoDuro,
      ),
    ).toBeInTheDocument()
    expect(api.editarAlcadaAprovacao).toHaveBeenCalledWith(2, {
      valor_minimo: 1000.01,
      valor_maximo: 6500.5,
      cargos_autorizados: ['PRESIDENTE'],
      exige_dupla_assinatura: true,
    })
  })

  it('a faixa escrita por cima de outra avisa antes de salvar, e salva mesmo assim', async () => {
    const u = userEvent.setup()
    vi.mocked(api.criarAlcadaAprovacao).mockResolvedValue(
      {} as Awaited<ReturnType<typeof api.criarAlcadaAprovacao>>,
    )
    desenhar()
    await waitFor(() => expect(faixasNaTela()).toHaveLength(3))
    await u.click(screen.getByRole('button', { name: 'Nova alçada' }))
    const janela = await screen.findByRole('alertdialog')
    const minimo = within(janela).getByLabelText('Valor mínimo (R$)')
    const maximo = within(janela).getByLabelText('Valor máximo (R$)')
    await u.clear(minimo)
    await u.type(minimo, '800')
    await u.type(maximo, '1.200,00')
    expect(
      within(janela).getByText(
        'Repete valores da faixa de R$ 0,00 a R$ 1.000,00 e da faixa de R$ 1.000,01 a R$ 5.000,00: no valor repetido, vale a faixa que começa mais alto.',
        semEspacoDuro,
      ),
    ).toBeInTheDocument()
    // sem repetir, o aviso some
    await u.clear(maximo)
    await u.clear(minimo)
    await u.type(maximo, 'abc')
    expect(within(janela).queryByText(/^Repete valores/)).toBeNull()
    await u.clear(maximo)
    await u.type(minimo, '900')
    await u.type(maximo, '950')
    await u.click(await within(janela).findByLabelText('Presidente'))
    await u.click(
      within(janela).getByRole('button', { name: 'Cadastrar alçada' }),
    )
    await waitFor(() => expect(api.criarAlcadaAprovacao).toHaveBeenCalled())
  })

  it('dupla assinatura com um cargo só avisa que a segunda pessoa vai faltar', async () => {
    const u = userEvent.setup()
    desenhar()
    await waitFor(() => expect(faixasNaTela()).toHaveLength(3))
    await u.click(
      screen.getAllByRole('button', { name: /^Editar a faixa/ })[0]!,
    )
    const janela = await screen.findByRole('alertdialog')
    expect(within(janela).queryByText(/só um cargo marcado/)).toBeNull()
    await u.click(within(janela).getByLabelText(/^Exige dupla assinatura/))
    expect(
      within(janela).getByText(
        'As duas assinaturas vêm de pessoas diferentes e há só um cargo marcado: se uma pessoa só ocupa esse cargo, marque outro, ou a compra não termina de ser aprovada.',
      ),
    ).toBeInTheDocument()
  })

  it('o valor maior do que o sistema guarda é recusado antes de enviar', async () => {
    const u = userEvent.setup()
    desenhar()
    await waitFor(() => expect(faixasNaTela()).toHaveLength(3))
    await u.click(
      screen.getAllByRole('button', { name: /^Editar a faixa/ })[0]!,
    )
    const janela = await screen.findByRole('alertdialog')
    for (const campo of ['Valor mínimo (R$)', 'Valor máximo (R$)']) {
      const entrada = within(janela).getByLabelText(campo)
      await u.clear(entrada)
      await u.type(entrada, '9999999999999')
    }
    await u.click(within(janela).getByRole('button', { name: 'Salvar alçada' }))
    expect(
      await within(janela).findAllByText(
        'O maior valor aceito é R$ 999.999.999.999,99.',
      ),
    ).toHaveLength(2)
    expect(api.editarAlcadaAprovacao).not.toHaveBeenCalled()
  })

  it('inativar (dentro de Editar) tira a faixa da régua; em "Faixas inativas" ela pode voltar', async () => {
    const u = userEvent.setup()
    desenhar()
    await u.click(
      await screen.findByRole('button', {
        name: /^Editar a faixa de R\$\s1\.000,01/,
      }),
    )
    await u.click(await screen.findByRole('button', { name: 'Inativar' }))
    expect(
      await screen.findByText(
        'Faixa de R$ 1.000,01 a R$ 5.000,00 inativada: ela agora está em Faixas inativas.',
        semEspacoDuro,
      ),
    ).toBeInTheDocument()
    await waitFor(() =>
      expect(document.querySelector('[data-alcada="2"]')).toBeNull(),
    )
    await u.click(screen.getByRole('button', { name: 'Faixas inativas (3)' }))
    // a mais recente primeiro
    expect(faixasNaTela().slice(-3)).toEqual([
      'R$ 2.000,00 a R$ 3.000,00',
      'R$ 1,00 a R$ 50,00',
      'R$ 1.000,01 a R$ 5.000,00',
    ])
    await u.click(
      screen.getByRole('button', {
        name: /^Reativar a faixa de R\$\s1\.000,01/,
      }),
    )
    expect(
      await screen.findByText(/reativada: ela voltou para a régua\./),
    ).toBeInTheDocument()
    expect(api.alternarAlcadaAprovacao).toHaveBeenLastCalledWith(2, true)
  })

  it('a recusa do servidor ao reativar aparece na tela', async () => {
    const u = userEvent.setup()
    vi.mocked(api.alternarAlcadaAprovacao).mockRejectedValue(
      new api.ApiError(400, 'Esta faixa não pode ser reativada.'),
    )
    desenhar()
    await u.click(
      await screen.findByRole('button', { name: 'Faixas inativas (2)' }),
    )
    await u.click(screen.getAllByRole('button', { name: /^Reativar/ })[0]!)
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Esta faixa não pode ser reativada.',
    )
  })

  it('as delegações numa tabela, em páginas de 10, a mais recente primeiro', async () => {
    vi.mocked(api.listarDelegacoesAprovacao).mockResolvedValue(
      Array.from({ length: 13 }, (_, i) => delegacao(13 - i)),
    )
    desenhar()
    expect(await screen.findByText('Férias 13')).toBeInTheDocument()
    expect(screen.queryByText('Férias 3')).toBeNull()
    expect(
      screen.getByRole('navigation', { name: 'Páginas das delegações' }),
    ).toBeInTheDocument()
  })

  it('quem delega e quem recebe aparecem com nome e cargo', async () => {
    vi.mocked(api.listarDelegacoesAprovacao).mockResolvedValue([
      {
        ...delegacao(1),
        cargo_delegante: '1º Tesoureiro',
        cargo_delegado: '2º Tesoureiro',
      },
      delegacao(2),
    ])
    desenhar()
    expect(
      await screen.findByRole('cell', { name: 'Ana Lúcia (1º Tesoureiro)' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('cell', { name: 'Gisele Moraes (2º Tesoureiro)' }),
    ).toBeInTheDocument()
    // sem mandato no dia, só o nome
    expect(screen.getByRole('cell', { name: 'Ana Lúcia' })).toBeInTheDocument()
  })

  it('cada delegação diz o período e se vale, vai começar ou terminou; o último dia é o que a pessoa escolheu', async () => {
    vi.mocked(api.listarDelegacoesAprovacao).mockResolvedValue([
      // como o servidor guarda agora: o fim do dia 01/01/2999 em Belém
      { ...delegacao(3), data_fim: '2999-01-02T02:59:59' },
      {
        ...delegacao(2),
        data_inicio: '2998-01-01T00:00:00',
        data_fim: '2999-01-01T00:00:00',
      },
      {
        ...delegacao(1),
        data_inicio: '2019-12-01T00:00:00',
        data_fim: '2020-01-01T00:00:00',
      },
    ])
    desenhar()
    expect(await screen.findByText('Férias 3')).toBeInTheDocument()
    const linha = (id: number) =>
      document.querySelector(`[data-delegacao="${id}"]`)!.textContent
    expect(linha(3)).toMatch(/01\/11\/2026 a 01\/01\/2999.*Vigente/)
    expect(linha(2)).toMatch(/01\/01\/2998 a 01\/01\/2999.*Vai começar/)
    expect(linha(1)).toMatch(/01\/12\/2019 a 01\/01\/2020.*Terminou/)
  })

  it('no computador e no celular a tela passa no axe', async () => {
    const { container, unmount } = desenhar()
    await waitFor(() => expect(faixasNaTela()).toHaveLength(3))
    expect(await axe(container)).toHaveNoViolations()
    unmount()
    vi.stubGlobal(
      'matchMedia',
      vi.fn((consulta: string) => ({ matches: true, media: consulta })),
    )
    const celular = desenhar()
    await waitFor(() => expect(faixasNaTela()).toHaveLength(3))
    expect(screen.getAllByText('uma assinatura')).toHaveLength(3)
    expect(await axe(celular.container)).toHaveNoViolations()
  })
})
