// v9.6f - ALÇADAS DE APROVAÇÃO (escolhas do Presidente, `fin-alcadas`: no computador, opção 1, "Régua de valores"; no celular, opção 1, "Faixas em
// cartões"): as faixas de valor da menor à maior, cada uma com quem assina e se precisa de duas assinaturas; a régua mostra também os valores que nenhuma
// faixa cobre (ninguém consegue aprovar) e as faixas que se repetem. Embaixo, as delegações temporárias (ex.: o tesoureiro de férias delega ao 2º: quem
// aprova de verdade fica registrado). "Editar" abre a faixa numa janela, de onde ela também pode ser inativada; as inativas ficam no fim, recolhidas.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Info, Plus, TriangleAlert } from 'lucide-react'
import { useRef, useState } from 'react'
import { z } from 'zod'

import { Assinaturas } from '@/components/compras/Assinaturas'
import { CAMPO, Rotulado } from '@/components/compras/campos'
import { Paginador } from '@/components/data/Paginador'
import { DialogoDeFormulario } from '@/components/feedback/DialogoDeFormulario'
import { ErroCampo, FormShell } from '@/components/forms/FormShell'
import { PageHeader } from '@/components/layout/PageHeader'
import { Button } from '@/components/ui/button'
import {
  faixaEmTexto,
  faixasRepetidas,
  montarRegua,
  regraEmTexto,
} from '@/lib/alcadas'
import {
  alternarAlcadaAprovacao,
  criarAlcadaAprovacao,
  criarDelegacaoAprovacao,
  editarAlcadaAprovacao,
  listarAlcadasAprovacao,
  listarAssociadosParaSelecao,
  listarDelegacoesAprovacao,
  listarOpcoesCatalogo,
  type AlcadaAprovacao,
  type DelegacaoAprovacao,
} from '@/lib/api'
import { ehCelular } from '@/lib/celular'
import { nomeECargo } from '@/lib/compras'
import { formatarDia, paraInstante } from '@/lib/datas'
import { usePaginaLocal } from '@/lib/pagina-local'
import { useRotuloDoCatalogo } from '@/lib/rotulo-do-catalogo'
import {
  alcadaAprovacaoCriarSchema,
  delegacaoAprovacaoCriarSchema,
} from '@/lib/schemas'
import { cn } from '@/lib/utils'
import { lerValorEmReais } from '@/lib/valores'

const POR_PAGINA = 10
// as três tintas do desenho, na ordem da régua; com mais faixas, recomeçam
const TINTAS = ['sm:bg-verde-tinta', 'sm:bg-ouro-tinta', 'sm:bg-azul-tinta']

/** O que a pessoa precisa saber da faixa que está escrevendo, antes de salvar. São avisos: a faixa é salva mesmo assim. */
function AvisosDaFaixa({
  minimo,
  maximo,
  cargos,
  dupla,
  emVigor,
  idEditada,
}: {
  minimo: unknown
  maximo: unknown
  cargos: number
  dupla: boolean
  emVigor: AlcadaAprovacao[]
  idEditada?: number
}) {
  const de = String(minimo ?? '').trim()
  const ate = String(maximo ?? '').trim()
  const teto = ate ? lerValorEmReais(ate) : null
  // sem os dois valores escritos direito ainda não há faixa para comparar
  const repetidas =
    de === '' || Number.isNaN(Number(de)) || (ate && teto === null)
      ? []
      : faixasRepetidas(
          {
            valor_minimo: Number(de),
            valor_maximo: teto === null ? null : Number(teto),
          },
          emVigor,
          idEditada,
        )
  return (
    <div
      role="status"
      className="grid gap-1 text-[13px] text-ouro-texto empty:hidden sm:col-span-2"
    >
      {repetidas.length > 0 && (
        <p>
          {`Repete valores ${new Intl.ListFormat('pt-BR').format(
            repetidas.map((a) => `da faixa de ${faixaEmTexto(a)}`),
          )}: no valor repetido, vale a faixa que começa mais alto.`}
        </p>
      )}
      {dupla && cargos === 1 && (
        <p>
          As duas assinaturas vêm de pessoas diferentes e há só um cargo
          marcado: se uma pessoa só ocupa esse cargo, marque outro, ou a compra
          não termina de ser aprovada.
        </p>
      )}
    </div>
  )
}

