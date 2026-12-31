import { useQuery } from '@tanstack/react-query'
import { ArrowUpFromLine, ChevronDown, Plus, QrCode } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'

import { SeletorDoMes } from '@/components/data/SeletorDoMes'
import { PageHeader } from '@/components/layout/PageHeader'
import { JanelaDaBaixa } from '@/components/titulos/BaixaDoTitulo'
import { DetalheDoTitulo } from '@/components/titulos/DetalheDoTitulo'
import {
  SituacaoDoTitulo,
  TipoDoTitulo,
  ValorDoTitulo,
} from '@/components/titulos/pecas'
import { Button } from '@/components/ui/button'
import {
  listarPlanoContas,
  listarTitulosDoMes,
  obterTitulo,
  resumirTitulos,
  urlArquivo,
  type TituloDaLista,
} from '@/lib/api'
import { porPaginaNaTela } from '@/lib/celular'
import { formatarData } from '@/lib/datas'
import { formatarReais, plural } from '@/lib/lugares-da-visao-geral'
import { useMenuDoModuloRecolhido } from '@/lib/menu-do-modulo'
import { mesDeHoje, mesValido } from '@/lib/meses'
import {
  diaEMes,
  ehEntrada,
  podeDarBaixa,
  rotaDoNovoTitulo,
  useEhCelular,
  useLarguraDe,
  CHAVE_DO_TITULO,
  type AbaDaBaixa,
} from '@/lib/titulos'
import { cn } from '@/lib/utils'

const TITULOS_POR_PAGINA = 25
// com o menu do módulo recolhido, a lista com o título aberto ao lado (pedido do Presidente na rodada 7); em tela larga também
const LARGURA_DO_LADO = 880
const LARGURA_LARGA = 1280

type Leiaute = 'tabela' | 'lado' | 'cartoes'
type Tipo = 'A Receber' | 'A Pagar'

const SEGMENTOS: { tipo?: Tipo; rotulo: string; rota: string }[] = [
  { tipo: 'A Receber', rotulo: 'Entradas', rota: '/financeiro/entradas' },
  { tipo: 'A Pagar', rotulo: 'Saídas', rota: '/financeiro/saidas' },
  { rotulo: 'Todos', rota: '/financeiro/titulos' },
]

