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

/** "Presidente ou 1º Tesoureiro" */
export function cargosEmTexto(cargos: string[], ligacao = 'ou'): string {
  if (cargos.length < 2) return cargos.join('')
  return `${cargos.slice(0, -1).join(', ')} ${ligacao} ${cargos.at(-1)}`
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
