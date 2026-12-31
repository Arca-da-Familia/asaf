import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import {
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { GovernancaOuSoMandatos } from '@/App'
import * as api from '@/lib/api'
import { itensVisiveis, moduloVisivel, modulos } from '@/lib/modulos'
import { AssembleiasPage } from '@/pages/Assembleias'
import { MandatosPage } from '@/pages/Mandatos'

// v9.6t (decisões do Presidente, 25/11/2026): quem registra e encerra mandato é quem está no cargo (o servidor diz, em `registrar_mandatos`), e a
// Presidência nunca fica vaga: o mandato do Presidente só se encerra dizendo quem assume no mesmo ato.
vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  me: vi.fn(),
  listarAssembleias: vi.fn(),
  listarAssociados: vi.fn(),
  listarOpcoesCatalogo: vi.fn(),
  listarMandatos: vi.fn(),
  listarMandatosVencendo: vi.fn(),
  listarConflitosInteresse: vi.fn(),
  criarMandato: vi.fn(),
  encerrarMandato: vi.fn(),
  obterTrocaDoPresidente: vi.fn(),
  obterFotoDaDiretoria: vi.fn(),
}))

const mandato = (id: number, idAssociado: number, cargo: string) => ({
  id_mandato: id,
  id_associado: idAssociado,
  orgao_codigo: 'DIRETORIA_EXECUTIVA',
  cargo_codigo: cargo,
  data_inicio: '2026-01-15T00:00:00',
  data_fim_previsto: '2030-01-15T00:00:00',
  data_fim_efetivo: null,
  motivo_encerramento: null,
  ato_origem: null,
  vigente: true,
})
const NOMES = ['Ana de Teste', 'Bruno de Teste', 'Carla de Teste']
const TROCA = { id_troca: 7, motivo: 'Renúncia' } as api.TrocaDoPresidente
const SEM_ACESSO = 'Carla de Teste'
const DESLIGADO = 'Davi de Teste'

function comPermissoes(permissoes: string[]) {
  vi.mocked(api.me).mockResolvedValue({
    id_usuario: 1,
    id_associado: 9,
    nome_completo: 'Quem Usa',
    email: 'q@teste.local',
    nivel: 'Associado',
    mfa_ativado: true,
    mfa_obrigatorio: true,
    mfa_pendente: false,
    permissoes,
  })
}

