// v9.6f - uma coluna do quadro por etapa (Compras; Reembolsos usa a mesma na versão dela): o nome, quantos são (e a soma, quando ajuda), os cartões e a
// frase do fim. Num mês com muitos pedidos mostra 10 e o resto por clique: nada de lista eterna.
import { useId, useState, type ReactNode } from 'react'

import { Button } from '@/components/ui/button'

const DE_CADA_VEZ = 10

export function ColunaDoQuadro<T>({
  titulo,
  itens,
  resumo,
  vazio,
  pe,
  children,
}: {
  titulo: string
  itens: T[]
  resumo?: string
  vazio: string
  pe?: string
  children: (item: T) => ReactNode
}) {
  const id = useId()
  const [mostrar, setMostrar] = useState(DE_CADA_VEZ)
  const resto = itens.length - mostrar
  return (
    <section
      aria-labelledby={id}
      className="flex min-w-0 flex-col gap-2.5 rounded-2xl border border-border bg-secondary p-[11px]"
    >
      <div className="flex items-center justify-between gap-2">
        <h2 id={id} className="font-titulo text-[15.5px] font-bold">
          {titulo}
        </h2>
        <span className="text-[13px] font-extrabold tabular-nums">
          {itens.length}
          {resumo && ` · ${resumo}`}
        </span>
      </div>
      {itens.length === 0 ? (
        <p className="text-sm text-muted-foreground">{vazio}</p>
      ) : (
        <ul className="flex flex-col gap-2.5">
          {itens.slice(0, mostrar).map(children)}
        </ul>
      )}
      {resto > 0 && (
        <Button
          type="button"
          variant="outline"
          className="min-h-11 sm:min-h-9"
          onClick={() => setMostrar((n) => n + DE_CADA_VEZ)}
        >
          Mostrar mais {Math.min(resto, DE_CADA_VEZ)} de {resto}
        </Button>
      )}
      {pe && <p className="text-[12.5px] text-muted-foreground">{pe}</p>}
    </section>
  )
}
