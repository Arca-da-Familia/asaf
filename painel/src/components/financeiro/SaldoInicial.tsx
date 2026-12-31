import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useId, useRef, useState } from 'react'
import { Link } from 'react-router'
import type { z } from 'zod'

import { DialogoDeFormulario } from '@/components/feedback/DialogoDeFormulario'
import { ErroCampo, FormShell } from '@/components/forms/FormShell'
import { Button } from '@/components/ui/button'
import {
  estornarLancamento,
  lancarSaldoInicial,
  listarPlanoContas,
  type ContaFinanceira,
} from '@/lib/api'
import { hojeParaCampoDeData } from '@/lib/atendimentos'
import { classeAreaDeTexto, classeCampo } from '@/lib/campos'
import { formatarData } from '@/lib/datas'
import { formatarReais } from '@/lib/lugares-da-visao-geral'
import { estornoCriarSchema, saldoInicialSchema } from '@/lib/schemas'
import { lerValorEmReais } from '@/lib/valores'

type Valores = z.infer<typeof saldoInicialSchema>
type DialogoProps = {
  conta: ContaFinanceira
  onFechar: () => void
  devolverFoco: () => HTMLElement | null
}

// O saldo e o razão mudam juntos: as duas telas são lidas de novo.
function useSaldoMudou() {
  const queryClient = useQueryClient()
  return () =>
    Promise.all(
      ['contas-financeiras', 'livro-caixa'].map((chave) =>
        queryClient.invalidateQueries({ queryKey: [chave] }),
      ),
    )
}

