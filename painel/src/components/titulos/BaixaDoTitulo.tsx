// v9.6d - a baixa de um título (escolha do Presidente, `fin-baixa`): no computador, a janela por cima da lista com o título no alto e as abas Dar baixa,
// Pix (só nas entradas) e Usar crédito (só quando o associado tem crédito); no celular, a tela própria (pages/TituloBaixa.tsx) com os mesmos pedaços.
// A data da baixa já vem com hoje. O valor aceita vírgula ("30,00"). O botão trava enquanto espera e o envio leva a chave: a mesma baixa que chegar duas
// vezes ao servidor é recusada lá (409) e a tela diz que já estava registrada.
import {
  useIsMutating,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query'
import { Check, ClipboardCopy } from 'lucide-react'
import { QRCodeSVG } from 'qrcode.react'
import { useMemo, useRef, useState } from 'react'
import { z } from 'zod'

import { DialogoDeFormulario } from '@/components/feedback/DialogoDeFormulario'
import { FormShell } from '@/components/forms/FormShell'
import {
  Anexo,
  CAMPO,
  Campo,
  TEXTO_ENQUANTO_SOBE,
  useAnexosSubindo,
} from '@/components/titulos/campos'
import { Button } from '@/components/ui/button'
import { Abas } from '@/components/ui/abas'
import {
  ApiError,
  aplicarCredito,
  darBaixaComChave,
  listarCentrosCusto,
  listarCreditosAssociado,
  listarPlanoContas,
  obterPixTitulo,
  obterTitulo,
  type TituloDetalhado,
} from '@/lib/api'
import { formatarDia } from '@/lib/datas'
import { formatarReais } from '@/lib/lugares-da-visao-geral'
import { CHAVE_DAS_PENDENCIAS_DO_FINANCEIRO } from '@/lib/pendencias-do-modulo'
import {
  abasDoTitulo,
  CHAVE_DO_TITULO,
  ehEntrada,
  FORMAS_DE_PAGAMENTO,
  hojeNoAparelho,
  naoEstaNoFuturo,
  SEM_DATA_NO_FUTURO,
  novaChaveDeEnvio,
  valorParaCampo,
  type AbaDaBaixa,
} from '@/lib/titulos'
import { cn } from '@/lib/utils'
import { lerValorEmReais } from '@/lib/valores'

// a baixa e o crédito em andamento: enquanto um deles espera o servidor, a janela não fecha (nem com Esc)
const ENVIO_DO_TITULO = (id: number) => ['envio-do-titulo', id]

function esquemaDaBaixa(
  exigeComprovante: boolean,
  saldo: number,
  deAssociado: boolean,
) {
  return z
    .object({
      valor_pago: z
        .string()
        .refine(
          (v) => lerValorEmReais(v) !== null,
          'Escreva o valor em reais, por exemplo 30,00.',
        ),
      forma_pagamento: z.string().min(1, 'Escolha a forma de pagamento.'),
      data_competencia: z.string().refine(naoEstaNoFuturo, SEM_DATA_NO_FUTURO),
      id_conta_contabil_contrapartida: z
        .string()
        .refine((v) => Number(v) > 0, 'Escolha a conta.'),
      id_centro_custo: z.string(),
      comprovante: exigeComprovante
        ? z
            .string()
            .min(1, 'Anexe o comprovante: a categoria deste título exige.')
        : z.string(),
      id_conta_contabil_adiantamento: z.string(),
    })
    .superRefine((v, ctx) => {
      const valor = lerValorEmReais(v.valor_pago)
      if (valor === null || Number(valor) <= saldo) return
      // a sobra só vira crédito num título de associado (o crédito precisa de um dono); nos outros, o valor não pode passar do saldo
      if (!deAssociado)
        ctx.addIssue({
          code: 'custom',
          path: ['valor_pago'],
          message: `O valor passa do saldo (${formatarReais(saldo)}): só num título de associado a sobra vira crédito.`,
        })
      else if (!Number(v.id_conta_contabil_adiantamento))
        ctx.addIssue({
          code: 'custom',
          path: ['id_conta_contabil_adiantamento'],
          message:
            'Pagou a mais: escolha a conta de adiantamento para guardar a sobra como crédito do associado.',
        })
    })
}
type ValoresDaBaixa = z.infer<ReturnType<typeof esquemaDaBaixa>>

/** O título no alto da janela e da tela da baixa: o que é, de quem, o vencimento e o saldo. */
export function CabecalhoDaBaixa({ titulo }: { titulo: TituloDetalhado }) {
  const quem = titulo.associado?.nome ?? titulo.fornecedor?.razao_social
  return (
    <div className="flex flex-nowrap items-start justify-between gap-3 rounded-lg border border-border bg-card p-3">
      <div className="min-w-0">
        <p className="font-bold text-foreground">
          {titulo.descricao}
          {quem ? ` · ${quem}` : ''}
        </p>
        <p className="text-sm text-muted-foreground">
          {titulo.em_atraso ? 'Venceu em' : 'Vence em'}{' '}
          {formatarDia(titulo.data_vencimento)}
          {titulo.categoria ? ` · ${titulo.categoria.descricao_conta}` : ''}
        </p>
      </div>
      <div className="shrink-0 text-right">
        <p className="text-xs text-muted-foreground">Saldo devedor</p>
        <p className="text-lg font-bold tabular-nums text-foreground">
          {formatarReais(titulo.saldo_devedor)}
        </p>
      </div>
    </div>
  )
}

export function FormularioDaBaixa({
  titulo,
  aoConcluir,
  aoCancelar,
  naPagina = false,
}: {
  titulo: TituloDetalhado
  aoConcluir: (mensagem: string) => void
  aoCancelar?: () => void
  /** a tela própria do celular: uma coluna e "Confirmar baixa" no fim, na largura toda */
  naPagina?: boolean
}) {
  const queryClient = useQueryClient()
  const [chave] = useState(novaChaveDeEnvio)
  const enviando = useRef(false)
  const { subindo, aoSubir } = useAnexosSubindo()
  const entrada = ehEntrada(titulo.tipo_titulo)
  const { data: contas } = useQuery({
    queryKey: ['plano-contas'],
    queryFn: listarPlanoContas,
  })
  const { data: centros } = useQuery({
    queryKey: ['centros-custo'],
    queryFn: listarCentrosCusto,
  })
  const contasDeDinheiro = (contas ?? []).filter(
    (c) => c.tipo === 'Ativo' && !c.sintetica,
  )
  const contasDeAdiantamento = (contas ?? []).filter(
    (c) => c.tipo === 'Passivo' && !c.sintetica,
  )
  const deAssociado = titulo.associado !== null
  const esquema = useMemo(
    () =>
      esquemaDaBaixa(
        titulo.exige_comprovante,
        titulo.saldo_devedor,
        deAssociado,
      ),
    [titulo.exige_comprovante, titulo.saldo_devedor, deAssociado],
  )
  const baixar = useMutation({
    mutationKey: ENVIO_DO_TITULO(titulo.id_titulo),
    mutationFn: darBaixaComChave,
  })

  async function atualizar() {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['titulos'] }),
      queryClient.invalidateQueries({
        queryKey: CHAVE_DAS_PENDENCIAS_DO_FINANCEIRO,
      }),
    ])
  }

  async function enviar(v: ValoresDaBaixa) {
    // o segundo clique, enquanto o primeiro ainda espera, não sai daqui (e o servidor confere de novo pela chave)
    if (enviando.current) return
    enviando.current = true
    try {
      const resposta = await baixar.mutateAsync({
        id_titulo: titulo.id_titulo,
        valor_pago: lerValorEmReais(v.valor_pago)!,
        forma_pagamento: v.forma_pagamento,
        id_conta_contabil_contrapartida: Number(
          v.id_conta_contabil_contrapartida,
        ),
        id_centro_custo: Number(v.id_centro_custo) || undefined,
        data_competencia: v.data_competencia || undefined,
        comprovante: v.comprovante || undefined,
        id_conta_contabil_adiantamento:
          Number(v.id_conta_contabil_adiantamento) || undefined,
        chave_idempotencia: chave,
      })
      await atualizar()
      aoConcluir(
        `Baixa registrada (lançamento nº ${resposta.numero_sequencial}). Saldo do título: ${formatarReais(resposta.saldo_restante)}.`,
      )
    } catch (erro) {
      if (erro instanceof ApiError && erro.status === 409) {
        await atualizar()
        aoConcluir(
          'Esta baixa já tinha sido registrada: o mesmo pedido chegou duas vezes e nada foi lançado de novo.',
        )
        return
      }
      throw erro
    } finally {
      enviando.current = false
    }
  }

  return (
    <FormShell<ValoresDaBaixa>
      schema={esquema}
      defaultValues={{
        valor_pago: valorParaCampo(titulo.saldo_devedor),
        forma_pagamento: '',
        data_competencia: hojeNoAparelho(),
        id_conta_contabil_contrapartida: '',
        id_centro_custo: '',
        comprovante: '',
        id_conta_contabil_adiantamento: '',
      }}
      onSubmit={enviar}
      // `v3-space-y-0`: o espaço é só o da grade (o padrão do FormShell desalinhava os campos da mesma linha)
      className={cn(
        'v3-space-y-0 grid gap-3',
        naPagina ? 'grid-cols-2' : 'sm:grid-cols-2',
      )}
    >
      {(form) => {
        const erros = form.formState.errors
        const valor = lerValorEmReais(form.watch('valor_pago') ?? '')
        const pagouAMais =
          valor !== null && Number(valor) > titulo.saldo_devedor
        const ocupado = form.formState.isSubmitting || baixar.isPending
        const id = `baixa-${titulo.id_titulo}`
        // na tela do celular só o valor e a forma dividem a linha (como no desenho)
        const largo = naPagina ? 'col-span-2' : undefined
        // na janela, a data e depois a conta; na tela do celular, a conta e depois a data (a ordem de cada desenho)
        const campoDaData = (
          <Campo
            id={`${id}-data`}
            rotulo="Data (vazia = hoje)"
            erro={erros.data_competencia?.message}
            className={largo}
          >
            <input
              id={`${id}-data`}
              type="date"
              max={hojeNoAparelho()}
              {...form.register('data_competencia')}
              className={CAMPO}
            />
          </Campo>
        )
        const campoDaConta = (
          <Campo
            id={`${id}-conta`}
            rotulo={
              entrada ? 'Conta que recebeu *' : 'De onde saiu o dinheiro *'
            }
            erro={erros.id_conta_contabil_contrapartida?.message}
            className={largo}
          >
            <select
              id={`${id}-conta`}
              {...form.register('id_conta_contabil_contrapartida')}
              className={CAMPO}
            >
              <option value="">Conta de banco ou caixa…</option>
              {contasDeDinheiro.map((c) => (
                <option key={c.id_conta} value={c.id_conta}>
                  {c.codigo_contabil} — {c.descricao_conta}
                </option>
              ))}
            </select>
          </Campo>
        )
        return (
          <>
            <Campo
              id={`${id}-valor`}
              rotulo="Valor pago (R$) *"
              erro={erros.valor_pago?.message}
            >
              <input
                id={`${id}-valor`}
                inputMode="decimal"
                autoComplete="off"
                autoFocus={!naPagina}
                {...form.register('valor_pago')}
                className={cn(CAMPO, 'font-bold tabular-nums')}
              />
            </Campo>
            <Campo
              id={`${id}-forma`}
              rotulo="Forma de pagamento *"
              erro={erros.forma_pagamento?.message}
            >
              <select
                id={`${id}-forma`}
                {...form.register('forma_pagamento')}
                className={CAMPO}
              >
                <option value="">Escolha…</option>
                {FORMAS_DE_PAGAMENTO.map((f) => (
                  <option key={f} value={f}>
                    {f}
                  </option>
                ))}
              </select>
            </Campo>
            {naPagina ? campoDaConta : campoDaData}
            {naPagina ? campoDaData : campoDaConta}
            <Campo
              id={`${id}-destinacao`}
              rotulo="Destinação (centro de custo)"
              className={largo}
            >
              <select
                id={`${id}-destinacao`}
                {...form.register('id_centro_custo')}
                className={CAMPO}
              >
                <option value="">Sem centro de custo</option>
                {(centros ?? [])
                  .filter((c) => c.ativo)
                  .map((c) => (
                    <option key={c.id_centro_custo} value={c.id_centro_custo}>
                      {c.codigo} — {c.nome}
                    </option>
                  ))}
              </select>
            </Campo>
            <Anexo
              rotulo={
                titulo.exige_comprovante
                  ? 'Comprovante *'
                  : 'Comprovante (opcional)'
              }
              valor={form.watch('comprovante') ?? ''}
              erro={erros.comprovante?.message}
              className={largo}
              aoSubir={aoSubir}
              aoAnexar={(caminho) =>
                form.setValue('comprovante', caminho, { shouldValidate: true })
              }
            />
            {pagouAMais && deAssociado ? (
              <Campo
                id={`${id}-adiantamento`}
                rotulo="Conta de adiantamento (Passivo) *"
                erro={erros.id_conta_contabil_adiantamento?.message}
                dica={`O valor passa do saldo (${formatarReais(titulo.saldo_devedor)}): a sobra vira crédito do associado, para usar num título dele depois.`}
                className={largo ?? 'sm:col-span-2'}
              >
                <select
                  id={`${id}-adiantamento`}
                  {...form.register('id_conta_contabil_adiantamento')}
                  className={CAMPO}
                >
                  <option value="">Conta de adiantamento de associados…</option>
                  {contasDeAdiantamento.map((c) => (
                    <option key={c.id_conta} value={c.id_conta}>
                      {c.codigo_contabil} — {c.descricao_conta}
                    </option>
                  ))}
                </select>
              </Campo>
            ) : deAssociado ? (
              <p
                className={cn(
                  'text-xs text-muted-foreground',
                  largo ?? 'sm:col-span-2',
                )}
              >
                Se pagou a mais, o que passar do saldo vira crédito do
                associado: a tela pede a conta de adiantamento (Passivo).
              </p>
            ) : null}
            <div
              className={cn(
                'flex flex-wrap gap-2',
                largo ?? 'sm:col-span-2',
                naPagina && 'flex-col',
              )}
            >
              <Button
                type="submit"
                disabled={ocupado || subindo}
                className={cn('min-h-11 sm:min-h-9', naPagina && 'w-full')}
              >
                {!ocupado && !subindo && <Check aria-hidden="true" />}
                {ocupado
                  ? 'Registrando…'
                  : subindo
                    ? TEXTO_ENQUANTO_SOBE
                    : 'Confirmar baixa'}
              </Button>
              {aoCancelar && (
                <Button
                  type="button"
                  variant="outline"
                  disabled={ocupado}
                  onClick={aoCancelar}
                  className={cn('min-h-11 sm:min-h-9', naPagina && 'w-full')}
                >
                  Cancelar
                </Button>
              )}
            </div>
          </>
        )
      }}
    </FormShell>
  )
}

