import { useId, type ReactNode } from 'react'

import { ErroCampo } from '@/components/forms/FormShell'

export const CAMPO =
  'min-h-11 w-full rounded-md border border-input bg-background px-3 text-base sm:min-h-9 sm:text-sm'

/** Um campo de formulário com o nome em cima e o erro embaixo. */
export function Rotulado({
  rotulo,
  erro,
  className,
  children,
}: {
  rotulo: string
  erro?: string
  className?: string
  children: (id: string) => ReactNode
}) {
  const id = useId()
  return (
    <div className={className}>
      <label htmlFor={id} className="mb-1 block text-sm font-medium">
        {rotulo}
      </label>
      {children(id)}
      <ErroCampo mensagem={erro} />
    </div>
  )
}