function FormularioAlcada({
  alcada,
  emVigor,
  aoSalvar,
  aoInativar,
  aoCancelar,
}: {
  alcada?: AlcadaAprovacao
  emVigor: AlcadaAprovacao[]
  aoSalvar: (mensagem: string) => void
  aoInativar?: () => void
  aoCancelar: () => void
}) {
  const queryClient = useQueryClient()
  // v9.3r (nada de nome técnico na tela): os cargos vêm da lista das Configurações e a pessoa MARCA quais podem aprovar. A ordem guardada é a da lista
  // (a do Estatuto), não a ordem dos cliques.
  const { data: cargos } = useQuery({
    queryKey: ['opcoes-catalogo', 'titulo_cargo'],
    queryFn: () => listarOpcoesCatalogo('titulo_cargo'),
  })
  const salvar = useMutation({
    mutationFn: async (v: z.infer<typeof alcadaAprovacaoCriarSchema>) => {
      const dados = {
        valor_minimo: v.valor_minimo,
        valor_maximo: v.valor_maximo
          ? Number(lerValorEmReais(String(v.valor_maximo)))
          : null,
        cargos_autorizados: v.cargos_autorizados,
        exige_dupla_assinatura: v.exige_dupla_assinatura,
      }
      if (alcada) await editarAlcadaAprovacao(alcada.id_alcada, dados)
      else await criarAlcadaAprovacao(dados)
      return `Faixa de ${faixaEmTexto(dados)} ${alcada ? 'atualizada' : 'cadastrada'}.`
    },
    onSuccess: async (mensagem) => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['alcadas-aprovacao'] }),
        queryClient.invalidateQueries({ queryKey: ['solicitacoes-compra'] }),
      ])
      aoSalvar(mensagem)
    },
  })

  return (
    <FormShell<z.infer<typeof alcadaAprovacaoCriarSchema>>
      schema={alcadaAprovacaoCriarSchema}
      defaultValues={{
        valor_minimo: alcada?.valor_minimo ?? 0,
        valor_maximo:
          alcada?.valor_maximo == null
            ? ''
            : alcada.valor_maximo.toFixed(2).replace('.', ','),
        cargos_autorizados: alcada?.cargos_autorizados ?? [],
        exige_dupla_assinatura: alcada?.exige_dupla_assinatura ?? false,
      }}
      onSubmit={(v) => salvar.mutateAsync(v)}
      className="v3-space-y-0 grid gap-3 sm:grid-cols-2"
    >
      {(form) => (
        <>
          <Rotulado
            rotulo="Valor mínimo (R$)"
            erro={form.formState.errors.valor_minimo?.message}
          >
            {(id) => (
              <input
                id={id}
                type="number"
                step="0.01"
                autoFocus
                {...form.register('valor_minimo')}
                className={CAMPO}
              />
            )}
          </Rotulado>
          <Rotulado
            rotulo="Valor máximo (R$)"
            erro={form.formState.errors.valor_maximo?.message}
          >
            {(id) => (
              <input
                id={id}
                {...form.register('valor_maximo')}
                placeholder="Vazio = sem teto"
                className={CAMPO}
              />
            )}
          </Rotulado>
          <fieldset className="sm:col-span-2">
            <legend className="mb-1 text-sm font-medium">
              Cargos que podem aprovar
            </legend>
            <div className="flex flex-wrap gap-x-4 gap-y-1">
              {(cargos ?? []).map((c) => {
                const marcados = form.watch('cargos_autorizados')
                return (
                  <label
                    key={c.codigo}
                    className="flex min-h-11 items-center gap-2 text-sm sm:min-h-9"
                  >
                    <input
                      type="checkbox"
                      checked={marcados.includes(c.codigo)}
                      onChange={(e) => {
                        const escolhidos = new Set(marcados)
                        if (e.target.checked) escolhidos.add(c.codigo)
                        else escolhidos.delete(c.codigo)
                        form.setValue(
                          'cargos_autorizados',
                          (cargos ?? [])
                            .map((o) => o.codigo)
                            .filter((codigo) => escolhidos.has(codigo)),
                          { shouldValidate: form.formState.isSubmitted },
                        )
                      }}
                    />
                    {c.rotulo}
                  </label>
                )
              })}
            </div>
            <ErroCampo
              mensagem={form.formState.errors.cargos_autorizados?.message}
            />
          </fieldset>
          <label className="flex min-h-11 items-center gap-2 text-sm sm:col-span-2 sm:min-h-9">
            <input
              type="checkbox"
              className="shrink-0"
              {...form.register('exige_dupla_assinatura')}
            />
            Exige dupla assinatura (duas aprovações de pessoas diferentes)
          </label>
          <AvisosDaFaixa
            minimo={form.watch('valor_minimo')}
            maximo={form.watch('valor_maximo')}
            cargos={form.watch('cargos_autorizados').length}
            dupla={form.watch('exige_dupla_assinatura')}
            emVigor={emVigor}
            idEditada={alcada?.id_alcada}
          />
          <div className="flex flex-wrap justify-end gap-2 sm:col-span-2">
            {aoInativar && (
              <Button
                type="button"
                variant="outline"
                className="mr-auto min-h-11"
                disabled={salvar.isPending}
                onClick={aoInativar}
              >
                Inativar
              </Button>
            )}
            <Button
              type="button"
              variant="outline"
              className="min-h-11"
              disabled={salvar.isPending}
              onClick={aoCancelar}
            >
              Cancelar
            </Button>
            <Button
              type="submit"
              className="min-h-11"
              disabled={salvar.isPending || !cargos}
            >
              {salvar.isPending
                ? 'Salvando…'
                : alcada
                  ? 'Salvar alçada'
                  : 'Cadastrar alçada'}
            </Button>
          </div>
        </>
      )}
    </FormShell>
  )
}

