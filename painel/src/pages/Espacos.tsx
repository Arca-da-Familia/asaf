import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { z } from 'zod'

import { Paginador } from '@/components/data/Paginador'
import { ConfirmDialog } from '@/components/feedback/ConfirmDialog'
import { ErroCampo, FormShell } from '@/components/forms/FormShell'
import { PageHeader } from '@/components/layout/PageHeader'
import { Abas } from '@/components/ui/abas'
import { Button } from '@/components/ui/button'
import {
  aprovarReserva,
  cancelarReserva,
  criarBloqueioEspaco,
  criarEspaco,
  criarIsencaoTaxaEspaco,
  criarReservaEspaco,
  criarReservaRecorrente,
  editarReservaEspaco,
  exportarReservasEspaco,
  listarAssociados,
  listarBloqueiosEspaco,
  listarEspacos,
  listarIsencoesTaxaEspaco,
  listarOpcoesCatalogo,
  listarPlanoContas,
  listarReservasEspacoPagina,
  marcarNaoCompareceu,
  obterAssociado,
  obterChecklistReserva,
  obterOcupacaoMapaCalorEspacos,
  recusarReserva,
  registrarDevolucaoEspaco,
  registrarRetiradaEspaco,
  type Espaco,
  type ReservaEspaco,
} from '@/lib/api'
import { formatarData, paraDataHoraLocalInput } from '@/lib/datas'
import {
  bloqueioEspacoCriarSchema,
  devolucaoEspacoSchema,
  espacoCriarSchema,
  isencaoTaxaCriarSchema,
  reservaEspacoCriarSchema,
  reservaEspacoEditarSchema,
  reservaRecorrenteCriarSchema,
  retiradaEspacoSchema,
} from '@/lib/schemas'
import { usePaginaLocal } from '@/lib/pagina-local'
import { simplificar } from '@/lib/texto'
import { useMe } from '@/lib/use-me'

// v9.2c: quantas por página (o servidor pagina: app/paginacao.py)
const POR_PAGINA_RESERVAS = 20

// v4.3 (FASE 4) - Reserva de espaço: fluxo instantâneo ou aprovação manual (por espaço),
// conflito de horário reaproveitando o motor de agenda (v4.0) - a garantia real sob concorrência
// é uma EXCLUDE constraint no Postgres, o painel só mostra a mensagem de erro quando ela dispara.
function formatarReais(valor: number): string {
  return new Intl.NumberFormat('pt-BR', {
    style: 'currency',
    currency: 'BRL',
  }).format(valor)
}

function formatarDataHora(iso: string): string {
  return formatarData(iso, { comHora: true })
}

function FormularioEspaco({
  onCancelar,
  aoCriar,
}: {
  onCancelar: () => void
  /** v9.3d: o número do espaço recém-cadastrado (a lista vai à página onde ele está) */
  aoCriar?: (idEspaco: number) => void
}) {
  const queryClient = useQueryClient()
  const { data: tipos } = useQuery({
    queryKey: ['opcoes-catalogo', 'tipo_espaco'],
    queryFn: () => listarOpcoesCatalogo('tipo_espaco'),
  })
  const { data: contas } = useQuery({
    queryKey: ['plano-contas'],
    queryFn: listarPlanoContas,
  })
  const contasReceita = (contas ?? []).filter(
    (c) => c.tipo === 'Receita' && !c.sintetica,
  )

  const criar = useMutation({
    mutationFn: (v: z.infer<typeof espacoCriarSchema>) => criarEspaco(v),
    onSuccess: (criado) => {
      queryClient.invalidateQueries({ queryKey: ['espacos'] })
      aoCriar?.(criado.id_espaco)
      onCancelar()
    },
  })

  return (
    <FormShell<z.infer<typeof espacoCriarSchema>>
      schema={espacoCriarSchema}
      defaultValues={{
        nome: '',
        tipo: '',
        exige_aprovacao: false,
        isento_para_associado_adimplente: true,
        prazo_cancelamento_horas: 24,
      }}
      onSubmit={(v) => criar.mutateAsync(v)}
      className="mb-4 grid gap-2 rounded-md border border-border p-3 sm:grid-cols-2"
    >
      {(form) => (
        <>
          <div>
            <input
              {...form.register('nome')}
              placeholder="Nome do espaço"
              className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
            />
            <ErroCampo mensagem={form.formState.errors.nome?.message} />
          </div>
          <div>
            <select
              {...form.register('tipo')}
              className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
            >
              <option value="">Tipo…</option>
              {(tipos ?? []).map((o) => (
                <option key={o.codigo} value={o.codigo}>
                  {o.rotulo}
                </option>
              ))}
            </select>
            <ErroCampo mensagem={form.formState.errors.tipo?.message} />
          </div>
          <div>
            <input
              type="number"
              {...form.register('capacidade')}
              placeholder="Capacidade"
              className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
            />
          </div>
          <div>
            <input
              type="number"
              step="0.01"
              {...form.register('valor_reserva')}
              placeholder="Valor da reserva (R$, opcional)"
              className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
            />
          </div>
          <div>
            <select
              {...form.register('id_conta_contabil_receita')}
              className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
            >
              <option value="">Conta de receita (se onerosa)…</option>
              {contasReceita.map((c) => (
                <option key={c.id_conta} value={c.id_conta}>
                  {c.codigo_contabil} — {c.descricao_conta}
                </option>
              ))}
            </select>
          </div>
          <div>
            <input
              type="number"
              {...form.register('prazo_cancelamento_horas')}
              placeholder="Prazo de cancelamento (horas)"
              className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
            />
          </div>
          <div>
            <input
              type="number"
              step="0.01"
              {...form.register('taxa_cancelamento_tardio')}
              placeholder="Taxa de cancelamento tardio (R$)"
              className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
            />
          </div>
          <div>
            <input
              type="number"
              {...form.register('limite_no_show_bloqueio')}
              placeholder="Bloquear após N faltas (opcional)"
              className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-muted-foreground">
              % de reembolso no cancelamento (em branco = usar padrão do
              sistema)
            </label>
            <input
              type="number"
              step="0.01"
              min={0}
              max={100}
              {...form.register('percentual_reembolso_cancelamento', {
                // '' -> undefined ANTES da validação (mesmo cuidado 0-vs-não-informado do
                // elegibilidadeConfigSchema, em Eventos.tsx): 0% reembolso é uma configuração
                // real e bem diferente de "não sobrescrever, usar o padrão do sistema".
                setValueAs: (v) => (v === '' ? undefined : Number(v)),
              })}
              placeholder="% de reembolso (opcional)"
              className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
            />
            <ErroCampo
              mensagem={
                form.formState.errors.percentual_reembolso_cancelamento?.message
              }
            />
          </div>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" {...form.register('exige_aprovacao')} />
            Exige aprovação manual (senão, instantânea)
          </label>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              {...form.register('isento_para_associado_adimplente')}
            />
            Isento para associado adimplente
          </label>
          <div className="flex gap-2 sm:col-span-2">
            <Button type="submit" size="sm" disabled={criar.isPending}>
              {criar.isPending ? 'Salvando…' : 'Cadastrar espaço'}
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={onCancelar}
            >
              Cancelar
            </Button>
          </div>
        </>
      )}
    </FormShell>
  )
}