/** AAAA-MM-DD de ontem no aparelho de quem usa (Belém): o último dia que já pode estar em atraso. */
function ontem(): string {
  const d = new Date(Date.now() - 24 * 3600 * 1000)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

const botaoPequeno = 'min-h-11 px-3 sm:min-h-8'

// Títulos = as entradas (a receber) e as saídas (a pagar). v9.6d (escolhas do Presidente, rodada 7, `fin-titulos`): Entradas, Saídas e Todos na mesma
// tela (os três botões do alto; as três rotas continuam), o mês no alto com as setas e "Todo o período", e a situação, a categoria e a busca junto da
// lista. Com o menu do módulo aberto, a tabela; com ele recolhido (ou tela larga), a lista com o título aberto ao lado; no celular, um cartão por
// título com "Dar baixa" (e o Pix, nas entradas) ali mesmo, logo depois do mês: o resumo e os filtros ficam recolhidos em "Procurar e filtrar", no
// começo da tela (decisão do Presidente, 30/12/2026). Clicar no título abre a página dele. "Baixar" abre a janela da baixa (no celular,
// a tela própria). Os filtros ficam no endereço (`?mes=2026-10&status=Pendente&pagina=2`). A Visão geral abre esta tela com `?vencidos=1` (só o que venceu e
// não foi pago, de qualquer mês), `?baixar=<título>` (a janela da baixa já aberta) e `?novo=1` (vai para a página do novo título).
export function TitulosPage({ tipoFixo }: { tipoFixo?: Tipo }) {
  const [filtros, setFiltros] = useSearchParams()
  const navegar = useNavigate()
  const celular = useEhCelular()
  const recolhido = useMenuDoModuloRecolhido()
  const area = useRef<HTMLElement>(null)
  const largura = useLarguraDe(area)
  const leiaute: Leiaute = celular
    ? 'cartoes'
    : (recolhido && largura >= LARGURA_DO_LADO) || largura >= LARGURA_LARGA
      ? 'lado'
      : 'tabela'
  // calculados uma vez ao abrir a tela (a regra de pureza do React não aceita ler o relógio a cada desenho)
  const [ateOntem] = useState(ontem)
  const [porPagina] = useState(() => porPaginaNaTela(TITULOS_POR_PAGINA))
  const [aviso, setAviso] = useState<string | null>(null)
  const [escolhido, setEscolhido] = useState<number | null>(null)
  const ultimoBotao = useRef<HTMLElement | null>(null)

  const soVencidos = filtros.get('vencidos') === '1'
  const todoPeriodo = soVencidos || filtros.get('periodo') === 'todos'
  const mes = todoPeriodo ? '' : (mesValido(filtros.get('mes')) ?? mesDeHoje())
  const status = soVencidos ? 'Pendente' : (filtros.get('status') ?? '')
  const tipoTitulo = tipoFixo ?? filtros.get('tipo') ?? ''
  const categoria = filtros.get('categoria') ?? ''
  const busca = filtros.get('busca') ?? ''
  const pagina = Math.max(1, Number(filtros.get('pagina') ?? '1') || 1)
  const baixando = Number(filtros.get('baixar')) || null
  const abaDaBaixa = (filtros.get('aba') as AbaDaBaixa | null) ?? 'baixa'

  function mudar(novos: Record<string, string | null>, manterPagina = false) {
    const proximo = new URLSearchParams(filtros)
    for (const [chave, valor] of Object.entries(novos)) {
      if (valor === null || valor === '') proximo.delete(chave)
      else proximo.set(chave, valor)
    }
    if (!('pagina' in novos) && !manterPagina) proximo.delete('pagina')
    setFiltros(proximo, { replace: true })
  }

  // "Novo título" da Visão geral (`?novo=1`): a página própria do título novo
  const pediuNovo = filtros.get('novo') === '1'
  useEffect(() => {
    if (pediuNovo) navegar(rotaDoNovoTitulo(tipoFixo), { replace: true })
  }, [pediuNovo, tipoFixo, navegar])

  // no celular a baixa é uma tela própria, também quando vem da Visão geral (`?baixar=`)
  useEffect(() => {
    if (baixando && celular)
      navegar(
        `/financeiro/titulos/${baixando}/baixa${abaDaBaixa !== 'baixa' ? `?aba=${abaDaBaixa}` : ''}`,
        { replace: true },
      )
  }, [baixando, celular, abaDaBaixa, navegar])

  function abrirBaixa(t: { id_titulo: number }, aba: AbaDaBaixa = 'baixa') {
    if (celular) {
      navegar(
        `/financeiro/titulos/${t.id_titulo}/baixa${aba !== 'baixa' ? `?aba=${aba}` : ''}`,
      )
      return
    }
    ultimoBotao.current = document.activeElement as HTMLElement | null
    setAviso(null)
    mudar(
      { baixar: String(t.id_titulo), aba: aba === 'baixa' ? null : aba },
      true,
    )
  }

  function fecharBaixa() {
    mudar({ baixar: null, aba: null }, true)
  }

  // a busca por texto espera a pessoa parar de digitar antes de ir ao servidor
  const [textoBusca, setTextoBusca] = useState(busca)
  useEffect(() => {
    if (textoBusca === busca) return
    const espera = setTimeout(() => mudar({ busca: textoBusca }), 400)
    return () => clearTimeout(espera)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [textoBusca])

  const consulta = {
    status: status || undefined,
    tipo_titulo: tipoTitulo || undefined,
    mes: mes || undefined,
    data_ate: soVencidos ? ateOntem : undefined,
    id_conta_contabil: categoria ? Number(categoria) : undefined,
    busca: busca || undefined,
  }
  const { data: titulos } = useQuery({
    queryKey: ['titulos', 'lista', consulta, pagina, porPagina],
    queryFn: () =>
      listarTitulosDoMes({ ...consulta, pagina, por_pagina: porPagina }),
  })
  const { data: resumo } = useQuery({
    queryKey: ['titulos', 'resumo', consulta],
    queryFn: () => resumirTitulos(consulta),
  })
  const { data: contas } = useQuery({
    queryKey: ['plano-contas'],
    queryFn: listarPlanoContas,
  })
  const categorias = (contas ?? []).filter((c) =>
    tipoFixo === 'A Receber'
      ? c.tipo === 'Receita'
      : tipoFixo === 'A Pagar'
        ? c.tipo === 'Despesa'
        : c.tipo === 'Receita' || c.tipo === 'Despesa',
  )
  const totalDePaginas = Math.max(
    1,
    Math.ceil((resumo?.total ?? 0) / porPagina),
  )
  const lista = titulos ?? []
  const idAberto =
    escolhido && lista.some((t) => t.id_titulo === escolhido)
      ? escolhido
      : (lista[0]?.id_titulo ?? null)
  const { data: aberto } = useQuery({
    queryKey: CHAVE_DO_TITULO(idAberto ?? 0),
    queryFn: () => obterTitulo(idAberto!),
    enabled: leiaute === 'lado' && idAberto !== null,
  })

  const nome =
    tipoFixo === 'A Receber'
      ? 'Entradas'
      : tipoFixo === 'A Pagar'
        ? 'Saídas'
        : 'Todos os títulos'
  // ao trocar entre Entradas, Saídas e Todos, o mês escolhido vai junto
  const doPeriodo = new URLSearchParams()
  if (filtros.get('periodo') === 'todos') doPeriodo.set('periodo', 'todos')
  else if (mesValido(filtros.get('mes')))
    doPeriodo.set('mes', filtros.get('mes')!)
  const sufixoDoPeriodo = doPeriodo.toString() ? `?${doPeriodo}` : ''

  const filtrada = Boolean(
    status || (!tipoFixo && tipoTitulo) || categoria || busca,
  )
  const botaoDoPeriodo = !soVencidos && (
    <Button
      variant="outline"
      className="min-h-11 sm:min-h-9 max-sm:w-full"
      onClick={() =>
        todoPeriodo
          ? mudar({ periodo: null, mes: null })
          : mudar({ periodo: 'todos', mes: null })
      }
    >
      {todoPeriodo ? 'Voltar ao mês atual' : 'Todo o período'}
    </Button>
  )
  // como no desenho: o resumo do mês logo abaixo do mês, e a situação, o tipo, a categoria e a busca junto da lista
  const resumoEFiltros = (
    <>
      {resumo && (
        <p className="mb-3 text-sm text-foreground" aria-live="polite">
          {plural(resumo.total, 'título', 'títulos')} · Original{' '}
          {formatarReais(resumo.soma_original)} · Saldo em aberto{' '}
          {formatarReais(resumo.soma_saldo)}
        </p>
      )}

      <div className="mb-3 flex flex-wrap items-center gap-2">
        {celular && !todoPeriodo && botaoDoPeriodo}
        <select
          aria-label="Situação"
          value={status}
          disabled={soVencidos}
          onChange={(e) => mudar({ status: e.target.value })}
          className="min-h-11 rounded-md border border-input bg-background px-3 text-base sm:min-h-9 sm:text-sm max-sm:w-full"
        >
          <option value="">Todas as situações</option>
          <option value="Pendente">Pendente</option>
          <option value="Pago">Pago</option>
          <option value="Renegociado">Renegociado</option>
          <option value="Cancelado">Cancelado</option>
        </select>
        {!tipoFixo && (
          <select
            aria-label="Tipo"
            value={tipoTitulo}
            onChange={(e) => mudar({ tipo: e.target.value })}
            className="min-h-11 rounded-md border border-input bg-background px-3 text-base sm:min-h-9 sm:text-sm max-sm:w-full"
          >
            <option value="">Todos os tipos</option>
            <option value="A Pagar">A pagar</option>
            <option value="A Receber">A receber</option>
          </select>
        )}
        <select
          aria-label="Categoria"
          value={categoria}
          onChange={(e) => mudar({ categoria: e.target.value })}
          className="min-h-11 rounded-md border border-input bg-background px-3 text-base sm:min-h-9 sm:text-sm max-sm:w-full"
        >
          <option value="">Todas as categorias</option>
          {categorias.map((c) => (
            <option key={c.id_conta} value={c.id_conta}>
              {c.descricao_conta}
            </option>
          ))}
        </select>
        <input
          type="search"
          aria-label="Buscar por descrição, nome ou fornecedor"
          placeholder="Buscar por descrição, nome ou fornecedor"
          value={textoBusca}
          onChange={(e) => setTextoBusca(e.target.value)}
          className="min-h-11 min-w-0 flex-1 rounded-md border border-input bg-background px-3 text-base sm:min-h-9 sm:text-sm max-sm:w-full"
        />
      </div>
    </>
  )

  // enquanto a lista não chega, "Carregando" (e não "Nenhum título", que seria mentira)
  const vazio =
    titulos === undefined ? (
      <p role="status" className="text-sm text-muted-foreground">
        Carregando os títulos…
      </p>
    ) : (
      <p className="text-sm text-muted-foreground">Nenhum título encontrado.</p>
    )

  return (
    <>
      <PageHeader
        titulo={nome}
        descricao={
          tipoFixo === 'A Receber'
            ? 'Títulos a receber: mensalidades, doações, taxas. Escolha o mês.'
            : tipoFixo === 'A Pagar'
              ? 'Títulos a pagar: despesas, compras, reembolsos. Escolha o mês.'
              : 'A pagar e a receber, e a baixa com a conta de onde saiu ou entrou o dinheiro.'
        }
        trilha={[
          { rotulo: 'Financeiro', href: '/financeiro' },
          { rotulo: nome },
        ]}
        acoes={
          // como no desenho: "Novo título" primeiro; nas Saídas ele fica em contorno e "Registrar saída (já paga)" é o botão principal
          <>
            <Button
              asChild
              variant={tipoFixo === 'A Pagar' ? 'outline' : 'default'}
              className="min-h-11 sm:min-h-9"
            >
              <Link to={rotaDoNovoTitulo(tipoFixo)}>
                <Plus aria-hidden="true" />
                Novo título
              </Link>
            </Button>
            {tipoFixo === 'A Pagar' && (
              <Button asChild className="min-h-11 sm:min-h-9">
                <Link to="/financeiro/registrar-saida">
                  <ArrowUpFromLine aria-hidden="true" />
                  Registrar saída (já paga)
                </Link>
              </Button>
            )}
          </>
        }
      />

      {aviso && (
        <p
          role="status"
          className="mb-4 rounded-lg bg-verde-tinta px-3 py-2 text-sm text-foreground"
        >
          {aviso}
        </p>
      )}

      <section
        ref={area}
        // no celular, sem quadro em volta: os cartões ficam na largura toda, como no desenho
        className="rounded-xl border border-border bg-card p-4 max-sm:border-0 max-sm:bg-transparent max-sm:p-0 sm:p-6"
      >
        {celular && (
          <details className="group mb-4 rounded-xl border border-border bg-card px-3">
            <summary className="flex min-h-11 cursor-pointer items-center justify-between text-sm font-bold text-foreground">
              Procurar e filtrar
              <ChevronDown
                aria-hidden="true"
                className="size-5 group-open:rotate-180"
              />
            </summary>
            <div className="pt-1">{resumoEFiltros}</div>
          </details>
        )}
        <div className="mb-4 flex flex-wrap items-center gap-3">
          <nav
            aria-label="Entradas, saídas ou todos"
            className="flex rounded-xl border border-input bg-background p-1 max-sm:w-full max-sm:bg-card"
          >
            {SEGMENTOS.map((s) => {
              const ativo = s.tipo === tipoFixo
              return (
                <Link
                  key={s.rota}
                  to={`${s.rota}${sufixoDoPeriodo}`}
                  aria-current={ativo ? 'page' : undefined}
                  className={cn(
                    'flex min-h-11 flex-1 items-center justify-center rounded-lg px-4 text-sm font-bold sm:min-h-9',
                    ativo
                      ? 'bg-primary text-primary-foreground'
                      : 'text-foreground hover:bg-accent hover:text-accent-foreground',
                  )}
                >
                  {s.rotulo}
                </Link>
              )
            })}
          </nav>
          <span className="flex-1 max-sm:hidden" />
          {todoPeriodo ? (
            <p className="text-sm font-bold text-foreground">
              {soVencidos ? 'Vencidos de qualquer mês' : 'Todo o período'}
            </p>
          ) : (
            <SeletorDoMes
              mes={mes}
              aoMudar={(m) => mudar({ mes: m, periodo: null })}
            />
          )}
          {(!celular || todoPeriodo) && botaoDoPeriodo}
        </div>

        {soVencidos && (
          <div
            role="status"
            className="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-lg bg-perigo-tinta px-3 py-2 text-sm text-foreground"
          >
            <span>
              Só o que já venceu e não foi pago, de qualquer mês (até{' '}
              {formatarData(ateOntem)}).
            </span>
            <Button
              variant="outline"
              className="min-h-11 sm:min-h-8"
              onClick={() => mudar({ vencidos: null })}
            >
              Ver o mês atual
            </Button>
          </div>
        )}

        {celular && filtrada && !soVencidos && (
          <div
            role="status"
            className="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-lg bg-accent px-3 py-2 text-sm text-accent-foreground"
          >
            <span>Lista filtrada.</span>
            <Button
              variant="outline"
              className="min-h-11"
              onClick={() => {
                setTextoBusca('')
                mudar({
                  status: null,
                  tipo: null,
                  categoria: null,
                  busca: null,
                })
              }}
            >
              Limpar os filtros
            </Button>
          </div>
        )}
        {!celular && resumoEFiltros}

        {leiaute === 'cartoes' && (
          <CartoesDosTitulos
            titulos={lista}
            comAno={todoPeriodo}
            vazio={vazio}
            aoBaixar={(t, aba) => abrirBaixa(t, aba)}
          />
        )}
        {leiaute === 'tabela' && (
          <TabelaDosTitulos
            titulos={lista}
            todos={!tipoFixo}
            comAno={todoPeriodo}
            vazio={vazio}
            aoBaixar={(t, aba) => abrirBaixa(t, aba)}
          />
        )}
        {leiaute === 'lado' && (
          <div className="flex items-start gap-4">
            <ul
              aria-label="Títulos do mês"
              className="relative flex max-h-[70vh] w-80 shrink-0 flex-col gap-1 overflow-y-auto"
            >
              {lista.length === 0 && <li>{vazio}</li>}
              {lista.map((t) => {
                const ativo = t.id_titulo === idAberto
                return (
                  <li key={t.id_titulo}>
                    <button
                      type="button"
                      aria-pressed={ativo}
                      onClick={() => setEscolhido(t.id_titulo)}
                      className={cn(
                        'flex w-full flex-col gap-1 rounded-lg border px-3 py-2 text-left',
                        ativo
                          ? 'border-primary bg-accent text-accent-foreground'
                          : 'border-border hover:bg-accent hover:text-accent-foreground',
                      )}
                    >
                      <span className="flex items-start justify-between gap-2">
                        <span className="min-w-0 font-medium">
                          {t.descricao}
                        </span>
                        <ValorDoTitulo
                          tipo={t.tipo_titulo}
                          valor={t.valor_original}
                          className="text-sm"
                        />
                      </span>
                      <span className="flex items-center justify-between gap-2 text-xs">
                        <span className="min-w-0 truncate">
                          {diaEMes(t.data_vencimento, todoPeriodo)} ·{' '}
                          {t.beneficiario}
                        </span>
                        <SituacaoDoTitulo
                          status={t.status}
                          emAtraso={t.em_atraso}
                        />
                      </span>
                    </button>
                  </li>
                )
              })}
            </ul>
            <div className="min-w-0 flex-1 rounded-lg border border-border p-4">
              {aberto && aberto.id_titulo === idAberto ? (
                <>
                  <DetalheDoTitulo
                    titulo={aberto}
                    compacto
                    aoDarBaixa={() => abrirBaixa(aberto)}
                    aoVerPix={() => abrirBaixa(aberto, 'pix')}
                    aoUsarCredito={() => abrirBaixa(aberto, 'credito')}
                  />
                  <p className="mt-4">
                    <Link
                      to={`/financeiro/titulos/${aberto.id_titulo}`}
                      className="text-sm font-medium text-primary underline"
                    >
                      Abrir a página do título
                    </Link>
                  </p>
                </>
              ) : idAberto ? (
                <p role="status" className="text-sm text-muted-foreground">
                  Carregando o título…
                </p>
              ) : null}
            </div>
          </div>
        )}

        {totalDePaginas > 1 && (
          <nav
            aria-label="Páginas de títulos"
            // no celular, os dois textos em cima e os dois botões do mesmo tamanho, lado a lado, embaixo
            className="mt-4 flex flex-wrap items-center gap-2 text-sm max-sm:grid max-sm:grid-cols-2"
          >
            <span className="text-muted-foreground max-sm:order-first max-sm:col-span-2 sm:mr-auto">
              Mostrando {lista.length} de {resumo?.total} · {porPagina} por
              página
            </span>
            <Button
              variant="outline"
              className="min-h-11 sm:min-h-9"
              disabled={pagina <= 1}
              onClick={() => mudar({ pagina: String(pagina - 1) })}
            >
              Página anterior
            </Button>
            <span className="text-muted-foreground max-sm:order-first max-sm:col-span-2">
              Página {pagina} de {totalDePaginas}
            </span>
            <Button
              variant="outline"
              className="min-h-11 sm:min-h-9"
              disabled={pagina >= totalDePaginas}
              onClick={() => mudar({ pagina: String(pagina + 1) })}
            >
              Próxima página
            </Button>
          </nav>
        )}
      </section>

      {baixando && !celular && (
        <JanelaDaBaixa
          key={`${baixando}-${abaDaBaixa}`}
          idTitulo={baixando}
          abaInicial={abaDaBaixa}
          aoFechar={fecharBaixa}
          aoConcluir={(mensagem) => {
            setAviso(mensagem)
            fecharBaixa()
          }}
          devolverFoco={() => ultimoBotao.current}
        />
      )}
    </>
  )
}

function AcoesDoTitulo({
  t,
  aoBaixar,
  grande = false,
}: {
  t: TituloDaLista
  aoBaixar: (t: TituloDaLista, aba?: AbaDaBaixa) => void
  /** no cartão do celular: "Dar baixa" com o nome inteiro */
  grande?: boolean
}) {
  if (!podeDarBaixa(t.status))
    return t.nota_fiscal ? (
      <a
        href={urlArquivo(t.nota_fiscal)}
        target="_blank"
        rel="noreferrer"
        className="inline-flex min-h-11 items-center text-sm font-bold text-primary underline sm:min-h-8"
      >
        Ver nota fiscal
      </a>
    ) : null
  const pix = ehEntrada(t.tipo_titulo) && (
    <Button
      type="button"
      // no cartão do celular, um botão com o ícone; na tabela, o "Pix" em letra de link ao lado de "Baixar" (como no desenho)
      variant={grande ? 'outline' : 'link'}
      className={cn(botaoPequeno, !grande && 'px-1 font-bold')}
      aria-label={`Pix de ${t.descricao}`}
      onClick={() => aoBaixar(t, 'pix')}
    >
      {grande && <QrCode aria-hidden="true" />}
      Pix
    </Button>
  )
  return (
    <span className="flex flex-wrap items-center justify-end gap-2">
      {grande && pix}
      <Button
        type="button"
        variant={grande ? 'default' : 'outline'}
        className={botaoPequeno}
        aria-label={`${grande ? 'Dar baixa' : 'Baixar'}: ${t.descricao}`}
        onClick={() => aoBaixar(t)}
      >
        {grande ? 'Dar baixa' : 'Baixar'}
      </Button>
      {!grande && pix}
    </span>
  )
}

/** No título pago em parte, quanto ainda falta (o saldo que o servidor mandou), embaixo do valor. */
function QuantoFalta({ t }: { t: TituloDaLista }) {
  if (!podeDarBaixa(t.status) || t.saldo_devedor === t.valor_original)
    return null
  return (
    <span className="block text-xs text-muted-foreground">
      falta {formatarReais(t.saldo_devedor)}
    </span>
  )
}

function TabelaDosTitulos({
  titulos,
  todos,
  comAno,
  vazio,
  aoBaixar,
}: {
  titulos: TituloDaLista[]
  todos: boolean
  /** na lista de todo o período, o vencimento com o ano */
  comAno: boolean
  vazio: ReactNode
  aoBaixar: (t: TituloDaLista, aba?: AbaDaBaixa) => void
}) {
  if (titulos.length === 0) return vazio
  return (
    <div className="relative overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-border text-left text-xs text-muted-foreground">
            <th scope="col" className="py-2 pr-3 font-bold">
              Vence
            </th>
            <th scope="col" className="py-2 pr-3 font-bold">
              Descrição e quem
            </th>
            <th scope="col" className="py-2 pr-3 font-bold">
              {todos ? 'Tipo' : 'Categoria'}
            </th>
            <th scope="col" className="py-2 pr-3 font-bold">
              Situação
            </th>
            <th scope="col" className="py-2 pr-3 text-right font-bold">
              Valor
            </th>
            <th scope="col" className="py-2 text-right font-bold">
              <span className="sr-only">Ações</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {titulos.map((t) => (
            <tr key={t.id_titulo} className="border-b border-border">
              <td className="py-2 pr-3 font-bold tabular-nums">
                {diaEMes(t.data_vencimento, comAno)}
              </td>
              <td className="py-2 pr-3">
                <Link
                  to={`/financeiro/titulos/${t.id_titulo}`}
                  className="font-medium text-foreground underline-offset-2 hover:underline"
                >
                  {t.descricao}
                </Link>
                <span className="block text-xs text-muted-foreground">
                  {t.beneficiario}
                </span>
              </td>
              <td className="py-2 pr-3">
                {todos ? (
                  <TipoDoTitulo tipo={t.tipo_titulo} />
                ) : (
                  t.conta_contabil
                )}
              </td>
              <td className="py-2 pr-3">
                <SituacaoDoTitulo status={t.status} emAtraso={t.em_atraso} />
              </td>
              <td className="py-2 pr-3 text-right">
                <ValorDoTitulo tipo={t.tipo_titulo} valor={t.valor_original} />
                <QuantoFalta t={t} />
              </td>
              <td className="py-2 text-right">
                <AcoesDoTitulo t={t} aoBaixar={aoBaixar} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function CartoesDosTitulos({
  titulos,
  comAno,
  vazio,
  aoBaixar,
}: {
  titulos: TituloDaLista[]
  comAno: boolean
  vazio: ReactNode
  aoBaixar: (t: TituloDaLista, aba?: AbaDaBaixa) => void
}) {
  if (titulos.length === 0) return vazio
  return (
    <ul aria-label="Títulos do mês" className="flex flex-col gap-3">
      {titulos.map((t) => (
        <li
          key={t.id_titulo}
          className="flex flex-col gap-2 rounded-xl border border-border bg-card p-3"
        >
          <span className="flex flex-nowrap items-start justify-between gap-2">
            <span className="min-w-0">
              <Link
                to={`/financeiro/titulos/${t.id_titulo}`}
                className="block text-base font-bold text-foreground"
              >
                {t.descricao}
              </Link>
              <span className="block text-sm text-muted-foreground">
                {diaEMes(t.data_vencimento, comAno)} · {t.beneficiario}
              </span>
            </span>
            <span className="shrink-0 text-right">
              <ValorDoTitulo tipo={t.tipo_titulo} valor={t.valor_original} />
              <QuantoFalta t={t} />
            </span>
          </span>
          <span className="flex flex-wrap items-center gap-2">
            <SituacaoDoTitulo status={t.status} emAtraso={t.em_atraso} />
            <span className="flex-1" />
            <AcoesDoTitulo t={t} aoBaixar={aoBaixar} grande />
          </span>
        </li>
      ))}
    </ul>
  )
}
