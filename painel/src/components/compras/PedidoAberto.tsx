import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check } from 'lucide-react'
import type { ReactNode } from 'react'
import { z } from 'zod'

import { DialogoDeFormulario } from '@/components/feedback/DialogoDeFormulario'
import { FormShell } from '@/components/forms/FormShell'
import { Button } from '@/components/ui/button'
import {
  listarFornecedores,
  listarPlanoContas,
  registrarCotacaoCompra,
  type SolicitacaoCompra,
} from '@/lib/api'
import { cargosEmTexto, faixaEmTexto, regraEmTexto } from '@/lib/alcadas'
import {
  assinaturasEmTexto,
  faltaSoConcluir,
  nomeECargo,
  oQueFalta,
  podeAprovarAgora,
} from '@/lib/compras'
import { formatarData, formatarDia } from '@/lib/datas'
import { formatarReais } from '@/lib/lugares-da-visao-geral'
import { cotacaoCompraCriarSchema } from '@/lib/schemas'
import { cn } from '@/lib/utils'

import { Assinaturas } from './Assinaturas'
import { CAMPO, Rotulado } from './campos'

function Dado({ nome, children }: { nome: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-muted-foreground">{nome}</dt>
      <dd className="min-w-0 [overflow-wrap:anywhere]">{children}</dd>
    </>
  )
}

function Passo({
  estado,
  quem,
  children,
}: {
  estado: 'ok' | 'falta' | 'nao'
  quem: string
  children: ReactNode
}) {
  return (
    <li className="flex items-start gap-2.5">
      <span
        aria-hidden="true"
        className={cn(
          'flex h-[22px] w-[22px] shrink-0 items-center justify-center rounded-full border-[1.5px]',
          estado === 'ok' &&
            'border-primary bg-primary text-primary-foreground',
          estado === 'falta' && 'border-ouro-texto bg-ouro-tinta',
          estado === 'nao' && 'border-input bg-secondary',
        )}
      >
        {estado === 'ok' && <Check className="h-3.5 w-3.5" strokeWidth={3} />}
      </span>
      <span className="min-w-0 [overflow-wrap:anywhere]">
        <strong>{quem}</strong>{' '}
        <span className="text-muted-foreground">{children}</span>
      </span>
    </li>
  )
}

function QuemAssina({ pedido: p }: { pedido: SolicitacaoCompra }) {
  const faltam = Math.max(0, (p.exigidas ?? 0) - p.aprovacoes.length)
  return (
    <ul className="flex flex-col gap-1.5">
      {p.aprovacoes.map((a, i) => (
        <Passo
          key={i}
          estado="ok"
          quem={nomeECargo(a.nome ?? 'Alguém', a.cargo)}
        >
          aprovou
          {a.data && ` em ${formatarData(a.data, { comHora: true })}`}
          {a.por_delegacao && ' (por delegação)'}
        </Passo>
      ))}
      {p.etapa === 'esperando' && p.alcada && faltam > 0 && (
        <Passo
          estado="falta"
          quem={p.posso_aprovar ? 'Você' : cargosEmTexto(p.alcada.cargos)}
        >
          falta aprovar
          {p.posso_aprovar &&
            p.alcada.cargos.length > 1 &&
            ` (assina quem for ${cargosEmTexto(p.alcada.cargos)}${faltam > 1 ? `; faltam ${faltam} pessoas diferentes` : ''})`}
        </Passo>
      )}
      {faltaSoConcluir(p) && p.alcada && (
        <Passo
          estado="falta"
          quem={p.posso_aprovar ? 'Você' : cargosEmTexto(p.alcada.cargos)}
        >
          falta concluir: as assinaturas já bastam para a faixa de agora
        </Passo>
      )}
      {p.etapa === 'esperando' && (
        <Passo
          estado="nao"
          quem={nomeECargo(
            p.nome_solicitante ?? 'Quem pediu',
            p.cargo_solicitante,
          )}
        >
          pediu a compra, por isso não pode aprovar
        </Passo>
      )}
    </ul>
  )
}