function PainelChecklist({ idReserva }: { idReserva: number }) {
  const queryClient = useQueryClient()
  const { data: checklist } = useQuery({
    queryKey: ['checklist-reserva', idReserva],
    queryFn: () => obterChecklistReserva(idReserva),
  })

  const retirada = useMutation({
    mutationFn: (v: z.infer<typeof retiradaEspacoSchema>) =>
      registrarRetiradaEspaco(idReserva, v.condicao_retirada),
    onSuccess: () =>
      queryClient.invalidateQueries({
        queryKey: ['checklist-reserva', idReserva],
      }),
  })
  const devolucao = useMutation({
    mutationFn: (v: z.infer<typeof devolucaoEspacoSchema>) =>
      registrarDevolucaoEspaco(idReserva, v),
    onSuccess: () => {
      queryClient.invalidateQueries({
        queryKey: ['checklist-reserva', idReserva],
      })
      queryClient.invalidateQueries({ queryKey: ['reservas-espaco'] })
    },
  })

  return (
    <div className="mt-2 rounded-md border border-border bg-muted/10 p-2 text-xs">
      {!checklist?.data_retirada && (
        <FormShell<z.infer<typeof retiradaEspacoSchema>>
          schema={retiradaEspacoSchema}
          defaultValues={{ condicao_retirada: '' }}
          onSubmit={(v) => retirada.mutateAsync(v)}
          className="flex flex-wrap items-end gap-2"
        >
          {(form) => (
            <>
              <div className="flex-1">
                <input
                  {...form.register('condicao_retirada')}
                  placeholder="Condição na retirada"
                  className="h-8 w-full rounded-md border border-input bg-background px-2 text-xs"
                />
              </div>
              <Button type="submit" size="sm" disabled={retirada.isPending}>
                Registrar retirada
              </Button>
            </>
          )}
        </FormShell>
      )}
      {checklist?.data_retirada && !checklist?.data_devolucao && (
        <FormShell<z.infer<typeof devolucaoEspacoSchema>>
          schema={devolucaoEspacoSchema}
          defaultValues={{ condicao_devolucao: '', houve_avaria: false }}
          onSubmit={(v) => devolucao.mutateAsync(v)}
          className="flex flex-wrap items-end gap-2"
        >
          {(form) => (
            <>
              <div className="flex-1">
                <input
                  {...form.register('condicao_devolucao')}
                  placeholder="Condição na devolução"
                  className="h-8 w-full rounded-md border border-input bg-background px-2 text-xs"
                />
              </div>
              <label className="flex items-center gap-1">
                <input type="checkbox" {...form.register('houve_avaria')} />
                Houve avaria
              </label>
              <input
                {...form.register('descricao_avaria')}
                placeholder="Descrição da avaria"
                className="h-8 rounded-md border border-input bg-background px-2 text-xs"
              />
              <Button type="submit" size="sm" disabled={devolucao.isPending}>
                Registrar devolução
              </Button>
            </>
          )}
        </FormShell>
      )}
      {checklist?.data_devolucao && (
        <p>
          Devolvido em {formatarDataHora(checklist.data_devolucao)}
          {checklist.houve_avaria && ` — avaria: ${checklist.descricao_avaria}`}
        </p>
      )}
    </div>
  )
}

// Status do motor de reserva (ver app/routers/reservas_espaco.py).
const STATUS_RESERVA = [
  'SOLICITADA',
  'CONFIRMADA',
  'RECUSADA',
  'CANCELADA',
  'CONCLUIDA',
  'NAO_COMPARECEU',
] as const

