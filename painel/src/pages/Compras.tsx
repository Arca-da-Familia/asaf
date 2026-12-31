// v9.6f - COMPRAS (escolhas do Presidente: no computador, `fin-compras-2` opção 1, "Quadro por etapa, só o mês escolhido"; no celular, `fin-compras`
// opção 2, "Cartões com Aprovar").
//
// No computador: o mês e os filtros no alto (quem pediu, a faixa de valor da alçada, "Só a minha assinatura" e a busca), a faixa amarela com os pedidos de
// meses anteriores que ainda esperam alguém, e três colunas largas (a coluna do módulo recolhe ao entrar: `telaLarga` em lib/modulos.ts). Os outros meses
// ficam em "Arquivadas". No celular: só o que espera a assinatura da pessoa, de qualquer mês; "Ver todos os pedidos" abre o quadro.
//
// Quem pode assinar é o servidor que diz (`posso_aprovar`), e aprovar revalida tudo lá: a alçada, o cargo ou a delegação, quem pediu e as cotações. O que a
// pessoa escolhe nos filtros fica no endereço (dá para mandar o link).
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query'
import {
  CircleDollarSign,
  Clock,
  Folder,
  Plus,
  Search,
  User,
  type LucideIcon,
} from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { useNavigationType, useSearchParams } from 'react-router'
import { z } from 'zod'

import { CAMPO, Rotulado } from '@/components/compras/campos'
import { CartaoDoPedido } from '@/components/compras/CartaoDoPedido'
import { PedidoAberto } from '@/components/compras/PedidoAberto'
import { ColunaDoQuadro } from '@/components/data/ColunaDoQuadro'
import { SeletorDoMes } from '@/components/data/SeletorDoMes'
import { DialogoDeFormulario } from '@/components/feedback/DialogoDeFormulario'
import { FormShell } from '@/components/forms/FormShell'
import { PageHeader } from '@/components/layout/PageHeader'
import { Button } from '@/components/ui/button'
import { faixaDoValor, faixaEmTexto } from '@/lib/alcadas'
import {
  ApiError,
  aprovarSolicitacaoCompra,
  criarSolicitacaoCompra,
  listarAlcadasAprovacao,
  listarFornecedores,
  listarPlanoContas,
  listarSolicitacoesCompra,
  obterQuadroDeCompras,
  reprovarSolicitacaoCompra,
  type FiltrosDeCompras,
  type SolicitacaoCompra,
} from '@/lib/api'
import { ehCelular } from '@/lib/celular'
import { formatarReais, plural } from '@/lib/lugares-da-visao-geral'
import { mesDeHoje, mesValido, nomeCurtoDoMes, nomeDoMes } from '@/lib/meses'
import {
  reprovarSolicitacaoSchema,
  solicitacaoCompraCriarSchema,
} from '@/lib/schemas'
import { useDebounce } from '@/lib/use-debounce'
import { useMe } from '@/lib/use-me'
import { cn } from '@/lib/utils'

const CAIXA =
  'flex min-h-11 flex-nowrap items-center gap-2 rounded-xl border border-input bg-card px-3 text-[13.5px] font-semibold sm:min-h-10'

function EscolhaNoAlto({
  icone: Icone,
  rotulo,
  valor,
  aoMudar,
  children,
}: {
  icone: LucideIcon
  rotulo: string
  valor: string
  aoMudar: (valor: string) => void
  children: ReactNode
}) {
  return (
    <span className={cn(CAIXA, 'pr-1 max-sm:w-full')}>
      <Icone aria-hidden="true" className="h-[17px] w-[17px] shrink-0" />
      <select
        aria-label={rotulo}
        value={valor}
        onChange={(e) => aoMudar(e.target.value)}
        className="min-h-9 min-w-0 flex-1 rounded-lg bg-card text-base font-semibold sm:max-w-42 sm:text-[13.5px]"
      >
        {children}
      </select>
    </span>
  )
}

