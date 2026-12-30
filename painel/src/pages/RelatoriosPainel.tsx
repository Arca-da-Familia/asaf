import { keepPreviousData, useQuery } from '@tanstack/react-query'
import {
  ChartColumn,
  FileText,
  Presentation,
  Printer,
  Table2,
} from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router'
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

import { EmptyState } from '@/components/feedback/EmptyState'
import {
  BarraDoPainel,
  BarrasDeitadas,
  CaixaDaDica,
  CartaoDoGrafico,
  Filtro,
  Legenda,
  linkDaAcao,
  ParteQueAbre,
  Personalizar,
  Rosca,
} from '@/components/graficos/PainelDeGraficos'
import { PageHeader } from '@/components/layout/PageHeader'
import { Button } from '@/components/ui/button'
import { obterPainelFinanceiro, type PainelFinanceiro } from '@/lib/api'
import { useEhCelular } from '@/lib/celular'
import {
  cabePorcentagem,
  CATALOGO_DO_FINANCEIRO,
  COR_DA_FAIXA,
  datasDoPeriodo,
  enderecoDaTabela,
  ESTORNOS_NAS_ENTRADAS,
  ESTORNOS_NAS_SAIDAS,
  fraseDasEntradas,
  fraseDasSaidas,
  fraseDoMovimento,
  MES_DE_CADA_VALOR,
  mesesDoPeriodo,
  mesNoEixo,
  PERIODO_PADRAO_DO_FINANCEIRO,
  periodoDoFinanceiro,
  PERIODOS_DO_FINANCEIRO,
  personalizacaoDoFinanceiro,
  porQueFaltou,
  reais,
  reaisNoEixo,
  TABELA_DO_GRAFICO,
  type FiltrosDoFinanceiro,
  type IdDoGraficoDoFinanceiro,
} from '@/lib/graficos-do-financeiro'
import {
  CORES,
  mesPorExtenso,
  numero,
  porcento,
  usePainelPersonalizado,
} from '@/lib/painel-de-graficos'
import { limitesDoMes, mesDeHoje } from '@/lib/meses'
import { useMe } from '@/lib/use-me'
import { cn } from '@/lib/utils'
import {
  SecaoBalancete,
  SecaoInadimplencia,
  SecaoPadroesSuspeitos,
  SecaoPrestacaoDeContas,
} from '@/pages/Relatorios'

// v9.6c - Relatórios do Financeiro no desenho escolhido pelo Presidente ("Painel de gráficos com filtros e 'Personalizar'"). No celular, "Assuntos que
// abrem e fecham": os RELATÓRIOS em partes (Receitas x despesas, Balancete, Inadimplência, Padrões suspeitos, Prestação de contas), só a aberta mostra o
// conteúdo; os números e os gráficos ficam no botão "Gráficos" (`?ver=graficos`). O que segue é o painel: filtros no alto (período, conta financeira, destinação), os 4 números, a grade de gráficos e o "Personalizar" guardado por pessoa,
// como nos Gráficos dos associados. Cada gráfico tem "Ver a tabela", que leva ao relatório completo de onde os números saem (as 7 tabelas de antes, em
// /financeiro/relatorios/tabela/...). Os valores vêm prontos do servidor: só somas e contagens, nenhum nome. "Apresentar" abre o Modo apresentação
// (só no notebook). Os cartões de relatório NÃO ficam nesta página (pedido do Presidente); o gerador de relatórios é a v9.6n.

// os endereços de antes (`?relatorio=balancete`) levam à tabela daquele relatório
export function RelatoriosPainelPage() {
  const [parametros] = useSearchParams()
  const antigo = parametros.get('relatorio')
  if (antigo) {
    const resto = new URLSearchParams(parametros)
    resto.delete('relatorio')
    const query = resto.toString()
    return (
      <Navigate
        to={`/financeiro/relatorios/tabela/${encodeURIComponent(antigo)}${query ? `?${query}` : ''}`}
        replace
      />
    )
  }
  return <PainelDosRelatorios />
}

function fraseDoPeriodo(valor: string): string {
  switch (valor) {
    case 'este-mes':
      return 'neste mês'
    case 'este-ano':
      return 'neste ano'
    case 'ano-passado':
      return 'no ano passado'
    default:
      return `em ${periodoDoFinanceiro(valor).curto}`
  }
}