function SecaoReservas({ espaco }: { espaco: Espaco }) {
  const queryClient = useQueryClient()
  const { data: me } = useMe()
  const podeExportar =
    me?.permissoes.includes('exportar_reservas_espaco') ?? false
  const [mostrarForm, setMostrarForm] = useState(false)
  const [mostrarFormRecorrente, setMostrarFormRecorrente] = useState(false)
  const [checklistAberto, setChecklistAberto] = useState<number | null>(null)
  const [editandoAberto, setEditandoAberto] = useState<number | null>(null)
  // v4.10 - filtros novos (status, intervalo de data pelo início da própria reserva).
  const [statusFiltro, setStatusFiltro] = useState('')
  const [dataInicioFiltro, setDataInicioFiltro] = useState('')
  const [dataFimFiltro, setDataFimFiltro] = useState('')
  // v9.2c: as reservas do espaço vêm do servidor de 20 em 20 (a mais recente primeiro); filtro novo volta à 1ª página
  const [paginaReservas, setPaginaReservas] = useState(1)
  const filtrosDasReservas = [
    statusFiltro,
    dataInicioFiltro,
    dataFimFiltro,
  ].join('|')
  const [filtrosVistos, setFiltrosVistos] = useState(filtrosDasReservas)
  if (filtrosVistos !== filtrosDasReservas) {
    setFiltrosVistos(filtrosDasReservas)
    setPaginaReservas(1)
  }
  const { data: paginaDeReservas } = useQuery({
    queryKey: [
      'reservas-espaco',
      espaco.id_espaco,
      statusFiltro,
      dataInicioFiltro,
      dataFimFiltro,
      paginaReservas,
    ],
    queryFn: () =>
      listarReservasEspacoPagina(
        {
          idEspaco: espaco.id_espaco,
          status: statusFiltro || undefined,
          dataInicio: dataInicioFiltro
            ? `${dataInicioFiltro}T00:00:00`
            : undefined,
          dataFim: dataFimFiltro ? `${dataFimFiltro}T23:59:59` : undefined,
        },
        paginaReservas,
        POR_PAGINA_RESERVAS,
      ),
    placeholderData: keepPreviousData,
  })
  const reservas = paginaDeReservas?.itens
  const { data: associados } = useQuery({
    queryKey: ['associados'],
    queryFn: listarAssociados,
  })

  const [resultadoExportacao, setResultadoExportacao] = useState<
    ReservaEspaco[] | null
  >(null)
  const exportar = useMutation({
    mutationFn: () =>
      exportarReservasEspaco({
        idEspaco: espaco.id_espaco,
        status: statusFiltro || undefined,
        dataInicio: dataInicioFiltro
          ? `${dataInicioFiltro}T00:00:00`
          : undefined,
        dataFim: dataFimFiltro ? `${dataFimFiltro}T23:59:59` : undefined,
      }),
    onSuccess: setResultadoExportacao,
  })

  function invalidar() {
    queryClient.invalidateQueries({
      queryKey: ['reservas-espaco', espaco.id_espaco],
    })
  }

  const editar = useMutation({
    mutationFn: ({
      id,
      dados,
    }: {
      id: number
      dados: z.infer<typeof reservaEspacoEditarSchema>
    }) => editarReservaEspaco(id, dados),
    onSuccess: () => {
      invalidar()
      setEditandoAberto(null)
    },
  })

  const criar = useMutation({
    mutationFn: (v: z.infer<typeof reservaEspacoCriarSchema>) =>
      criarReservaEspaco({ ...v, id_espaco: espaco.id_espaco }),
    onSuccess: () => {
      invalidar()
      setMostrarForm(false)
    },
  })
  const criarRecorrente = useMutation({
    mutationFn: (v: z.infer<typeof reservaRecorrenteCriarSchema>) =>
      criarReservaRecorrente({ ...v, id_espaco: espaco.id_espaco }),
    onSuccess: () => {
      invalidar()
      setMostrarFormRecorrente(false)
    },
  })
  const aprovar = useMutation({
    mutationFn: aprovarReserva,
    onSuccess: invalidar,
  })
  const recusar = useMutation({
    mutationFn: ({ id, motivo }: { id: number; motivo: string }) =>
      recusarReserva(id, motivo),
    onSuccess: invalidar,
  })
  // v4.9 - cancelar uma reserva paga pode gerar reembolso de verdade agora: guardamos o
  // resultado por reserva (não só o último) pra mostrar o aviso na linha certa da lista.
  const [reembolsosRecentes, setReembolsosRecentes] = useState<
    Record<number, { id_titulo: number; valor: number } | null>
  >({})
  const [taxasRecentes, setTaxasRecentes] = useState<
    Record<number, { id_titulo: number; valor: number } | null>
  >({})
  const [avisosRecentes, setAvisosRecentes] = useState<
    Record<number, string | null>
  >({})
  const [canceladaPelaAsaf, setCanceladaPelaAsaf] = useState<number | null>(
    null,
  )
  const cancelar = useMutation({
    mutationFn: (v: { id: number; motivo: string; pelaAsaf?: boolean }) =>
      cancelarReserva(v.id, v.motivo, v.pelaAsaf),
    onSettled: () => setCanceladaPelaAsaf(null),
    onSuccess: (r, variaveis) => {
      invalidar()
      setAvisosRecentes((s) => ({ ...s, [variaveis.id]: r.aviso ?? null }))
      setReembolsosRecentes((s) => ({ ...s, [variaveis.id]: r.reembolso }))
      setTaxasRecentes((s) => ({ ...s, [variaveis.id]: r.taxa ?? null }))
    },
  })
  const naoCompareceu = useMutation({
    mutationFn: marcarNaoCompareceu,
    onSuccess: invalidar,
  })
  // a recusa do servidor (aprovar, recusar, cancelar, "não compareceu" antes da hora) aparece no alto da lista: antes o clique parecia não fazer nada
  const erroDeAcao = [aprovar, recusar, cancelar, naoCompareceu].find(
    (m) => m.isError,
  )?.error as Error | undefined

  return (
    <div>
      <div className="mb-2 flex items-center justify-between">
        <h3 className="text-sm font-semibold">Reservas</h3>
        <div className="flex gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => setMostrarForm((v) => !v)}
          >
            {mostrarForm ? 'Cancelar' : 'Nova reserva'}
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => setMostrarFormRecorrente((v) => !v)}
          >
            {mostrarFormRecorrente ? 'Cancelar' : 'Reserva recorrente'}
          </Button>
          {podeExportar && (
            <Button
              variant="outline"
              size="sm"
              disabled={exportar.isPending}
              onClick={() => exportar.mutate()}
            >
              {exportar.isPending ? 'Exportando…' : 'Exportar'}
            </Button>
          )}
        </div>
      </div>
      {erroDeAcao && (
        <p role="alert" className="mb-2 text-sm text-destructive">
          {erroDeAcao.message}
        </p>
      )}
      <div className="mb-3 flex flex-wrap items-end gap-2">
        <div>
          <label className="mb-1 block text-xs text-muted-foreground">
            Situação
          </label>
          <select
            value={statusFiltro}
            onChange={(e) => setStatusFiltro(e.target.value)}
            className="h-9 rounded-md border border-input bg-background px-3 text-sm"
          >
            <option value="">Todas as situações</option>
            {STATUS_RESERVA.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className="mb-1 block text-xs text-muted-foreground">De</label>
          <input
            type="date"
            value={dataInicioFiltro}
            onChange={(e) => setDataInicioFiltro(e.target.value)}
            className="h-9 rounded-md border border-input bg-background px-3 text-sm"
          />
        </div>
        <div>
          <label className="mb-1 block text-xs text-muted-foreground">
            Até
          </label>
          <input
            type="date"
            value={dataFimFiltro}
            onChange={(e) => setDataFimFiltro(e.target.value)}
            className="h-9 rounded-md border border-input bg-background px-3 text-sm"
          />
        </div>
      </div>
      {exportar.isError && (
        <p className="mb-2 text-sm text-destructive">
          {(exportar.error as Error).message}
        </p>
      )}
      {resultadoExportacao && (
        <div
          role="region"
          aria-label="Reservas"
          tabIndex={0}
          className="mb-3 relative overflow-x-auto rounded-md border border-border"
        >
          <table className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/50">
                <th className="px-3 py-2 font-medium">Início</th>
                <th className="px-3 py-2 font-medium">Fim</th>
                <th className="px-3 py-2 font-medium">Finalidade</th>
                <th className="px-3 py-2 font-medium">Situação</th>
              </tr>
            </thead>
            <tbody>
              {resultadoExportacao.map((r) => (
                <tr
                  key={r.id_reserva}
                  className="border-b border-border last:border-0"
                >
                  <td className="px-3 py-2">
                    {formatarDataHora(r.data_hora_inicio)}
                  </td>
                  <td className="px-3 py-2">
                    {formatarDataHora(r.data_hora_fim)}
                  </td>
                  <td className="px-3 py-2">{r.finalidade}</td>
                  <td className="px-3 py-2">{r.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {resultadoExportacao.length === 0 && (
            <p className="p-3 text-sm text-muted-foreground">
              Nenhuma linha no resultado.
            </p>
          )}
        </div>
      )}
      {mostrarForm && (
        <FormShell<z.infer<typeof reservaEspacoCriarSchema>>
          schema={reservaEspacoCriarSchema}
          defaultValues={{
            id_associado_solicitante: 0,
            data_hora_inicio: '',
            data_hora_fim: '',
            finalidade: '',
          }}
          onSubmit={(v) => criar.mutateAsync(v)}
          className="mb-3 flex flex-wrap items-end gap-2 rounded-md border border-border p-2"
        >
          {(form) => (
            <>
              <select
                {...form.register('id_associado_solicitante')}
                className="h-9 rounded-md border border-input bg-background px-3 text-sm"
              >
                <option value="0">Solicitante…</option>
                {(associados ?? []).map((a) => (
                  <option key={a.id_associado} value={a.id_associado}>
                    {a.nome_completo}
                  </option>
                ))}
              </select>
              <input
                type="datetime-local"
                {...form.register('data_hora_inicio')}
                className="h-9 rounded-md border border-input bg-background px-3 text-sm"
              />
              <input
                type="datetime-local"
                {...form.register('data_hora_fim')}
                className="h-9 rounded-md border border-input bg-background px-3 text-sm"
              />
              <div className="flex-1">
                <input
                  {...form.register('finalidade')}
                  placeholder="Finalidade"
                  className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
                />
                <ErroCampo
                  mensagem={form.formState.errors.finalidade?.message}
                />
              </div>
              <Button type="submit" size="sm" disabled={criar.isPending}>
                Reservar
              </Button>
            </>
          )}
        </FormShell>
      )}
      {mostrarFormRecorrente && (
        <FormShell<z.infer<typeof reservaRecorrenteCriarSchema>>
          schema={reservaRecorrenteCriarSchema}
          defaultValues={{
            id_associado_solicitante: 0,
            data_hora_inicio: '',
            data_hora_fim: '',
            finalidade: '',
            quantidade_semanas: 4,
          }}
          onSubmit={(v) => criarRecorrente.mutateAsync(v)}
          className="mb-3 flex flex-wrap items-end gap-2 rounded-md border border-border p-2"
        >
          {(form) => (
            <>
              <select
                {...form.register('id_associado_solicitante')}
                className="h-9 rounded-md border border-input bg-background px-3 text-sm"
              >
                <option value="0">Solicitante…</option>
                {(associados ?? []).map((a) => (
                  <option key={a.id_associado} value={a.id_associado}>
                    {a.nome_completo}
                  </option>
                ))}
              </select>
              <input
                type="datetime-local"
                {...form.register('data_hora_inicio')}
                className="h-9 rounded-md border border-input bg-background px-3 text-sm"
              />
              <input
                type="datetime-local"
                {...form.register('data_hora_fim')}
                className="h-9 rounded-md border border-input bg-background px-3 text-sm"
              />
              <input
                type="number"
                {...form.register('quantidade_semanas')}
                placeholder="Semanas"
                className="h-9 w-24 rounded-md border border-input bg-background px-3 text-sm"
              />
              <div className="flex-1">
                <input
                  {...form.register('finalidade')}
                  placeholder="Finalidade"
                  className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
                />
              </div>
              <Button
                type="submit"
                size="sm"
                disabled={criarRecorrente.isPending}
              >
                Criar série
              </Button>
            </>
          )}
        </FormShell>
      )}
      {criarRecorrente.data && (
        <div className="mb-3 v3-space-y-1 rounded-md border border-border p-2 text-xs">
          {criarRecorrente.data.ocorrencias.map((o) => (
            <p
              key={o.ocorrencia}
              className={
                o.sucesso
                  ? 'text-green-700 dark:text-green-400'
                  : 'text-destructive'
              }
            >
              Semana {o.ocorrencia} ({formatarDataHora(o.data_hora_inicio)}):{' '}
              {o.sucesso ? 'reservada' : o.erro}
            </p>
          ))}
        </div>
      )}
      <div className="v3-space-y-2">
        {(reservas ?? []).map((r) => (
          <div
            key={r.id_reserva}
            className="rounded-md border border-border p-2 text-sm"
          >
            <div className="flex items-center justify-between">
              <span>
                {formatarDataHora(r.data_hora_inicio)} — {r.finalidade}
              </span>
              <span
                className={
                  r.status === 'CONFIRMADA'
                    ? 'text-green-700 dark:text-green-400'
                    : r.status === 'CANCELADA' ||
                        r.status === 'RECUSADA' ||
                        r.status === 'NAO_COMPARECEU'
                      ? 'text-destructive'
                      : 'text-muted-foreground'
                }
              >
                {r.status}
              </span>
            </div>
            {r.id_titulo_cobranca && (
              <p className="text-xs text-muted-foreground">
                Cobrança gerada (título #{r.id_titulo_cobranca})
              </p>
            )}
            <div className="mt-1 flex flex-wrap gap-2">
              {r.status === 'SOLICITADA' && (
                <>
                  <Button
                    size="sm"
                    onClick={() => aprovar.mutate(r.id_reserva)}
                  >
                    Aprovar
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() =>
                      recusar.mutate({
                        id: r.id_reserva,
                        motivo: 'Recusada pela administração.',
                      })
                    }
                  >
                    Recusar
                  </Button>
                </>
              )}
              {r.status === 'CONFIRMADA' && (
                <>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() =>
                      cancelar.mutate({
                        id: r.id_reserva,
                        motivo: 'Cancelada pelo solicitante.',
                      })
                    }
                  >
                    Cancelar
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => setCanceladaPelaAsaf(r.id_reserva)}
                  >
                    Cancelamento da ASAF
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => naoCompareceu.mutate(r.id_reserva)}
                  >
                    Não compareceu
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() =>
                      setChecklistAberto((v) =>
                        v === r.id_reserva ? null : r.id_reserva,
                      )
                    }
                  >
                    Checklist
                  </Button>
                </>
              )}
              {/* v4.10 - edição da própria reserva só é aceita pelo backend em
                  SOLICITADA/CONFIRMADA (400 fora disso). */}
              {(r.status === 'SOLICITADA' || r.status === 'CONFIRMADA') && (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() =>
                    setEditandoAberto((v) =>
                      v === r.id_reserva ? null : r.id_reserva,
                    )
                  }
                >
                  {editandoAberto === r.id_reserva ? 'Fechar edição' : 'Editar'}
                </Button>
              )}
            </div>
            {editandoAberto === r.id_reserva && (
              <FormShell<z.infer<typeof reservaEspacoEditarSchema>>
                schema={reservaEspacoEditarSchema}
                defaultValues={{
                  data_hora_inicio: paraDataHoraLocalInput(r.data_hora_inicio),
                  data_hora_fim: paraDataHoraLocalInput(r.data_hora_fim),
                  finalidade: r.finalidade,
                }}
                onSubmit={(v) =>
                  editar.mutateAsync({ id: r.id_reserva, dados: v })
                }
                className="mt-2 flex flex-wrap items-end gap-2 rounded-md border border-border p-2"
              >
                {(form) => (
                  <>
                    <input
                      type="datetime-local"
                      {...form.register('data_hora_inicio')}
                      className="h-9 rounded-md border border-input bg-background px-3 text-sm"
                    />
                    <input
                      type="datetime-local"
                      {...form.register('data_hora_fim')}
                      className="h-9 rounded-md border border-input bg-background px-3 text-sm"
                    />
                    <div className="flex-1">
                      <input
                        {...form.register('finalidade')}
                        placeholder="Finalidade"
                        className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
                      />
                      <ErroCampo
                        mensagem={form.formState.errors.finalidade?.message}
                      />
                    </div>
                    <Button type="submit" size="sm" disabled={editar.isPending}>
                      {editar.isPending ? 'Salvando…' : 'Salvar'}
                    </Button>
                  </>
                )}
              </FormShell>
            )}
            {checklistAberto === r.id_reserva && (
              <PainelChecklist idReserva={r.id_reserva} />
            )}
            {taxasRecentes[r.id_reserva] && (
              <p className="mt-1 rounded-md border border-destructive/30 bg-destructive/5 p-2 text-xs">
                Taxa de cancelamento tardio:{' '}
                {formatarReais(taxasRecentes[r.id_reserva]!.valor)} — título a
                receber #{taxasRecentes[r.id_reserva]!.id_titulo}, cobrado
                porque o cancelamento foi fora do prazo. Veja em{' '}
                <Link to="/financeiro/titulos" className="underline">
                  Financeiro &gt; Títulos
                </Link>
                .
              </p>
            )}
            {avisosRecentes[r.id_reserva] && (
              <p className="mt-1 rounded-md border border-destructive/30 bg-destructive/5 p-2 text-xs">
                {avisosRecentes[r.id_reserva]}
              </p>
            )}
            {reembolsosRecentes[r.id_reserva] && (
              <p className="mt-1 rounded-md border border-primary/30 bg-primary/5 p-2 text-xs">
                Reembolso gerado:{' '}
                {formatarReais(reembolsosRecentes[r.id_reserva]!.valor)} —
                título a pagar #{reembolsosRecentes[r.id_reserva]!.id_titulo}.
                Dar baixa em{' '}
                <Link to="/financeiro/titulos" className="underline">
                  Financeiro &gt; Títulos
                </Link>
                .
              </p>
            )}
          </div>
        ))}
        {(reservas ?? []).length === 0 && (
          <p className="text-sm text-muted-foreground">
            Nenhuma reserva para este espaço.
          </p>
        )}
      </div>
      <Paginador
        rotulo="Páginas das reservas"
        pagina={paginaReservas}
        porPagina={POR_PAGINA_RESERVAS}
        total={paginaDeReservas?.total ?? 0}
        aoMudar={setPaginaReservas}
      />
      {canceladaPelaAsaf !== null && (
        <ConfirmDialog
          aberto
          onAbertoChange={(aberto) => {
            if (!aberto) setCanceladaPelaAsaf(null)
          }}
          titulo="A ASAF está cancelando esta reserva?"
          descricao="Use quando quem desiste é a ASAF, e não quem reservou: a pessoa recebe de volta tudo o que já pagou, não paga taxa, e o que faltava deixa de ser cobrado."
          rotuloConfirmar="Cancelar e devolver tudo"
          onConfirmar={() =>
            cancelar.mutate({
              id: canceladaPelaAsaf,
              motivo: 'Cancelada pela ASAF.',
              pelaAsaf: true,
            })
          }
          carregando={cancelar.isPending}
        />
      )}
    </div>
  )
}