// v3.2 - Pix estático (BR Code): o QR (desenhado aqui com `qrcode.react`) e o "copia e cola" que o servidor monta, com o botão de copiar.
export function PixDoTitulo({ idTitulo }: { idTitulo: number }) {
  const { data, isLoading, isError, error } = useQuery({
    queryKey: ['pix-titulo', idTitulo],
    queryFn: () => obterPixTitulo(idTitulo),
  })
  const [copiado, setCopiado] = useState(false)
  if (isLoading)
    return (
      <p role="status" className="text-sm text-muted-foreground">
        Gerando o Pix…
      </p>
    )
  if (isError)
    return (
      <p role="alert" className="text-sm text-destructive">
        {(error as Error).message}
      </p>
    )
  if (!data) return null
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-4 rounded-lg border border-border bg-card p-3">
        <div className="rounded-md bg-white p-2">
          <QRCodeSVG value={data.payload} size={140} title="QR do Pix" />
        </div>
        <div className="min-w-0 flex-1">
          <p className="mb-1 text-sm text-foreground">
            Pix de <strong>{formatarReais(data.valor)}</strong> para a
            associação. Mostre o QR ou mande o código "copia e cola".
          </p>
          <p className="mb-2 break-all rounded-md border border-border bg-background px-2 py-1.5 font-mono text-xs text-foreground">
            {data.payload}
          </p>
          <Button
            type="button"
            variant="outline"
            className="min-h-11 sm:min-h-9"
            onClick={async () => {
              await navigator.clipboard.writeText(data.payload)
              setCopiado(true)
              setTimeout(() => setCopiado(false), 2000)
            }}
          >
            <ClipboardCopy aria-hidden="true" />
            {copiado ? 'Copiado!' : 'Copiar código Pix'}
          </Button>
        </div>
      </div>
      <p className="text-xs text-muted-foreground">
        O Pix não dá baixa sozinho: quando o dinheiro aparecer no extrato, volte
        e use "Dar baixa".
      </p>
    </div>
  )
}

