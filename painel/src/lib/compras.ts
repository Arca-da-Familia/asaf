// v9.6f - os textos do quadro de Compras (escolhas do Presidente: `fin-compras-2`, opção 1, no computador; `fin-compras`, opção 2, no celular). Quem pode
// assinar vem pronto do servidor (`posso_aprovar`): aqui só se escreve a frase.
import { cargosEmTexto } from './alcadas'
import type { SolicitacaoCompra } from './api'
import { formatarData, formatarDia } from './datas'
import { plural } from './lugares-da-visao-geral'

/** "Fábio de Teste (1º Tesoureiro)" (resposta do Presidente, 30/12/2026: nome e cargo); quem não tinha cargo no dia aparece só com o nome. */
export function nomeECargo(nome: string, cargo?: string | null): string {
  return cargo ? `${nome} (${cargo})` : nome
}

export function assinaturasEmTexto(p: SolicitacaoCompra): string {
  const de = p.exigidas ?? 0
  return `${p.aprovacoes.length} de ${plural(de, 'assinatura', 'assinaturas')}`
}

/** A faixa mudou depois das assinaturas e o que ela pede agora já está cumprido: falta só alguém que possa aprovar concluir. */
export function faltaSoConcluir(p: SolicitacaoCompra): boolean {
  return (
    p.etapa === 'esperando' &&
    p.exigidas !== null &&
    p.aprovacoes.length >= p.exigidas
  )
}

/** A linha que diz o que falta (ou o que aconteceu) com o pedido, com o dia e o mês (a data inteira fica no pedido aberto). `meuId`: o usuário que está na tela. */
export function oQueFalta(p: SolicitacaoCompra, meuId?: number): string {
  if (p.etapa === 'reprovada')
    return `Motivo: ${p.motivo_reprovacao ?? 'não informado'}`
  if (p.etapa === 'paga')
    return p.titulo?.pago_em
      ? `Paga em ${formatarData(p.titulo.pago_em).slice(0, 5)}`
      : 'Paga'
  if (p.etapa === 'aprovada')
    return p.titulo?.vencimento
      ? `Virou título a pagar · vence ${formatarDia(p.titulo.vencimento).slice(0, 5)}`
      : 'Virou título a pagar'
  if (!p.alcada)
    return 'Nenhuma alçada cobre este valor: cadastre a faixa em Alçadas de aprovação'
  if (p.falta_quem_assine)
    return 'Uma das duas assinaturas deste valor seria a de quem pediu, e quem pede não assina: ninguém conseguirá concluir a aprovação. O pedido deve ser feito por outra pessoa.'
  if (p.faltam_cotacoes > 0)
    return `${p.faltam_cotacoes === 1 ? 'Falta' : 'Faltam'} ${plural(p.faltam_cotacoes, 'cotação', 'cotações')} de fornecedores diferentes`
  const quem = cargosEmTexto(p.alcada.cargos)
  if (faltaSoConcluir(p))
    return `Já tem a assinatura que precisa: ${p.posso_aprovar ? 'falta concluir' : `conclui ${quem}`}`
  if (p.posso_aprovar)
    return p.exigidas === 1 && p.alcada.cargos.length > 1
      ? `Pode ser você: ${quem}`
      : 'Falta a sua assinatura'
  if (meuId !== undefined && p.id_usuario_solicitante === meuId)
    return `Você pediu; quem assina é ${quem}`
  return `Falta assinar: ${quem}`
}

/** Só com a assinatura desta pessoa liberada e as cotações completas: o servidor revalida na hora. */
export function podeAprovarAgora(p: SolicitacaoCompra): boolean {
  return p.posso_aprovar && p.faltam_cotacoes === 0
}