function SecaoBloqueios({ idEspaco }: { idEspaco: number }) {
  const queryClient = useQueryClient()
  const [mostrarForm, setMostrarForm] = useState(false)
  const { data: bloqueios } = useQuery({
    queryKey: ['bloqueios-espaco', idEspaco],
    queryFn: () => listarBloqueiosEspaco(idEspaco),
  })
  const { data: motivos } = useQuery({
    queryKey: ['opcoes-catalogo', 'motivo_bloqueio_espaco'],
    queryFn: () => listarOpcoesCatalogo('motivo_bloqueio_espaco'),
  })

  const criar = useMutation({
    mutationFn: (v: z.infer<typeof bloqueioEspacoCriarSchema>) =>
      criarBloqueioEspaco(idEspaco, v),
    onSuccess: () => {
      queryClient.invalidateQueries({
        queryKey: ['bloqueios-espaco', idEspaco],
      })
      setMostrarForm(false)
    },
  })

  return (
    <div>
      <div className="mb-2 flex items-center justify-between">
        <h3 className="text-sm font-semibold">Bloqueios</h3>
        <Button
          variant="outline"
          size="sm"
          onClick={() => setMostrarForm((v) => !v)}
        >
          {mostrarForm ? 'Cancelar' : 'Novo bloqueio'}
        </Button>
      </div>
      {mostrarForm && (
        <FormShell<z.infer<typeof bloqueioEspacoCriarSchema>>
          schema={bloqueioEspacoCriarSchema}
          defaultValues={{
            data_hora_inicio: '',
            data_hora_fim: '',
            motivo: '',
          }}
          onSubmit={(v) => criar.mutateAsync(v)}
          className="mb-3 flex flex-wrap items-end gap-2 rounded-md border border-border p-2"
        >
          {(form) => (
            <>
              <input
                type="datetime-local"
                {...form.register('data_hora_inicio')}
                className="h-9 rounded-md border border-input bg-background px-3 text-sm"
              />
              <input
                type="datetime-local"
                {...form.register('data_hora_fim')}
                className="h-9 rounded-md border border-input bg-background px-3 text-sm"
              />
              <select
                {...form.register('motivo')}
                className="h-9 rounded-md border border-input bg-background px-3 text-sm"
              >
                <option value="">Motivo…</option>
                {(motivos ?? []).map((o) => (
                  <option key={o.codigo} value={o.codigo}>
                    {o.rotulo}
                  </option>
                ))}
              </select>
              <Button type="submit" size="sm" disabled={criar.isPending}>
                Bloquear
              </Button>
            </>
          )}
        </FormShell>
      )}
      <div className="v3-space-y-1">
        {(bloqueios ?? []).map((b) => (
          <div
            key={b.id_bloqueio}
            className="rounded-md border border-border p-2 text-xs"
          >
            {formatarDataHora(b.data_hora_inicio)} —{' '}
            {formatarDataHora(b.data_hora_fim)} · {b.motivo}
          </div>
        ))}
        {(bloqueios ?? []).length === 0 && (
          <p className="text-xs text-muted-foreground">
            Nenhum bloqueio registrado.
          </p>
        )}
      </div>
    </div>
  )
}

