// v9.6f - as contas da RÉGUA das alçadas (escolha do Presidente, `fin-alcadas`, opção 1): as faixas em vigor da menor à maior, e o que nelas deixa uma compra
// sem quem aprove (buraco) ou cobre o mesmo valor duas vezes (sobreposição). Tudo em centavos inteiros: 1.000,00 + 0,01 tem de dar 1.000,01.
import type { AlcadaAprovacao } from './api'
import { formatarReais } from './lugares-da-visao-geral'

const centavos = (valor: number) => Math.round(valor * 100)

export function faixaEmTexto(a: {
  valor_minimo: number
  valor_maximo: number | null
}): string {
  return `${formatarReais(a.valor_minimo)} a ${
    a.valor_maximo === null ? 'sem teto' : formatarReais(a.valor_maximo)
  }`
}

/** "Presidente ou 1º Tesoureiro"; os dois últimos do mesmo cargo se juntam: "Presidente, 1º ou 2º Tesoureiro" */
export function cargosEmTexto(cargos: string[], ligacao = 'ou'): string {
  if (cargos.length < 2) return cargos.join('')
  const [ordem, cargo] = (cargos.at(-2) ?? '').split(/ (.*)/)
  if (cargo && /^\d[ºª]$/.test(ordem!) && cargos.at(-1)!.endsWith(` ${cargo}`))
    cargos = [...cargos.slice(0, -2), ordem!, cargos.at(-1)!]
  return `${cargos.slice(0, -1).join(', ')} ${ligacao} ${cargos.at(-1)}`
}

/** Quem assina pela regra da alçada: com dupla assinatura e só dois cargos, assinam os dois ("e"); senão, qualquer um deles ("ou"). */
export function regraEmTexto(cargos: string[], duplaAssinatura: boolean) {
  return cargosEmTexto(
    cargos,
    duplaAssinatura && cargos.length === 2 ? 'e' : 'ou',
  )
}

/** As faixas em vigor que cobrem algum valor da faixa que está sendo escrita (sem contar ela mesma, ao editar). */
export function faixasRepetidas(
  nova: { valor_minimo: number; valor_maximo: number | null },
  alcadas: AlcadaAprovacao[],
  idEditada?: number,
): AlcadaAprovacao[] {
  const teto = (maximo: number | null) => maximo ?? Number.POSITIVE_INFINITY
  return alcadas.filter(
    (a) =>
      a.ativo &&
      a.id_alcada !== idEditada &&
      a.valor_minimo <= teto(nova.valor_maximo) &&
      nova.valor_minimo <= teto(a.valor_maximo),
  )
}

/** A faixa que vale para o valor, como no servidor: entre as em vigor que o cobrem, a que começa mais alto. */
export function faixaDoValor(
  alcadas: AlcadaAprovacao[],
  valor: number,
): AlcadaAprovacao | undefined {
  return alcadas
    .filter(
      (a) =>
        a.ativo &&
        a.valor_minimo <= valor &&
        (a.valor_maximo === null || valor <= a.valor_maximo),
    )
    .sort(
      (a, b) => b.valor_minimo - a.valor_minimo || a.id_alcada - b.id_alcada,
    )[0]
}

/** Por que ninguém concluiria a aprovação: `deQuem` é a assinatura que falta ("a sua", "a de quem pediu"). */
export function faltaQuemAssineEmTexto(
  faixa: { exige_dupla_assinatura: boolean },
  deQuem: string,
): string {
  return `${faixa.exige_dupla_assinatura ? 'Uma das duas assinaturas' : 'A assinatura'} deste valor seria ${deQuem}, e quem pede não assina: ninguém conseguirá concluir a aprovação.`
}

export type ParteDaRegua =
  | { tipo: 'faixa'; alcada: AlcadaAprovacao; repete: boolean }
  | { tipo: 'buraco'; texto: string }

/** As faixas na ordem da régua, com os valores que nenhuma cobre entre elas; `repete` = cobre valores que uma faixa anterior já cobre. */
export function montarRegua(emVigor: AlcadaAprovacao[]): ParteDaRegua[] {
  const faixas = [...emVigor].sort(
    (a, b) => a.valor_minimo - b.valor_minimo || a.id_alcada - b.id_alcada,
  )
  const partes: ParteDaRegua[] = []
  // até onde a régua já está coberta (a menor compra é de um centavo)
  let coberto = 0
  for (const alcada of faixas) {
    const minimo = Math.max(1, centavos(alcada.valor_minimo))
    if (minimo > coberto + 1)
      partes.push({
        tipo: 'buraco',
        texto: `De ${formatarReais((coberto + 1) / 100)} a ${formatarReais((minimo - 1) / 100)}`,
      })
    partes.push({ tipo: 'faixa', alcada, repete: minimo <= coberto })
    coberto = Math.max(
      coberto,
      alcada.valor_maximo === null
        ? Number.POSITIVE_INFINITY
        : centavos(alcada.valor_maximo),
    )
  }
  if (faixas.length > 0 && Number.isFinite(coberto))
    partes.push({
      tipo: 'buraco',
      texto: `Acima de ${formatarReais(coberto / 100)}`,
    })
  return partes
}