const comMaiuscula = (texto: string) => texto[0]!.toUpperCase() + texto.slice(1)

function PainelDosRelatorios() {
  const { data: eu } = useMe()
  const idUsuario = eu?.id_usuario
  const navegar = useNavigate()
  const celular = useEhCelular()
  const [filtros, setFiltros] = useSearchParams()
  const periodo = periodoDoFinanceiro(filtros.get('periodo'))
  const conta = filtros.get('conta') ?? ''
  const centro = filtros.get('centro') ?? ''
  const filtrosAtuais: FiltrosDoFinanceiro = {
    ...(periodo.valor !== PERIODO_PADRAO_DO_FINANCEIRO
      ? { periodo: periodo.valor }
      : {}),
    ...(conta ? { conta } : {}),
    ...(centro ? { centro } : {}),
  }
  // no celular, a tela abre nos relatórios; os números e os gráficos ficam a um toque
  const verGraficos = filtros.get('ver') === 'graficos'
  const emGraficos = !celular || verGraficos
  const algumFiltro = Object.keys(filtrosAtuais).length > 0
  const meses = mesesDoPeriodo(periodo.valor)

  const painel = usePainelPersonalizado(
    personalizacaoDoFinanceiro,
    idUsuario,
    filtros,
    setFiltros,
  )
  const { arranjo, rascunho } = painel

  const { data, isLoading, isFetching, isError, error } = useQuery({
    queryKey: ['financeiro', 'painel', meses.de, meses.ate, conta, centro],
    queryFn: () =>
      obterPainelFinanceiro({
        de: meses.de,
        ate: meses.ate,
        idContaFinanceira: conta ? Number(conta) : undefined,
        idCentroCusto: centro ? Number(centro) : undefined,
      }),
    // trocar o filtro mantém o painel na tela (mais claro) até chegar o novo: nada pula
    placeholderData: keepPreviousData,
  })

  // no celular, cada assunto abre e fecha; o primeiro chega aberto
  const [abertos, setAbertos] = useState<Set<string> | null>(null)
  const visiveis = arranjo.graficos.filter((g) => g.visivel)
  const estaAberto = (id: string) =>
    abertos ? abertos.has(id) : id === visiveis[0]?.id
  function alternar(id: string) {
    const agora = new Set(
      abertos ?? (visiveis[0] ? [visiveis[0].id] : ([] as string[])),
    )
    if (agora.has(id)) agora.delete(id)
    else agora.add(id)
    setAbertos(agora)
  }

  function mudar(
    campo: (typeof personalizacaoDoFinanceiro.camposDeFiltro)[number],
    valor: string,
  ) {
    const proximo = new URLSearchParams(filtros)
    if (
      !valor ||
      (campo === 'periodo' && valor === PERIODO_PADRAO_DO_FINANCEIRO)
    )
      proximo.delete(campo)
    else proximo.set(campo, valor)
    setFiltros(proximo, { replace: true })
  }
  function limparFiltros() {
    setFiltros(new URLSearchParams(verGraficos ? { ver: 'graficos' } : {}), {
      replace: true,
    })
  }
  const daOutraVista = new URLSearchParams({
    ...filtrosAtuais,
    ...(verGraficos ? {} : { ver: 'graficos' }),
  })

  const contas = data?.filtros_disponiveis.contas_financeiras ?? []
  const centros = data?.filtros_disponiveis.centros_de_custo ?? []
  const nomeDaConta = (id?: string) =>
    id
      ? (contas.find((c) => String(c.id) === id)?.nome ?? 'a conta escolhida')
      : 'todas as contas'
  const nomeDoCentro = (id?: string) =>
    id
      ? (centros.find((c) => String(c.id) === id)?.nome ??
        'a destinação escolhida')
      : 'todas as destinações'
  const descreverFiltros = (f: FiltrosDoFinanceiro) =>
    [
      periodoDoFinanceiro(f.periodo).nome,
      nomeDaConta(f.conta),
      nomeDoCentro(f.centro),
    ].join(' · ')

  // o Modo apresentação ocupa a tela inteira: o pedido de tela cheia precisa sair do clique (o navegador só aceita assim)
  function apresentar() {
    try {
      void document.documentElement.requestFullscreen?.()?.catch(() => {})
    } catch {
      // sem tela cheia (navegador antigo): a apresentação abre do mesmo jeito
    }
    // com os mesmos filtros; o mês é o último do período (no "Ano passado", dezembro)
    const query = new URLSearchParams(filtrosAtuais)
    if (meses.ate !== mesDeHoje()) query.set('mes', meses.ate)
    navegar(`/financeiro/relatorios/apresentar${query.size ? `?${query}` : ''}`)
  }

  return (
    <div className={CORES}>
      <PageHeader
        titulo="Relatórios"
        descricao="O retrato do dinheiro da associação. Os números mudam com os filtros."
        trilha={[
          { rotulo: 'Financeiro', href: '/financeiro' },
          { rotulo: 'Relatórios' },
        ]}
      />

      <BarraDoPainel
        resumoDosFiltros={`${periodo.curto}${conta || centro ? ' e mais' : ''}`}
        algumFiltro={algumFiltro}
        aoLimpar={limparFiltros}
        botaoPersonalizar={painel.botaoPersonalizar}
        aoPersonalizar={emGraficos ? painel.abrir : undefined}
        personalizado={painel.personalizado}
        soDestaVez={!!painel.daSessao}
        mostrarFaixa={!rascunho && emGraficos}
        aoVoltarAoPadrao={painel.voltarAoPadraoPelaFaixa}
        aviso={painel.aviso}
        filtros={
          <>
            <Filtro
              rotulo="Período"
              valor={periodo.valor}
              aoMudar={(v) => mudar('periodo', v)}
              opcoes={PERIODOS_DO_FINANCEIRO.map((p) => ({
                valor: p.valor,
                nome: p.nome,
              }))}
            />
            <Filtro
              rotulo="Conta financeira"
              valor={conta}
              aoMudar={(v) => mudar('conta', v)}
              todas="Todas"
              opcoes={contas.map((c) => ({
                valor: String(c.id),
                nome: c.nome,
              }))}
            />
            <Filtro
              rotulo="Destinação"
              valor={centro}
              aoMudar={(v) => mudar('centro', v)}
              todas="Todas"
              opcoes={centros.map((c) => ({
                valor: String(c.id),
                nome: c.nome,
              }))}
            />
          </>
        }
        acoes={
          <>
            <Button
              asChild
              variant="outline"
              className="min-h-11 px-3 sm:min-h-10"
            >
              {celular ? (
                <Link to={{ search: daOutraVista.toString() }}>
                  {verGraficos ? (
                    <FileText aria-hidden="true" />
                  ) : (
                    <ChartColumn aria-hidden="true" />
                  )}
                  {verGraficos ? 'Relatórios' : 'Gráficos'}
                </Link>
              ) : (
                <Link
                  to={enderecoDaTabela('balancete', meses, { conta, centro })}
                >
                  <Table2 aria-hidden="true" />
                  Ver as tabelas
                </Link>
              )}
            </Button>
            <Button
              type="button"
              variant="outline"
              className="hidden sm:min-h-10 lg:inline-flex"
              onClick={apresentar}
            >
              <Presentation aria-hidden="true" />
              Apresentar
            </Button>
            <Button
              type="button"
              variant="outline"
              className="hidden sm:inline-flex sm:min-h-10"
              onClick={() => window.print()}
            >
              <Printer aria-hidden="true" />
              Imprimir
            </Button>
          </>
        }
      />

      {/* no papel, a barra dos filtros não vai: a escolha vai escrita */}
      <p className="mb-3 hidden text-sm print:block">
        {datasDoPeriodo(meses)} · Conta financeira:{' '}
        {conta ? nomeDaConta(conta) : 'todas'} · Destinação:{' '}
        {centro ? nomeDoCentro(centro) : 'todas'}
      </p>

      {isLoading ? (
        <p className="text-sm text-muted-foreground">Carregando…</p>
      ) : isError || !data ? (
        <EmptyState
          titulo="Não foi possível carregar os relatórios"
          descricao={
            error instanceof Error && error.message
              ? error.message
              : 'Confira a conexão e tente de novo daqui a pouco.'
          }
          acao={
            algumFiltro ? (
              <Button type="button" variant="outline" onClick={limparFiltros}>
                Limpar filtros
              </Button>
            ) : undefined
          }
        />
      ) : (
        <div
          className={cn(
            'flex flex-col gap-4 transition-opacity',
            isFetching && 'opacity-60',
          )}
          aria-busy={isFetching}
        >
          {emGraficos ? (
            <>
              {arranjo.numeros && (
                <Numeros dados={data} frase={fraseDoPeriodo(periodo.valor)} />
              )}
              <div
                className={cn(
                  'grid gap-4',
                  celular
                    ? 'grid-cols-1'
                    : // no papel, um cartão por linha: o gráfico já vem desenhado na largura da tela e não cabe em meia folha
                      'grid-flow-dense md:grid-cols-2 xl:grid-cols-6 print:grid-cols-1',
                )}
              >
                {visiveis.map((g) => (
                  <Grafico
                    key={g.id}
                    id={g.id}
                    dados={data}
                    frase={fraseDoPeriodo(periodo.valor)}
                    filtros={filtrosAtuais}
                    sanfona={
                      celular
                        ? {
                            aberto: estaAberto(g.id),
                            aoAlternar: () => alternar(g.id),
                          }
                        : undefined
                    }
                  />
                ))}
              </div>
              {!arranjo.numeros && visiveis.length === 0 && (
                <EmptyState
                  titulo="Nada escolhido para aparecer"
                  descricao='Use "Personalizar" para escolher os números e os gráficos.'
                />
              )}
            </>
          ) : (
            <RelatoriosEmPartes
              dados={data}
              frase={fraseDoPeriodo(periodo.valor)}
              filtros={filtrosAtuais}
            />
          )}
        </div>
      )}

      {rascunho && (
        <Personalizar
          catalogo={CATALOGO_DO_FINANCEIRO}
          rascunho={rascunho}
          mudar={painel.setRascunho}
          filtrosAtuais={filtrosAtuais}
          descreverFiltros={descreverFiltros}
          descricaoDosFiltros={descreverFiltros(filtrosAtuais)}
          podeGuardar={!!idUsuario}
          aoGuardar={painel.guardar}
          aoUsarSoAgora={painel.usarSoAgora}
          aoVoltarAoPadrao={painel.voltarAoPadrao}
          aoCancelar={painel.cancelar}
        />
      )}
    </div>
  )
}

