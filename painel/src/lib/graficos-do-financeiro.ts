import {
  criarPersonalizacao,
  type ArranjoDe,
  type GraficoDe,
} from '@/lib/graficos-personalizados'
import { limitesDoMes, mesDeHoje, somarMeses } from '@/lib/meses'
import { mesCurto } from '@/lib/painel-de-graficos'

// v9.6c - os Relatórios do Financeiro como painel de gráficos (desenho escolhido pelo Presidente, "Painel de gráficos com filtros e 'Personalizar'"):
// o catálogo dos gráficos, os períodos do filtro, a guarda do "Personalizar" (por pessoa, como nos Associados, numa chave própria) e o caminho de cada
// gráfico até a sua tabela completa. Os valores vêm prontos do servidor (GET /api/financeiro/painel): aqui só se escreve em reais.

export type IdDoGraficoDoFinanceiro =
  'mes' | 'despesas' | 'atraso' | 'projetos' | 'saldo' | 'receitas'

// na ordem do painel padrão: os quatro do desenho aprovado em cima; o saldo e "De onde veio" (que o Presidente mandou do Início para cá) ficam para
// quem quiser ligar no "Personalizar"
export const CATALOGO_DO_FINANCEIRO: GraficoDe<IdDoGraficoDoFinanceiro>[] = [
  {
    id: 'mes',
    titulo: 'Entradas e saídas por mês',
    explica: 'Quanto entrou e quanto saiu em cada mês do período',
    largo: true,
    padrao: true,
  },
  {
    id: 'despesas',
    titulo: 'Para onde foi o dinheiro',
    explica: 'As despesas do período, das maiores para as menores',
    largo: true,
    padrao: true,
  },
  {
    id: 'atraso',
    titulo: 'Atraso por tempo',
    explica:
      'Quantos associados têm mensalidade em atraso, por tempo de atraso',
    largo: true,
    padrao: true,
  },
  {
    id: 'projetos',
    titulo: 'Projetos · saldo',
    explica: 'O que sobrou (ou faltou) em cada projeto até o fim do período',
    largo: true,
    padrao: true,
  },
  {
    id: 'saldo',
    titulo: 'Saldo no fim de cada mês',
    explica: 'O dinheiro nas contas no último dia de cada mês',
    largo: true,
    padrao: false,
  },
  {
    id: 'receitas',
    titulo: 'De onde veio o dinheiro',
    explica: 'As receitas do período, das maiores para as menores',
    largo: true,
    padrao: false,
  },
]

export const CAMPOS_DE_FILTRO_DO_FINANCEIRO = [
  'periodo',
  'conta',
  'centro',
] as const

export type FiltrosDoFinanceiro = {
  periodo?: string
  conta?: string
  centro?: string
}

export type ArranjoDoFinanceiro = ArranjoDe<
  IdDoGraficoDoFinanceiro,
  FiltrosDoFinanceiro
>

export const personalizacaoDoFinanceiro = criarPersonalizacao(
  'asaf.graficos-financeiro',
  CATALOGO_DO_FINANCEIRO,
  CAMPOS_DE_FILTRO_DO_FINANCEIRO,
)

// ----------------------------------------------------------------------------------------------------------------------------------------------
// o período do filtro: sempre meses inteiros (o servidor soma do primeiro dia do mês inicial ao último dia do mês final)
// ----------------------------------------------------------------------------------------------------------------------------------------------
export type PeriodoDoFinanceiro = {
  valor: string
  nome: string
  curto: string
}

export const PERIODOS_DO_FINANCEIRO: PeriodoDoFinanceiro[] = [
  { valor: 'este-mes', nome: 'Este mês', curto: 'este mês' },
  { valor: '3', nome: 'Últimos 3 meses', curto: '3 meses' },
  { valor: '6', nome: 'Últimos 6 meses', curto: '6 meses' },
  { valor: '12', nome: 'Últimos 12 meses', curto: '12 meses' },
  { valor: 'este-ano', nome: 'Este ano', curto: 'este ano' },
  { valor: 'ano-passado', nome: 'Ano passado', curto: 'ano passado' },
]

export const PERIODO_PADRAO_DO_FINANCEIRO = '6'

export function periodoDoFinanceiro(valor: string | null | undefined) {
  return (
    PERIODOS_DO_FINANCEIRO.find((p) => p.valor === valor) ??
    PERIODOS_DO_FINANCEIRO.find(
      (p) => p.valor === PERIODO_PADRAO_DO_FINANCEIRO,
    )!
  )
}

/** O mês inicial e o final (AAAA-MM) do período escolhido, contados a partir do mês de hoje. */
export function mesesDoPeriodo(
  valor: string,
  hoje = mesDeHoje(),
): { de: string; ate: string } {
  const ano = hoje.slice(0, 4)
  switch (valor) {
    case 'este-mes':
      return { de: hoje, ate: hoje }
    case '3':
      return { de: somarMeses(hoje, -2), ate: hoje }
    case '12':
      return { de: somarMeses(hoje, -11), ate: hoje }
    case 'este-ano':
      return { de: `${ano}-01`, ate: hoje }
    case 'ano-passado':
      return { de: `${Number(ano) - 1}-01`, ate: `${Number(ano) - 1}-12` }
    default:
      return { de: somarMeses(hoje, -5), ate: hoje }
  }
}