function Interruptor({
  ligado,
  aoMudar,
  children,
}: {
  ligado: boolean
  aoMudar: (ligado: boolean) => void
  children: ReactNode
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={ligado}
      onClick={() => aoMudar(!ligado)}
      className={cn(CAIXA, 'whitespace-nowrap max-sm:w-full')}
    >
      <span
        aria-hidden="true"
        className={cn(
          'flex h-6 w-10 shrink-0 items-center rounded-full border-2 px-0.5',
          ligado
            ? 'justify-end border-primary bg-primary'
            : 'border-input bg-secondary',
        )}
      >
        <span
          className={cn(
            'h-4 w-4 rounded-full',
            ligado ? 'bg-primary-foreground' : 'bg-input',
          )}
        />
      </span>
      {children}
    </button>
  )
}

function NovaSolicitacao({
  aoFechar,
  aoCriar,
  devolverFoco,
}: {
  aoFechar: () => void
  aoCriar: () => void
  devolverFoco: () => HTMLElement | null
}) {
  const queryClient = useQueryClient()
  const { data: contas } = useQuery({
    queryKey: ['plano-contas'],
    queryFn: listarPlanoContas,
  })
  const { data: fornecedores } = useQuery({
    queryKey: ['fornecedores'],
    queryFn: listarFornecedores,
  })
  const { data: alcadas } = useQuery({
    queryKey: ['alcadas-aprovacao'],
    queryFn: listarAlcadasAprovacao,
  })
  const criar = useMutation({
    mutationFn: (v: z.infer<typeof solicitacaoCompraCriarSchema>) =>
      criarSolicitacaoCompra(v),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['solicitacoes-compra'] })
      aoCriar()
    },
  })
  return (
    <DialogoDeFormulario
      titulo="Nova solicitação de compra"
      descricao={
        <p>
          A despesa do dia a dia não passa por aqui: é lançada em Registrar
          saída, com a nota fiscal. Compras é para o que precisa de aprovação
          antes de comprar.
        </p>
      }
      onFechar={aoFechar}
      bloqueado={criar.isPending}
      devolverFoco={devolverFoco}
    >
      <FormShell<z.infer<typeof solicitacaoCompraCriarSchema>>
        schema={solicitacaoCompraCriarSchema}
        defaultValues={{
          descricao: '',
          justificativa: '',
          valor_estimado: 0,
          id_conta_contabil: 0,
        }}
        onSubmit={(v) => criar.mutateAsync(v)}
        className="v3-space-y-0 grid gap-3 sm:grid-cols-2"
      >
        {(form) => {
          const erros = form.formState.errors
          const valor = Number(form.watch('valor_estimado'))
          return (
            <>
              <Rotulado
                rotulo="O que comprar"
                erro={erros.descricao?.message}
                className="sm:col-span-2"
              >
                {(id) => (
                  <input
                    id={id}
                    autoFocus
                    {...form.register('descricao')}
                    className={CAMPO}
                  />
                )}
              </Rotulado>
              <Rotulado
                rotulo="Valor estimado (R$)"
                erro={erros.valor_estimado?.message}
              >
                {(id) => (
                  <input
                    id={id}
                    type="number"
                    step="0.01"
                    {...form.register('valor_estimado')}
                    className={CAMPO}
                  />
                )}
              </Rotulado>
              <Rotulado
                rotulo="Conta contábil (Despesa)"
                erro={erros.id_conta_contabil?.message}
              >
                {(id) => (
                  <select
                    id={id}
                    {...form.register('id_conta_contabil')}
                    className={CAMPO}
                  >
                    <option value="0">Escolha…</option>
                    {(contas ?? [])
                      .filter((c) => c.tipo === 'Despesa' && !c.sintetica)
                      .map((c) => (
                        <option key={c.id_conta} value={c.id_conta}>
                          {c.codigo_contabil} — {c.descricao_conta}
                        </option>
                      ))}
                  </select>
                )}
              </Rotulado>
              <Rotulado
                rotulo="Fornecedor (opcional)"
                erro={erros.id_fornecedor?.message}
                className="sm:col-span-2"
              >
                {(id) => (
                  <select
                    id={id}
                    {...form.register('id_fornecedor')}
                    className={CAMPO}
                  >
                    <option value="">Ainda não sei</option>
                    {(fornecedores ?? []).map((f) => (
                      <option key={f.id_fornecedor} value={f.id_fornecedor}>
                        {f.razao_social}
                      </option>
                    ))}
                  </select>
                )}
              </Rotulado>
              <Rotulado
                rotulo="Por quê (opcional)"
                erro={erros.justificativa?.message}
                className="sm:col-span-2"
              >
                {(id) => (
                  <textarea
                    id={id}
                    rows={2}
                    {...form.register('justificativa')}
                    className={cn(CAMPO, 'py-2')}
                  />
                )}
              </Rotulado>
              {/* só avisa: o pedido pode ser feito assim mesmo */}
              <div
                role="status"
                className="text-sm font-semibold text-ouro-texto empty:hidden sm:col-span-2"
              >
                {valor > 0 &&
                  faixaDoValor(alcadas ?? [], valor)
                    ?.falta_quem_assine_se_eu_pedir &&
                  'Uma das duas assinaturas deste valor seria a sua, e quem pede não assina: ninguém conseguirá concluir a aprovação. Peça a outra pessoa para fazer este pedido.'}
              </div>
              <BotoesDaJanela
                texto={criar.isPending ? 'Salvando…' : 'Criar solicitação'}
                ocupado={criar.isPending}
                aoFechar={aoFechar}
              />
            </>
          )
        }}
      </FormShell>
    </DialogoDeFormulario>
  )
}

