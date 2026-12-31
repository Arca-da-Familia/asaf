import Papa from 'papaparse'

import { formatarCpf, somenteDigitos, validarCpf } from '@/lib/cpf'
import { simplificar } from '@/lib/texto'

// v1.3 - parsing acontece no navegador (o arquivo bruto nunca sobe pro servidor). Só CSV por
// enquanto: a única biblioteca client-side madura para .xlsx (SheetJS `xlsx` via npm) tem duas
// vulnerabilidades de alta severidade sem correção disponível (prototype pollution + ReDoS) -
// exatamente a superfície de ataque de "parsear arquivo enviado por qualquer um". Excel exporta
// para CSV nativamente (Salvar como > CSV), então o requisito é atendido sem esse risco.
export type PlanilhaParseada = {
  cabecalhos: string[]
  linhas: Record<string, string>[]
  /** O número que cada linha tem na planilha aberta (a dos nomes das colunas é a 1). */
  numeros: number[]
}

/** O "CSV (separado por vírgulas)" do Excel em português sai no formato antigo do Windows, e não em UTF-8: sem reconhecer, "João" viraria "Jo�o". */
function lerTexto(conteudo: Uint8Array): string {
  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(conteudo)
  } catch {
    return new TextDecoder('windows-1252').decode(conteudo)
  }
}

export async function parseArquivoCsv(
  arquivo: File,
): Promise<PlanilhaParseada> {
  const texto = lerTexto(new Uint8Array(await arquivo.arrayBuffer()))
  // a linha em branco é pulada aqui, e não pelo leitor: ela conta no número que a pessoa vê na planilha
  // (o separador é descoberto antes, sem as linhas em branco, que atrapalham a conta do leitor numa planilha pequena)
  const { delimiter } = Papa.parse(texto, {
    preview: 10,
    skipEmptyLines: true,
  }).meta
  const [titulos, ...linhas] = Papa.parse<string[]>(texto, { delimiter })
    .data.map((celulas, i) => ({ celulas, numero: i + 1 }))
    .filter(({ celulas }) => celulas.some((c) => c.trim()))
  const cabecalhos = (titulos?.celulas ?? []).map((titulo, i, todos) => {
    if (!titulo.trim()) return `Coluna ${i + 1}`
    return todos.indexOf(titulo) < i ? `${titulo} (coluna ${i + 1})` : titulo
  })
  return {
    cabecalhos,
    linhas: linhas.map(({ celulas }) =>
      Object.fromEntries(cabecalhos.map((c, i) => [c, celulas[i] ?? ''])),
    ),
    numeros: linhas.map(({ numero }) => numero),
  }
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

/** O que há de errado no CPF, com o conserto quando foi o Excel que o estragou (ou `null`). */
function erroDoCpf(cpf: string): string | null {
  if (validarCpf(cpf)) return null
  if (!cpf) return 'Falta o CPF.'
  if (/\dE\+\d/i.test(cpf))
    return 'O Excel abreviou este CPF. Deixe a coluna do CPF como Texto e escreva o número inteiro.'
  const comZero = somenteDigitos(cpf).padStart(11, '0')
  if (/^\d{9,10}$/.test(cpf) && validarCpf(comZero))
    return `CPF sem o zero do começo, que o Excel tira. Deixe a coluna do CPF como Texto e escreva ${formatarCpf(comZero)}.`
  return 'CPF inválido.'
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
  const cpfRuim = erroDoCpf(linha.cpf)
  const dataFutura = datas.find(([, d]) => d > hoje)
  let erro: string | null = null
  if (linha.nome_completo.length < 3) erro = 'Nome incompleto.'
  else if (cpfRuim) erro = cpfRuim
  else if (dataRuim)
    erro = `${dataRuim[0]} inválida: “${dataDaPlanilha(dataRuim[1])}”. Escreva como 22/07/1975.`
  else if (dataFutura) erro = `${dataFutura[0]} não pode estar no futuro.`
  else if (linha.data_admissao && linha.data_admissao < linha.data_nascimento)
    erro = 'Data de entrada antes do nascimento.'
  else if (!categoria)
    erro = `A categoria “${informada}” não existe. Use uma destas: ${categorias.join(', ')}.`
  return { linha: { ...linha, categoria: categoria ?? informada }, erro }
}

/**
 * Procura a mesma pessoa duas vezes na planilha e devolve o que há de errado em cada linha (ou `null`). Repetida igual, só a primeira entra. Com o nome
 * ou o CPF diferente, uma das duas está errada e não dá para saber qual: nenhuma entra (o CPF não se corrige depois do cadastro).
 */
export function apontarRepetidas(
  linhas: (Pick<
    LinhaDaPlanilha,
    'nome_completo' | 'cpf' | 'data_nascimento'
  > & {
    numero: number
  })[],
): (string | null)[] {
  const chaves = linhas.map((l) => ({
    numero: l.numero,
    cpf: somenteDigitos(l.cpf),
    nome: simplificar(l.nome_completo),
    nascimento: l.data_nascimento,
  }))
  return chaves.map((l, i) => {
    for (const [j, outra] of chaves.entries()) {
      if (i === j) continue
      const mesmoNome = l.nome === outra.nome
      if (l.cpf === outra.cpf) {
        if (!mesmoNome)
          return `O mesmo CPF está na linha ${outra.numero}, com outro nome.`
        if (j < i) return `É a mesma pessoa da linha ${outra.numero}.`
      } else if (mesmoNome && l.nascimento && l.nascimento === outra.nascimento)
        return `A mesma pessoa está na linha ${outra.numero}, com outro CPF.`
    }
    return null
  })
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
