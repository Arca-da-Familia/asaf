import Papa from 'papaparse'

import { validarCpf } from '@/lib/cpf'
import { simplificar } from '@/lib/texto'

// v1.3 - parsing acontece no navegador (o arquivo bruto nunca sobe pro servidor). Só CSV por
// enquanto: a única biblioteca client-side madura para .xlsx (SheetJS `xlsx` via npm) tem duas
// vulnerabilidades de alta severidade sem correção disponível (prototype pollution + ReDoS) -
// exatamente a superfície de ataque de "parsear arquivo enviado por qualquer um". Excel exporta
// para CSV nativamente (Salvar como > CSV), então o requisito é atendido sem esse risco.
export type PlanilhaParseada = {
  cabecalhos: string[]
  linhas: Record<string, string>[]
}

export function parseArquivoCsv(arquivo: File): Promise<PlanilhaParseada> {
  return new Promise((resolve, reject) => {
    Papa.parse<Record<string, string>>(arquivo, {
      header: true,
      skipEmptyLines: true,
      complete: (resultado) => {
        resolve({
          cabecalhos: resultado.meta.fields ?? [],
          linhas: resultado.data,
        })
      },
      error: (erro: Error) => reject(erro),
    })
  })
}

export const CAMPOS_SISTEMA = [
  { chave: 'nome_completo', rotulo: 'Nome completo', obrigatorio: true },
  { chave: 'cpf', rotulo: 'CPF', obrigatorio: true },
  { chave: 'email_contato', rotulo: 'E-mail', obrigatorio: false },
  {
    chave: 'telefone_whatsapp',
    rotulo: 'Telefone/WhatsApp',
    obrigatorio: false,
  },
  {
    chave: 'data_nascimento',
    rotulo: 'Data de nascimento (dia/mês/ano)',
    obrigatorio: false,
  },
  {
    chave: 'data_admissao',
    rotulo: 'Data de entrada na associação (dia/mês/ano)',
    obrigatorio: false,
  },
  { chave: 'categoria', rotulo: 'Categoria', obrigatorio: false },
] as const

export type ChaveCampoSistema = (typeof CAMPOS_SISTEMA)[number]['chave']
export type MapeamentoColunas = Partial<Record<ChaveCampoSistema, string>>

// Sugestão automática de mapeamento por semelhança de nome - o usuário sempre confirma/ajusta
// na tela, isto só poupa clique em planilha com cabeçalho óbvio (ex.: "Nome", "CPF").
export function sugerirMapeamento(cabecalhos: string[]): MapeamentoColunas {
  const normalizado = (s: string) =>
    s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().trim()
  const pistas: Record<ChaveCampoSistema, string[]> = {
    nome_completo: ['nome', 'nome completo', 'associado'],
    cpf: ['cpf'],
    email_contato: ['email', 'e-mail'],
    telefone_whatsapp: ['telefone', 'whatsapp', 'celular'],
    data_nascimento: ['nascimento', 'data de nascimento', 'data nasc'],
    data_admissao: [
      'entrada',
      'data de entrada',
      'data da entrada',
      'data de entrada na associacao',
      'admissao',
      'data de admissao',
      'associado desde',
    ],
    categoria: ['categoria'],
  }
  const mapeamento: MapeamentoColunas = {}
  for (const campo of CAMPOS_SISTEMA) {
    const achado = cabecalhos.find((c) =>
      pistas[campo.chave].includes(normalizado(c)),
    )
    if (achado) mapeamento[campo.chave] = achado
  }
  return mapeamento
}

// v9.5d (pedido do Presidente, 13/11): a data pode vir do jeito brasileiro (22/07/1975, como o Excel em português grava) ou no formato do sistema
// (1975-07-22); o servidor recebe sempre no formato do sistema. Outro jeito segue como veio e o servidor aponta o erro na linha.
export function dataParaOSistema(valor: string): string {
  const br = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec(valor.trim())
  if (!br) return valor.trim()
  const [, dia, mes, ano] = br
  return `${ano}-${mes!.padStart(2, '0')}-${dia!.padStart(2, '0')}`
}