// ----------------------------------------------------------------------------------------------------------------------------------------------
// o celular (desenho aprovado: "Assuntos que abrem e fecham"): cada relatório é uma parte; a primeira chega aberta
// ----------------------------------------------------------------------------------------------------------------------------------------------
function RelatoriosEmPartes({
  dados,
  frase,
  filtros,
}: {
  dados: PainelFinanceiro
  frase: string
  filtros: FiltrosDoFinanceiro
}) {
  const [abertas, setAbertas] = useState(new Set(['receitas-despesas']))
  const alternar = (id: string) =>
    setAbertas((antes) => {
      const agora = new Set(antes)
      if (!agora.delete(id)) agora.add(id)
      return agora
    })
  const sanfona = (id: string) => ({
    aberto: abertas.has(id),
    aoAlternar: () => alternar(id),
  })
  const periodo = {
    inicio: limitesDoMes(dados.periodo.de).inicio,
    fim: limitesDoMes(dados.periodo.ate).fim,
  }
  const partes: { id: string; titulo: string; conteudo: ReactNode }[] = [
    {
      id: 'balancete',
      titulo: 'Balancete',
      conteudo: <SecaoBalancete periodo={periodo} />,
    },
    {
      id: 'inadimplencia',
      titulo: 'Inadimplência',
      conteudo: <SecaoInadimplencia naParte />,
    },
    {
      id: 'padroes-suspeitos',
      titulo: 'Padrões suspeitos',
      // outro período no alto da tela: o mês dela recomeça nele
      conteudo: <SecaoPadroesSuspeitos key={periodo.fim} periodo={periodo} />,
    },
    {
      id: 'prestacao-de-contas',
      titulo: 'Prestação de contas',
      conteudo: <SecaoPrestacaoDeContas naParte />,
    },
  ]
  return (
    <>
      <Grafico
        id="mes"
        dados={dados}
        frase={frase}
        filtros={filtros}
        sanfona={sanfona('receitas-despesas')}
        noRelatorio
      />
      {partes.map((p) => (
        <ParteQueAbre key={p.id} titulo={p.titulo} {...sanfona(p.id)}>
          {/* fechada, nem pede os dados */}
          {abertas.has(p.id) && (
            <>
              {(filtros.conta || filtros.centro) && (
                <p className="text-sm text-muted-foreground">
                  Este relatório mostra todas as contas e destinações.
                </p>
              )}
              <div className="min-w-0">{p.conteudo}</div>
            </>
          )}
        </ParteQueAbre>
      ))}
      <p className="text-sm text-muted-foreground">
        Outros relatórios:{' '}
        <Link
          to={enderecoDaTabela('extrato', dados.periodo, filtros)}
          className={linkDaAcao}
        >
          Extrato por conta
        </Link>{' '}
        ·{' '}
        <Link
          to={enderecoDaTabela('por-projeto', dados.periodo, filtros)}
          className={linkDaAcao}
        >
          Por projeto
        </Link>
      </p>
    </>
  )
}