function FormularioDelegacao({
  aoSalvar,
  aoCancelar,
}: {
  aoSalvar: () => void
  aoCancelar: () => void
}) {
  const queryClient = useQueryClient()
  const { data: associados } = useQuery({
    queryKey: ['associados-selecao'],
    queryFn: listarAssociadosParaSelecao,
  })
  const criar = useMutation({
    mutationFn: (v: z.infer<typeof delegacaoAprovacaoCriarSchema>) =>
      criarDelegacaoAprovacao(v),
    onSuccess: async () => {
      await queryClient.invalidateQueries({
        queryKey: ['delegacoes-aprovacao'],
      })
      aoSalvar()
    },
  })
  const pessoas = (associados ?? []).map((a) => (
    <option key={a.id_associado} value={a.id_associado}>
      {a.nome_completo}
    </option>
  ))

  return (
    <FormShell<z.infer<typeof delegacaoAprovacaoCriarSchema>>
      schema={delegacaoAprovacaoCriarSchema}
      defaultValues={{
        id_associado_delegante: 0,
        id_associado_delegado: 0,
        data_fim: '',
        motivo: '',
      }}
      onSubmit={(v) => criar.mutateAsync(v)}
      className="v3-space-y-0 grid gap-3 sm:grid-cols-2"
    >
      {(form) => {
        const erros = form.formState.errors
        return (
          <>
            <Rotulado
              rotulo="Quem delega"
              erro={erros.id_associado_delegante?.message}
            >
              {(id) => (
                <select
                  id={id}
                  {...form.register('id_associado_delegante')}
                  className={CAMPO}
                >
                  <option value="0">Escolha…</option>
                  {pessoas}
                </select>
              )}
            </Rotulado>
            <Rotulado
              rotulo="Para quem (vai aprovar)"
              erro={erros.id_associado_delegado?.message}
            >
              {(id) => (
                <select
                  id={id}
                  {...form.register('id_associado_delegado')}
                  className={CAMPO}
                >
                  <option value="0">Escolha…</option>
                  {pessoas}
                </select>
              )}
            </Rotulado>
            <Rotulado rotulo="Até quando vale" erro={erros.data_fim?.message}>
              {(id) => (
                <input
                  id={id}
                  type="date"
                  {...form.register('data_fim')}
                  className={CAMPO}
                />
              )}
            </Rotulado>
            <Rotulado rotulo="Motivo" erro={erros.motivo?.message}>
              {(id) => (
                <input
                  id={id}
                  {...form.register('motivo')}
                  placeholder="Ex.: férias"
                  className={CAMPO}
                />
              )}
            </Rotulado>
            <div className="flex flex-wrap justify-end gap-2 sm:col-span-2">
              <Button
                type="button"
                variant="outline"
                className="min-h-11"
                disabled={criar.isPending}
                onClick={aoCancelar}
              >
                Cancelar
              </Button>
              <Button
                type="submit"
                className="min-h-11"
                disabled={criar.isPending}
              >
                {criar.isPending ? 'Salvando…' : 'Registrar delegação'}
              </Button>
            </div>
          </>
        )
      }}
    </FormShell>
  )
}