function abrir(caminho = '/governanca/mandatos') {
  const cliente = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  render(
    <QueryClientProvider client={cliente}>
      <MemoryRouter initialEntries={[caminho]}>
        <Routes>
          <Route path="/governanca" element={<GovernancaOuSoMandatos />}>
            <Route path="mandatos" element={<MandatosPage />} />
            <Route path="atas" element={<p>Tela das atas</p>} />
            <Route index element={<AssembleiasPage />} />
            <Route path=":id" element={<p>Tela da assembleia</p>} />
            <Route path=":id/sessao" element={<p>Tela da sessão</p>} />
            <Route path=":id/ata" element={<p>Tela da ata</p>} />
          </Route>
          <Route path="/403" element={<p>Acesso negado</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  comPermissoes(['governanca', 'registrar_mandatos'])
  vi.mocked(api.listarAssociados).mockResolvedValue(
    NOMES.map((nome_completo, i) => ({
      id_associado: i + 1,
      nome_completo,
      tem_acesso: nome_completo !== SEM_ACESSO,
    })) as Awaited<ReturnType<typeof api.listarAssociados>>,
  )
  vi.mocked(api.listarOpcoesCatalogo).mockResolvedValue([])
  vi.mocked(api.listarMandatos).mockResolvedValue([
    mandato(1, 1, 'PRESIDENTE'),
    mandato(2, 2, 'VICE_PRESIDENTE'),
  ])
  vi.mocked(api.listarMandatosVencendo).mockResolvedValue([])
  vi.mocked(api.obterTrocaDoPresidente).mockResolvedValue({ troca: null })
  vi.mocked(api.listarConflitosInteresse).mockResolvedValue([])
  vi.mocked(api.obterFotoDaDiretoria).mockResolvedValue({
    foto: null,
    aparece_no_site: false,
  })
})

const opcoes = () =>
  [
    ...(screen.getByLabelText('Quem assume a Presidência') as HTMLSelectElement)
      .options,
  ]
    .slice(1)
    .map((o) => o.text)

describe('quem registra e encerra', () => {
  it('quem tem sucessor no último dia aparece com a data da ata, sem "encerramento antecipado"; quem renunciou, com', async () => {
    vi.mocked(api.listarMandatos).mockResolvedValue([
      {
        ...mandato(1, 1, 'PRESIDENTE'),
        data_fim_efetivo: '2030-01-15T03:00:00',
      },
      {
        ...mandato(2, 2, 'TESOUREIRO'),
        data_fim_efetivo: '2026-06-01T15:00:00',
        motivo_encerramento: 'Renúncia',
        vigente: false,
      },
    ])
    abrir()
    expect(await screen.findByText('15/01/2026 até 15/01/2030')).toBeVisible()
    expect(
      screen.getByText(
        '15/01/2026 até 01/06/2026 (encerramento antecipado) - Renúncia',
      ),
    ).toBeVisible()
  })

  it('só com `governanca`, a tela abre sem os botões e diz de quem é a tarefa', async () => {
    comPermissoes(['governanca'])
    abrir()
    expect(
      await screen.findByText(/Só o Presidente e o 1º Secretário em exercício/),
    ).toBeInTheDocument()
    expect(await screen.findByText('Ana de Teste')).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Registrar mandato' }),
    ).toBeNull()
    expect(
      screen.queryByRole('button', { name: 'Encerrar mandato' }),
    ).toBeNull()
  })

  it('o 2º Secretário no lugar do 1º (sem `governanca`) registra aqui, sem o resto da Governança', async () => {
    comPermissoes(['associados', 'registrar_mandatos'])
    abrir('/governanca/atas')
    expect(
      await screen.findByRole('button', { name: 'Registrar mandato' }),
    ).toBeInTheDocument()
    expect(screen.queryByText('Tela das atas')).toBeNull()
    expect(
      screen.queryByRole('heading', { name: 'Mandatos vencendo' }),
    ).toBeNull()
    expect(api.listarMandatosVencendo).not.toHaveBeenCalled()
    expect(api.listarConflitosInteresse).not.toHaveBeenCalled()
    expect(api.obterFotoDaDiretoria).not.toHaveBeenCalled()

    const governanca = modulos.find((m) => m.rota === '/governanca')!
    expect(moduloVisivel(governanca, ['registrar_mandatos'])).toBe(true)
    expect(
      itensVisiveis(governanca, ['registrar_mandatos']).map((i) => i.rotulo),
    ).toEqual(['Mandatos'])
    expect(itensVisiveis(governanca, ['governanca'])).toHaveLength(
      governanca.itens!.length,
    )
  })

  it('sem 1º Secretário, o 2º abre também as assembleias, as atas e as deliberações, e mais nada', async () => {
    const permissoes = ['associados', 'redigir_atas', 'registrar_mandatos']
    const governanca = modulos.find((m) => m.rota === '/governanca')!
    expect(itensVisiveis(governanca, permissoes).map((i) => i.rotulo)).toEqual([
      'Assembleias',
      'Atas',
      'Deliberações pendentes',
      'Mandatos',
    ])
    comPermissoes(permissoes)
    abrir('/governanca/12/ata')
    expect(await screen.findByText('Tela da ata')).toBeInTheDocument()
    cleanup()
    for (const caminho of ['/governanca/12', '/governanca/12/sessao']) {
      abrir(caminho)
      expect(
        await screen.findByRole('button', { name: 'Registrar mandato' }),
      ).toBeInTheDocument()
      cleanup()
    }
  })

  it('na lista de assembleias, ele vai direto à ata e não vê "Nova assembleia"; quem tem `governanca`, como antes', async () => {
    vi.mocked(api.listarAssembleias).mockResolvedValue([
      {
        id_assembleia: 12,
        tipo: 'Ordinária',
        pauta: 'Pauta de teste',
        status: 'Realizada',
        primeira_convocacao: '2026-03-01T19:00:00',
      },
    ] as Awaited<ReturnType<typeof api.listarAssembleias>>)
    comPermissoes(['redigir_atas', 'registrar_mandatos'])
    abrir('/governanca')
    await waitFor(() =>
      expect(
        screen.getAllByRole('link', { name: 'Ordinária' })[0],
      ).toHaveAttribute('href', '/governanca/12/ata'),
    )
    expect(screen.queryByRole('link', { name: 'Nova assembleia' })).toBeNull()
    expect(
      screen.queryByRole('link', { name: 'Petições de convocação' }),
    ).toBeNull()
    cleanup()
    comPermissoes(['governanca'])
    abrir('/governanca')
    expect(
      await screen.findByRole('link', { name: 'Nova assembleia' }),
    ).toBeInTheDocument()
    expect(
      (await screen.findAllByRole('link', { name: 'Ordinária' }))[0],
    ).toHaveAttribute('href', '/governanca/12')
  })

  it('sem nenhuma das duas, acesso negado', async () => {
    comPermissoes(['financeiro'])
    abrir()
    expect(await screen.findByText('Acesso negado')).toBeInTheDocument()
  })
})