// ----------------------------------------------------------------------------------------------------------------------------------------------
// reais
// ----------------------------------------------------------------------------------------------------------------------------------------------
const REAIS = new Intl.NumberFormat('pt-BR', {
  style: 'currency',
  currency: 'BRL',
})
const REAIS_SEM_CENTAVOS = new Intl.NumberFormat('pt-BR', {
  style: 'currency',
  currency: 'BRL',
  maximumFractionDigits: 0,
})

/** "R$ 1.234,56" */
export const reais = (valor: number) => REAIS.format(valor)

/** O mês no eixo, só as três letras ("jun"): o período tem no máximo 12 meses, e assim todos cabem com o nome, também no celular. */
export const mesNoEixo = (mes: string) => mesCurto(mes).slice(0, 3)

const JUNTO = '\u00a0'
/** O eixo dos gráficos: "R$ 800", "R$ 1,2 mil", "R$ 3,4 mi", com espaços que não quebram a linha (o valor exato fica na dica e na tabela). */
export function reaisNoEixo(valor: number): string {
  const absoluto = Math.abs(valor)
  if (absoluto >= 1_000_000)
    return `R$${JUNTO}${(valor / 1_000_000).toLocaleString('pt-BR', { maximumFractionDigits: 1 })}${JUNTO}mi`
  if (absoluto >= 1_000)
    return `R$${JUNTO}${(valor / 1_000).toLocaleString('pt-BR', { maximumFractionDigits: 1 })}${JUNTO}mil`
  return REAIS_SEM_CENTAVOS.format(valor)
}

/** Por qual mês cada valor conta (a data a que o lançamento se refere), dito onde estão os números. */
export const MES_DE_CADA_VALOR =
  'Cada valor conta no mês a que se refere, não no dia do pagamento. O semestre pago de uma vez entra um pouco em cada mês.'

const dataNoPapel = (iso: string) => iso.split('-').reverse().join('/')
/** "De 01/06/2026 a 30/11/2026" */
export const datasDoPeriodo = (periodo: { de: string; ate: string }) =>
  `De ${dataNoPapel(limitesDoMes(periodo.de).inicio)} a ${dataNoPapel(limitesDoMes(periodo.ate).fim)}`

export const ESTORNOS_NAS_ENTRADAS = 'os estornos passaram das entradas'
export const ESTORNOS_NAS_SAIDAS = 'os estornos passaram das saídas'
// com mais estorno do que movimento no período, a frase diz isso (e não "entraram -R$ 500,00")
export const fraseDasEntradas = (entrou: number) =>
  entrou >= 0
    ? `entraram ${reais(entrou)}`
    : `${ESTORNOS_NAS_ENTRADAS} em ${reais(-entrou)}`
export const fraseDasSaidas = (saiu: number) =>
  saiu >= 0
    ? `saíram ${reais(saiu)}`
    : `${ESTORNOS_NAS_SAIDAS} em ${reais(-saiu)}`

/** "entraram R$ 100,00 e saíram R$ 80,00" */
export const fraseDoMovimento = (n: { entrou: number; saiu: number }) =>
  `${fraseDasEntradas(n.entrou)} e ${fraseDasSaidas(n.saiu)}`

/** Por que faltou dinheiro no período: a frase não pode dizer que "saiu mais" quando quem fez a diferença foi o estorno. */
export const porQueFaltou = (n: { entrou: number }) =>
  n.entrou < 0 ? ESTORNOS_NAS_ENTRADAS : 'saiu mais do que entrou'

/** A porcentagem de cada parte só faz sentido quando nenhuma parte é negativa (o estorno de outro mês deixa a conta negativa). */
export const cabePorcentagem = (itens: { valor: number }[]) =>
  itens.every((x) => x.valor >= 0)

// as cores do atraso: o tempo é um ESTADO (o nome vai escrito ao lado); vermelho só para o atraso mais longo
export const COR_DA_FAIXA: Record<string, string> = {
  '1 mês': 'var(--serie-2)',
  '2 a 3 meses': 'var(--serie-3)',
  '4 meses ou mais': 'hsl(var(--destructive))',
}

// ----------------------------------------------------------------------------------------------------------------------------------------------
// "Ver a tabela": cada gráfico leva à tabela completa de onde os números saem, com o mesmo período
// ----------------------------------------------------------------------------------------------------------------------------------------------
export const TABELA_DO_GRAFICO: Record<IdDoGraficoDoFinanceiro, string> = {
  mes: 'receitas-despesas',
  despesas: 'receitas-despesas',
  receitas: 'receitas-despesas',
  atraso: 'inadimplencia',
  projetos: 'por-projeto',
  saldo: 'balancete',
}

/** O endereço da tabela de um relatório, com o período (do primeiro dia do mês inicial ao último dia do mês final), a conta e a destinação, quando há. */
export function enderecoDaTabela(
  relatorio: string,
  periodo?: { de: string; ate: string },
  filtros: { conta?: string; centro?: string } = {},
): string {
  const params = new URLSearchParams()
  if (periodo) {
    params.set('de', limitesDoMes(periodo.de).inicio)
    params.set('ate', limitesDoMes(periodo.ate).fim)
  }
  if (filtros.conta) params.set('conta', filtros.conta)
  if (filtros.centro) params.set('centro', filtros.centro)
  const query = params.toString()
  return `/financeiro/relatorios/tabela/${relatorio}${query ? `?${query}` : ''}`
}