function Selo({ tom, children }: { tom: string; children: string }) {
  return (
    <span
      className={cn(
        'inline-block rounded-full px-2.5 py-0.5 text-[12.5px] font-bold',
        tom,
      )}
    >
      {children}
    </span>
  )
}

function Situacao({ delegacao: d }: { delegacao: DelegacaoAprovacao }) {
  const agora = new Date()
  if (paraInstante(d.data_fim) < agora)
    return <Selo tom="bg-secondary text-muted-foreground">Terminou</Selo>
  if (paraInstante(d.data_inicio) > agora)
    return <Selo tom="bg-azul-tinta text-azul-texto">Vai começar</Selo>
  return <Selo tom="bg-verde-tinta text-verde-texto">Vigente</Selo>
}

// as delegações antigas guardavam só o dia (meia-noite); as de agora guardam o instante em que ele termina em Belém, e o dia mostrado é sempre o de lá,
// mesmo num aparelho com outro fuso
const diaEmBelem = new Intl.DateTimeFormat('pt-BR', {
  timeZone: 'America/Belem',
})
const dia = (valor: string) =>
  /T00:00:00(\.0+)?$/.test(valor)
    ? formatarDia(valor)
    : diaEmBelem.format(paraInstante(valor))

type Janela =
  { tipo: 'alcada'; alcada?: AlcadaAprovacao } | { tipo: 'delegacao' } | null