// v4.9 - isenção justificada de taxa de reserva (mesmo motor genérico usado por Eventos.tsx):
// vale pra qualquer reserva futura da mesma pessoa neste espaço, não só uma reserva já existente.
function SecaoIsencoesEspaco({ idEspaco }: { idEspaco: number }) {
  const { data: me } = useMe()
  const podeGerenciar = me?.permissoes.includes('projetos') ?? false
  const queryClient = useQueryClient()
  const { data: associados } = useQuery({
    queryKey: ['associados'],
    queryFn: listarAssociados,
    enabled: podeGerenciar,
  })
  const { data: motivos } = useQuery({
    queryKey: ['opcoes-catalogo', 'motivo_isencao_taxa_evento'],
    queryFn: () => listarOpcoesCatalogo('motivo_isencao_taxa_evento'),
    enabled: podeGerenciar,
  })
  const { data: isencoes } = useQuery({
    queryKey: ['isencoes-espaco', idEspaco],
    queryFn: () => listarIsencoesTaxaEspaco(idEspaco),
    enabled: podeGerenciar,
  })

  const conceder = useMutation({
    mutationFn: async (v: z.infer<typeof isencaoTaxaCriarSchema>) => {
      // O backend exige `id_pessoa` (não `id_associado`) - resolvido aqui buscando o associado
      // escolhido, já que `listarAssociados` (usado no seletor abaixo) não devolve `id_pessoa`.
      const idPessoa = v.id_associado
        ? (await obterAssociado(v.id_associado)).id_pessoa
        : v.id_pessoa_manual!
      return criarIsencaoTaxaEspaco(idEspaco, {
        id_pessoa: idPessoa,
        motivo: v.motivo,
        percentual_isencao: v.percentual_isencao,
      })
    },
    onSuccess: () =>
      queryClient.invalidateQueries({
        queryKey: ['isencoes-espaco', idEspaco],
      }),
  })

  if (!podeGerenciar) return null

  return (
    <div>
      <h3 className="mb-2 text-sm font-semibold">
        Isenções justificadas de taxa de reserva
      </h3>
      <p className="mb-3 text-xs text-muted-foreground">
        Vale pra qualquer reserva futura desta pessoa neste espaço. Selecione um
        associado cadastrado ou, se a pessoa não for associada, informe o número
        da pessoa.
      </p>
      <FormShell<z.infer<typeof isencaoTaxaCriarSchema>>
        schema={isencaoTaxaCriarSchema}
        defaultValues={{ motivo: '', percentual_isencao: 100 }}
        onSubmit={(v) => conceder.mutateAsync(v)}
        className="mb-3 flex flex-wrap items-end gap-2"
      >
        {(form) => (
          <>
            <div>
              <select
                {...form.register('id_associado', {
                  setValueAs: (v) => (v === '' ? undefined : Number(v)),
                })}
                className="h-9 w-56 rounded-md border border-input bg-background px-3 text-sm"
              >
                <option value="">Associado…</option>
                {(associados ?? []).map((a) => (
                  <option key={a.id_associado} value={a.id_associado}>
                    {a.nome_completo}
                  </option>
                ))}
              </select>
              <ErroCampo
                mensagem={form.formState.errors.id_associado?.message}
              />
            </div>
            <div>
              <input
                type="number"
                min={1}
                {...form.register('id_pessoa_manual', {
                  setValueAs: (v) => (v === '' ? undefined : Number(v)),
                })}
                placeholder="ou número da pessoa (avançado)"
                className="h-9 w-48 rounded-md border border-input bg-background px-3 text-sm"
              />
            </div>
            <div>
              <select
                {...form.register('motivo')}
                className="h-9 w-56 rounded-md border border-input bg-background px-3 text-sm"
              >
                <option value="">Motivo…</option>
                {(motivos ?? []).map((o) => (
                  <option key={o.codigo} value={o.codigo}>
                    {o.rotulo}
                  </option>
                ))}
              </select>
              <ErroCampo mensagem={form.formState.errors.motivo?.message} />
            </div>
            <div>
              <input
                type="number"
                step="0.01"
                min={0.01}
                max={100}
                {...form.register('percentual_isencao')}
                placeholder="% isento"
                className="h-9 w-28 rounded-md border border-input bg-background px-3 text-sm"
              />
              <ErroCampo
                mensagem={form.formState.errors.percentual_isencao?.message}
              />
            </div>
            <Button type="submit" size="sm" disabled={conceder.isPending}>
              Conceder isenção
            </Button>
          </>
        )}
      </FormShell>
      <div className="v3-space-y-1">
        {(isencoes ?? []).map((i) => (
          <div
            key={i.id_isencao}
            className="rounded-md border border-border p-2 text-sm"
          >
            Pessoa #{i.id_pessoa} — {i.percentual_isencao}% isento · {i.motivo}
          </div>
        ))}
        {(isencoes ?? []).length === 0 && (
          <p className="text-sm text-muted-foreground">
            Nenhuma isenção concedida.
          </p>
        )}
      </div>
    </div>
  )
}

