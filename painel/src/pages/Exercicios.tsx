import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { z } from 'zod'

import { ConfirmDialog } from '@/components/feedback/ConfirmDialog'
import { ErroCampo, FormShell } from '@/components/forms/FormShell'
import { PageHeader } from '@/components/layout/PageHeader'
import { Button } from '@/components/ui/button'
import {
  abrirExercicio,
  fecharExercicio,
  listarExercicios,
  type Exercicio,
} from '@/lib/api'
import { formatarData } from '@/lib/datas'
import { exercicioAbrirSchema } from '@/lib/schemas'

// v2.5.8 (FASE 2.5 - Painel) - Exercícios contábeis (backend v3.0, só faltava a tela). Sem
// PUT/DELETE no backend: só abrir (POST) e fechar (POST .../fechar) - nunca editar ou reabrir.
// Regra de negócio real (app/services/contabilidade.py::exigir_exercicio_aberto): cada
// lançamento entra no exercício do ano da data dele; na virada do ano, o que termina e o seguinte
// ficam abertos juntos, nunca mais que dois - o backend recusa (400) e a mensagem de erro real é
// mostrada, o painel não tenta adivinhar/bloquear antes.
export function ExerciciosPage() {
  const [mostrarForm, setMostrarForm] = useState(false)
  const [aFechar, setAFechar] = useState<Exercicio | null>(null)
  const queryClient = useQueryClient()

  const { data: exercicios } = useQuery({
    queryKey: ['exercicios'],
    queryFn: listarExercicios,
  })

  function invalidar() {
    queryClient.invalidateQueries({ queryKey: ['exercicios'] })
  }

  const abrir = useMutation({
    mutationFn: (v: z.infer<typeof exercicioAbrirSchema>) => abrirExercicio(v),
    onSuccess: () => {
      invalidar()
      setMostrarForm(false)
    },
  })

  const fechar = useMutation({
    mutationFn: (idExercicio: number) => fecharExercicio(idExercicio),
    onSuccess: invalidar,
    onSettled: () => setAFechar(null),
  })

  return (
    <>
      <PageHeader
        titulo="Exercícios contábeis"
        descricao="Cada lançamento entra no exercício do ano da data dele. Na virada do ano, o que termina e o seguinte podem ficar abertos juntos; fechar um exercício bloqueia novos lançamentos nele."
        trilha={[
          { rotulo: 'Financeiro', href: '/financeiro' },
          { rotulo: 'Exercícios' },
        ]}
      />

      <section className="rounded-xl border border-border bg-card p-6">
        <div className="mb-4 flex items-center justify-between">
          <h2 className="font-semibold">Exercícios cadastrados</h2>
          <Button
            variant="outline"
            size="sm"
            onClick={() => setMostrarForm((v) => !v)}
          >
            {mostrarForm ? 'Cancelar' : 'Abrir exercício'}
          </Button>
        </div>

        {mostrarForm && (
          <FormShell<z.infer<typeof exercicioAbrirSchema>>
            schema={exercicioAbrirSchema}
            defaultValues={{ ano: new Date().getFullYear() }}
            onSubmit={(v) => abrir.mutateAsync(v)}
            className="mb-4 flex items-start gap-2 rounded-md border border-border p-3"
          >
            {(form) => (
              <>
                <div>
                  <input
                    type="number"
                    {...form.register('ano')}
                    className="h-9 w-32 rounded-md border border-input bg-background px-3 text-sm"
                  />
                  <ErroCampo mensagem={form.formState.errors.ano?.message} />
                </div>
                <Button type="submit" size="sm">
                  Abrir
                </Button>
              </>
            )}
          </FormShell>
        )}

        {fechar.isError && (
          <p className="mb-2 text-sm text-destructive">
            {(fechar.error as Error).message}
          </p>
        )}

        <div className="v3-space-y-2">
          {(exercicios ?? []).map((e) => (
            <div
              key={e.id_exercicio}
              className="flex items-center justify-between rounded-md border border-border p-3 text-sm"
            >
              <div>
                <p className="font-medium">
                  Exercício {e.ano}{' '}
                  <span
                    className={
                      e.status === 'Aberto'
                        ? 'text-green-700 dark:text-green-400'
                        : 'text-muted-foreground'
                    }
                  >
                    ({e.status})
                  </span>
                </p>
                <p className="text-xs text-muted-foreground">
                  Aberto em {formatarData(e.data_abertura)}
                  {e.data_fechamento &&
                    ` · Fechado em ${formatarData(e.data_fechamento)}`}
                </p>
              </div>
              {e.status === 'Aberto' && e.ano >= new Date().getFullYear() && (
                <p className="text-xs text-muted-foreground">
                  Fecha depois de 31/12/{e.ano}
                </p>
              )}
              {e.status === 'Aberto' && e.ano < new Date().getFullYear() && (
                <Button
                  variant="outline"
                  size="sm"
                  disabled={fechar.isPending}
                  onClick={() => setAFechar(e)}
                >
                  Fechar
                </Button>
              )}
            </div>
          ))}
          {(exercicios ?? []).length === 0 && (
            <p className="text-sm text-muted-foreground">
              Nenhum exercício cadastrado.
            </p>
          )}
        </div>
      </section>

      {aFechar && (
        <ConfirmDialog
          aberto
          onAbertoChange={(aberto) => {
            if (!aberto) setAFechar(null)
          }}
          titulo={`Fechar o exercício de ${aFechar.ano}?`}
          descricao={`Nenhum lançamento com data de ${aFechar.ano} será mais aceito: nem recebimento, nem saída, transferência ou estorno. Hoje não dá para reabrir o exercício pelo sistema. Antes de fechar, confira se tudo o que é de ${aFechar.ano} já foi lançado.`}
          rotuloConfirmar={`Fechar o exercício de ${aFechar.ano}`}
          onConfirmar={() => fechar.mutate(aFechar.id_exercicio)}
          carregando={fechar.isPending}
        />
      )}
    </>
  )
}
