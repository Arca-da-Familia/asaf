import { useId } from 'react'
import { z } from 'zod'

import { DialogoDeFormulario } from '@/components/feedback/DialogoDeFormulario'
import { ErroCampo, FormShell } from '@/components/forms/FormShell'
import { Button } from '@/components/ui/button'
import { classeAreaDeTexto } from '@/lib/campos'

const esquema = z.object({
  motivo: z.string().trim().min(3, 'Diga o motivo do cancelamento.'),
})

// A ASAF é que desiste, e não a pessoa: volta tudo o que foi pago. Por isso a tela confirma e pede o motivo, que fica registrado.
export function CancelamentoDaAsaf({
  titulo,
  descricao,
  carregando,
  onFechar,
  onConfirmar,
}: {
  titulo: string
  descricao: string
  carregando: boolean
  onFechar: () => void
  onConfirmar: (motivo: string) => void
}) {
  const idMotivo = useId()
  return (
    <DialogoDeFormulario
      titulo={titulo}
      descricao={<p>{descricao}</p>}
      onFechar={onFechar}
      bloqueado={carregando}
    >
      <FormShell<z.infer<typeof esquema>>
        schema={esquema}
        defaultValues={{ motivo: '' }}
        onSubmit={async (v) => onConfirmar(v.motivo)}
      >
        {(form) => (
          <>
            <div>
              <label
                htmlFor={idMotivo}
                className="mb-1 block text-sm font-medium"
              >
                Motivo
              </label>
              <textarea
                id={idMotivo}
                rows={2}
                autoFocus
                aria-invalid={form.formState.errors.motivo ? true : undefined}
                className={classeAreaDeTexto}
                {...form.register('motivo')}
              />
              <ErroCampo mensagem={form.formState.errors.motivo?.message} />
            </div>
            <div className="flex flex-wrap justify-end gap-2 pt-1">
              <Button
                type="button"
                variant="outline"
                disabled={carregando}
                onClick={onFechar}
              >
                Voltar
              </Button>
              <Button type="submit" variant="destructive" disabled={carregando}>
                {carregando ? 'Cancelando…' : 'Cancelar e devolver tudo'}
              </Button>
            </div>
          </>
        )}
      </FormShell>
    </DialogoDeFormulario>
  )
}
