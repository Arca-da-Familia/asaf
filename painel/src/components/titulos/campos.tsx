// v9.6d - os campos dos formulários de Títulos (a baixa e o novo título): rótulo de verdade ligado ao campo, a altura de toque (44 px no celular, 36 no
// computador), letra de 16 px no celular (o navegador não aproxima a tela ao tocar) e o anexo enviado na hora.
import { useId, useRef, useState, type ReactNode } from 'react'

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

// o nome do arquivo de cada anexo já enviado (pelo caminho no servidor): o campo pode sair da tela e voltar (os passos do celular) sem perder o nome
const NOMES_DOS_ANEXOS = new Map<string, string>()

/** Quantos arquivos do formulário ainda estão subindo: enquanto houver algum, o botão de confirmar espera (senão o registro iria sem o anexo). */
export function useAnexosSubindo() {
  const [subindo, setSubindo] = useState(0)
  return {
    subindo: subindo > 0,
    aoSubir: (comecou: boolean) => setSubindo((n) => n + (comecou ? 1 : -1)),
  }
}
export const TEXTO_ENQUANTO_SOBE = 'Espere o arquivo subir…'

// Um anexo (comprovante ou nota fiscal): o arquivo é enviado na hora e o caminho que o servidor devolve vai para o formulário. Depois de anexado, mostra
// o nome do arquivo e deixa tirar.
export function Anexo({
  rotulo,
  valor,
  erro,
  aoAnexar,
  aoSubir,
  className,
}: {
  rotulo: string
  valor: string
  erro?: string
  /** o caminho do arquivo no servidor; vazio quando a pessoa tira o anexo */
  aoAnexar: (caminho: string) => void
  /** o arquivo começou (true) ou terminou (false) de subir: veja `useAnexosSubindo` */
  aoSubir: (comecou: boolean) => void
  className?: string
}) {
  const id = useId()
  const campo = useRef<HTMLInputElement>(null)
  const nomeDoCampo = rotulo.replace(/\s*\*$|\s*\(opcional\)$/, '')
  const [enviando, setEnviando] = useState(false)
  const [erroDoEnvio, setErroDoEnvio] = useState<string | null>(null)
  return (
    <div className={className}>
      <label htmlFor={id} className="mb-1 block text-sm font-medium">
        {rotulo}
      </label>
      <input
        id={id}
        ref={campo}
        type="file"
        accept=".pdf,.jpg,.jpeg,.png"
        disabled={enviando}
        onChange={async (e) => {
          const seletor = e.target
          const arquivo = seletor.files?.[0]
          if (!arquivo) return
          setErroDoEnvio(null)
          setEnviando(true)
          aoSubir(true)
          try {
            const { comprovante } = await enviarComprovante(arquivo)
            NOMES_DOS_ANEXOS.set(comprovante, arquivo.name)
            aoAnexar(comprovante)
          } catch (falha) {
            // o campo volta a ficar vazio: não parece anexado e aceita o mesmo arquivo outra vez
            seletor.value = ''
            setErroDoEnvio((falha as Error).message)
          } finally {
            setEnviando(false)
            aoSubir(false)
          }
        }}
        className={cn(CAMPO, 'py-2 file:mr-3 file:text-sm')}
      />
      {enviando && (
        <p role="status" className="mt-1 text-xs text-muted-foreground">
          Enviando o arquivo… O botão de confirmar espera ele terminar.
        </p>
      )}
      {valor && !enviando && (
        <div className="mt-1 flex flex-wrap items-center gap-x-2 text-xs">
          <span className="font-medium text-verde-texto">
            {nomeDoCampo}: anexado.
          </span>
          <span className="min-w-0 break-all text-muted-foreground">
            {NOMES_DOS_ANEXOS.get(valor)}
          </span>
          <button
            type="button"
            onClick={() => {
              if (campo.current) campo.current.value = ''
              aoAnexar('')
              campo.current?.focus()
            }}
            className="min-h-11 px-1 font-bold text-primary underline sm:min-h-6"
          >
            Tirar{' '}
            <span className="sr-only">o arquivo: {nomeDoCampo}</span>
          </button>
        </div>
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