function Lancar({ conta, onFechar, devolverFoco }: DialogoProps) {
  const id = useId()
  const saldoMudou = useSaldoMudou()
  const { data: contas } = useQuery({
    queryKey: ['plano-contas'],
    queryFn: listarPlanoContas,
  })
  const patrimonio = (contas ?? []).filter(
    (c) => c.tipo === 'Patrimônio Líquido' && !c.sintetica,
  )
  const [valores, setValores] = useState<Valores | null>(null)
  const [conferindo, setConferindo] = useState(false)
  const lancar = useMutation({
    mutationFn: (v: Valores) =>
      lancarSaldoInicial(conta.id_conta_financeira, {
        valor: lerValorEmReais(v.valor)!,
        data: v.data,
        id_conta_patrimonio: v.id_conta_patrimonio,
        origem: v.origem.trim(),
      }),
    onSuccess: () => {
      onFechar()
      return saldoMudou()
    },
  })
  const nomeDaConta = `${conta.codigo_contabil} — ${conta.descricao_conta}`
  const contrapartida = patrimonio.find(
    (c) => c.id_conta === valores?.id_conta_patrimonio,
  )

  return (
    <DialogoDeFormulario
      titulo={
        conferindo
          ? 'Confira antes de lançar'
          : `Saldo inicial de ${nomeDaConta}`
      }
      descricao={
        <p>
          {conferindo
            ? 'O saldo inicial entra uma vez só em cada conta. Depois de lançado, um erro se corrige com o estorno, dizendo o motivo.'
            : 'É o dinheiro que a conta já tinha no dia em que os lançamentos começam no sistema. Não conta como receita nem como despesa.'}
        </p>
      }
      onFechar={onFechar}
      devolverFoco={devolverFoco}
      bloqueado={lancar.isPending}
    >
      {!contas ? (
        <p className="text-sm text-muted-foreground">Carregando…</p>
      ) : patrimonio.length === 0 ? (
        <>
          <p className="text-sm">
            Falta uma conta do tipo Patrimônio Líquido (por exemplo, “Patrimônio
            social”). Cadastre-a no{' '}
            <Link
              to="/financeiro/plano-contas"
              className="font-medium text-primary underline"
            >
              Plano de contas
            </Link>{' '}
            e volte aqui.
          </p>
          <div className="mt-4 flex justify-end">
            <Button type="button" variant="outline" onClick={onFechar}>
              Fechar
            </Button>
          </div>
        </>
      ) : conferindo && valores ? (
        <>
          <dl className="grid gap-x-4 gap-y-2 text-sm sm:grid-cols-[9rem_1fr]">
            {[
              ['Conta', nomeDaConta],
              [
                'Saldo inicial',
                formatarReais(Number(lerValorEmReais(valores.valor))),
              ],
              ['Data', formatarData(valores.data)],
              [
                'Contra a conta',
                `${contrapartida?.codigo_contabil} — ${contrapartida?.descricao_conta}`,
              ],
              ['De onde vem', valores.origem],
            ].map(([nome, valor]) => (
              <div key={nome} className="contents">
                <dt className="text-muted-foreground">{nome}</dt>
                <dd className="font-medium break-words">{valor}</dd>
              </div>
            ))}
          </dl>
          {lancar.isError && (
            <p
              role="alert"
              className="mt-3 rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive"
            >
              {lancar.error.message}
            </p>
          )}
          <div className="mt-4 flex flex-wrap justify-end gap-2">
            <Button
              type="button"
              variant="outline"
              disabled={lancar.isPending}
              onClick={() => {
                lancar.reset()
                setConferindo(false)
              }}
            >
              Voltar e corrigir
            </Button>
            <Button
              type="button"
              autoFocus
              disabled={lancar.isPending}
              onClick={() => lancar.mutate(valores)}
            >
              {lancar.isPending ? 'Lançando…' : 'Lançar saldo inicial'}
            </Button>
          </div>
        </>
      ) : (
        <FormShell<Valores>
          schema={saldoInicialSchema}
          defaultValues={
            valores ?? {
              valor: '',
              data: `${hojeParaCampoDeData().slice(0, 4)}-01-01`,
              id_conta_patrimonio:
                patrimonio.length === 1 ? patrimonio[0]!.id_conta : 0,
              origem: '',
            }
          }
          onSubmit={(v) => {
            setValores(v)
            setConferindo(true)
          }}
        >
          {(form) => (
            <>
              <div>
                <label
                  htmlFor={`${id}-valor`}
                  className="mb-1 block text-sm font-medium"
                >
                  Saldo inicial (R$)
                </label>
                <input
                  id={`${id}-valor`}
                  inputMode="decimal"
                  autoFocus
                  placeholder="Ex.: 1.250,40"
                  className={classeCampo}
                  {...form.register('valor')}
                />
                <ErroCampo mensagem={form.formState.errors.valor?.message} />
              </div>
              <div>
                <label
                  htmlFor={`${id}-data`}
                  className="mb-1 block text-sm font-medium"
                >
                  Data de início dos lançamentos
                </label>
                <input
                  id={`${id}-data`}
                  type="date"
                  max={hojeParaCampoDeData()}
                  className={classeCampo}
                  {...form.register('data')}
                />
                <ErroCampo mensagem={form.formState.errors.data?.message} />
              </div>
              <div>
                <label
                  htmlFor={`${id}-patrimonio`}
                  className="mb-1 block text-sm font-medium"
                >
                  Conta de patrimônio
                </label>
                <select
                  id={`${id}-patrimonio`}
                  className={classeCampo}
                  {...form.register('id_conta_patrimonio')}
                >
                  <option value="0">Selecione…</option>
                  {patrimonio.map((c) => (
                    <option key={c.id_conta} value={c.id_conta}>
                      {c.codigo_contabil} — {c.descricao_conta}
                    </option>
                  ))}
                </select>
                <ErroCampo
                  mensagem={form.formState.errors.id_conta_patrimonio?.message}
                />
              </div>
              <div>
                <label
                  htmlFor={`${id}-origem`}
                  className="mb-1 block text-sm font-medium"
                >
                  De onde vem este valor
                </label>
                <input
                  id={`${id}-origem`}
                  maxLength={200}
                  placeholder="Ex.: relatório de dezembro aprovado pelo Conselho Fiscal"
                  className={classeCampo}
                  {...form.register('origem')}
                />
                <ErroCampo mensagem={form.formState.errors.origem?.message} />
              </div>
              <div className="flex flex-wrap justify-end gap-2 pt-1">
                <Button type="button" variant="outline" onClick={onFechar}>
                  Cancelar
                </Button>
                <Button type="submit">Conferir</Button>
              </div>
            </>
          )}
        </FormShell>
      )}
    </DialogoDeFormulario>
  )
}