function BotoesDaJanela({
  texto,
  ocupado,
  aoFechar,
}: {
  texto: string
  ocupado: boolean
  aoFechar: () => void
}) {
  return (
    <div className="flex flex-wrap justify-end gap-2 sm:col-span-2">
      <Button
        type="button"
        variant="outline"
        className="min-h-11"
        disabled={ocupado}
        onClick={aoFechar}
      >
        Cancelar
      </Button>
      <Button type="submit" className="min-h-11" disabled={ocupado}>
        {texto}
      </Button>
    </div>
  )
}

function Reprovar({
  pedido,
  aoFechar,
  aoReprovar,
  devolverFoco,
}: {
  pedido: SolicitacaoCompra
  aoFechar: () => void
  aoReprovar: (mensagem: string) => void
  devolverFoco: () => HTMLElement | null
}) {
  const queryClient = useQueryClient()
  const reprovar = useMutation({
    mutationFn: (v: z.infer<typeof reprovarSolicitacaoSchema>) =>
      reprovarSolicitacaoCompra(pedido.id_solicitacao, v.motivo),
    onSuccess: async (r) => {
      await queryClient.invalidateQueries({ queryKey: ['solicitacoes-compra'] })
      aoReprovar(r.mensagem)
    },
  })
  return (
    <DialogoDeFormulario
      titulo="Reprovar o pedido"
      descricao={
        <p>
          {pedido.descricao}, {formatarReais(pedido.valor_estimado)}. Reprovado
          não volta: quem pediu faz um pedido novo.
        </p>
      }
      onFechar={aoFechar}
      bloqueado={reprovar.isPending}
      devolverFoco={devolverFoco}
    >
      <FormShell<z.infer<typeof reprovarSolicitacaoSchema>>
        schema={reprovarSolicitacaoSchema}
        defaultValues={{ motivo: '' }}
        onSubmit={(v) => reprovar.mutateAsync(v)}
      >
        {(form) => (
          <>
            <Rotulado
              rotulo="Motivo da reprovação"
              erro={form.formState.errors.motivo?.message}
            >
              {(id) => (
                <textarea
                  id={id}
                  rows={2}
                  autoFocus
                  {...form.register('motivo')}
                  className={cn(CAMPO, 'py-2')}
                />
              )}
            </Rotulado>
            <BotoesDaJanela
              texto={
                reprovar.isPending ? 'Reprovando…' : 'Confirmar reprovação'
              }
              ocupado={reprovar.isPending}
              aoFechar={aoFechar}
            />
          </>
        )}
      </FormShell>
    </DialogoDeFormulario>
  )
}