function NovaCotacao({ pedido }: { pedido: SolicitacaoCompra }) {
  const queryClient = useQueryClient()
  const { data: fornecedores } = useQuery({
    queryKey: ['fornecedores'],
    queryFn: listarFornecedores,
  })
  const cotar = useMutation({
    mutationFn: (v: z.infer<typeof cotacaoCompraCriarSchema>) =>
      registrarCotacaoCompra(pedido.id_solicitacao, v),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: ['solicitacoes-compra'] }),
  })
  return (
    <FormShell<z.infer<typeof cotacaoCompraCriarSchema>>
      // a cotação registrada entra na lista e o formulário volta em branco
      key={pedido.cotacoes.length}
      schema={cotacaoCompraCriarSchema}
      defaultValues={{ id_fornecedor: 0, valor: 0 }}
      onSubmit={(v) => cotar.mutateAsync(v)}
      className="v3-space-y-0 mt-2 grid items-start gap-2 sm:grid-cols-[minmax(0,1fr)_8rem_auto]"
    >
      {(form) => (
        <>
          <Rotulado
            rotulo="Fornecedor"
            erro={form.formState.errors.id_fornecedor?.message}
          >
            {(id) => (
              <select
                id={id}
                {...form.register('id_fornecedor')}
                className={CAMPO}
              >
                <option value="0">Escolha…</option>
                {(fornecedores ?? []).map((f) => (
                  <option key={f.id_fornecedor} value={f.id_fornecedor}>
                    {f.razao_social}
                  </option>
                ))}
              </select>
            )}
          </Rotulado>
          <Rotulado
            rotulo="Valor (R$)"
            erro={form.formState.errors.valor?.message}
          >
            {(id) => (
              <input
                id={id}
                type="number"
                step="0.01"
                {...form.register('valor')}
                className={CAMPO}
              />
            )}
          </Rotulado>
          <div className="sm:pt-6">
            <Button
              type="submit"
              variant="outline"
              className="min-h-11 sm:min-h-9"
              disabled={cotar.isPending}
            >
              {cotar.isPending ? 'Salvando…' : 'Adicionar cotação'}
            </Button>
          </div>
        </>
      )}
    </FormShell>
  )
}

