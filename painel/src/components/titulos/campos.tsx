// v9.6d - os campos dos formulários de Títulos (a baixa e o novo título): rótulo de verdade ligado ao campo, a altura de toque (44 px no celular, 36 no
// computador), letra de 16 px no celular (o navegador não aproxima a tela ao tocar) e o anexo enviado na hora.
import { useId, useState, type ReactNode } from 'react'

import { ErroCampo } from '@/components/forms/FormShell'
import { enviarComprovante } from '@/lib/api'
import { cn } from '@/lib/utils'

export const CAMPO =
  'min-h-11 w-full rounded-md border border-input bg-background px-3 text-base sm:min-h-9 sm:text-sm dark:scheme-dark'

export function Campo({
  id,
  rotulo,
  erro,
  dica,
  children,
  className,
}: {
  id: string
  rotulo: string
  erro?: string
  dica?: string
  children: ReactNode
  className?: string
}) {
  return (
    <div className={className}>
      <label htmlFor={id} className="mb-1 block text-sm font-medium">
        {rotulo}
      </label>
      {children}
      {dica && <p className="mt-1 text-xs text-muted-foreground">{dica}</p>}
      <ErroCampo mensagem={erro} />
    </div>
  )
}

// Um anexo (comprovante ou nota fiscal): o arquivo é enviado na hora e o caminho que o servidor devolve vai para o formulário.
export function Anexo({
  rotulo,
  valor,
  erro,
  aoAnexar,
  className,
}: {
  rotulo: string
  valor: string
  erro?: string
  aoAnexar: (caminho: string) => void
  className?: string
}) {
  const id = useId()
  const [enviando, setEnviando] = useState(false)
  const [erroDoEnvio, setErroDoEnvio] = useState<string | null>(null)
  return (
    <div className={className}>
      <label htmlFor={id} className="mb-1 block text-sm font-medium">
        {rotulo}
      </label>
      <input
        id={id}
        type="file"
        accept=".pdf,.jpg,.jpeg,.png"
        disabled={enviando}
        onChange={async (e) => {
          const arquivo = e.target.files?.[0]
          if (!arquivo) return
          setErroDoEnvio(null)
          setEnviando(true)
          try {
            const { comprovante } = await enviarComprovante(arquivo)
            aoAnexar(comprovante)
          } catch (falha) {
            setErroDoEnvio((falha as Error).message)
          } finally {
            setEnviando(false)
          }
        }}
        className={cn(CAMPO, 'py-2 file:mr-3 file:text-sm')}
      />
      {enviando && (
        <p role="status" className="mt-1 text-xs text-muted-foreground">
          Enviando o arquivo…
        </p>
      )}
      {valor && !enviando && (
        <p className="mt-1 text-xs font-medium text-verde-texto">
          {rotulo.replace(/\s*\*$|\s*\(opcional\)$/, '')}: anexado.
        </p>
      )}
      {erroDoEnvio && (
        <p role="alert" className="mt-1 text-sm text-destructive">
          {erroDoEnvio}
        </p>
      )}
      <ErroCampo mensagem={erro} />
    </div>
  )
}
