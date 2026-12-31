import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { z } from 'zod'

import { DialogoDeFormulario } from '@/components/feedback/DialogoDeFormulario'
import { ErroCampo, FormShell } from '@/components/forms/FormShell'
import {
  BotoesDoDialogo,
  TrocaDoPresidente,
} from '@/components/mandatos/TrocaDoPresidente'
import { Button } from '@/components/ui/button'
import { listarMeusCargos, renunciarAoCargo, type MeuCargo } from '@/lib/api'
import { formatarDia } from '@/lib/datas'

// Resposta do Presidente (30/12/2026): a própria pessoa renuncia ao cargo. Escreve por que, lê os avisos, digita a senha e confirma; a Diretoria fica sabendo.
// A renúncia do Presidente espera a segunda pessoa, como toda troca do Presidente.
const renunciaSchema = z.object({
  declaracao: z
    .string()
    .trim()
    .min(5, 'Escreva por que você renuncia.')
    .max(4000, 'Escreva em até 4.000 letras.'),
  li: z.boolean().refine(Boolean, 'Marque que você leu os avisos.'),
  senha: z.string().min(1, 'Digite a sua senha.'),
})

function avisosDaRenuncia(c: MeuCargo) {
  return [
    ...(c.da_presidencia
      ? [
          `Quem assume é ${c.quem_assume}, interinamente: a Presidência não fica vaga.`,
          'A renúncia só vale depois que outra pessoa da Diretoria confirmar. Até lá você continua Presidente e pode desistir.',
        ]
      : [
          'A renúncia vale na hora e não se desfaz: para voltar ao cargo, só com uma nova posse.',
        ]),
    'Você perde os acessos ao sistema que vêm deste cargo.',
    'Se você não tiver outro cargo, a sua foto sai do site.',
    'A Diretoria é avisada no sino do painel. O texto não vai no aviso.',
    'O texto é lido só por você e por quem registra mandatos (e, na renúncia do Presidente, por quem vai confirmar), e é apagado depois de 5 anos.',
  ]
}

export function useMeusCargos() {
  return useQuery({ queryKey: ['meus-cargos'], queryFn: listarMeusCargos })
}

export function MeusCargos() {
  const queryClient = useQueryClient()
  const { data: cargos } = useMeusCargos()
  const [renunciando, setRenunciando] = useState<MeuCargo | null>(null)
  const [resultado, setResultado] = useState<string | null>(null)
  const secao = useRef<HTMLElement>(null)
  const renunciar = useMutation({
    mutationFn: (v: z.infer<typeof renunciaSchema>) =>
      renunciarAoCargo(renunciando!.id_mandato, {
        declaracao: v.declaracao,
        senha: v.senha,
      }),
    onSuccess: (r) => {
      setResultado(
        r.situacao === 'AGUARDANDO'
          ? 'Pedido registrado. Você continua Presidente até outra pessoa da Diretoria confirmar.'
          : `Renúncia registrada: você deixou o cargo de ${renunciando!.cargo}. A Diretoria foi avisada.`,
      )
      setRenunciando(null)
      for (const chave of [
        'meus-cargos',
        'mandatos',
        'troca-do-presidente',
        'me',
      ])
        queryClient.invalidateQueries({ queryKey: [chave] })
    },
  })

  return (
    <>
      <TrocaDoPresidente />
      <section
        ref={secao}
        tabIndex={-1}
        aria-label="Meus cargos"
        className="rounded-2xl border border-border bg-card p-5 shadow-sm"
      >
        {resultado && (
          <p
            role="status"
            className="mb-3 rounded-md border border-border bg-muted/40 px-3 py-2 text-sm"
          >
            {resultado}
          </p>
        )}
        <div className="v3-space-y-2">
          {(cargos ?? []).map((c) => (
            <div
              key={c.id_mandato}
              className="rounded-md border border-border p-3 text-sm"
            >
              <p className="font-medium">{c.cargo}</p>
              <p className="text-xs text-muted-foreground">
                {formatarDia(c.data_inicio)} até{' '}
                {formatarDia(c.data_fim_previsto)}
              </p>
              {c.da_presidencia && !c.quem_assume ? (
                <p className="mt-2 text-muted-foreground">
                  Para renunciar, registre antes um Vice-Presidente em
                  Governança &gt; Mandatos: a Presidência não pode ficar vaga.
                </p>
              ) : (
                <Button
                  variant="outline"
                  size="sm"
                  className="mt-2"
                  onClick={() => {
                    setResultado(null)
                    setRenunciando(c)
                  }}
                >
                  Renunciar ao cargo
                </Button>
              )}
            </div>
          ))}
          {cargos?.length === 0 && (
            <p className="text-sm text-muted-foreground">
              Você não ocupa nenhum cargo agora.
            </p>
          )}
        </div>
      </section>

      {renunciando && (
        <DialogoDeFormulario
          titulo={`Renunciar ao cargo de ${renunciando.cargo}`}
          descricao={
            <ul className="list-disc space-y-1 pl-5">
              {avisosDaRenuncia(renunciando).map((aviso) => (
                <li key={aviso}>{aviso}</li>
              ))}
            </ul>
          }
          onFechar={() => setRenunciando(null)}
          bloqueado={renunciar.isPending}
          devolverFoco={() => secao.current}
        >
          <FormShell<z.infer<typeof renunciaSchema>>
            schema={renunciaSchema}
            defaultValues={{ declaracao: '', li: false, senha: '' }}
            onSubmit={(v) => renunciar.mutateAsync(v)}
          >
            {(form) => (
              <>
                <div>
                  <label className="block text-sm font-medium">
                    Por que você renuncia
                    <textarea
                      {...form.register('declaracao')}
                      autoFocus
                      rows={4}
                      className="mt-1 w-full rounded-md border border-input bg-background px-3 py-2 text-sm"
                    />
                  </label>
                  <ErroCampo
                    mensagem={form.formState.errors.declaracao?.message}
                  />
                </div>
                <div>
                  <label className="flex items-center gap-2 text-sm">
                    <input type="checkbox" {...form.register('li')} />
                    Li os avisos acima
                  </label>
                  <ErroCampo mensagem={form.formState.errors.li?.message} />
                </div>
                <div>
                  <label className="block text-sm font-medium">
                    A sua senha
                    <input
                      {...form.register('senha')}
                      type="password"
                      autoComplete="current-password"
                      className="mt-1 h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
                    />
                  </label>
                  <ErroCampo mensagem={form.formState.errors.senha?.message} />
                </div>
                <BotoesDoDialogo
                  rotulo={
                    renunciando.da_presidencia
                      ? 'Pedir a renúncia'
                      : 'Renunciar ao cargo'
                  }
                  andando={renunciar.isPending}
                  onVoltar={() => setRenunciando(null)}
                />
              </>
            )}
          </FormShell>
        </DialogoDeFormulario>
      )}
    </>
  )
}
