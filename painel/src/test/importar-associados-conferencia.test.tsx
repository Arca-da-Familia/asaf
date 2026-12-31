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

async function atePrevia(
  u: ReturnType<typeof userEvent.setup>,
  planilha = PLANILHA,
) {
  const { container } = render(
    <MemoryRouter>
      <ImportarAssociadosPage />
    </MemoryRouter>,
  )
  await u.upload(
    container.querySelector<HTMLInputElement>('input[type=file]')!,
    new File([planilha], 'associados.csv', { type: 'text/csv' }),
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
        erro: null,
        descartados: [],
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

  it('diz a linha da planilha, tira o contato ruim com aviso e não deixa entrar o que o servidor recusaria', async () => {
    const u = userEvent.setup()
    vi.mocked(api.verificarDuplicidade).mockImplementation((linhas) =>
      Promise.resolve({
        resultados: linhas.map((l, indice) => ({
          indice,
          tipo: null,
          id_associado: null,
          nome_encontrado: null,
          erro: l.data_admissao === '1890-01-01' ? 'Data antiga demais.' : null,
          descartados: l.email_contato === 'nao tem' ? ['email_contato'] : [],
        })),
      }),
    )
    await atePrevia(
      u,
      [
        'Nome completo;CPF;E-mail;Data de entrada',
        'Ana de Teste;529.982.247-25;nao tem;10/03/2015',
        ';;;',
        'Bruno de Teste;111.444.777-35;;01/01/1890',
        'Carla de Teste;123.456.789-09;;',
        'Carla de Teste;12345678909;;',
      ].join('\r\n'),
    )
    const linha = async (nome: string, vez = 0) =>
      (await screen.findAllByText(nome))[vez]!.closest('tr')!
    expect(await linha('Ana de Teste')).toHaveTextContent(
      /^2Ana.*E-mail “nao tem” não vale: a pessoa entra sem ele/,
    )
    expect(await linha('Bruno de Teste')).toHaveTextContent(
      /^4Bruno.*Data antiga demais\./,
    )
    expect(await linha('Carla de Teste', 1)).toHaveTextContent(
      /^6Carla.*É a mesma pessoa da linha 5\./,
    )
    expect(
      screen.getByText(/2 de 4 linha\(s\) prontas para entrar/),
    ).toBeVisible()

    vi.mocked(api.importarLote).mockResolvedValue({
      id_lote: 1,
      criados: 1,
      ignorados: 0,
      erros: [{ indice: 1, motivo: 'Já entrou.' }],
    })
    await u.click(screen.getByRole('button', { name: 'Continuar' }))
    await u.click(screen.getByRole('button', { name: 'Confirmar importação' }))
    const enviadas = vi.mocked(api.importarLote).mock.calls[0]![0]
    expect(enviadas.map((l) => l.nome_completo)).toEqual([
      'Ana de Teste',
      'Carla de Teste',
    ])
    expect(enviadas[0]!.email_contato).toBeUndefined()
    expect(await screen.findByText('Linha 5: Já entrou.')).toBeVisible()
  })

  it('quem já está no cadastro fica de fora, com o nome de quem é', async () => {
    const u = userEvent.setup()
    vi.mocked(api.verificarDuplicidade).mockImplementation((linhas) =>
      Promise.resolve({
        resultados: linhas.map((_, indice) => ({
          indice,
          tipo: 'cpf_exato' as const,
          id_associado: 7,
          nome_encontrado: 'Ana Antiga',
          erro: null,
          descartados: [],
        })),
      }),
    )
    await atePrevia(u)
    expect(
      (await screen.findAllByText(/Já está no cadastro \(Ana Antiga\)/))[0],
    ).toBeVisible()
    expect(screen.queryByRole('combobox')).toBeNull()
    expect(
      screen.getByText(/0 de 3 linha\(s\) prontas para entrar/),
    ).toBeVisible()
    expect(screen.getByRole('button', { name: 'Continuar' })).toBeDisabled()
  })

  it('se a gravação recusa, diz a linha da planilha e que nada foi gravado', async () => {
    const u = userEvent.setup()
    vi.mocked(api.importarLote).mockRejectedValue(
      new api.ApiError(422, 'recusado', [
        { campo: 'linhas.1.cpf', mensagem: 'CPF inválido.' },
      ]),
    )
    await atePrevia(u)
    await screen.findByText('Ana de Teste')
    await u.click(screen.getByRole('button', { name: 'Continuar' }))
    await u.click(screen.getByRole('button', { name: 'Confirmar importação' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Nada foi gravado. Linha 4: CPF inválido.',
    )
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
