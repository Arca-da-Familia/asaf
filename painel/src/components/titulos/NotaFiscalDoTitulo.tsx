// v9.6d - a caixa da nota fiscal no título aberto (desenho aprovado, `fin-titulos`): tracejada enquanto falta, verde quando já está. O arquivo escolhido
// só vale depois de "Guardar a nota fiscal": é a hora de conferir, porque a nota guardada não se troca por aqui.
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Check, Upload } from 'lucide-react'
import { useState } from 'react'

import {
  Anexo,
  TEXTO_ENQUANTO_SOBE,
  useAnexosSubindo,
} from '@/components/titulos/campos'
import { Button } from '@/components/ui/button'
import { anexarNotaFiscal, urlArquivo, type TituloDetalhado } from '@/lib/api'
import { cn } from '@/lib/utils'

const CAIXA = 'flex flex-nowrap items-start gap-3 rounded-xl border-2 p-3'
const BOLINHA =
  'flex size-9 shrink-0 items-center justify-center rounded-full [&_svg]:size-4'

export function NotaFiscalDoTitulo({
  titulo,
}: {
  titulo: Pick<TituloDetalhado, 'id_titulo' | 'nota_fiscal'>
}) {
  const queryClient = useQueryClient()
  const [caminho, setCaminho] = useState('')
  const { subindo, aoSubir } = useAnexosSubindo()
  const guardar = useMutation({
    mutationFn: () => anexarNotaFiscal(titulo.id_titulo, caminho),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['titulos'] }),
  })

  if (titulo.nota_fiscal)
    return (
      <div
        className={cn(CAIXA, 'items-center border-verde-texto bg-verde-tinta')}
      >
        <span className={cn(BOLINHA, 'bg-primary text-primary-foreground')}>
          <Check aria-hidden="true" />
        </span>
        <div className="min-w-0 text-sm">
          <p className="font-bold text-verde-texto">Nota fiscal anexada</p>
          <a
            href={urlArquivo(titulo.nota_fiscal)}
            target="_blank"
            rel="noreferrer"
            className="inline-flex min-h-11 items-center font-medium text-primary underline sm:min-h-6"
          >
            Ver nota fiscal
          </a>
        </div>
      </div>
    )

  return (
    <div className={cn(CAIXA, 'border-dashed border-input bg-background')}>
      <span className={cn(BOLINHA, 'border border-border bg-card')}>
        <Upload aria-hidden="true" />
      </span>
      <div className="flex min-w-0 flex-1 flex-col gap-2">
        <Anexo
          rotulo="Nota fiscal"
          dica="Ainda não anexada · PDF ou foto"
          depoisDeSubir="arquivo escolhido"
          valor={caminho}
          aoAnexar={(novo) => {
            guardar.reset()
            setCaminho(novo)
          }}
          aoSubir={aoSubir}
          className="sm:max-w-xs"
        />
        {caminho && (
          <>
            <p className="text-xs text-muted-foreground">
              Confira o arquivo: depois de guardada, a nota não pode ser trocada
              por aqui.
            </p>
            <Button
              type="button"
              disabled={subindo || guardar.isPending || guardar.isSuccess}
              onClick={() => guardar.mutate()}
              className="min-h-11 self-start max-sm:w-full sm:min-h-9"
            >
              {guardar.isPending
                ? 'Guardando…'
                : subindo
                  ? TEXTO_ENQUANTO_SOBE
                  : 'Guardar a nota fiscal'}
            </Button>
          </>
        )}
        {guardar.isError && (
          <p role="alert" className="text-sm text-destructive">
            {guardar.error.message}
          </p>
        )}
      </div>
    </div>
  )
}
