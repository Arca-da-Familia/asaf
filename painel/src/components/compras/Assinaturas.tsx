import { cn } from '@/lib/utils'

/** A barrinha das assinaturas: um pedaço por assinatura exigida, cheio quando já foi dada. O texto ao lado diz o mesmo (a barrinha é só desenho). */
export function Assinaturas({
  dadas,
  exigidas,
  texto,
  className,
}: {
  dadas: number
  exigidas: number
  texto: string
  className?: string
}) {
  const completa = exigidas > 0 && dadas >= exigidas
  return (
    <span className="flex items-center gap-1.5">
      <span
        aria-hidden="true"
        className={cn('flex w-[54px] shrink-0 gap-[3px]', className)}
      >
        {Array.from({ length: Math.max(1, exigidas) }, (_, i) => (
          <span
            key={i}
            className={cn(
              'h-[7px] flex-1 rounded',
              i < dadas ? 'bg-primary' : 'bg-border',
            )}
          />
        ))}
      </span>
      <span
        className={cn(
          'text-[12.5px] font-extrabold',
          completa ? 'text-verde-texto' : 'text-ouro-texto',
        )}
      >
        {texto}
      </span>
    </span>
  )
}
