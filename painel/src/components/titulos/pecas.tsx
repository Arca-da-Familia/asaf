// v9.6d - as peças pequenas das telas de Títulos: a etiqueta da situação, a do tipo (a receber / a pagar) e o valor com o sinal (+ verde entra, − sai).
// As cores são pares já medidos em src/test/tokens-contraste.test.ts (nenhuma cor nova).
import { formatarReais } from '@/lib/lugares-da-visao-geral'
import { ehEntrada, situacaoNaTela } from '@/lib/titulos'
import { cn } from '@/lib/utils'

const ETIQUETA =
  'inline-flex min-h-6 items-center whitespace-nowrap rounded-full px-2.5 text-xs font-bold'

export function SituacaoDoTitulo({
  status,
  emAtraso,
}: {
  status: string
  emAtraso: boolean
}) {
  const nome = situacaoNaTela(status, emAtraso)
  const cor =
    nome === 'Em atraso'
      ? 'bg-perigo-tinta text-destructive'
      : nome === 'Pago'
        ? 'bg-verde-tinta text-verde-texto'
        : nome === 'Pendente'
          ? 'bg-ouro-tinta text-ouro-texto'
          : 'bg-muted text-muted-foreground'
  return <span className={cn(ETIQUETA, cor)}>{nome}</span>
}

export function TipoDoTitulo({ tipo }: { tipo: string }) {
  return ehEntrada(tipo) ? (
    <span className={cn(ETIQUETA, 'bg-verde-tinta text-verde-texto')}>
      A receber
    </span>
  ) : (
    <span className={cn(ETIQUETA, 'bg-ouro-tinta text-ouro-texto')}>
      A pagar
    </span>
  )
}

/** O valor com o sinal: + (verde) o que entra, − (letra normal) o que sai. O leitor de tela ouve "entra" ou "sai" em vez do sinal. */
export function ValorDoTitulo({
  tipo,
  valor,
  className,
}: {
  tipo: string
  valor: number
  className?: string
}) {
  const entra = ehEntrada(tipo)
  return (
    <span
      className={cn(
        'shrink-0 whitespace-nowrap font-bold tabular-nums',
        entra ? 'text-verde-texto' : 'text-foreground',
        className,
      )}
    >
      <span aria-hidden="true">{entra ? '+ ' : '− '}</span>
      <span className="sr-only">{entra ? 'entra ' : 'sai '}</span>
      {formatarReais(valor)}
    </span>
  )
}