function Arquivadas({
  meses,
  aoEscolher,
  aoFechar,
  devolverFoco,
}: {
  meses: { mes: string; total: number }[]
  aoEscolher: (mes: string) => void
  aoFechar: () => void
  devolverFoco: () => HTMLElement | null
}) {
  return (
    <DialogoDeFormulario
      titulo="Arquivadas"
      descricao={<p>Os pedidos dos outros meses. Escolha o mês para ver.</p>}
      onFechar={aoFechar}
      devolverFoco={devolverFoco}
    >
      {meses.length === 0 ? (
        <p className="text-sm">Nenhum outro mês tem pedido de compra.</p>
      ) : (
        <ul className="flex flex-col gap-1.5">
          {meses.map((m) => (
            <li key={m.mes}>
              <Button
                type="button"
                variant="outline"
                className="min-h-11 w-full justify-between"
                onClick={() => aoEscolher(m.mes)}
              >
                <span>{nomeDoMes(m.mes)}</span>
                <span className="text-muted-foreground">
                  {plural(m.total, 'pedido', 'pedidos')}
                </span>
              </Button>
            </li>
          ))}
        </ul>
      )}
      <div className="mt-4 flex justify-end">
        <Button
          type="button"
          variant="outline"
          className="min-h-11"
          onClick={aoFechar}
        >
          Fechar
        </Button>
      </div>
    </DialogoDeFormulario>
  )
}

/** "1 pedido de outubro ainda espera assinatura" / "3 pedidos de meses anteriores ainda esperam assinatura" */
function fraseDosOutrosMeses(pedidos: SolicitacaoCompra[], mes: string) {
  const meses = new Set(
    pedidos.map((p) =>
      p.data_solicitacao ? mesDeHoje(new Date(`${p.data_solicitacao}Z`)) : '',
    ),
  )
  const [unico] = meses
  const quando =
    meses.size === 1 && unico
      ? (unico.slice(0, 4) === mes.slice(0, 4)
          ? nomeCurtoDoMes(unico)
          : nomeDoMes(unico)
        ).toLowerCase()
      : 'meses anteriores'
  return pedidos.length === 1
    ? `1 pedido de ${quando} ainda espera assinatura`
    : `${pedidos.length} pedidos de ${quando} ainda esperam assinatura`
}

const soma = (pedidos: SolicitacaoCompra[]) =>
  pedidos.reduce((total, p) => total + p.valor_estimado, 0)

type Janela =
  | { tipo: 'nova' | 'arquivadas' }
  | { tipo: 'pedido' | 'reprovar'; id: number }
  | null