// ==========================================
// MAPA DE CALOR DE OCUPAÇÃO (v4.10) - Recharts não tem um tipo "heatmap" nativo (decisão
// arquitetural congelada: Recharts é a única lib de gráfico do painel, ver
// AssociadosGraficos.tsx) - a resposta visual pro caso aqui é uma grade de células coloridas
// (dia da semana × hora), não um componente Recharts. A cor de cada célula é derivada do MESMO
// token `--primary` já usado no resto do painel (`color-mix` contra `--card`, sem hex fixo) -
// então se adapta sozinha a claro/escuro, como todo o resto das cores do painel.
// ==========================================
const DIAS_SEMANA_MAPA_CALOR = [
  'Segunda',
  'Terça',
  'Quarta',
  'Quinta',
  'Sexta',
  'Sábado',
  'Domingo',
]

function paraDataInput(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

function corCelulaMapaCalor(quantidade: number, maximo: number): string {
  if (quantidade <= 0) return 'hsl(var(--muted))'
  const pct = Math.round(
    15 + 80 * Math.min(1, quantidade / Math.max(1, maximo)),
  )
  return `color-mix(in srgb, hsl(var(--primary)) ${pct}%, hsl(var(--card)))`
}

function LinhaHoraMapaCalor({
  hora,
  mapa,
  maximo,
}: {
  hora: number
  mapa: Map<string, number>
  maximo: number
}) {
  return (
    // v9.1a: uma LINHA de tabela de verdade (`contents` não muda o desenho da grade); antes eram 168 células soltas, cada uma uma parada do Tab, e o leitor
    // de tela não achava as linhas (axe: aria-required-parent/children). Quem usa leitor de tela anda pela tabela com os comandos dela.
    <div role="row" className="contents">
      <div
        role="rowheader"
        className="flex items-center justify-end pr-2 text-xs text-muted-foreground"
      >
        {String(hora).padStart(2, '0')}h
      </div>
      {DIAS_SEMANA_MAPA_CALOR.map((nomeDia, diaSemana) => {
        const quantidade = mapa.get(`${diaSemana}-${hora}`) ?? 0
        return (
          <div
            key={diaSemana}
            role="cell"
            title={`${nomeDia} ${String(hora).padStart(2, '0')}h — ${quantidade} reserva(s)`}
            aria-label={`${nomeDia} ${String(hora).padStart(2, '0')}h: ${quantidade} reserva(s)`}
            className="aspect-square rounded-sm"
            style={{ backgroundColor: corCelulaMapaCalor(quantidade, maximo) }}
          />
        )
      })}
    </div>
  )
}

function SecaoMapaCalorOcupacao({ espacos }: { espacos: Espaco[] }) {
  const [dataInicio, setDataInicio] = useState(() =>
    paraDataInput(new Date(Date.now() - 90 * 24 * 60 * 60 * 1000)),
  )
  const [dataFim, setDataFim] = useState(() => paraDataInput(new Date()))
  const [idEspacoFiltro, setIdEspacoFiltro] = useState('')

  const { data: celulas } = useQuery({
    queryKey: ['ocupacao-mapa-calor', dataInicio, dataFim, idEspacoFiltro],
    queryFn: () =>
      obterOcupacaoMapaCalorEspacos({
        dataInicio: `${dataInicio}T00:00:00`,
        dataFim: `${dataFim}T23:59:59`,
        idEspaco: idEspacoFiltro ? Number(idEspacoFiltro) : undefined,
      }),
    enabled: Boolean(dataInicio && dataFim),
  })

  const mapa = new Map<string, number>()
  let maximo = 0
  for (const c of celulas ?? []) {
    mapa.set(`${c.dia_semana}-${c.hora}`, c.quantidade)
    if (c.quantidade > maximo) maximo = c.quantidade
  }

  return (
    <section className="mb-6 rounded-xl border border-border bg-card p-6">
      <h2 className="mb-1 font-semibold">Mapa de calor de ocupação</h2>
      <p className="mb-4 text-sm text-muted-foreground">
        Reservas CONFIRMADA/CONCLUÍDA, por dia da semana e hora, no período
        selecionado.
      </p>
      <div className="mb-4 flex flex-wrap items-end gap-2">
        <div>
          <label className="mb-1 block text-xs text-muted-foreground">De</label>
          <input
            type="date"
            value={dataInicio}
            onChange={(e) => setDataInicio(e.target.value)}
            className="h-9 rounded-md border border-input bg-background px-3 text-sm"
          />
        </div>
        <div>
          <label className="mb-1 block text-xs text-muted-foreground">
            Até
          </label>
          <input
            type="date"
            value={dataFim}
            onChange={(e) => setDataFim(e.target.value)}
            className="h-9 rounded-md border border-input bg-background px-3 text-sm"
          />
        </div>
        <div>
          <label className="mb-1 block text-xs text-muted-foreground">
            Espaço
          </label>
          <select
            value={idEspacoFiltro}
            onChange={(e) => setIdEspacoFiltro(e.target.value)}
            className="h-9 rounded-md border border-input bg-background px-3 text-sm"
          >
            <option value="">Todos os espaços</option>
            {espacos.map((e) => (
              <option key={e.id_espaco} value={e.id_espaco}>
                {e.nome}
              </option>
            ))}
          </select>
        </div>
      </div>
      <div
        role="region"
        aria-label="Ocupação por dia e hora"
        tabIndex={0}
        className="relative overflow-x-auto"
      >
        <div
          className="inline-grid gap-px"
          style={{
            gridTemplateColumns: '3rem repeat(7, minmax(2.25rem, 1fr))',
          }}
          role="table"
          aria-label="Mapa de calor de ocupação por dia da semana e hora"
        >
          <div role="row" className="contents">
            <div role="cell" />
            {DIAS_SEMANA_MAPA_CALOR.map((d) => (
              <div
                key={d}
                role="columnheader"
                aria-label={d}
                className="px-1 pb-1 text-center text-xs font-medium text-muted-foreground"
              >
                {d.slice(0, 3)}
              </div>
            ))}
          </div>
          {Array.from({ length: 24 }, (_, hora) => (
            <LinhaHoraMapaCalor
              key={hora}
              hora={hora}
              mapa={mapa}
              maximo={maximo}
            />
          ))}
        </div>
      </div>
      <div className="mt-4 flex items-center gap-2 text-xs text-muted-foreground">
        <span>Menos</span>
        {[0, 0.25, 0.5, 0.75, 1].map((fracao) => (
          <span
            key={fracao}
            className="h-4 w-6 rounded-sm"
            style={{
              backgroundColor: corCelulaMapaCalor(
                fracao === 0 ? 0 : Math.max(1, Math.round(fracao * maximo)),
                maximo,
              ),
            }}
          />
        ))}
        <span>Mais ({maximo})</span>
      </div>
    </section>
  )
}

function DetalheEspaco({ espaco }: { espaco: Espaco }) {
  return (
    <div className="v3-space-y-6 rounded-xl border border-border bg-card p-6">
      <div>
        <h2 className="font-semibold">{espaco.nome}</h2>
        <p className="text-sm text-muted-foreground">
          {espaco.tipo}
          {espaco.capacidade && ` · capacidade ${espaco.capacidade}`} ·{' '}
          {espaco.exige_aprovacao
            ? 'Exige aprovação manual'
            : 'Confirmação instantânea'}
          {espaco.valor_reserva
            ? ` · ${formatarReais(espaco.valor_reserva)}`
            : ' · gratuito'}
        </p>
      </div>
      <SecaoBloqueios idEspaco={espaco.id_espaco} />
      <SecaoReservas espaco={espaco} />
      <SecaoIsencoesEspaco idEspaco={espaco.id_espaco} />
    </div>
  )
}

const ESPACOS_POR_PAGINA = 10

export function EspacosPage() {
  const [mostrarForm, setMostrarForm] = useState(false)
  const [idSelecionado, setIdSelecionado] = useState<number | null>(null)
  // v9.3d: a tela tinha 20 alturas de notebook — o mapa de ocupação foi para uma aba própria (no endereço, `?aba=mapa`) e a lista de espaços
  // ganhou busca e páginas de 10
  const [parametros, setParametros] = useSearchParams()
  const aba = parametros.get('aba') === 'mapa' ? 'mapa' : 'espacos'
  const [busca, setBusca] = useState('')
  const { data: espacos } = useQuery({
    queryKey: ['espacos'],
    queryFn: listarEspacos,
  })

  const espacoSelecionado =
    (espacos ?? []).find((e) => e.id_espaco === idSelecionado) ?? null
  const termo = simplificar(busca.trim())
  const encontrados = termo
    ? (espacos ?? []).filter(
        (e) =>
          simplificar(e.nome).includes(termo) ||
          simplificar(e.tipo).includes(termo),
      )
    : espacos
  const pagina = usePaginaLocal(encontrados, ESPACOS_POR_PAGINA, termo)
  // o espaço recém-cadastrado: a lista vai à página onde ele está (ajuste durante a renderização, uma vez)
  const [mostrar, setMostrar] = useState<number | null>(null)
  if (mostrar !== null && encontrados) {
    const posicao = encontrados.findIndex((e) => e.id_espaco === mostrar)
    if (posicao >= 0) {
      setMostrar(null)
      pagina.setPagina(Math.floor(posicao / ESPACOS_POR_PAGINA) + 1)
    }
  }

  function alternar(id: number) {
    setIdSelecionado(id === idSelecionado ? null : id)
  }
  function mudarDeAba(chave: string) {
    setParametros(
      (p) => {
        if (chave === 'mapa') p.set('aba', 'mapa')
        else p.delete('aba')
        return p
      },
      { replace: true },
    )
  }

  const listaDeEspacos = (
    <>
      <section className="rounded-xl border border-border bg-card p-6">
        <div className="mb-4 flex items-center justify-between">
          <h2 className="font-semibold">Espaços</h2>
          <Button
            variant="outline"
            size="sm"
            onClick={() => setMostrarForm((v) => !v)}
          >
            {mostrarForm ? 'Cancelar' : 'Novo espaço'}
          </Button>
        </div>
        {mostrarForm && (
          <FormularioEspaco
            onCancelar={() => setMostrarForm(false)}
            aoCriar={(id) => {
              setBusca('')
              setMostrar(id)
            }}
          />
        )}
        {(espacos ?? []).length > ESPACOS_POR_PAGINA && (
          <div className="mb-3 max-w-md">
            <label htmlFor="procurar-espaco" className="text-sm font-medium">
              Procurar espaço
            </label>
            <input
              id="procurar-espaco"
              type="search"
              value={busca}
              onChange={(e) => setBusca(e.target.value)}
              placeholder="Nome ou tipo"
              className="mt-1 h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
            />
            {termo && (
              <p
                aria-live="polite"
                className="mt-1 text-xs text-muted-foreground"
              >
                {pagina.total}{' '}
                {pagina.total === 1
                  ? 'espaço encontrado'
                  : 'espaços encontrados'}
                .
              </p>
            )}
          </div>
        )}
        <div className="flex flex-col gap-2">
          {pagina.daPagina.map((e) => (
            <div
              key={e.id_espaco}
              role="button"
              tabIndex={0}
              aria-pressed={e.id_espaco === idSelecionado}
              className="cursor-pointer rounded-md border border-border p-3 text-sm hover:bg-muted/30"
              onClick={() => alternar(e.id_espaco)}
              onKeyDown={(ev) => {
                if (ev.key === 'Enter' || ev.key === ' ') {
                  ev.preventDefault()
                  alternar(e.id_espaco)
                }
              }}
            >
              <div className="flex items-center justify-between">
                <p className="font-medium">{e.nome}</p>
                <span className="text-muted-foreground">{e.tipo}</span>
              </div>
            </div>
          ))}
          {(espacos ?? []).length === 0 && (
            <p className="text-sm text-muted-foreground">
              Nenhum espaço cadastrado.
            </p>
          )}
          {termo && pagina.total === 0 && (
            <p className="text-sm text-muted-foreground">
              Nenhum espaço com esse nome ou tipo.
            </p>
          )}
        </div>
        <Paginador
          pagina={pagina.pagina}
          porPagina={pagina.porPagina}
          total={pagina.total}
          aoMudar={pagina.setPagina}
          rotulo="Páginas dos espaços"
        />
      </section>
      {espacoSelecionado && <DetalheEspaco espaco={espacoSelecionado} />}
    </>
  )

  return (
    <>
      <PageHeader
        titulo="Reserva de Espaço"
        descricao="Espaços, bloqueios e reservas — conflito de horário reaproveita o motor de agenda (v4.0), com garantia real no banco em produção."
        trilha={[{ rotulo: 'Reserva de Espaço' }]}
      />
      <Abas
        rotulo="Partes da reserva de espaço"
        atual={aba}
        aoMudar={mudarDeAba}
        abas={[
          { chave: 'espacos', rotulo: 'Espaços', conteudo: listaDeEspacos },
          {
            chave: 'mapa',
            rotulo: 'Mapa de ocupação',
            conteudo: <SecaoMapaCalorOcupacao espacos={espacos ?? []} />,
          },
        ]}
      />
    </>
  )
}