// v3.2 - o crédito do associado (pagou a mais antes) abate o saldo deste título sem dinheiro novo entrar. Só aparece quando há crédito (o servidor diz).
export function CreditoDoTitulo({
  titulo,
  aoConcluir,
  aoCancelar,
}: {
  titulo: TituloDetalhado
  aoConcluir: (mensagem: string) => void
  /** na janela da baixa: "Cancelar" fecha a janela (como no desenho) */
  aoCancelar?: () => void
}) {
  const queryClient = useQueryClient()
  const idAssociado = titulo.associado?.id_associado ?? 0
  const enviando = useRef(false)
  const { data: creditos, isLoading } = useQuery({
    queryKey: ['creditos-associado', idAssociado],
    queryFn: () => listarCreditosAssociado(idAssociado),
    enabled: idAssociado > 0,
  })
  const { data: contas } = useQuery({
    queryKey: ['plano-contas'],
    queryFn: listarPlanoContas,
  })
  const contasDeAdiantamento = (contas ?? []).filter(
    (c) => c.tipo === 'Passivo' && !c.sintetica,
  )
  const [idCredito, setIdCredito] = useState('')
  const [idConta, setIdConta] = useState('')
  const aplicar = useMutation({
    mutationKey: ENVIO_DO_TITULO(titulo.id_titulo),
    mutationFn: () =>
      aplicarCredito({
        id_credito: Number(idCredito),
        id_titulo: titulo.id_titulo,
        id_conta_contabil_adiantamento: Number(idConta),
      }),
  })
  const disponiveis = (creditos ?? []).filter((c) => c.valor > 0)
  const id = `credito-${titulo.id_titulo}`

  async function usar() {
    if (enviando.current) return
    enviando.current = true
    try {
      const r = await aplicar.mutateAsync()
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['titulos'] }),
        queryClient.invalidateQueries({
          queryKey: ['creditos-associado', idAssociado],
        }),
      ])
      aoConcluir(
        `Crédito usado: ${formatarReais(r.valor_aplicado)}. Saldo do título: ${formatarReais(r.saldo_devedor_titulo)}.`,
      )
    } catch {
      // a mensagem do servidor aparece embaixo (aplicar.error)
    } finally {
      enviando.current = false
    }
  }

  if (isLoading)
    return (
      <p role="status" className="text-sm text-muted-foreground">
        Carregando os créditos do associado…
      </p>
    )
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <p className="rounded-lg bg-accent p-3 text-sm text-accent-foreground sm:col-span-2">
        {titulo.associado?.nome} tem{' '}
        <strong>{formatarReais(titulo.credito_disponivel)} de crédito</strong>.
        Usar o crédito abate o saldo deste título sem dinheiro novo entrar.
      </p>
      <Campo id={`${id}-qual`} rotulo="Crédito *">
        <select
          id={`${id}-qual`}
          value={idCredito}
          onChange={(e) => setIdCredito(e.target.value)}
          className={CAMPO}
        >
          <option value="">Escolha…</option>
          {disponiveis.map((c) => (
            <option key={c.id_credito} value={c.id_credito}>
              {formatarReais(c.valor)} · {c.origem}
            </option>
          ))}
        </select>
      </Campo>
      <Campo id={`${id}-conta`} rotulo="Conta de adiantamento (Passivo) *">
        <select
          id={`${id}-conta`}
          value={idConta}
          onChange={(e) => setIdConta(e.target.value)}
          className={CAMPO}
        >
          <option value="">Escolha…</option>
          {contasDeAdiantamento.map((c) => (
            <option key={c.id_conta} value={c.id_conta}>
              {c.codigo_contabil} — {c.descricao_conta}
            </option>
          ))}
        </select>
      </Campo>
      {aplicar.isError && (
        <p role="alert" className="text-sm text-destructive sm:col-span-2">
          {(aplicar.error as Error).message}
        </p>
      )}
      <div className="flex flex-wrap gap-2 sm:col-span-2">
        <Button
          type="button"
          disabled={!idCredito || !idConta || aplicar.isPending}
          onClick={usar}
          className="min-h-11 sm:min-h-9"
        >
          {aplicar.isPending ? 'Aplicando o crédito…' : 'Aplicar crédito'}
        </Button>
        {aoCancelar && (
          <Button
            type="button"
            variant="outline"
            disabled={aplicar.isPending}
            onClick={aoCancelar}
            className="min-h-11 sm:min-h-9"
          >
            Cancelar
          </Button>
        )}
      </div>
    </div>
  )
}