export function ComprasPage() {
  const [endereco, setEndereco] = useSearchParams()
  const [{ celular, mesAtual }] = useState(() => ({
    celular: ehCelular(),
    mesAtual: mesDeHoje(),
  }))
  const { data: eu } = useMe()
  const queryClient = useQueryClient()

  const mes = mesValido(endereco.get('mes')) ?? mesAtual
  const quem = endereco.get('quem') ?? ''
  const faixa = endereco.get('faixa') ?? ''
  const soMinha = endereco.get('minha') === '1'
  // no celular a tela abre no que espera a assinatura da pessoa; o quadro inteiro fica em "Ver todos os pedidos"
  const mostraQuadro = !celular || endereco.get('todos') === '1'
  const buscaDoEndereco = endereco.get('busca') ?? ''
  const [busca, setBusca] = useState(buscaDoEndereco)
  const buscaEspera = useDebounce(busca.trim())

  // o endereço da tela só muda no redesenho: duas escolhas seguidas partiriam do mesmo endereço, e a segunda apagaria a primeira. As escolhas daqui são
  // sempre REPLACE; só o que vem de fora (voltar, avançar, o link do menu) entra pelo redesenho, que chega atrasado e desfaria a escolha mais nova
  const enderecoMaisNovo = useRef(endereco)
  const chegada = useNavigationType()
  useEffect(() => {
    if (chegada !== 'REPLACE') enderecoMaisNovo.current = endereco
  }, [chegada, endereco])
  // a caixa de busca também acompanha o que vem de fora: o link do menu a limpa, voltar e avançar a refazem
  const [chegou, setChegou] = useState(endereco)
  if (chegada !== 'REPLACE' && chegou !== endereco) {
    setChegou(endereco)
    setBusca(buscaDoEndereco)
  }
  function mudar(chave: string, valor: string) {
    const novo = new URLSearchParams(enderecoMaisNovo.current)
    if (valor) novo.set(chave, valor)
    else novo.delete(chave)
    enderecoMaisNovo.current = novo
    setEndereco(novo, { replace: true })
  }
  useEffect(() => {
    if (buscaDoEndereco !== buscaEspera) mudar('busca', buscaEspera)
    // só quando a pessoa para de digitar: aí a busca vai para o endereço, e é o endereço que vale para o servidor
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [buscaEspera])

  const filtros: FiltrosDeCompras = {
    busca: buscaDoEndereco || undefined,
    so_minha_assinatura: soMinha || undefined,
  }
  if (/^\d+$/.test(quem)) filtros.id_usuario_solicitante = Number(quem)
  const limites = /^(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)?$/.exec(faixa)
  if (limites) {
    filtros.valor_min = Number(limites[1])
    if (limites[2]) filtros.valor_max = Number(limites[2])
  }

  const quadro = useQuery({
    queryKey: ['solicitacoes-compra', 'quadro', mes, filtros],
    queryFn: () => obterQuadroDeCompras(mes, filtros),
    enabled: mostraQuadro,
    placeholderData: keepPreviousData,
  })
  const minhas = useQuery({
    queryKey: ['solicitacoes-compra', 'minhas'],
    queryFn: () => listarSolicitacoesCompra({ so_minha_assinatura: true }),
    enabled: !mostraQuadro,
  })
  const { data: alcadas } = useQuery({
    queryKey: ['alcadas-aprovacao'],
    queryFn: listarAlcadasAprovacao,
    enabled: mostraQuadro,
  })
  const consulta = mostraQuadro ? quadro : minhas
  const itens = quadro.data?.itens ?? []
  const deOutrosMeses = quadro.data?.de_outros_meses ?? []
  const todos = mostraQuadro
    ? [...itens, ...deOutrosMeses]
    : (minhas.data ?? [])

  const [janela, setJanela] = useState<Janela>(null)
  const [verOutros, setVerOutros] = useState(false)
  const [erros, setErros] = useState<Record<number, string>>({})
  const [aviso, setAviso] = useState('')
  const linhaDoAviso = useRef<HTMLParagraphElement>(null)
  const quemAbriu = useRef<HTMLElement | null>(null)
  // o botão que abriu a janela pode ter sumido (o pedido mudou de coluna): aí o foco vai para o aviso do que aconteceu
  const devolverFoco = () =>
    quemAbriu.current?.isConnected ? quemAbriu.current : linhaDoAviso.current

  function abrir(nova: Janela) {
    if (!janela) quemAbriu.current = document.activeElement as HTMLElement
    setAviso('')
    setJanela(nova)
  }

  const aprovar = useMutation({
    mutationFn: (p: SolicitacaoCompra) =>
      aprovarSolicitacaoCompra(p.id_solicitacao),
    onSuccess: async (r, p) => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['solicitacoes-compra'] }),
        queryClient.invalidateQueries({ queryKey: ['titulos'] }),
      ])
      setErros((atual) => ({ ...atual, [p.id_solicitacao]: '' }))
      setJanela(null)
      setAviso(`${p.descricao}: ${r.mensagem}`)
      linhaDoAviso.current?.focus()
    },
    onError: (erro, p) => {
      setErros((atual) => ({
        ...atual,
        [p.id_solicitacao]:
          erro instanceof ApiError
            ? erro.detail
            : 'Não foi possível aprovar agora (sem conexão com o servidor). Tente de novo.',
      }))
      // a recusa quer dizer que algo mudou (a faixa, o mandato, outra pessoa decidiu): a tela mostra o de agora
      void queryClient.invalidateQueries({ queryKey: ['solicitacoes-compra'] })
    },
  })

  const cartao = (p: SolicitacaoCompra) => (
    <CartaoDoPedido
      key={p.id_solicitacao}
      pedido={p}
      meuId={eu?.id_usuario}
      grande={!mostraQuadro}
      aprovando={
        aprovar.isPending &&
        aprovar.variables.id_solicitacao === p.id_solicitacao
      }
      ocupado={aprovar.isPending}
      erro={erros[p.id_solicitacao]}
      aoAprovar={() => {
        setAviso('')
        aprovar.mutate(p)
      }}
      aoReprovar={() => abrir({ tipo: 'reprovar', id: p.id_solicitacao })}
      aoAbrir={() => abrir({ tipo: 'pedido', id: p.id_solicitacao })}
    />
  )

  const idNaJanela = janela && 'id' in janela ? janela.id : null
  const naJanela = todos.find((p) => p.id_solicitacao === idNaJanela)
  const esperando = itens.filter((p) => p.etapa === 'esperando')
  const aprovadas = itens.filter(
    (p) => p.etapa === 'aprovada' || p.etapa === 'paga',
  )
  const reprovadas = itens.filter((p) => p.etapa === 'reprovada')
  const faixas = (alcadas ?? []).filter((a) => a.ativo)

  return (
    <>
      <PageHeader
        titulo="Compras"
        descricao={
          celular
            ? undefined
            : 'Pedido → aprovação pela alçada → pagamento. Quem pede nunca aprova a própria compra.'
        }
        trilha={[
          { rotulo: 'Início', href: '/' },
          { rotulo: 'Financeiro', href: '/financeiro' },
          { rotulo: 'Compras' },
        ]}
        acoes={
          <Button
            type="button"
            className={cn(
              'min-h-11 sm:min-h-10',
              celular &&
                'bg-brand-secondary font-extrabold text-brand-secondary-foreground hover:bg-brand-secondary/90',
            )}
            onClick={() => abrir({ tipo: 'nova' })}
          >
            <Plus aria-hidden="true" />
            {celular ? 'Novo' : 'Nova solicitação'}
          </Button>
        }
      />

      <p
        ref={linhaDoAviso}
        tabIndex={-1}
        role="status"
        data-aviso-compras
        className={cn(
          'text-sm font-semibold text-verde-texto [overflow-wrap:anywhere]',
          aviso && 'mb-3',
        )}
      >
        {aviso}
      </p>

      {consulta.isError && (
        <p role="alert" className="mb-3 text-sm text-destructive">
          Não deu para ver os pedidos agora: {(consulta.error as Error).message}
        </p>
      )}

      {!mostraQuadro && (
        <div className="flex flex-col gap-3">
          <h2 className="font-titulo text-base font-bold">
            Esperando a sua assinatura
            {minhas.data && ` · ${minhas.data.length}`}
          </h2>
          {minhas.isLoading && <Carregando />}
          {minhas.data?.length === 0 && (
            <p className="text-sm text-muted-foreground">
              Nenhum pedido espera a sua assinatura.
            </p>
          )}
          {!!minhas.data?.length && (
            <ul className="flex flex-col gap-3">{minhas.data.map(cartao)}</ul>
          )}
          <Button
            type="button"
            variant="outline"
            className="min-h-[46px] w-full bg-card font-bold"
            onClick={() => mudar('todos', '1')}
          >
            Ver todos os pedidos
          </Button>
        </div>
      )}

      {mostraQuadro && (
        <div className="flex flex-col gap-3">
          {celular && (
            <Button
              type="button"
              variant="outline"
              className="min-h-[46px] w-full bg-card font-bold"
              onClick={() => mudar('todos', '')}
            >
              Só o que espera a minha assinatura
            </Button>
          )}
          <div
            role="search"
            aria-label="Filtros dos pedidos"
            className="flex flex-wrap items-center gap-2"
          >
            <SeletorDoMes
              mes={mes}
              aoMudar={(m) => mudar('mes', m === mesAtual ? '' : m)}
              className="sm:min-h-10 sm:[&>span]:min-w-36"
            />
            <EscolhaNoAlto
              icone={User}
              rotulo="Quem pediu"
              valor={quem}
              aoMudar={(v) => mudar('quem', v)}
            >
              <option value="">Quem pediu: todos</option>
              {(quadro.data?.solicitantes ?? []).map((s) => (
                <option key={s.id_usuario} value={s.id_usuario}>
                  {s.nome}
                </option>
              ))}
            </EscolhaNoAlto>
            <EscolhaNoAlto
              icone={CircleDollarSign}
              rotulo="Faixa de valor"
              valor={faixa}
              aoMudar={(v) => mudar('faixa', v)}
            >
              <option value="">Valor: qualquer faixa</option>
              {faixas.map((a) => (
                <option
                  key={a.id_alcada}
                  value={`${a.valor_minimo}-${a.valor_maximo ?? ''}`}
                >
                  {faixaEmTexto(a)}
                </option>
              ))}
            </EscolhaNoAlto>
            <Interruptor
              ligado={soMinha}
              aoMudar={(l) => mudar('minha', l ? '1' : '')}
            >
              Só a minha assinatura
            </Interruptor>
            <span className={cn(CAIXA, 'min-w-28 flex-1 max-sm:w-full')}>
              <Search
                aria-hidden="true"
                className="h-[17px] w-[17px] shrink-0"
              />
              <input
                type="search"
                aria-label="Procurar pelo pedido, por quem pediu ou pelo fornecedor"
                placeholder="Procurar"
                value={busca}
                onChange={(e) => setBusca(e.target.value)}
                className="min-h-9 w-full min-w-0 bg-transparent text-base font-normal sm:text-[13.5px]"
              />
            </span>
            <Button
              type="button"
              variant="outline"
              className="min-h-11 rounded-xl bg-card font-bold max-sm:w-full sm:min-h-10"
              onClick={() => abrir({ tipo: 'arquivadas' })}
            >
              <Folder aria-hidden="true" />
              Arquivadas
            </Button>
          </div>

          {deOutrosMeses.length > 0 && (
            <section
              aria-label="Pedidos de meses anteriores que esperam assinatura"
              className="flex flex-col gap-2.5 rounded-xl border border-border bg-ouro-tinta px-3 py-2"
            >
              <div className="flex items-center gap-2.5 text-[13.5px]">
                <Clock
                  aria-hidden="true"
                  className="h-[18px] w-[18px] shrink-0 text-ouro-texto"
                />
                <p className="min-w-0 flex-1 [overflow-wrap:anywhere]">
                  <strong>{fraseDosOutrosMeses(deOutrosMeses, mes)}</strong>{' '}
                  {deOutrosMeses.length === 1
                    ? `(${deOutrosMeses[0]!.descricao}, ${formatarReais(deOutrosMeses[0]!.valor_estimado)}). Ele aparece aqui até ser decidido, para não ser esquecido.`
                    : `(${formatarReais(soma(deOutrosMeses))}). Eles aparecem aqui até serem decididos, para não serem esquecidos.`}
                </p>
                <button
                  type="button"
                  aria-expanded={verOutros}
                  onClick={() => setVerOutros((v) => !v)}
                  className="min-h-9 shrink-0 px-1 font-bold text-azul-texto underline-offset-4 hover:underline"
                >
                  {verOutros ? 'Esconder' : 'Ver'}
                </button>
              </div>
              {verOutros && (
                <ul className="grid max-h-[60vh] gap-2.5 overflow-y-auto pb-1 md:grid-cols-2 lg:grid-cols-3">
                  {deOutrosMeses.map(cartao)}
                </ul>
              )}
            </section>
          )}

          {quadro.isLoading ? (
            <Carregando />
          ) : (
            quadro.data && (
              <div
                className={cn(
                  'grid items-stretch gap-3 lg:min-h-[420px] lg:grid-cols-3',
                  quadro.isPlaceholderData && 'opacity-60',
                )}
                aria-busy={quadro.isPlaceholderData}
              >
                <ColunaDoQuadro
                  titulo="Esperando assinatura"
                  itens={esperando}
                  resumo={
                    esperando.length > 0
                      ? formatarReais(soma(esperando))
                      : undefined
                  }
                  vazio="Nada esperando assinatura neste mês."
                >
                  {cartao}
                </ColunaDoQuadro>
                <ColunaDoQuadro
                  titulo="Aprovadas"
                  itens={aprovadas}
                  vazio="Nenhuma aprovada neste mês."
                  pe="Aprovada, a compra vira um título a pagar em Saídas."
                >
                  {cartao}
                </ColunaDoQuadro>
                <ColunaDoQuadro
                  titulo="Reprovadas"
                  itens={reprovadas}
                  vazio="Nenhuma reprovada neste mês."
                  pe="Reprovada não volta: quem pediu faz um pedido novo."
                >
                  {cartao}
                </ColunaDoQuadro>
              </div>
            )
          )}
        </div>
      )}

      {janela?.tipo === 'nova' && (
        <NovaSolicitacao
          aoFechar={() => setJanela(null)}
          aoCriar={() => {
            setJanela(null)
            setAviso('Solicitação de compra criada.')
            // o pedido novo é deste mês: quem estava olhando outro volta para ele
            mudar('mes', '')
          }}
          devolverFoco={devolverFoco}
        />
      )}
      {janela?.tipo === 'arquivadas' && (
        <Arquivadas
          meses={(quadro.data?.meses ?? []).filter((m) => m.mes !== mes)}
          aoEscolher={(m) => {
            setJanela(null)
            mudar('mes', m === mesAtual ? '' : m)
          }}
          aoFechar={() => setJanela(null)}
          devolverFoco={devolverFoco}
        />
      )}
      {janela?.tipo === 'pedido' && naJanela && (
        <PedidoAberto
          pedido={naJanela}
          meuId={eu?.id_usuario}
          aprovando={aprovar.isPending}
          erro={erros[naJanela.id_solicitacao]}
          aoAprovar={() => aprovar.mutate(naJanela)}
          aoReprovar={() =>
            abrir({ tipo: 'reprovar', id: naJanela.id_solicitacao })
          }
          aoFechar={() => setJanela(null)}
          devolverFoco={devolverFoco}
        />
      )}
      {janela?.tipo === 'reprovar' && naJanela && (
        <Reprovar
          pedido={naJanela}
          aoFechar={() => setJanela(null)}
          aoReprovar={(mensagem) => {
            setJanela(null)
            setAviso(`${naJanela.descricao}: ${mensagem}`)
          }}
          devolverFoco={devolverFoco}
        />
      )}
    </>
  )
}

function Carregando() {
  return (
    <p role="status" className="text-sm text-muted-foreground">
      Carregando os pedidos…
    </p>
  )
}