// ----------------------------------------------------------------------------------------------------------------------------------------------
// os 4 números do alto (desenho aprovado: Entrou, Saiu, Sobrou, Em atraso)
// ----------------------------------------------------------------------------------------------------------------------------------------------
function Numeros({ dados, frase }: { dados: PainelFinanceiro; frase: string }) {
  const n = dados.numeros
  const atraso = n.em_atraso
  const cartoes: {
    rotulo: string
    valor: string
    detalhe: string
    cor?: string
  }[] = [
    {
      rotulo: 'Entrou',
      valor: reais(n.entrou),
      detalhe: n.entrou < 0 ? ESTORNOS_NAS_ENTRADAS : frase,
      cor: n.entrou < 0 ? undefined : 'text-verde-texto',
    },
    {
      rotulo: 'Saiu',
      valor: reais(n.saiu),
      detalhe: n.saiu < 0 ? ESTORNOS_NAS_SAIDAS : frase,
    },
    n.resultado >= 0
      ? {
          rotulo: 'Sobrou',
          valor: reais(n.resultado),
          detalhe: 'o que entrou menos o que saiu',
        }
      : {
          rotulo: 'Faltou',
          valor: reais(-n.resultado),
          detalhe: porQueFaltou(n),
        },
    {
      rotulo: 'Em atraso',
      valor: reais(atraso.valor),
      detalhe:
        atraso.associados === 0
          ? 'nenhum associado'
          : `${numero(atraso.associados)} ${atraso.associados === 1 ? 'associado' : 'associados'}`,
      cor: atraso.valor > 0 ? 'text-destructive' : undefined,
    },
  ]
  return (
    <section aria-label="Números principais">
      <ul className="grid grid-cols-2 gap-3 xl:grid-cols-4">
        {cartoes.map((c) => (
          <li
            key={c.rotulo}
            className="flex min-w-0 flex-col gap-0.5 rounded-2xl border border-border bg-card px-4 py-3 shadow-card"
          >
            <span className="text-[13px] font-bold text-muted-foreground">
              {c.rotulo}
            </span>
            <span
              className={cn(
                'font-titulo text-xl font-extrabold break-words tabular-nums sm:text-2xl',
                c.cor,
              )}
            >
              {c.valor}
            </span>
            <span className="text-xs text-muted-foreground">{c.detalhe}</span>
          </li>
        ))}
      </ul>
      <p className="mt-2 text-sm text-muted-foreground">
        Saldo nas contas no fim do período:{' '}
        <strong className="text-foreground">{reais(n.saldo)}</strong>
      </p>
      <p className="text-sm text-muted-foreground">{MES_DE_CADA_VALOR}</p>
    </section>
  )
}