export function aplicarMapeamento(
  linhas: Record<string, string>[],
  mapeamento: MapeamentoColunas,
): Record<ChaveCampoSistema, string>[] {
  return linhas.map((linha) => {
    const resultado = {} as Record<ChaveCampoSistema, string>
    for (const campo of CAMPOS_SISTEMA) {
      const coluna = mapeamento[campo.chave]
      const valor = coluna ? (linha[coluna] ?? '').trim() : ''
      resultado[campo.chave] =
        campo.chave === 'data_nascimento' || campo.chave === 'data_admissao'
          ? dataParaOSistema(valor)
          : valor
    }
    return resultado
  })
}

export type LinhaDaPlanilha = Record<ChaveCampoSistema, string>

const CATEGORIA_DE_QUEM_NAO_INFORMA = 'Efetivo'

/** A data da linha como a pessoa a escreveu, mesmo quando ela não existe no calendário (31/02/1980). */
export function dataDaPlanilha(dia: string): string {
  return dia.replace(/^(\d{4})-(\d{2})-(\d{2})$/, '$3/$2/$1')
}

/** O dia existe no calendário e está no formato do sistema (31/02 não existe). */
function diaExiste(dia: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(dia)) return false
  const lido = new Date(`${dia}T12:00:00Z`)
  return !Number.isNaN(lido.getTime()) && lido.toISOString().startsWith(dia)
}

/**
 * Confere uma linha antes de gravar: devolve o que há de errado nela (ou `null`) e a linha com a categoria escrita como no cadastro ("EFETIVO" e
 * "efetivo" viram "Efetivo"). A categoria que não existe é apontada, nunca trocada: a cobrança compara a categoria letra por letra com a do plano.
 */
export function conferirLinha(
  linha: LinhaDaPlanilha,
  categorias: string[],
  hoje: string,
): { linha: LinhaDaPlanilha; erro: string | null } {
  const informada = linha.categoria || CATEGORIA_DE_QUEM_NAO_INFORMA
  const categoria = categorias.find(
    (c) => simplificar(c) === simplificar(informada),
  )
  const datas = [
    ['Data de nascimento', linha.data_nascimento],
    ['Data de entrada', linha.data_admissao],
  ] as const
  const dataRuim = datas.find(([, d]) => d && !diaExiste(d))
  const dataFutura = datas.find(([, d]) => d > hoje)
  let erro: string | null = null
  if (linha.nome_completo.length < 3) erro = 'Nome incompleto.'
  else if (!validarCpf(linha.cpf)) erro = 'CPF inválido.'
  else if (dataRuim)
    erro = `${dataRuim[0]} inválida: “${dataDaPlanilha(dataRuim[1])}”. Escreva como 22/07/1975.`
  else if (dataFutura) erro = `${dataFutura[0]} não pode estar no futuro.`
  else if (linha.data_admissao && linha.data_admissao < linha.data_nascimento)
    erro = 'Data de entrada antes do nascimento.'
  else if (!categoria)
    erro = `A categoria “${informada}” não existe. Use uma destas: ${categorias.join(', ')}.`
  return { linha: { ...linha, categoria: categoria ?? informada }, erro }
}

// v9.5d (pedido do Presidente, 13/11: "tem que ter a opção de baixar a planilha modelo"): a planilha modelo traz só a linha dos nomes das colunas, com os
// nomes que o assistente já reconhece sozinho. Separada por ponto e vírgula e com a marca de acentos (BOM), que é como o Excel em português abre um CSV
// direto em colunas. Sem linha de exemplo: uma linha de exemplo esquecida na planilha viraria um associado inventado.
export const COLUNAS_DA_PLANILHA_MODELO = [
  'Nome completo',
  'CPF',
  'E-mail',
  'Telefone',
  'Data de nascimento',
  'Categoria',
  'Data de entrada',
]

export function planilhaModeloCsv(): string {
  return `\uFEFF${COLUNAS_DA_PLANILHA_MODELO.join(';')}\r\n`
}