export function AlcadasAprovacaoPage() {
  const nomeDoCargo = useRotuloDoCatalogo('titulo_cargo')
  const queryClient = useQueryClient()
  const [celular] = useState(ehCelular)
  const [janela, setJanela] = useState<Janela>(null)
  const [aviso, setAviso] = useState('')
  const [verInativas, setVerInativas] = useState(false)
  const quemAbriu = useRef<HTMLElement | null>(null)
  const linhaDoAviso = useRef<HTMLParagraphElement>(null)
  const devolverFoco = () =>
    quemAbriu.current?.isConnected ? quemAbriu.current : linhaDoAviso.current

  function abrir(nova: Janela) {
    quemAbriu.current = document.activeElement as HTMLElement
    setAviso('')
    setJanela(nova)
  }
  function fechar(mensagem = '') {
    setAviso(mensagem)
    setJanela(null)
  }

  const { data: alcadas, error: erroDasAlcadas } = useQuery({
    queryKey: ['alcadas-aprovacao'],
    queryFn: listarAlcadasAprovacao,
  })
  const { data: delegacoes } = useQuery({
    queryKey: ['delegacoes-aprovacao'],
    queryFn: listarDelegacoesAprovacao,
  })
  const regua = montarRegua((alcadas ?? []).filter((a) => a.ativo))
  const faixas = regua.filter((p) => p.tipo === 'faixa')
  // a mais recente primeiro
  const inativas = (alcadas ?? [])
    .filter((a) => !a.ativo)
    .sort((a, b) => b.id_alcada - a.id_alcada)
  const paginaInativas = usePaginaLocal(inativas, POR_PAGINA)
  const paginaDelegacoes = usePaginaLocal(delegacoes, POR_PAGINA)

  const alternar = useMutation({
    mutationFn: (alcada: AlcadaAprovacao) =>
      alternarAlcadaAprovacao(alcada.id_alcada, !alcada.ativo),
    onSuccess: async (_r, alcada) => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['alcadas-aprovacao'] }),
        queryClient.invalidateQueries({ queryKey: ['solicitacoes-compra'] }),
      ])
      fechar(
        alcada.ativo
          ? `Faixa de ${faixaEmTexto(alcada)} inativada: ela agora está em Faixas inativas.`
          : `Faixa de ${faixaEmTexto(alcada)} reativada: ela voltou para a régua.`,
      )
    },
  })

  const cargosDa = (a: AlcadaAprovacao) =>
    regraEmTexto(
      a.cargos_autorizados.map(nomeDoCargo),
      a.exige_dupla_assinatura,
    )

  return (
    <>
      <PageHeader
        titulo="Alçadas de aprovação"
        descricao={
          celular
            ? undefined
            : 'Quem aprova as compras em cada faixa de valor, quando é preciso dupla assinatura, e as delegações temporárias.'
        }
        trilha={[
          { rotulo: 'Início', href: '/' },
          { rotulo: 'Financeiro', href: '/financeiro' },
          { rotulo: 'Alçadas de aprovação' },
        ]}
        acoes={
          celular ? (
            <Button
              type="button"
              className="min-h-11 bg-brand-secondary font-extrabold text-brand-secondary-foreground hover:bg-brand-secondary/90"
              onClick={() => abrir({ tipo: 'alcada' })}
            >
              <Plus aria-hidden="true" />
              Novo
            </Button>
          ) : (
            <>
              <Button
                type="button"
                variant="outline"
                className="min-h-10"
                onClick={() => abrir({ tipo: 'delegacao' })}
              >
                <Plus aria-hidden="true" />
                Nova delegação
              </Button>
              <Button
                type="button"
                className="min-h-10"
                onClick={() => abrir({ tipo: 'alcada' })}
              >
                <Plus aria-hidden="true" />
                Nova alçada
              </Button>
            </>
          )
        }
      />

      <p className="mb-3 flex flex-nowrap items-start gap-2.5 rounded-xl bg-azul-tinta px-3.5 py-2.5 text-[13px]">
        <Info
          aria-hidden="true"
          className="h-[18px] w-[18px] shrink-0 text-azul-texto"
        />
        <span>
          Vale para as <strong>compras</strong>. A saída do dia a dia é só o
          registro do que já foi pago: a dupla assinatura dela acontece no
          banco.
        </span>
      </p>

      <p
        ref={linhaDoAviso}
        tabIndex={-1}
        role="status"
        data-aviso-alcada
        className={cn(
          'text-sm font-semibold text-verde-texto',
          aviso && 'mb-3',
        )}
      >
        {aviso}
      </p>
      {alternar.isError && (
        <p role="alert" className="mb-3 text-sm text-destructive">
          {(alternar.error as Error).message}
        </p>
      )}
      {erroDasAlcadas && (
        <p role="alert" className="mb-3 text-sm text-destructive">
          Não deu para ver as alçadas agora: {erroDasAlcadas.message}
        </p>
      )}

      <section aria-label="Faixas de valor" className="mb-5">
        {alcadas && regua.length === 0 && (
          <p className="text-sm text-muted-foreground">
            Nenhuma alçada em vigor: enquanto não houver, nenhuma compra pode
            ser aprovada.
          </p>
        )}
        <ol
          className={cn(
            'grid gap-3 sm:gap-1',
            regua.length === 3
              ? 'sm:grid-cols-[1fr_1.3fr_1.1fr]'
              : faixas.length < 4
                ? 'sm:auto-cols-fr sm:grid-flow-col'
                : 'sm:grid-cols-2 lg:grid-cols-4',
          )}
        >
          {regua.map((parte) => {
            if (parte.tipo === 'buraco')
              return (
                <li
                  key={parte.texto}
                  data-buraco
                  className="flex flex-col gap-1.5 rounded-2xl border border-dashed border-ouro-texto bg-card px-4 py-3 text-[13px] text-ouro-texto sm:rounded"
                >
                  <strong className="flex items-center gap-1.5">
                    <TriangleAlert
                      aria-hidden="true"
                      className="h-4 w-4 shrink-0"
                    />
                    Sem alçada
                  </strong>
                  <span>{parte.texto}: ninguém pode aprovar.</span>
                </li>
              )
            const a = parte.alcada
            const ordem = faixas.indexOf(parte)
            const dupla = a.exige_dupla_assinatura
            return (
              <li
                key={a.id_alcada}
                data-alcada={a.id_alcada}
                className={cn(
                  'relative flex flex-col items-start gap-1.5 rounded-2xl border border-border bg-card px-3.5 py-3 sm:gap-2 sm:rounded sm:border-0 sm:px-4 sm:py-3.5 sm:first:rounded-l-2xl sm:last:rounded-r-2xl',
                  TINTAS[ordem % TINTAS.length],
                )}
              >
                <h2 className="font-titulo text-[17px] font-extrabold">
                  {faixaEmTexto(a)}
                </h2>
                <p className="text-sm">{cargosDa(a)}</p>
                {celular ? (
                  <Selo
                    tom={
                      dupla
                        ? 'w-full bg-ouro-tinta text-ouro-texto'
                        : 'w-full bg-secondary text-muted-foreground'
                    }
                  >
                    {dupla ? 'dupla assinatura' : 'uma assinatura'}
                  </Selo>
                ) : (
                  <Assinaturas
                    dadas={0}
                    exigidas={dupla ? 2 : 1}
                    texto={dupla ? 'dupla assinatura' : 'uma assinatura'}
                    className={dupla ? 'w-[50px]' : 'w-[26px]'}
                  />
                )}
                {parte.repete && (
                  <p className="text-[12.5px] text-ouro-texto">
                    Cobre valores de outra faixa: no valor repetido, vale a
                    faixa que começa mais alto.
                  </p>
                )}
                {/* no celular o cartão é o do desenho: tocar em qualquer lugar dele abre a faixa */}
                <button
                  type="button"
                  aria-label={`Editar a faixa de ${faixaEmTexto(a)}`}
                  onClick={() => abrir({ tipo: 'alcada', alcada: a })}
                  className="text-[13px] font-bold text-azul-texto underline-offset-4 hover:underline max-sm:absolute max-sm:inset-0 max-sm:rounded-2xl sm:min-h-6"
                >
                  <span className="max-sm:sr-only">Editar</span>
                </button>
              </li>
            )
          })}
        </ol>
        <p className="mt-3 text-[13px] text-muted-foreground">
          Quem pede a compra nunca aprova a própria compra, em nenhuma faixa.
        </p>
        {inativas.length > 0 && (
          <div className="mt-1">
            <button
              type="button"
              aria-expanded={verInativas}
              onClick={() => setVerInativas((v) => !v)}
              className="min-h-11 text-[13px] font-bold text-azul-texto underline-offset-4 hover:underline sm:min-h-9"
            >
              {verInativas ? 'Esconder as faixas' : 'Faixas'} inativas (
              {inativas.length})
            </button>
            {verInativas && (
              <>
                <ul className="grid gap-2 md:grid-cols-2">
                  {paginaInativas.daPagina.map((a) => (
                    <li
                      key={a.id_alcada}
                      data-alcada={a.id_alcada}
                      className="flex items-center justify-between gap-2 rounded-xl border border-border bg-card px-3 py-2 text-sm"
                    >
                      <span className="min-w-0">
                        <strong>{faixaEmTexto(a)}</strong>
                        <span className="block text-muted-foreground">
                          {cargosDa(a)}
                          {a.exige_dupla_assinatura && ' · dupla assinatura'}
                        </span>
                      </span>
                      <Button
                        type="button"
                        variant="outline"
                        className="min-h-11 sm:min-h-9"
                        disabled={alternar.isPending}
                        aria-label={`Reativar a faixa de ${faixaEmTexto(a)}`}
                        onClick={() => {
                          setAviso('')
                          alternar.mutate(a)
                        }}
                      >
                        Reativar
                      </Button>
                    </li>
                  ))}
                </ul>
                <Paginador
                  pagina={paginaInativas.pagina}
                  porPagina={paginaInativas.porPagina}
                  total={paginaInativas.total}
                  aoMudar={paginaInativas.setPagina}
                  rotulo="Páginas das faixas inativas"
                />
              </>
            )}
          </div>
        )}
      </section>

      <section aria-labelledby="delegacoes-temporarias">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <h2
            id="delegacoes-temporarias"
            className="font-titulo text-base font-bold"
          >
            Delegações temporárias
          </h2>
          {celular && (
            <Button
              type="button"
              variant="outline"
              className="min-h-11"
              onClick={() => abrir({ tipo: 'delegacao' })}
            >
              <Plus aria-hidden="true" />
              Nova delegação
            </Button>
          )}
        </div>
        {delegacoes?.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            Nenhuma delegação registrada.
          </p>
        ) : (
          <div className="overflow-hidden rounded-2xl border border-border bg-card max-sm:border-0 max-sm:bg-transparent">
            <table className="w-full text-left text-sm">
              <thead className="bg-secondary text-xs tracking-wide text-muted-foreground uppercase">
                <tr>
                  {[
                    'Quem delega',
                    'Para quem',
                    'Período',
                    'Motivo',
                    'Situação',
                  ].map((t) => (
                    <th key={t} scope="col" className="px-4 py-2.5 font-bold">
                      {t}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {paginaDelegacoes.daPagina.map((d) => (
                  <tr
                    key={d.id_delegacao}
                    data-delegacao={d.id_delegacao}
                    className="border-t border-border [&>td]:px-4 [&>td]:py-2"
                  >
                    <td className="font-bold">
                      {nomeECargo(
                        d.nome_delegante ??
                          `associado nº ${d.id_associado_delegante}`,
                        d.cargo_delegante,
                      )}
                    </td>
                    <td>
                      {nomeECargo(
                        d.nome_delegado ??
                          `associado nº ${d.id_associado_delegado}`,
                        d.cargo_delegado,
                      )}
                    </td>
                    <td className="tabular-nums">
                      {dia(d.data_inicio)} a {dia(d.data_fim)}
                    </td>
                    <td className="[overflow-wrap:anywhere]">{d.motivo}</td>
                    <td>
                      <Situacao delegacao={d} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <Paginador
          pagina={paginaDelegacoes.pagina}
          porPagina={paginaDelegacoes.porPagina}
          total={paginaDelegacoes.total}
          aoMudar={paginaDelegacoes.setPagina}
          rotulo="Páginas das delegações"
        />
      </section>

      {janela?.tipo === 'alcada' && (
        <DialogoDeFormulario
          titulo={janela.alcada ? 'Editar alçada' : 'Nova alçada'}
          descricao={
            <p>
              {janela.alcada
                ? 'Vale para as compras que ainda esperam assinatura e para as próximas. A compra já aprovada fica como está.'
                : 'A faixa de valor, quem pode aprovar e se precisa de duas assinaturas.'}
            </p>
          }
          onFechar={() => fechar()}
          bloqueado={alternar.isPending}
          devolverFoco={devolverFoco}
        >
          <FormularioAlcada
            alcada={janela.alcada}
            emVigor={alcadas ?? []}
            aoSalvar={fechar}
            aoCancelar={() => fechar()}
            aoInativar={
              janela.alcada ? () => alternar.mutate(janela.alcada!) : undefined
            }
          />
        </DialogoDeFormulario>
      )}
      {janela?.tipo === 'delegacao' && (
        <DialogoDeFormulario
          titulo="Nova delegação"
          descricao={
            <p>
              Quem tem o cargo passa a aprovação a outra pessoa por um tempo. Só
              quem delega pode registrar, e toda aprovação feita assim fica
              marcada na compra.
            </p>
          }
          onFechar={() => fechar()}
          devolverFoco={devolverFoco}
        >
          <FormularioDelegacao
            aoSalvar={() => fechar('Delegação registrada.')}
            aoCancelar={() => fechar()}
          />
        </DialogoDeFormulario>
      )}
    </>
  )
}
