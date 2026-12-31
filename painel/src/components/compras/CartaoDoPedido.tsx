import { Check } from 'lucide-react'

import { Button } from '@/components/ui/button'
import type { SolicitacaoCompra } from '@/lib/api'
import {
  assinaturasEmTexto,
  nomeECargo,
  oQueFalta,
  podeAprovarAgora,
} from '@/lib/compras'
import { formatarData } from '@/lib/datas'
import { formatarReais } from '@/lib/lugares-da-visao-geral'
import { cn } from '@/lib/utils'

import { Assinaturas } from './Assinaturas'

// Um pedido no quadro (computador) ou entre os que esperam a assinatura da pessoa (celular, botões grandes). "Aprovar" só aparece para quem o servidor
// disse que pode assinar; "Abrir" (no celular, o nome do pedido) mostra tudo: a regra da alçada, quem assinou, quem falta e as cotações.
export function CartaoDoPedido({
  pedido: p,
  meuId,
  grande = false,
  aprovando,
  ocupado,
  erro,
  aoAprovar,
  aoReprovar,
  aoAbrir,
}: {
  pedido: SolicitacaoCompra
  meuId?: number
  grande?: boolean
  aprovando: boolean
  ocupado: boolean
  erro?: string
  aoAprovar: () => void
  aoReprovar: () => void
  aoAbrir: () => void
}) {
  const esperando = p.etapa === 'esperando'
  const aprovar = podeAprovarAgora(p)
  const altura = grande
    ? 'min-h-[46px] flex-1 font-bold'
    : 'min-h-11 font-bold sm:min-h-9'
  // onde o desenho não tem "Abrir" (o pedido já decidido e o cartão do celular), tocar no nome abre o pedido inteiro
  const nomeAbre = !esperando || (grande && aprovar)
  return (
    <li
      data-pedido={p.id_solicitacao}
      data-etapa={p.etapa}
      className={cn(
        'flex flex-col rounded-xl border border-border bg-card text-card-foreground',
        grande ? 'gap-2.5 px-3.5 py-3' : 'gap-[7px] px-3 py-2.5',
      )}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <h3
            className={cn(
              'font-bold [overflow-wrap:anywhere]',
              grande ? 'text-[15px]' : 'text-sm',
            )}
          >
            {nomeAbre ? (
              <button
                type="button"
                className="min-h-6 text-left [overflow-wrap:anywhere] underline-offset-4 hover:underline"
                aria-label={`Abrir ${p.descricao}`}
                onClick={aoAbrir}
              >
                {p.descricao}
              </button>
            ) : (
              p.descricao
            )}
          </h3>
          <p className="text-[12.5px] text-muted-foreground [overflow-wrap:anywhere]">
            {nomeECargo(
              p.nome_solicitante ?? 'Não informado',
              p.cargo_solicitante,
            )}
            {p.data_solicitacao &&
              ` · ${formatarData(p.data_solicitacao).slice(0, 5)}`}
          </p>
        </div>
        <span
          className={cn(
            'shrink-0 font-bold tabular-nums',
            grande ? 'font-titulo text-lg font-extrabold' : 'text-[15px]',
          )}
        >
          {formatarReais(p.valor_estimado)}
        </span>
      </div>
      {p.exigidas !== null && (
        <Assinaturas
          dadas={p.aprovacoes.length}
          exigidas={p.exigidas}
          texto={assinaturasEmTexto(p)}
          className={grande ? 'w-[90px]' : undefined}
        />
      )}
      {(!(grande && aprovar) || p.falta_quem_assine) && (
        <p
          className={cn(
            'text-[12.5px] [overflow-wrap:anywhere]',
            esperando ? 'font-bold text-ouro-texto' : 'text-muted-foreground',
          )}
        >
          {oQueFalta(p, meuId)}
        </p>
      )}
      {erro && (
        <p role="alert" className="text-sm font-semibold text-destructive">
          {erro}
        </p>
      )}
      {esperando && (
        <div className="flex flex-wrap gap-1.5">
          {grande && p.posso_aprovar && (
            <Button
              type="button"
              variant="outline"
              className={cn('bg-card', altura)}
              disabled={ocupado}
              aria-label={`Reprovar ${p.descricao}`}
              onClick={aoReprovar}
            >
              Reprovar
            </Button>
          )}
          {aprovar && (
            <Button
              type="button"
              className={altura}
              disabled={ocupado}
              aria-label={`Aprovar ${p.descricao}`}
              onClick={aoAprovar}
            >
              <Check aria-hidden="true" />
              {aprovando ? 'Aprovando…' : 'Aprovar'}
            </Button>
          )}
          {!grande && p.posso_aprovar && (
            <Button
              type="button"
              variant="outline"
              className={cn('bg-card', altura)}
              disabled={ocupado}
              aria-label={`Reprovar… ${p.descricao}`}
              onClick={aoReprovar}
            >
              Reprovar…
            </Button>
          )}
          {!nomeAbre && (
            <Button
              type="button"
              variant="outline"
              className={cn('bg-card', altura)}
              aria-label={`Abrir ${p.descricao}`}
              onClick={aoAbrir}
            >
              Abrir
            </Button>
          )}
        </div>
      )}
    </li>
  )
}