// ----------------------------------------------------------------------------------------------------------------------------------------------
// cada gráfico do catálogo
// ----------------------------------------------------------------------------------------------------------------------------------------------
function Grafico({
  id,
  dados,
  frase,
  filtros,
  sanfona,
  noRelatorio = false,
}: {
  id: IdDoGraficoDoFinanceiro
  dados: PainelFinanceiro
  frase: string
  filtros: FiltrosDoFinanceiro
  sanfona?: { aberto: boolean; aoAlternar: () => void }
  // a parte "Receitas x despesas" do celular: o gráfico dos meses com a frase do desenho e o último mês em destaque
  noRelatorio?: boolean
}) {
  const doCatalogo = CATALOGO_DO_FINANCEIRO.find((g) => g.id === id)!
  const titulo = noRelatorio ? 'Receitas x despesas' : doCatalogo.titulo
  const n = dados.numeros
  // no celular, 12 nomes de mês não cabem deitados um ao lado do outro
  const mesesInclinados = !!sanfona && dados.por_mes.length > 7
  const verATabela = (
    <Link
      to={enderecoDaTabela(TABELA_DO_GRAFICO[id], dados.periodo, filtros)}
      className={linkDaAcao}
    >
      Ver a tabela<span className="sr-only">: {titulo}</span>
    </Link>
  )
  const comum = {
    titulo,
    largo: doCatalogo.largo,
    acao: verATabela,
    verEmTabela: false,
    sanfona,
  }

  switch (id) {
    case 'mes':
      return (
        <CartaoDoGrafico
          {...comum}
          subtitulo={
            noRelatorio && n.entrou >= 0 && n.saiu >= 0 ? (
              <span className="text-foreground">
                Entrou <strong>{reais(n.entrou)}</strong> · saiu{' '}
                <strong>{reais(n.saiu)}</strong> {frase}
              </span>
            ) : (
              `${comMaiuscula(fraseDoMovimento(n))} ${frase}`
            )
          }
          tabela={{
            colunas: ['Mês', 'Entradas', 'Saídas', 'Saldo no fim do mês'],
            linhas: dados.por_mes.map((m) => [
              mesPorExtenso(m.mes),
              reais(m.entradas),
              reais(m.saidas),
              reais(m.saldo_no_fim),
            ]),
          }}
        >
          <Legenda
            itens={[
              { nome: 'Entradas', cor: 'var(--serie-1)' },
              { nome: 'Saídas', cor: 'var(--serie-2)' },
            ]}
          />
          {/* o desenho fica fora do leitor de tela (a tabela do cartão tem os mesmos números) */}
          <div aria-hidden="true" className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart
                accessibilityLayer={false}
                data={dados.por_mes.map((m) => ({
                  ...m,
                  rotulo: mesNoEixo(m.mes),
                }))}
                barGap={2}
                margin={{ top: 8, right: 8, left: 0, bottom: 0 }}
              >
                <CartesianGrid vertical={false} stroke="hsl(var(--border))" />
                <XAxis
                  dataKey="rotulo"
                  tickLine={false}
                  axisLine={{ stroke: 'hsl(var(--border))' }}
                  tick={
                    <MesDoEixo
                      destacar={
                        noRelatorio ? dados.por_mes.at(-1)?.mes : undefined
                      }
                      inclinado={mesesInclinados}
                    />
                  }
                  height={mesesInclinados ? 40 : 30}
                  interval={0}
                />
                <YAxis
                  tickLine={false}
                  axisLine={false}
                  width={76}
                  tickFormatter={reaisNoEixo}
                  tick={{ fontSize: 12, fill: 'hsl(var(--muted-foreground))' }}
                />
                <Tooltip
                  content={<DicaDoMes />}
                  cursor={{ fill: 'hsl(var(--accent))', opacity: 0.6 }}
                />
                <Bar
                  dataKey="entradas"
                  name="Entradas"
                  fill="var(--serie-1)"
                  radius={[4, 4, 0, 0]}
                  maxBarSize={22}
                  isAnimationActive={false}
                />
                <Bar
                  dataKey="saidas"
                  name="Saídas"
                  fill="var(--serie-2)"
                  radius={[4, 4, 0, 0]}
                  maxBarSize={22}
                  isAnimationActive={false}
                />
              </BarChart>
            </ResponsiveContainer>
          </div>
          {noRelatorio && (
            <p className="text-sm text-muted-foreground">{MES_DE_CADA_VALOR}</p>
          )}
        </CartaoDoGrafico>
      )
    case 'despesas':
    case 'receitas': {
      const despesas = id === 'despesas'
      const itens = despesas
        ? dados.despesas_por_categoria
        : dados.receitas_por_origem
      const total = despesas ? n.saiu : n.entrou
      const comPorcento = cabePorcentagem(itens)
      return (
        <CartaoDoGrafico
          {...comum}
          subtitulo={`${comMaiuscula(despesas ? fraseDasSaidas(total) : fraseDasEntradas(total))} ${frase}`}
          tabela={{
            colunas: [
              despesas ? 'Despesa' : 'Receita',
              'Valor',
              ...(comPorcento
                ? [despesas ? 'Parte do que saiu' : 'Parte do que entrou']
                : []),
            ],
            linhas: itens.map((x) => [
              x.nome,
              reais(x.valor),
              ...(comPorcento ? [porcento(x.valor, total)] : []),
            ]),
          }}
        >
          {itens.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              {despesas
                ? 'Nenhuma despesa no período.'
                : 'Nenhuma receita no período.'}
            </p>
          ) : (
            <div aria-hidden="true">
              <BarrasDeitadas
                itens={itens.map((x) => ({
                  nome: x.nome,
                  total: x.valor,
                  cor: despesas ? 'var(--serie-2)' : 'var(--serie-1)',
                }))}
                total={total}
                mostrarPorcento={comPorcento}
                larguraDoNome="sm:w-40"
                formatar={reais}
                larguraDoValor="w-40"
              />
            </div>
          )}
        </CartaoDoGrafico>
      )
    }
    case 'atraso': {
      const atraso = n.em_atraso
      return (
        <CartaoDoGrafico
          {...comum}
          subtitulo="As mensalidades vencidas e não pagas hoje (não muda com os filtros)"
          tabela={{
            colunas: ['Tempo de atraso', 'Associados', 'Valor'],
            linhas: dados.atraso_por_faixa.map((f) => [
              f.faixa,
              f.associados,
              reais(f.valor),
            ]),
          }}
        >
          {atraso.associados === 0 ? (
            <p className="text-sm text-muted-foreground">
              Nenhuma mensalidade em atraso.
            </p>
          ) : (
            <div
              aria-hidden="true"
              className="flex flex-col items-center gap-4 sm:flex-row"
            >
              <Rosca
                className="w-40 shrink-0"
                fatias={dados.atraso_por_faixa.map((f) => ({
                  nome: f.faixa,
                  valor: f.associados,
                  cor: COR_DA_FAIXA[f.faixa] ?? 'var(--serie-5)',
                }))}
                centro={
                  <>
                    <strong className="font-titulo text-2xl font-extrabold">
                      {numero(atraso.associados)}
                    </strong>
                    <span className="text-xs text-muted-foreground">
                      {atraso.associados === 1 ? 'associado' : 'associados'}
                    </span>
                  </>
                }
              />
              <ul className="flex w-full min-w-0 flex-col text-sm">
                {dados.atraso_por_faixa.map((f) => (
                  <li
                    key={f.faixa}
                    className="flex min-h-10 flex-wrap items-center gap-x-2 border-b border-border py-1.5 last:border-0"
                  >
                    <span
                      className="h-3 w-3 shrink-0 rounded-[3px]"
                      style={{
                        background: COR_DA_FAIXA[f.faixa] ?? 'var(--serie-5)',
                      }}
                    />
                    <span className="min-w-0 flex-1">{f.faixa}</span>
                    <strong className="tabular-nums">
                      {numero(f.associados)}
                    </strong>
                    <span className="text-muted-foreground tabular-nums">
                      {reais(f.valor)}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </CartaoDoGrafico>
      )
    }
    case 'projetos':
      return (
        <CartaoDoGrafico
          {...comum}
          subtitulo={`O que sobrou em cada projeto, desde o começo dele até o fim de ${mesPorExtenso(dados.periodo.ate)}`}
          tabela={{
            colunas: ['Projeto', 'Entradas', 'Saídas', 'Saldo'],
            linhas: dados.projetos.map((p) => [
              p.nome,
              reais(p.entradas),
              reais(p.saidas),
              reais(p.saldo),
            ]),
          }}
        >
          {dados.projetos.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              Nenhum projeto com movimento.
            </p>
          ) : (
            <div aria-hidden="true">
              <BarrasDeitadas
                itens={dados.projetos.map((p) => ({
                  nome: p.nome,
                  total: p.saldo,
                  cor: p.saldo >= 0 ? 'var(--serie-1)' : 'var(--serie-4)',
                }))}
                total={0}
                larguraDoNome="sm:w-40"
                formatar={reais}
                mostrarPorcento={false}
                larguraDoValor="w-32"
              />
            </div>
          )}
        </CartaoDoGrafico>
      )
    case 'saldo': {
      const ultimo = dados.por_mes.at(-1)
      return (
        <CartaoDoGrafico
          {...comum}
          subtitulo={
            ultimo
              ? `${reais(ultimo.saldo_no_fim)} no fim de ${mesPorExtenso(ultimo.mes)}`
              : undefined
          }
          tabela={{
            colunas: ['Mês', 'Saldo no fim do mês'],
            linhas: dados.por_mes.map((m) => [
              mesPorExtenso(m.mes),
              reais(m.saldo_no_fim),
            ]),
          }}
        >
          <div aria-hidden="true" className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart
                accessibilityLayer={false}
                data={dados.por_mes.map((m) => ({
                  ...m,
                  rotulo: mesNoEixo(m.mes),
                }))}
                margin={{ top: 8, right: 8, left: 0, bottom: 0 }}
              >
                <CartesianGrid vertical={false} stroke="hsl(var(--border))" />
                <XAxis
                  dataKey="rotulo"
                  tickLine={false}
                  axisLine={{ stroke: 'hsl(var(--border))' }}
                  tick={<MesDoEixo inclinado={mesesInclinados} />}
                  height={mesesInclinados ? 40 : 30}
                  interval={0}
                />
                <YAxis
                  tickLine={false}
                  axisLine={false}
                  width={76}
                  tickFormatter={reaisNoEixo}
                  tick={{ fontSize: 12, fill: 'hsl(var(--muted-foreground))' }}
                />
                <Tooltip content={<DicaDoSaldo />} />
                <Area
                  type="monotone"
                  dataKey="saldo_no_fim"
                  name="Saldo"
                  stroke="var(--serie-3)"
                  strokeWidth={2}
                  fill="var(--serie-3)"
                  fillOpacity={0.15}
                  isAnimationActive={false}
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </CartaoDoGrafico>
      )
    }
  }
}

/** O nome do mês embaixo das colunas; o do mês em destaque, em negrito (desenho do celular). */
function MesDoEixo({
  x,
  y,
  payload,
  destacar,
  inclinado = false,
}: {
  x?: number
  y?: number
  payload?: { value: string }
  destacar?: string
  inclinado?: boolean
}) {
  const forte = !!destacar && payload?.value === mesNoEixo(destacar)
  return (
    <text
      x={x}
      y={y}
      dy="0.71em"
      textAnchor={inclinado ? 'end' : 'middle'}
      transform={inclinado ? `rotate(-55 ${x} ${y})` : undefined}
      fontSize={12}
      fontWeight={forte ? 700 : undefined}
      fill={forte ? 'hsl(var(--foreground))' : 'hsl(var(--muted-foreground))'}
    >
      {payload?.value}
    </text>
  )
}

type DadoDaDica = {
  active?: boolean
  payload?: {
    payload: {
      mes: string
      entradas: number
      saidas: number
      saldo_no_fim: number
    }
  }[]
}

function DicaDoMes({ active, payload }: DadoDaDica) {
  const ponto = payload?.[0]?.payload
  if (!active || !ponto) return null
  return (
    <CaixaDaDica
      titulo={mesPorExtenso(ponto.mes)}
      formatar={reais}
      linhas={[
        { cor: 'var(--serie-1)', valor: ponto.entradas, nome: 'entrou' },
        { cor: 'var(--serie-2)', valor: ponto.saidas, nome: 'saiu' },
      ]}
    />
  )
}

function DicaDoSaldo({ active, payload }: DadoDaDica) {
  const ponto = payload?.[0]?.payload
  if (!active || !ponto) return null
  return (
    <CaixaDaDica
      titulo={`Fim de ${mesPorExtenso(ponto.mes)}`}
      formatar={reais}
      linhas={[
        {
          cor: 'var(--serie-3)',
          valor: ponto.saldo_no_fim,
          nome: 'nas contas',
        },
      ]}
    />
  )
}