function Corrigir({ conta, onFechar, devolverFoco }: DialogoProps) {
  const id = useId()
  const saldoMudou = useSaldoMudou()
  const estornar = useMutation({
    mutationFn: (v: z.infer<typeof estornoCriarSchema>) =>
      estornarLancamento(conta.saldo_inicial!.id_lancamento, v.motivo),
    onSuccess: () => {
      onFechar()
      return saldoMudou()
    },
  })
  return (
    <DialogoDeFormulario
      titulo="Corrigir o saldo inicial"
      descricao={
        <p>
          O lançamento de {formatarReais(conta.saldo_inicial!.valor)} é
          estornado e continua no Razão, com o motivo. Depois, lance o saldo
          inicial certo nesta mesma tela. Só dá enquanto o primeiro mês desta
          conta não foi fechado na Conciliação.
        </p>
      }
      onFechar={onFechar}
      devolverFoco={devolverFoco}
      bloqueado={estornar.isPending}
    >
      <FormShell<z.infer<typeof estornoCriarSchema>>
        schema={estornoCriarSchema}
        defaultValues={{ motivo: '' }}
        onSubmit={(v) => estornar.mutateAsync(v)}
      >
        {(form) => (
          <>
            <div>
              <label htmlFor={id} className="mb-1 block text-sm font-medium">
                Motivo da correção
              </label>
              <textarea
                id={id}
                rows={2}
                autoFocus
                className={classeAreaDeTexto}
                {...form.register('motivo')}
              />
              <ErroCampo mensagem={form.formState.errors.motivo?.message} />
            </div>
            <div className="flex flex-wrap justify-end gap-2 pt-1">
              <Button
                type="button"
                variant="outline"
                disabled={estornar.isPending}
                onClick={onFechar}
              >
                Cancelar
              </Button>
              <Button type="submit" disabled={estornar.isPending}>
                {estornar.isPending ? 'Estornando…' : 'Estornar para corrigir'}
              </Button>
            </div>
          </>
        )}
      </FormShell>
    </DialogoDeFormulario>
  )
}

/** O saldo inicial de uma conta financeira: lançar (uma vez), ver e corrigir. */
export function SaldoInicial({ conta }: { conta: ContaFinanceira }) {
  const [aberto, setAberto] = useState(false)
  const botao = useRef<HTMLButtonElement>(null)
  const lancado = conta.saldo_inicial
  const Dialogo = lancado ? Corrigir : Lancar
  const nome = `${conta.codigo_contabil} — ${conta.descricao_conta}`
  return (
    <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1">
      {lancado && (
        <p className="text-xs text-muted-foreground">
          Saldo inicial: {formatarReais(lancado.valor)} em{' '}
          {formatarData(lancado.data)}
        </p>
      )}
      <Button
        ref={botao}
        type="button"
        variant="outline"
        size="sm"
        aria-label={
          lancado
            ? `Corrigir saldo inicial: ${nome}`
            : `Lançar saldo inicial: ${nome}`
        }
        onClick={() => setAberto(true)}
      >
        {lancado ? 'Corrigir' : 'Lançar saldo inicial'}
      </Button>
      {aberto && (
        <Dialogo
          conta={conta}
          onFechar={() => setAberto(false)}
          devolverFoco={() => botao.current}
        />
      )}
    </div>
  )
}