/** O pedido inteiro, por cima do quadro: o porquê, a regra da alçada, quem já assinou e quem falta, as cotações (se houver) e os botões no fim. */
export function PedidoAberto({
  pedido: p,
  meuId,
  aprovando,
  erro,
  aoAprovar,
  aoReprovar,
  aoFechar,
  devolverFoco,
}: {
  pedido: SolicitacaoCompra
  meuId?: number
  aprovando: boolean
  erro?: string
  aoAprovar: () => void
  aoReprovar: () => void
  aoFechar: () => void
  devolverFoco: () => HTMLElement | null
}) {
  const { data: contas } = useQuery({
    queryKey: ['plano-contas'],
    queryFn: listarPlanoContas,
  })
  const conta = (contas ?? []).find((c) => c.id_conta === p.id_conta_contabil)
  const menor = p.cotacoes[0]?.valor
  const esperando = p.etapa === 'esperando'
  return (
    <DialogoDeFormulario
      titulo={p.descricao}
      descricao={
        <p>
          Pedido por{' '}
          {nomeECargo(
            p.nome_solicitante ?? 'não informado',
            p.cargo_solicitante,
          )}
          {p.data_solicitacao && ` em ${formatarData(p.data_solicitacao)}`}
        </p>
      }
      onFechar={aoFechar}
      bloqueado={aprovando}
      devolverFoco={devolverFoco}
    >
      <div className="flex flex-col gap-3 text-sm">
        <p className="font-titulo text-[21px] font-extrabold tabular-nums">
          {formatarReais(p.valor_estimado)}
        </p>
        <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1.5">
          {p.justificativa && <Dado nome="Por quê">{p.justificativa}</Dado>}
          {conta && (
            <Dado nome="Categoria">
              {conta.codigo_contabil} {conta.descricao_conta}
            </Dado>
          )}
          <Dado nome="Fornecedor">{p.fornecedor ?? 'Sem fornecedor'}</Dado>
          {p.alcada && (
            <Dado nome="Regra da alçada">
              {faixaEmTexto(p.alcada)}:{' '}
              {regraEmTexto(p.alcada.cargos, p.alcada.exige_dupla_assinatura)}
              {p.alcada.exige_dupla_assinatura
                ? ' (dupla assinatura)'
                : ' (uma assinatura)'}
            </Dado>
          )}
          {p.titulo && (
            <Dado nome="Título">
              nº {p.titulo.id_titulo} · {p.titulo.situacao}
              {p.titulo.vencimento &&
                ` · vence ${formatarDia(p.titulo.vencimento)}`}
              {p.titulo.pago_em &&
                ` · pago em ${formatarData(p.titulo.pago_em)}`}
            </Dado>
          )}
        </dl>
        {(!esperando ||
          !p.alcada ||
          p.falta_quem_assine ||
          p.faltam_cotacoes > 0) && (
          <p
            className={cn(
              'font-semibold',
              esperando ? 'text-ouro-texto' : 'text-muted-foreground',
            )}
          >
            {oQueFalta(p, meuId)}
          </p>
        )}
        {(esperando || p.aprovacoes.length > 0) && (
          <section
            aria-label="Assinaturas"
            className="flex flex-col gap-2 border-t border-border pt-3"
          >
            <div className="flex flex-wrap items-center gap-3">
              <h3 className="font-bold">Assinaturas</h3>
              {p.exigidas !== null && (
                <Assinaturas
                  dadas={p.aprovacoes.length}
                  exigidas={p.exigidas}
                  texto={assinaturasEmTexto(p)}
                  className="w-[60px]"
                />
              )}
            </div>
            <QuemAssina pedido={p} />
          </section>
        )}
        {(esperando || p.cotacoes.length > 0) && (
          <section
            aria-label="Cotações"
            className="border-t border-border pt-3"
          >
            <h3 className="font-bold">
              Cotações
              {p.faltam_cotacoes === 0 &&
                p.cotacoes.length === 0 &&
                ' (opcional)'}
            </h3>
            {p.cotacoes.length === 0 ? (
              <p className="text-muted-foreground">Nenhuma cotação.</p>
            ) : (
              <ul className="mt-1">
                {p.cotacoes.map((c) => (
                  <li
                    key={c.id_cotacao}
                    className="flex justify-between gap-2 py-1"
                  >
                    <span className="min-w-0 [overflow-wrap:anywhere]">
                      {c.fornecedor ?? 'Fornecedor'}
                      {p.cotacoes.length > 1 && c.valor === menor && (
                        <strong className="text-[12.5px] text-verde-texto">
                          {' '}
                          · a menor
                        </strong>
                      )}
                    </span>
                    <strong className="tabular-nums">
                      {formatarReais(c.valor)}
                    </strong>
                  </li>
                ))}
              </ul>
            )}
            {esperando && <NovaCotacao pedido={p} />}
          </section>
        )}
        {erro && (
          <p role="alert" className="font-semibold text-destructive">
            {erro}
          </p>
        )}
        <div className="flex flex-wrap gap-2.5 border-t border-border pt-3">
          {podeAprovarAgora(p) && (
            <Button
              type="button"
              className="min-h-11"
              disabled={aprovando}
              onClick={aoAprovar}
            >
              <Check aria-hidden="true" />
              {aprovando ? 'Aprovando…' : 'Aprovar'}
            </Button>
          )}
          {esperando && (
            <Button
              type="button"
              variant="outline"
              className="min-h-11"
              disabled={aprovando}
              onClick={aoReprovar}
            >
              Reprovar…
            </Button>
          )}
          <Button
            type="button"
            variant="outline"
            className="ml-auto min-h-11"
            disabled={aprovando}
            onClick={aoFechar}
          >
            Fechar
          </Button>
        </div>
      </div>
    </DialogoDeFormulario>
  )
}