describe('encerrar o mandato do Presidente', () => {
  async function abrirEncerramento(indice: number) {
    const u = userEvent.setup()
    abrir()
    const botoes = await screen.findAllByRole('button', {
      name: 'Encerrar mandato',
    })
    await u.click(botoes[indice]!)
    return u
  }

  it('pede quem assume: sem escolher, não envia', async () => {
    const u = await abrirEncerramento(0)
    await u.click(screen.getByRole('button', { name: 'Pedir a troca' }))
    expect(
      await screen.findByText('Selecione quem assume a Presidência.'),
    ).toBeInTheDocument()
    expect(api.encerrarMandato).not.toHaveBeenCalled()
  })

  it('interino, só um Vice em exercício; eleito, qualquer associado menos quem sai; e a tela diz que falta a segunda pessoa', async () => {
    vi.mocked(api.encerrarMandato).mockResolvedValue({ troca_pedida: TROCA })
    const u = await abrirEncerramento(0)
    await waitFor(() => expect(opcoes()).toEqual(['Bruno de Teste']))
    await u.selectOptions(
      screen.getByLabelText('Como assume a Presidência'),
      'ELEITO',
    )
    expect(opcoes()).toEqual(['Bruno de Teste', 'Carla de Teste'])
    await u.selectOptions(
      screen.getByLabelText('Como assume a Presidência'),
      'INTERINO',
    )
    await u.selectOptions(
      screen.getByLabelText('Quem assume a Presidência'),
      'Bruno de Teste',
    )
    await u.click(screen.getByRole('button', { name: 'Pedir a troca' }))
    expect(await screen.findByRole('status')).toHaveTextContent(
      'só vale depois que outra pessoa da Diretoria confirmar',
    )
    expect(api.obterTrocaDoPresidente).toHaveBeenCalledTimes(2) // o cartão do alto aparece sem recarregar a tela
    expect(vi.mocked(api.encerrarMandato).mock.calls[0]).toEqual([
      1,
      {
        motivo: 'Renúncia',
        referencia_ato: '',
        quem_assume: {
          forma: 'INTERINO',
          id_associado: 2,
          data_fim_previsto: undefined,
        },
      },
    ])
  })

  it('nos outros cargos nada disso aparece nem é enviado', async () => {
    vi.mocked(api.encerrarMandato).mockResolvedValue({
      ...mandato(2, 2, 'VICE_PRESIDENTE'),
      vigente: false,
      vaga_aberta: false,
    })
    const u = await abrirEncerramento(1)
    expect(screen.queryByLabelText('Quem assume a Presidência')).toBeNull()
    await u.click(
      screen.getByRole('button', { name: 'Confirmar encerramento' }),
    )
    await waitFor(() => expect(api.encerrarMandato).toHaveBeenCalled())
    expect(
      vi.mocked(api.encerrarMandato).mock.calls[0]![1].quem_assume,
    ).toBeUndefined()
  })
})

