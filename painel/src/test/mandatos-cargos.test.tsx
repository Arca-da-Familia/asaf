import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { GovernancaOuSoMandatos } from '@/App'
import * as api from '@/lib/api'
import { itensVisiveis, moduloVisivel, modulos } from '@/lib/modulos'
import { MandatosPage } from '@/pages/Mandatos'

// v9.6t (decisões do Presidente, 25/11/2026): quem registra e encerra mandato é quem está no cargo (o servidor diz, em `registrar_mandatos`), e a
// Presidência nunca fica vaga: o mandato do Presidente só se encerra dizendo quem assume no mesmo ato.
vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  me: vi.fn(),
  listarAssociados: vi.fn(),
  listarOpcoesCatalogo: vi.fn(),
  listarMandatos: vi.fn(),
  listarMandatosVencendo: vi.fn(),
  listarConflitosInteresse: vi.fn(),
  encerrarMandato: vi.fn(),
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
    })) as Awaited<ReturnType<typeof api.listarAssociados>>,
  )
  vi.mocked(api.listarOpcoesCatalogo).mockResolvedValue([])
  vi.mocked(api.listarMandatos).mockResolvedValue([
    mandato(1, 1, 'PRESIDENTE'),
    mandato(2, 2, 'VICE_PRESIDENTE'),
  ])
  vi.mocked(api.listarMandatosVencendo).mockResolvedValue([])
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
    await u.click(
      screen.getByRole('button', { name: 'Confirmar encerramento' }),
    )
    expect(
      await screen.findByText('Selecione quem assume a Presidência.'),
    ).toBeInTheDocument()
    expect(api.encerrarMandato).not.toHaveBeenCalled()
  })

  it('interino, só um Vice em exercício; eleito, qualquer associado menos quem sai; e a tela diz quem assumiu', async () => {
    vi.mocked(api.encerrarMandato).mockResolvedValue({
      ...mandato(1, 1, 'PRESIDENTE'),
      vigente: false,
      vaga_aberta: false,
      quem_assumiu: mandato(3, 2, 'PRESIDENTE'),
    })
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
    await u.click(
      screen.getByRole('button', { name: 'Confirmar encerramento' }),
    )
    expect(await screen.findByRole('status')).toHaveTextContent(
      'Bruno de Teste assumiu a Presidência, com mandato até 15/01/2030.',
    )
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
