import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import * as api from '@/lib/api'
import { PerfilPage } from '@/pages/Perfil'

// Resposta do Presidente (30/12/2026): a própria pessoa renuncia ao cargo em Meu perfil; a do Presidente espera a segunda pessoa.
vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  me: vi.fn(),
  obterPerfil: vi.fn(),
  listarMeusCargos: vi.fn(),
  renunciarAoCargo: vi.fn(),
  obterTrocaDoPresidente: vi.fn(),
  lerDeclaracaoDeRenuncia: vi.fn(),
}))

const cargo = (dados: Partial<api.MeuCargo> = {}): api.MeuCargo => ({
  id_mandato: 3,
  cargo: '1º Tesoureiro',
  data_inicio: '2026-01-15T00:00:00',
  data_fim_previsto: '2030-01-15T00:00:00',
  da_presidencia: false,
  quem_assume: null,
  ...dados,
})
const DO_PRESIDENTE = cargo({
  cargo: 'Presidente',
  da_presidencia: true,
  quem_assume: 'Bruno de Teste',
})

function abrir(cargos: api.MeuCargo[], caminho = '/perfil?parte=cargos') {
  vi.mocked(api.listarMeusCargos).mockResolvedValue(cargos)
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={[caminho]}>
        <PerfilPage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(api.obterTrocaDoPresidente).mockResolvedValue({ troca: null })
})

async function preencher(usuario: ReturnType<typeof userEvent.setup>) {
  await usuario.click(
    await screen.findByRole('button', { name: 'Renunciar ao cargo' }),
  )
  const dialogo = within(screen.getByRole('alertdialog'))
  await usuario.type(
    dialogo.getByLabelText('Por que você renuncia'),
    'Mudança de cidade',
  )
  await usuario.type(dialogo.getByLabelText('A sua senha'), 'SenhaDeTeste1')
  return dialogo
}

describe('Meus cargos, em Meu perfil', () => {
  it('só aparece para quem tem cargo, e vem fechado como as outras partes', async () => {
    abrir([cargo()], '/perfil')
    const parte = await screen.findByRole('button', { name: 'Meus cargos' })
    expect(parte).toHaveAttribute('aria-expanded', 'false')
  })

  it('quem não tem cargo não vê a parte', async () => {
    abrir([], '/perfil')
    await waitFor(() => expect(api.listarMeusCargos).toHaveBeenCalled())
    expect(screen.queryByRole('button', { name: 'Meus cargos' })).toBeNull()
  })

  it('a renúncia mostra os avisos e só sai com eles lidos, o texto e a senha', async () => {
    vi.mocked(api.renunciarAoCargo).mockResolvedValue({
      situacao: 'ENCERRADO',
    })
    const usuario = userEvent.setup()
    abrir([cargo()])
    const dialogo = await preencher(usuario)
    expect(dialogo.getByText(/vale na hora e não se desfaz/)).toBeVisible()
    expect(dialogo.getByText(/apagado depois de 5 anos/)).toBeVisible()
    await usuario.click(
      dialogo.getByRole('button', { name: 'Renunciar ao cargo' }),
    )
    expect(
      await dialogo.findByText('Marque que você leu os avisos.'),
    ).toBeVisible()
    expect(api.renunciarAoCargo).not.toHaveBeenCalled()
    await usuario.click(dialogo.getByLabelText('Li os avisos acima'))
    await usuario.click(
      dialogo.getByRole('button', { name: 'Renunciar ao cargo' }),
    )
    expect(
      await screen.findByText(/você deixou o cargo de 1º Tesoureiro/),
    ).toBeVisible()
    expect(api.renunciarAoCargo).toHaveBeenCalledWith(3, {
      declaracao: 'Mudança de cidade',
      senha: 'SenhaDeTeste1',
    })
  })

  it('a do Presidente diz quem assume e que espera a segunda pessoa', async () => {
    vi.mocked(api.renunciarAoCargo).mockResolvedValue({
      situacao: 'AGUARDANDO',
    })
    const usuario = userEvent.setup()
    abrir([DO_PRESIDENTE])
    const dialogo = await preencher(usuario)
    expect(
      dialogo.getByText(/Quem assume é Bruno de Teste, interinamente/),
    ).toBeVisible()
    expect(dialogo.getByText(/pode desistir/)).toBeVisible()
    await usuario.click(dialogo.getByLabelText('Li os avisos acima'))
    await usuario.click(
      dialogo.getByRole('button', { name: 'Pedir a renúncia' }),
    )
    expect(
      await screen.findByText(/Você continua Presidente até/),
    ).toBeVisible()
  })

  it('sem Vice-Presidente, o Presidente não renuncia, e a tela diz o que fazer', async () => {
    abrir([{ ...DO_PRESIDENTE, quem_assume: null }])
    expect(
      await screen.findByText(/registre antes um Vice-Presidente/),
    ).toBeVisible()
    expect(
      screen.queryByRole('button', { name: 'Renunciar ao cargo' }),
    ).toBeNull()
  })

  it('quem vai confirmar lê o texto só quando pede', async () => {
    vi.mocked(api.obterTrocaDoPresidente).mockResolvedValue({
      troca: {
        id_troca: 7,
        motivo: 'Renúncia',
        forma: 'INTERINO',
        referencia_ato: null,
        pedida_em: '2026-12-31T13:00:00',
        quem_sai: 'Ana de Teste',
        quem_assume: 'Bruno de Teste',
        quem_pediu: 'Ana de Teste',
        data_inicio: null,
        data_fim_previsto: null,
        id_mandato_da_declaracao: 1,
        confirmam: [{ nome: 'Daniel de Teste', a_partir_de: null }],
        confirmar_ate: '2027-01-30',
        pode_confirmar: true,
        pode_recusar: true,
        pode_cancelar: false,
      },
    })
    vi.mocked(api.lerDeclaracaoDeRenuncia).mockResolvedValue({
      declaracao: 'Texto de teste da renúncia',
    })
    const usuario = userEvent.setup()
    abrir([cargo()])
    const ler = await screen.findByRole('button', {
      name: 'Ler a declaração de renúncia',
    })
    expect(api.lerDeclaracaoDeRenuncia).not.toHaveBeenCalled()
    await usuario.click(ler)
    expect(await screen.findByText('Texto de teste da renúncia')).toBeVisible()
  })
})
