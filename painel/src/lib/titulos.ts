// v9.6d - peças comuns das telas de Títulos do Financeiro (a lista do mês, a página do título, a baixa e o novo título), nas escolhas do Presidente na
// rodada 7 (`fin-titulos`, `fin-baixa`, `fin-novo-titulo`). Nenhum valor em dinheiro é CALCULADO aqui: o painel só formata o que o servidor mandou e lê
// o que a pessoa escreveu ("30,00" vira "30.00" para o servidor); saldo, crédito e "em atraso" vêm prontos de lá.
import { useEffect, useState, type RefObject } from 'react'

import type { TituloDetalhado } from '@/lib/api'

export const FORMAS_DE_PAGAMENTO = [
  'Pix',
  'Transferência bancária',
  'Boleto',
  'Dinheiro',
  'Cartão de débito',
  'Cartão de crédito',
] as const

export type TipoDoTitulo = 'A Receber' | 'A Pagar'

export const ehEntrada = (tipo: string) => tipo === 'A Receber'

/** A chave de envio de um formulário: gerada uma vez quando ele abre; o mesmo envio que chegar duas vezes ao servidor é recusado lá (409). */
export function novaChaveDeEnvio(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function')
    return crypto.randomUUID()
  const bytes = new Uint8Array(16)
  crypto.getRandomValues(bytes)
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')
}

/** AAAA-MM-DD de hoje no aparelho de quem usa (Belém). */
export function hojeNoAparelho(agora = new Date()): string {
  return `${agora.getFullYear()}-${String(agora.getMonth() + 1).padStart(2, '0')}-${String(agora.getDate()).padStart(2, '0')}`
}

/** Só se registra o que já aconteceu (o servidor confere de novo, pelo dia de Belém). A data vazia vale: é hoje. */
export const naoEstaNoFuturo = (dia: string) => dia <= hojeNoAparelho()
export const SEM_DATA_NO_FUTURO =
  'A data não pode estar no futuro: aqui só se registra o que já aconteceu.'

/** O valor que veio do servidor no jeito de escrever do Brasil, para começar um campo de valor ("1.234,50", sem o R$). */
export function valorParaCampo(valor: number): string {
  return new Intl.NumberFormat('pt-BR', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(valor)
}

/** "05/11" de uma data só-dia (AAAA-MM-DD...); com `comAno`, "05/11/2026" (a lista de todo o período mistura anos). */
export function diaEMes(
  valor: string | null | undefined,
  comAno = false,
): string {
  if (!valor) return ''
  const [ano, mes, dia] = valor.slice(0, 10).split('-')
  if (!dia || !mes) return ''
  return comAno ? `${dia}/${mes}/${ano}` : `${dia}/${mes}`
}

/** Tela de celular (menos de 640 px, o mesmo corte do `sm`), acompanhando quando o aparelho gira. */
export function useEhCelular(): boolean {
  const consulta = '(max-width: 639.98px)'
  const [celular, setCelular] = useState(
    () =>
      typeof window !== 'undefined' &&
      typeof window.matchMedia === 'function' &&
      window.matchMedia(consulta).matches,
  )
  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return
    const mq = window.matchMedia(consulta)
    const mudou = () => setCelular(mq.matches)
    mq.addEventListener?.('change', mudou)
    return () => mq.removeEventListener?.('change', mudou)
  }, [])
  return celular
}

/** A largura de um bloco da tela (o "container query" decidido aqui: a casca limita a largura do conteúdo, e o leiaute da lista depende dela). */
export function useLarguraDe(ref: RefObject<HTMLElement | null>): number {
  const [largura, setLargura] = useState(0)
  useEffect(() => {
    const elemento = ref.current
    if (!elemento || typeof ResizeObserver === 'undefined') return
    const observador = new ResizeObserver((entradas) => {
      const ultima = entradas[entradas.length - 1]
      if (ultima) setLargura(Math.round(ultima.contentRect.width))
    })
    observador.observe(elemento)
    return () => observador.disconnect()
  }, [ref])
  return largura
}

/** O nome da situação que a tela mostra: o pendente que já venceu (no dia de Belém, conta do servidor) é "Em atraso". */
export function situacaoNaTela(status: string, emAtraso: boolean): string {
  return status === 'Pendente' && emAtraso ? 'Em atraso' : status
}

export const SITUACOES_SEM_BAIXA = ['Pago', 'Renegociado', 'Cancelado']

export const podeDarBaixa = (status: string) =>
  !SITUACOES_SEM_BAIXA.includes(status)

/** A página do título novo, já com o tipo quando a pessoa vem de Entradas ou de Saídas. */
export function rotaDoNovoTitulo(tipo?: TipoDoTitulo): string {
  if (tipo === 'A Receber') return '/financeiro/titulos/novo?tipo=entrada'
  if (tipo === 'A Pagar') return '/financeiro/titulos/novo?tipo=saida'
  return '/financeiro/titulos/novo'
}

/** Na trilha das páginas de um título: o mesmo item que o menu do módulo marca nelas. */
export const TRILHA_DOS_TITULOS = {
  rotulo: 'Todos os títulos',
  href: '/financeiro/titulos',
}

/** A chave do título detalhado no cache (a página, o painel ao lado da lista e a janela da baixa leem a mesma). */
export const CHAVE_DO_TITULO = (id: number) => ['titulos', 'detalhe', id]

export type AbaDaBaixa = 'baixa' | 'pix' | 'credito'

/** As abas que este título oferece: Pix só nas entradas em aberto; Usar crédito só quando o associado tem crédito (o servidor diz quanto). */
export function abasDoTitulo(
  titulo: Pick<
    TituloDetalhado,
    'tipo_titulo' | 'associado' | 'credito_disponivel'
  >,
): AbaDaBaixa[] {
  const abas: AbaDaBaixa[] = ['baixa']
  if (ehEntrada(titulo.tipo_titulo)) abas.push('pix')
  if (
    ehEntrada(titulo.tipo_titulo) &&
    titulo.associado &&
    titulo.credito_disponivel > 0
  )
    abas.push('credito')
  return abas
}