/** A janela da baixa (computador): o título no alto e as abas. Fecha com Esc ou "Cancelar" (nunca no meio de um envio). */
export function JanelaDaBaixa({
  idTitulo,
  abaInicial = 'baixa',
  aoFechar,
  aoConcluir,
  devolverFoco,
}: {
  idTitulo: number
  abaInicial?: AbaDaBaixa
  aoFechar: () => void
  aoConcluir: (mensagem: string) => void
  devolverFoco?: () => HTMLElement | null
}) {
  const {
    data: titulo,
    isError,
    error,
  } = useQuery({
    queryKey: CHAVE_DO_TITULO(idTitulo),
    queryFn: () => obterTitulo(idTitulo),
  })
  const [aba, setAba] = useState<AbaDaBaixa>(abaInicial)
  const disponiveis = titulo ? abasDoTitulo(titulo) : []
  const atual = disponiveis.includes(aba) ? aba : 'baixa'
  const entrada = titulo ? ehEntrada(titulo.tipo_titulo) : true
  const enviando = useIsMutating({ mutationKey: ENVIO_DO_TITULO(idTitulo) }) > 0

  return (
    <DialogoDeFormulario
      titulo={entrada ? 'Receber: dar baixa' : 'Pagar: dar baixa'}
      descricao={
        titulo ? (
          <CabecalhoDaBaixa titulo={titulo} />
        ) : isError ? (
          <span role="alert" className="text-destructive">
            {(error as Error).message}
          </span>
        ) : (
          <span role="status">Carregando o título…</span>
        )
      }
      comCabecalhoProprio
      onFechar={aoFechar}
      bloqueado={enviando}
      devolverFoco={devolverFoco}
    >
      {titulo && !titulo.pode_dar_baixa && (
        <div className="space-y-3">
          <p className="text-sm text-foreground">
            Este título está {titulo.status.toLowerCase()}: não há baixa a dar.
          </p>
          <Button
            type="button"
            variant="outline"
            onClick={aoFechar}
            className="min-h-11 sm:min-h-9"
          >
            Fechar
          </Button>
        </div>
      )}
      {titulo && titulo.pode_dar_baixa && (
        <Abas
          rotulo="Como receber ou pagar"
          atual={atual}
          manterMontado="visitadas"
          aoMudar={(chave) => setAba(chave as AbaDaBaixa)}
          abas={disponiveis.map((chave) =>
            chave === 'baixa'
              ? {
                  chave,
                  rotulo: 'Dar baixa',
                  conteudo: (
                    <FormularioDaBaixa
                      titulo={titulo}
                      aoConcluir={aoConcluir}
                      aoCancelar={aoFechar}
                    />
                  ),
                }
              : chave === 'pix'
                ? {
                    chave,
                    rotulo: 'Pix',
                    conteudo: (
                      <>
                        <PixDoTitulo idTitulo={titulo.id_titulo} />
                        <Button
                          type="button"
                          variant="outline"
                          onClick={aoFechar}
                          className="min-h-11 self-start sm:min-h-9"
                        >
                          Fechar
                        </Button>
                      </>
                    ),
                  }
                : {
                    chave,
                    rotulo: `Usar crédito · ${formatarReais(titulo.credito_disponivel)}`,
                    conteudo: (
                      <CreditoDoTitulo
                        titulo={titulo}
                        aoConcluir={aoConcluir}
                        aoCancelar={aoFechar}
                      />
                    ),
                  },
          )}
        />
      )}
    </DialogoDeFormulario>
  )
}