describe('antes de registrar, a tela avisa quem vai deixar de poder registrar', () => {
  const opcao = (codigo: string, rotulo: string) => ({ codigo, rotulo })

  /** Preenche "Registrar mandato" e envia; `quemUsa` é o cargo de quem está na tela (a ficha 9), se tiver. */
  async function registrar(d: {
    quemUsa?: string
    outros?: ReturnType<typeof mandato>[]
    associado?: string
    orgao?: string
    cargo: string
    inicio?: string
    fim?: string
    recusa?: string
  }) {
    vi.mocked(api.listarMandatos).mockResolvedValue([
      ...(d.quemUsa ? [mandato(8, 9, d.quemUsa)] : []),
      ...(d.outros ?? []),
    ])
    vi.mocked(api.listarOpcoesCatalogo).mockImplementation(
      async (chave) =>
        (chave === 'orgao_direcao'
          ? [
              opcao('DIRETORIA_EXECUTIVA', 'Diretoria Executiva'),
              opcao('CONSELHO_FISCAL', 'Conselho Fiscal'),
            ]
          : [
              opcao('PRESIDENTE', 'Presidente'),
              opcao('SECRETARIO', '1º Secretário'),
              opcao('VICE_SECRETARIO', '2º Secretário'),
              opcao('TESOUREIRO', '1º Tesoureiro'),
            ]) as Awaited<ReturnType<typeof api.listarOpcoesCatalogo>>,
    )
    if (d.associado === DESLIGADO)
      vi.mocked(api.listarAssociados).mockResolvedValue(
        [...NOMES, DESLIGADO].map((nome_completo, i) => ({
          id_associado: i + 1,
          nome_completo,
          tem_acesso: true,
          status_arrolamento:
            nome_completo === DESLIGADO ? 'Desligado' : 'Ativo - Em Dia',
        })) as Awaited<ReturnType<typeof api.listarAssociados>>,
      )
    if (d.recusa)
      vi.mocked(api.criarMandato).mockRejectedValue(
        new api.ApiError(400, d.recusa),
      )
    else vi.mocked(api.criarMandato).mockResolvedValue(mandato(20, 2, d.cargo))
    const u = userEvent.setup()
    abrir()
    await u.click(
      await screen.findByRole('button', { name: 'Registrar mandato' }),
    )
    await screen.findByRole('option', { name: 'Bruno de Teste' })
    await screen.findByRole('option', { name: 'Diretoria Executiva' })
    await screen.findByRole('option', { name: '1º Tesoureiro' })
    await u.selectOptions(
      screen.getByLabelText('Associado'),
      d.associado ?? 'Bruno de Teste',
    )
    await u.selectOptions(
      screen.getByLabelText('Órgão'),
      d.orgao ?? 'DIRETORIA_EXECUTIVA',
    )
    await u.selectOptions(screen.getByLabelText('Cargo'), d.cargo)
    const datas = document.querySelectorAll('input[type="date"]')
    await u.type(datas[0]!, d.inicio ?? '2026-01-15')
    if (d.fim) await u.type(datas[1]!, d.fim)
    await u.click(screen.getByRole('button', { name: 'Registrar mandato' }))
    return u
  }

  it.each([
    ['PRESIDENTE', 'Presidente'],
    ['SECRETARIO', '1º Secretário'],
    ['VICE_SECRETARIO', '2º Secretário'],
  ])(
    'na primeira carga, %s: diz quem passa a registrar e a ordem certa; só registra depois do sim',
    async (cargo) => {
      const u = await registrar({ cargo })
      const aviso = await screen.findByRole('alertdialog')
      expect(aviso).toHaveTextContent('Você vai deixar de registrar mandatos')
      expect(aviso).toHaveTextContent(
        'A partir deste registro, quem registra e encerra mandatos é Bruno de Teste, e você deixa de poder.',
      )
      expect(aviso).toHaveTextContent(
        'primeiro os Vice-Presidentes, os Tesoureiros e o Conselho Fiscal; por último, o 1º Secretário',
      )
      expect(aviso).toHaveTextContent('cadastrou o segundo passo')
      expect(api.criarMandato).not.toHaveBeenCalled()

      await u.click(within(aviso).getByRole('button', { name: 'Cancelar' }))
      expect(screen.queryByRole('alertdialog')).toBeNull()
      expect(api.criarMandato).not.toHaveBeenCalled()
      // cancelar não perde o que foi preenchido
      expect(screen.getByLabelText('Cargo')).toHaveValue(cargo)

      await u.click(screen.getByRole('button', { name: 'Registrar mandato' }))
      await u.click(
        await screen.findByRole('button', { name: 'Registrar mesmo assim' }),
      )
      await waitFor(() => expect(api.criarMandato).toHaveBeenCalledTimes(1))
      expect(vi.mocked(api.criarMandato).mock.calls[0]![0]).toMatchObject({
        id_associado: 2,
        cargo_codigo: cargo,
      })
    },
  )

  it('se a pessoa escolhida não tem acesso, avisa o que fazer antes; quem insiste vê a recusa do servidor e não perde o que preencheu', async () => {
    const recusa =
      'Nada foi gravado: a partir de 15/01/2026, só registraria mandatos quem não tem acesso ao sistema.'
    const u = await registrar({
      cargo: 'SECRETARIO',
      associado: SEM_ACESSO,
      recusa,
    })
    const aviso = await screen.findByRole('alertdialog')
    expect(aviso).toHaveTextContent(
      'Carla de Teste ainda não tem acesso ao sistema. Cancele e, em Associados, use "Conceder acesso" antes.',
    )
    expect(api.criarMandato).not.toHaveBeenCalled()
    await u.click(
      within(aviso).getByRole('button', { name: 'Registrar mesmo assim' }),
    )
    expect(await screen.findByText(recusa)).toBeInTheDocument()
    expect(screen.getByLabelText('Cargo')).toHaveValue('SECRETARIO')
  })

  it('se a pessoa escolhida está desligada, a conta dela não entra: manda readmitir antes', async () => {
    await registrar({ cargo: 'SECRETARIO', associado: DESLIGADO })
    const aviso = await screen.findByRole('alertdialog')
    expect(aviso).toHaveTextContent(
      'Davi de Teste não entra no sistema: o cadastro está como Desligado. Cancele e, em Associados, use "Readmitir associado" antes.',
    )
    expect(aviso).not.toHaveTextContent('cadastrou o segundo passo')
  })

  it('o Presidente, ao registrar quem o sucede no dia em que o mandato dele termina, deixa de poder', async () => {
    // o mandato(8, 9) do teste termina em 15/01/2030
    await registrar({
      quemUsa: 'PRESIDENTE',
      cargo: 'PRESIDENTE',
      inicio: '2030-01-15',
    })
    expect(await screen.findByRole('alertdialog')).toHaveTextContent(
      'A partir de 15/01/2030, quem registra e encerra mandatos é Bruno de Teste, e você deixa de poder.',
    )
  })

  it('posse marcada para depois: avisa desde que dia', async () => {
    await registrar({ cargo: 'SECRETARIO', inicio: '2099-01-01' })
    expect(await screen.findByRole('alertdialog')).toHaveTextContent(
      'A partir de 01/01/2099, quem registra e encerra mandatos é Bruno de Teste',
    )
  })

  it('o 2º Secretário, ao registrar o 1º, deixa de poder; sem acesso, resta o Presidente em exercício', async () => {
    await registrar({
      quemUsa: 'VICE_SECRETARIO',
      outros: [mandato(1, 1, 'PRESIDENTE')],
      cargo: 'SECRETARIO',
      associado: SEM_ACESSO,
    })
    const aviso = await screen.findByRole('alertdialog')
    expect(aviso).toHaveTextContent('Você vai deixar de registrar mandatos')
    expect(aviso).toHaveTextContent(
      'Carla de Teste ainda não tem acesso ao sistema',
    )
    expect(aviso).not.toHaveTextContent('por último')
  })

  it.each([
    ['o Presidente registra o 1º Secretário', 'PRESIDENTE', 'SECRETARIO', {}],
    ['o 1º Secretário registra o Presidente', 'SECRETARIO', 'PRESIDENTE', {}],
    [
      'o 2º Secretário registra o Presidente',
      'VICE_SECRETARIO',
      'PRESIDENTE',
      {},
    ],
    ['outro cargo na primeira carga', undefined, 'TESOUREIRO', {}],
    [
      'cargo de mesmo nome em outro órgão',
      undefined,
      'SECRETARIO',
      { orgao: 'CONSELHO_FISCAL' },
    ],
    [
      'mandato antigo, já terminado',
      undefined,
      'PRESIDENTE',
      { inicio: '2018-02-01', fim: '2022-02-01' },
    ],
  ])('sem aviso: %s', async (_caso, quemUsa, cargo, mais) => {
    await registrar({ quemUsa, cargo, ...mais })
    await waitFor(() => expect(api.criarMandato).toHaveBeenCalledTimes(1))
    expect(screen.queryByRole('alertdialog')).toBeNull()
  })
})
