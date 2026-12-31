import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import App from '@/App'
import { ThemeProvider } from '@/lib/theme'

// v9.6d - as três telas novas de Títulos (o novo título, a página do título e a tela da baixa) OPERAM o dinheiro: no aplicativo de verdade (as rotas do
// App.tsx, não uma cópia delas), quem só audita (`financeiro_auditar`, o Conselho Fiscal) cai em "Acesso negado" mesmo digitando o endereço, e a tela
// nem chega a pedir o título ao servidor. Quem opera (`financeiro`) abre as três.

// as telas são carregadas sob demanda: com a suíte toda rodando junto, a máquina ocupada pode passar dos 5 s padrão
const CARGA_DA_ROTA = { timeout: 20_000 }

const sessao = vi.hoisted(() => ({
  permissoes: ['financeiro'] as string[],
}))
vi.mock('@/lib/auth-context', () => ({
  useAuth: () => ({
    isAuthenticated: true,
    isBootstrapping: false,
    signIn: vi.fn(),
    signOut: vi.fn(),
  }),
}))
vi.mock('@/lib/use-me', () => ({
  useMe: () => ({
    data: {
      id_usuario: 1,
      nome_completo: 'Conselheira de Teste',
      nivel: 'Conselho Fiscal',
      mfa_ativado: true,
      mfa_obrigatorio: false,
      mfa_pendente: false,
      permissoes: sessao.permissoes,
    },
    isLoading: false,
  }),
}))

const TITULO = {
  id_titulo: 12,
  tipo_titulo: 'A Receber',
  descricao: 'Mensalidade de teste',
  status: 'Pendente',
  em_atraso: false,
  pode_dar_baixa: true,
  valor_original: 60,
  saldo_devedor: 60,
  data_vencimento: '2061-03-10',
  data_emissao: null,
  categoria: null,
  associado: null,
  fornecedor: null,
  nota_fiscal: null,
  competencia: null,
  competencia_fim: null,
  origem: { tipo: 'manual', rotulo: 'Lançado à mão', detalhe: '' },
  baixas: [],
  credito_disponivel: 0,
  exige_comprovante: false,
  auditoria: { situacao: 'Pendente', aprovacoes: 0, quorum: 2, votos: [] },
  perguntas: [],
  lancado_por: null,
  historico: [],
  lancado_em: null,
  dias_ate_o_lancamento: null,
  lancamento_tardio: false,
  hoje: '2061-03-12',
}

const pedidos: string[] = []

function desenhar(caminho: string) {
  const cliente = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(
    <QueryClientProvider client={cliente}>
      <ThemeProvider>
        <MemoryRouter initialEntries={[caminho]}>
          <App />
        </MemoryRouter>
      </ThemeProvider>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  sessao.permissoes = ['financeiro']
  pedidos.length = 0
  // o tema do painel pergunta ao navegador se o aparelho prefere o escuro
  window.matchMedia = vi.fn().mockReturnValue({
    matches: false,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }) as unknown as typeof window.matchMedia
  vi.stubGlobal(
    'fetch',
    vi.fn(async (entrada: string) => {
      const caminho = new URL(entrada, 'http://localhost').pathname
      pedidos.push(caminho)
      const corpo = caminho === '/api/titulos/12' ? TITULO : []
      return new Response(JSON.stringify(corpo), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      })
    }),
  )
})

// as telas já vêm carregadas: o teste confere a ROTA, não o tempo de baixar a tela
beforeAll(async () => {
  await Promise.all([
    import('@/pages/TituloNovo'),
    import('@/pages/TituloDetalhe'),
    import('@/pages/TituloBaixa'),
  ])
}, 60_000)

const TELAS_QUE_OPERAM = [
  ['o novo título', '/financeiro/titulos/novo?tipo=entrada'],
  ['a página do título', '/financeiro/titulos/12'],
  ['a tela da baixa', '/financeiro/titulos/12/baixa'],
] as const

describe('as telas novas de Títulos para quem só audita (v9.6d)', () => {
  it.each(TELAS_QUE_OPERAM)(
    '%s: "Acesso negado", sem pedir o título ao servidor',
    async (_nome, caminho) => {
      sessao.permissoes = ['financeiro_auditar']
      desenhar(caminho)
      expect(
        await screen.findByRole(
          'heading',
          { name: 'Acesso negado' },
          CARGA_DA_ROTA,
        ),
      ).toBeInTheDocument()
      expect(pedidos.some((p) => p.startsWith('/api/titulos/'))).toBe(false)
    },
  )
})

describe('as telas novas de Títulos para quem opera (v9.6d)', () => {
  it('abre o novo título', async () => {
    desenhar('/financeiro/titulos/novo?tipo=entrada')
    expect(
      await screen.findByRole(
        'heading',
        { name: 'Novo título', level: 1 },
        CARGA_DA_ROTA,
      ),
    ).toBeInTheDocument()
  })

  it('abre a página do título, com o que o servidor mandou', async () => {
    desenhar('/financeiro/titulos/12')
    expect(
      await screen.findByRole(
        'heading',
        { name: 'Mensalidade de teste' },
        CARGA_DA_ROTA,
      ),
    ).toBeInTheDocument()
    expect(pedidos).toContain('/api/titulos/12')
  })

  it('abre a tela da baixa', async () => {
    desenhar('/financeiro/titulos/12/baixa')
    expect(
      await screen.findByRole(
        'button',
        { name: /Confirmar baixa/ },
        CARGA_DA_ROTA,
      ),
    ).toBeInTheDocument()
  })
})
