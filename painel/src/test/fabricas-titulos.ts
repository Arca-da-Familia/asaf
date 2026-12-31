import type { PlanoDeContas, TituloDetalhado } from '@/lib/api'

// Dados dos testes das telas de Títulos do Financeiro (v9.6d): o título detalhado que o servidor devolve e o plano de contas das escolhas.
// Datas em 2061/2062, anos que nenhum outro teste usa.

export function tituloDetalhado(
  sobrescrever: Partial<TituloDetalhado> = {},
): TituloDetalhado {
  return {
    id_titulo: 7,
    tipo_titulo: 'A Receber',
    descricao: 'Mensalidade de março',
    status: 'Pendente',
    em_atraso: false,
    pode_dar_baixa: true,
    valor_original: 60,
    saldo_devedor: 60,
    data_vencimento: '2061-03-10T00:00:00',
    data_emissao: '2061-03-01T00:00:00',
    categoria: {
      id_conta: 1,
      codigo_contabil: '4.1.1',
      descricao_conta: 'Mensalidades',
      tipo: 'Receita',
    },
    associado: { id_associado: 3, nome: 'Joana Teste' },
    fornecedor: null,
    nota_fiscal: null,
    competencia: '2061-03-01T00:00:00',
    competencia_fim: null,
    origem: {
      tipo: 'mensalidade',
      rotulo: 'Mensalidade',
      detalhe: 'Competência 03/2061',
      competencia: '2061-03-01T00:00:00',
    },
    baixas: [],
    credito_disponivel: 0,
    exige_comprovante: false,
    auditoria: { situacao: 'Pendente', aprovacoes: 0, quorum: 2, votos: [] },
    perguntas: [],
    lancado_por: 'Tesoureiro Teste, 1º Tesoureiro',
    historico: [
      {
        data: '2061-03-01',
        texto: 'Lançado por Tesoureiro Teste, 1º Tesoureiro (Mensalidade)',
      },
    ],
    lancado_em: '2061-03-01T12:00:00',
    dias_ate_o_lancamento: null,
    lancamento_tardio: false,
    hoje: '2061-03-15',
    ...sobrescrever,
  }
}

export const PLANO_DE_CONTAS: PlanoDeContas[] = [
  {
    id_conta: 1,
    codigo_contabil: '4.1.1',
    descricao_conta: 'Mensalidades',
    tipo: 'Receita',
    codigo_contabil_pai: '4.1',
    sintetica: false,
  },
  {
    id_conta: 2,
    codigo_contabil: '5.1.1',
    descricao_conta: 'Energia elétrica',
    tipo: 'Despesa',
    codigo_contabil_pai: '5.1',
    sintetica: false,
  },
  {
    id_conta: 3,
    codigo_contabil: '1.1.1',
    descricao_conta: 'Banco do Brasil',
    tipo: 'Ativo',
    codigo_contabil_pai: '1.1',
    sintetica: false,
  },
  {
    id_conta: 4,
    codigo_contabil: '2.1.1',
    descricao_conta: 'Adiantamento de associados',
    tipo: 'Passivo',
    codigo_contabil_pai: '2.1',
    sintetica: false,
  },
  {
    id_conta: 5,
    codigo_contabil: '4.1',
    descricao_conta: 'Receitas sociais',
    tipo: 'Receita',
    codigo_contabil_pai: '4',
    sintetica: true,
  },
]
