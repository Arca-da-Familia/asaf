import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import * as api from '@/lib/api'
import { associadoEditarSchema } from '@/lib/schemas'
import { AssociadoDetalhePage } from '@/pages/AssociadoDetalhe'

// Quem veio da planilha pode não ter contato nem endereço: a data de entrada se corrige do mesmo jeito. O que já existe não se apaga.
vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  obterAssociado: vi.fn(),
  editarAssociado: vi.fn(),
  listarOpcoesLegado: vi.fn(),
  obterCompletude: vi.fn(),
  me: vi.fn(),
}))

const VAZIO = {
  cep: '',
  logradouro: '',
  numero: '',
  bairro: '',
  cidade: '',
  estado: '',
}
const COMPLETO = {
  cep: '66000-000',
  logradouro: 'Rua Inventada',
  numero: '1',
  bairro: 'Centro',
  cidade: 'Belém',
  estado: 'PA',
}

describe('Ficha de quem ainda não tem contato nem endereço', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    vi.mocked(api.obterCompletude).mockReturnValue(new Promise(() => {}))
    vi.mocked(api.listarOpcoesLegado).mockImplementation((catalogo) =>
      Promise.resolve(
        catalogo === 'categoria_associado'
          ? [{ id_opcao: 1, valor: 'Efetivo', ativo: true }]
          : [],
      ),
    )
    vi.mocked(api.editarAssociado).mockResolvedValue({ mensagem: 'ok' })
    vi.mocked(api.obterAssociado).mockResolvedValue({
      id_associado: 7,
      id_pessoa: 70,
      id_usuario: null,
      nome_completo: 'Ana de Teste',
      cpf_mascarado: '***.***.***-25',
      email_contato: null,
      telefone_whatsapp: null,
      categoria: 'Efetivo',
      status_arrolamento: 'Ativo',
      foto: null,
      numero_matricula: 1,
      data_nascimento: null,
      data_admissao: '2026-12-31',
      estado_civil: null,
      profissao: null,
      naturalidade: null,
      endereco: VAZIO,
    })
  })

  it('salva a data de entrada sem exigir o que a pessoa não tem', async () => {
    const u = userEvent.setup()
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter initialEntries={['/associados/7']}>
          <Routes>
            <Route path="/associados/:id" element={<AssociadoDetalhePage />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    )
    const entrada = await screen.findByLabelText(
      'Data de entrada na associação',
    )
    await screen.findByRole('option', { name: 'Efetivo' })
    expect(screen.getByText('E-mail')).toBeVisible()
    expect(screen.queryByText('E-mail *')).toBeNull()
    await u.clear(entrada)
    await u.type(entrada, '2015-03-10')
    await u.click(screen.getByRole('button', { name: 'Salvar alterações' }))
    await waitFor(() =>
      expect(api.editarAssociado).toHaveBeenCalledWith(
        7,
        expect.objectContaining({ data_admissao: '2015-03-10' }),
      ),
    )
  })
})

describe('associadoEditarSchema', () => {
  const erros = (
    antes: Parameters<typeof associadoEditarSchema>[0],
    agora: Record<string, string>,
  ) => {
    const lido = associadoEditarSchema(antes).safeParse({
      nome_completo: 'Ana de Teste',
      categoria: 'Efetivo',
      email_contato: '',
      telefone_whatsapp: '',
      ...VAZIO,
      ...agora,
    })
    return lido.success ? [] : lido.error.issues.map((e) => e.path[0])
  }
  const semNada = {
    email_contato: null,
    telefone_whatsapp: null,
    endereco: VAZIO,
  }
  const comTudo = {
    email_contato: 'ana@exemplo.com',
    telefone_whatsapp: '91988881234',
    endereco: COMPLETO,
  }

  it('o que a pessoa já tem não pode ficar em branco', () => {
    expect(erros(semNada, {})).toEqual([])
    expect(erros(comTudo, {})).toEqual([
      'email_contato',
      'telefone_whatsapp',
      'cep',
      'logradouro',
      'numero',
      'bairro',
      'cidade',
      'estado',
    ])
  })

  it('o que for preenchido tem de estar certo, e o endereço começado vai até o fim', () => {
    expect(erros(semNada, { email_contato: 'nao tem' })).toEqual([
      'email_contato',
    ])
    expect(erros(semNada, { cidade: 'Belém' })).toEqual([
      'cep',
      'logradouro',
      'numero',
      'bairro',
      'estado',
    ])
    expect(erros(semNada, COMPLETO)).toEqual([])
  })
})
