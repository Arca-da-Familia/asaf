import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { z } from 'zod'

import { ConfirmDialog } from '@/components/feedback/ConfirmDialog'
import { DialogoDeFormulario } from '@/components/feedback/DialogoDeFormulario'
import { ErroCampo, FormShell } from '@/components/forms/FormShell'
import { DeclaracaoDeRenuncia } from '@/components/mandatos/DeclaracaoDeRenuncia'
import { Button } from '@/components/ui/button'
import {
  cancelarTrocaDoPresidente,
  confirmarTrocaDoPresidente,
  obterTrocaDoPresidente,
  recusarTrocaDoPresidente,
  type TrocaDoPresidente as Troca,
} from '@/lib/api'
import { formatarData, formatarDia } from '@/lib/datas'

// Resposta do Presidente (30/12/2026): a troca do Presidente só vale depois que uma segunda pessoa da Diretoria confirma, com o login e a senha dela. O
// servidor diz o que quem está logado pode fazer; sem troca à espera, este cartão não aparece.
const senhaSchema = z.object({
  senha: z.string().min(1, 'Digite a sua senha.'),
})
const motivoSchema = z.object({
  motivo: z
    .string()
    .trim()
    .min(3, 'Escreva o motivo da recusa.')
    .max(500, 'Escreva em até 500 letras.'),
})

function comoAssume(t: Troca) {
  if (t.motivo === 'Eleição')
    return `eleito, com posse em ${t.data_inicio ? formatarDia(t.data_inicio) : '—'}`
  return t.forma === 'INTERINO'
    ? 'Vice-Presidente, interinamente, no ato da confirmação'
    : 'novo Presidente eleito, no ato da confirmação'
}

