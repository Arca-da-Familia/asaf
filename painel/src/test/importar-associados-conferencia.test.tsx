import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { axe } from 'jest-axe'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import * as api from '@/lib/api'
import { ImportarAssociadosPage } from '@/pages/ImportarAssociados'

// A primeira carga de associados: a categoria que não existe e a data errada aparecem na linha, antes de gravar; o que vai ao servidor já sai certo.
vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  listarOpcoesLegado: vi.fn(),
  verificarDuplicidade: vi.fn(),
  importarLote: vi.fn(),
}))

const PLANILHA = [
  'Nome completo;CPF;E-mail;Telefone;Data de nascimento;Categoria;Data de entrada',
  'Ana de Teste;529.982.247-25;;;;FUNDADOR;10/03/2015',
  'Bruno de Teste;111.444.777-35;;;;Sócio;',
  'Carla de Teste;123.456.789-09;;;;;',
].join('\r\n')

async function atePrevia(u: ReturnType<typeof userEvent.setup>) {
  const { container } = render(
    <MemoryRouter>
      <ImportarAssociadosPage />
    </MemoryRouter>,
  )
  await u.upload(
    container.querySelector<HTMLInputElement>('input[type=file]')!,
    new File([PLANILHA], 'associados.csv', { type: 'text/csv' }),
  )
  await u.click(await screen.findByRole('button', { name: 'Continuar' }))
  return container
}

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(api.listarOpcoesLegado).mockResolvedValue(
    ['Efetivo', 'Contribuinte', 'Fundador'].map((valor, i) => ({
      id_opcao: i,
      valor,
      ativo: true,
    })),
  )
  vi.mocked(api.verificarDuplicidade).mockImplementation((linhas) =>
    Promise.resolve({
      resultados: linhas.map((_, indice) => ({
        indice,
        tipo: null,
        id_associado: null,
        nome_encontrado: null,
      })),
    }),
  )
  vi.mocked(api.importarLote).mockResolvedValue({
    id_lote: 1,
    criados: 2,
    ignorados: 0,
    erros: [],
  })
})

describe('Importar associados: conferência antes de gravar', () => {
  it('mostra a categoria e a entrada de cada linha e aponta a categoria que não existe', async () => {
    const u = userEvent.setup()
    const container = await atePrevia(u)
    const linha = async (nome: string) =>
      within((await screen.findByText(nome)).closest('tr')!)
    expect((await linha('Ana de Teste')).getByText('Fundador')).toBeVisible()
    expect((await linha('Ana de Teste')).getByText('10/03/2015')).toBeVisible()
    expect(
      (await linha('Bruno de Teste')).getByText(
        /A categoria “Sócio” não existe/,
      ),
    ).toBeVisible()
    expect((await linha('Carla de Teste')).getByText('hoje')).toBeVisible()
    expect(
      screen.getByText(/1 pessoa\(s\) sem a data de entrada/),
    ).toBeVisible()
    expect(await axe(container)).toHaveNoViolations()

    await u.click(screen.getByRole('button', { name: 'Continuar' }))
    await u.click(screen.getByRole('button', { name: 'Confirmar importação' }))
    expect(vi.mocked(api.importarLote).mock.calls[0]![0]).toMatchObject([
      {
        nome_completo: 'Ana de Teste',
        categoria: 'Fundador',
        data_admissao: '2015-03-10',
      },
      { nome_completo: 'Carla de Teste', categoria: 'Efetivo' },
    ])
  })

  it('se o servidor não responde, diz que nada foi gravado', async () => {
    const u = userEvent.setup()
    vi.mocked(api.verificarDuplicidade).mockRejectedValue(new Error('caiu'))
    await atePrevia(u)
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Não foi possível conferir as linhas. Nada foi gravado.',
    )
  })
})