export function TrocaDoPresidente({ className }: { className?: string }) {
  const queryClient = useQueryClient()
  const [aberto, setAberto] = useState<'confirmar' | 'recusar' | null>(null)
  const [cancelando, setCancelando] = useState(false)
  const [resultado, setResultado] = useState<string | null>(null)
  const cartao = useRef<HTMLDivElement>(null)
  const { data } = useQuery({
    queryKey: ['troca-do-presidente'],
    queryFn: obterTrocaDoPresidente,
    retry: false,
  })
  const troca = data?.troca

  function terminou(mensagem: string) {
    setAberto(null)
    setCancelando(false)
    setResultado(mensagem)
    for (const chave of [
      'troca-do-presidente',
      'mandatos',
      'meus-cargos',
      'me',
    ])
      queryClient.invalidateQueries({ queryKey: [chave] })
  }
  const confirmar = useMutation({
    mutationFn: ({ senha }: { senha: string }) =>
      confirmarTrocaDoPresidente(troca!.id_troca, senha),
    onSuccess: ({ quem_assumiu: q, foto_apagada }) =>
      terminou(
        `Troca confirmada: ${q.nome} é Presidente a partir de ${formatarDia(q.data_inicio)}, com mandato até ${formatarDia(q.data_fim_previsto)}.` +
          (foto_apagada
            ? ' A foto de quem saiu foi apagada do site junto com o mandato.'
            : ''),
      ),
  })
  const recusar = useMutation({
    mutationFn: ({ motivo }: { motivo: string }) =>
      recusarTrocaDoPresidente(troca!.id_troca, motivo),
    onSuccess: (r) => terminou(r.mensagem),
  })
  const cancelar = useMutation({
    mutationFn: () => cancelarTrocaDoPresidente(troca!.id_troca),
    onSuccess: (r) => terminou(r.mensagem),
  })

  if (!troca && !resultado) return null
  const devolverFoco = () => cartao.current

  return (
    <div ref={cartao} tabIndex={-1} className={className}>
      {resultado && (
        <p
          role="status"
          className="rounded-md border border-border bg-muted/40 px-3 py-2 text-sm"
        >
          {resultado}
        </p>
      )}
      {troca && (
        <section
          aria-label="Troca do Presidente à espera"
          className="rounded-xl border border-amber-600/30 bg-card p-6"
        >
          <h2 className="font-semibold">
            Troca do Presidente: falta a segunda pessoa confirmar
          </h2>
          <p className="mt-1 text-sm text-muted-foreground">
            Nada mudou ainda. A troca só vale depois que outra pessoa da
            Diretoria, que não seja quem pediu nem quem assume, entrar no
            sistema e confirmar com a senha dela.
          </p>
          <dl className="mt-3 grid gap-2 text-sm sm:grid-cols-2">
            {[
              ['Quem assume', `${troca.quem_assume} (${comoAssume(troca)})`],
              ['Quem sai', troca.quem_sai ?? 'Ninguém: o cargo está vago'],
              ['Motivo', troca.motivo],
              [
                'Pedido por',
                `${troca.quem_pediu ?? 'conta sem cadastro de associado'}, em ${formatarData(troca.pedida_em, { comHora: true })}`,
              ],
              ...(troca.data_fim_previsto
                ? [['Mandato até', formatarDia(troca.data_fim_previsto)]]
                : []),
              ...(troca.referencia_ato
                ? [['Referência do ato', troca.referencia_ato]]
                : []),
              ['Confirmar até', formatarDia(troca.confirmar_ate)],
              [
                'Quem pode confirmar',
                troca.confirmam
                  .map(
                    (p) =>
                      p.nome +
                      (p.a_partir_de
                        ? ` (a partir de ${formatarData(p.a_partir_de)})`
                        : ''),
                  )
                  .join(', ') || 'Ninguém agora: cancele e peça de novo',
              ],
            ].map(([rotulo, valor]) => (
              <div key={rotulo}>
                <dt className="text-muted-foreground">{rotulo}</dt>
                <dd className="font-medium break-words">{valor}</dd>
              </div>
            ))}
          </dl>
          {troca.id_mandato_da_declaracao && (
            <DeclaracaoDeRenuncia idMandato={troca.id_mandato_da_declaracao} />
          )}
          <div className="mt-4 flex flex-wrap gap-2">
            {troca.pode_confirmar && (
              <Button onClick={() => setAberto('confirmar')}>
                Confirmar a troca
              </Button>
            )}
            {troca.pode_recusar && (
              <Button variant="outline" onClick={() => setAberto('recusar')}>
                Recusar
              </Button>
            )}
            {troca.pode_cancelar && (
              <Button variant="outline" onClick={() => setCancelando(true)}>
                Cancelar o pedido
              </Button>
            )}
          </div>
          {cancelar.error && (
            <p role="alert" className="mt-2 text-sm text-destructive">
              {cancelar.error.message}
            </p>
          )}
        </section>
      )}

      {troca && aberto === 'confirmar' && (
        <DialogoDeFormulario
          titulo="Confirmar a troca do Presidente"
          descricao={
            <p>
              {troca.quem_assume} passa a ser o Presidente
              {troca.motivo === 'Eleição' && troca.data_inicio
                ? ` a partir de ${formatarDia(troca.data_inicio)}`
                : ' agora'}
              {troca.quem_sai && ` no lugar de ${troca.quem_sai}`}. Confira com
              a Diretoria antes: depois de confirmada, só outra troca muda isso.
            </p>
          }
          onFechar={() => setAberto(null)}
          bloqueado={confirmar.isPending}
          devolverFoco={devolverFoco}
        >
          <FormShell<z.infer<typeof senhaSchema>>
            schema={senhaSchema}
            defaultValues={{ senha: '' }}
            onSubmit={(v) => confirmar.mutateAsync(v)}
          >
            {(form) => (
              <>
                <label className="block text-sm font-medium">
                  A sua senha
                  <input
                    {...form.register('senha')}
                    autoFocus
                    type="password"
                    autoComplete="current-password"
                    className="mt-1 h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
                  />
                </label>
                <ErroCampo mensagem={form.formState.errors.senha?.message} />
                <BotoesDoDialogo
                  rotulo="Confirmar a troca"
                  andando={confirmar.isPending}
                  onVoltar={() => setAberto(null)}
                />
              </>
            )}
          </FormShell>
        </DialogoDeFormulario>
      )}

      {troca && aberto === 'recusar' && (
        <DialogoDeFormulario
          titulo="Recusar a troca do Presidente"
          descricao={
            <p>
              Nada muda nos mandatos, e quem pediu recebe o motivo no sino do
              painel.
            </p>
          }
          onFechar={() => setAberto(null)}
          bloqueado={recusar.isPending}
          devolverFoco={devolverFoco}
        >
          <FormShell<z.infer<typeof motivoSchema>>
            schema={motivoSchema}
            defaultValues={{ motivo: '' }}
            onSubmit={(v) => recusar.mutateAsync(v)}
          >
            {(form) => (
              <>
                <label className="block text-sm font-medium">
                  Motivo da recusa
                  <textarea
                    {...form.register('motivo')}
                    autoFocus
                    rows={3}
                    className="mt-1 w-full rounded-md border border-input bg-background px-3 py-2 text-sm"
                  />
                </label>
                <ErroCampo mensagem={form.formState.errors.motivo?.message} />
                <BotoesDoDialogo
                  rotulo="Recusar a troca"
                  andando={recusar.isPending}
                  onVoltar={() => setAberto(null)}
                />
              </>
            )}
          </FormShell>
        </DialogoDeFormulario>
      )}

      <ConfirmDialog
        aberto={cancelando && !!troca}
        onAbertoChange={setCancelando}
        titulo="Cancelar o pedido de troca?"
        descricao="Nada muda nos mandatos. Para trocar o Presidente depois, é preciso pedir de novo."
        rotuloConfirmar="Cancelar o pedido"
        onConfirmar={() =>
          cancelar.mutate(undefined, { onError: () => setCancelando(false) })
        }
        carregando={cancelar.isPending}
      />
    </div>
  )
}

export function BotoesDoDialogo({
  rotulo,
  andando,
  onVoltar,
}: {
  rotulo: string
  andando: boolean
  onVoltar: () => void
}) {
  return (
    <div className="flex flex-wrap justify-end gap-2">
      <Button
        type="button"
        variant="outline"
        disabled={andando}
        onClick={onVoltar}
      >
        Voltar
      </Button>
      <Button type="submit" disabled={andando}>
        {andando ? 'Enviando…' : rotulo}
      </Button>
    </div>
  )
}
