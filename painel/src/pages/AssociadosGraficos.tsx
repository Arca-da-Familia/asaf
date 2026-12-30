import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Printer } from 'lucide-react'
import { Link, useSearchParams } from 'react-router'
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
  CartaoDoGrafico as Cartao,
  Filtro,
  Legenda,
  linkDaAcao,
  Personalizar,
} from '@/components/graficos/PainelDeGraficos'
import { PageHeader } from '@/components/layout/PageHeader'
import { Button } from '@/components/ui/button'
import {
  obterPainelDeGraficosDeAssociados,
  type PainelDeGraficosDeAssociados,
} from '@/lib/api'
import {
  CATALOGO_DE_GRAFICOS,
  personalizacaoDosAssociados,
  type FiltrosGuardados,
  type IdDoGrafico,
} from '@/lib/graficos-personalizados'
import {
  CORES,
  larguraDoEixo,
  mesCurto,
  mesPorExtenso,
  numero,
  porcento,
  usePainelPersonalizado,
} from '@/lib/painel-de-graficos'
import { useMe } from '@/lib/use-me'
import { cn } from '@/lib/utils'

// v9.5h - Gráficos do módulo Associados no desenho aprovado pelo Presidente (rodada 5, opção 1 no notebook e no celular): filtros no alto (período,
// situação, categoria, bairro), os 6 números principais e uma grade de gráficos; "Personalizar" escolhe o que aparece e em que ordem, guardado por
// pessoa. Os números vêm prontos do servidor (só contagens: nenhum nome, CPF ou contato).
// v9.6c: as cores, o cartão, as barras, a legenda, a barra dos filtros e o Personalizar foram para components/graficos/PainelDeGraficos.tsx (o painel
// de gráficos de cada módulo usa as mesmas peças); aqui ficam o catálogo, os números e os gráficos dos associados.
const SERIES_DE_CATEGORIA = [
  'var(--serie-1)',
  'var(--serie-2)',
  'var(--serie-3)',
  'var(--serie-4)',
  'var(--serie-5)',
]

// a situação é um ESTADO: a cor acompanha o nome escrito (nunca a cor sozinha); vermelho só para o atraso
const COR_DA_SITUACAO: Record<string, string> = {
  'Ativo - Em Dia': 'var(--serie-1)',
  'Ativo - Inadimplente': 'hsl(var(--destructive))',
  'Em Experiência': 'var(--serie-3)',
  'Suspenso (Estatuto)': 'var(--serie-2)',
  Licenciado: 'var(--serie-outras)',
  Desligado: 'var(--serie-desligado)',
}

const PERIODOS = [
  { meses: '3', nome: 'Últimos 3 meses', curto: '3 meses' },
  { meses: '6', nome: 'Últimos 6 meses', curto: '6 meses' },
  { meses: '12', nome: 'Últimos 12 meses', curto: '12 meses' },
  { meses: '24', nome: 'Últimos 2 anos', curto: '2 anos' },
  { meses: '60', nome: 'Últimos 5 anos', curto: '5 anos' },
]
const PERIODO_PADRAO = '12'
export function AssociadosGraficosPage() {
  const { data: eu } = useMe()
  const idUsuario = eu?.id_usuario
  const [filtros, setFiltros] = useSearchParams()
  const meses = filtros.get('meses') ?? PERIODO_PADRAO
  const situacao = filtros.get('situacao') ?? ''
  const categoria = filtros.get('categoria') ?? ''
  const bairro = filtros.get('bairro') ?? ''
  const filtrosAtuais: FiltrosGuardados = {
    ...(meses !== PERIODO_PADRAO ? { meses } : {}),
    ...(situacao ? { situacao } : {}),
    ...(categoria ? { categoria } : {}),
    ...(bairro ? { bairro } : {}),
  }
  const algumFiltro = Object.keys(filtrosAtuais).length > 0
  const periodo =
    PERIODOS.find((p) => p.meses === meses) ??
    PERIODOS.find((p) => p.meses === PERIODO_PADRAO)!

  const painel = usePainelPersonalizado(
    personalizacaoDosAssociados,
    idUsuario,
    filtros,
    setFiltros,
  )
  const { arranjo, rascunho } = painel

  const { data, isLoading, isFetching, isError } = useQuery({
    queryKey: [
      'associados',
      'painel-de-graficos',
      meses,
      situacao,
      categoria,
      bairro,
    ],
    queryFn: () =>
      obterPainelDeGraficosDeAssociados({
        meses: Number(meses),
        situacao: situacao || undefined,
        categoria: categoria || undefined,
        bairro: bairro || undefined,
      }),
    // trocar o filtro mantém o painel na tela (mais claro) até chegar o novo: nada pula
    placeholderData: keepPreviousData,
  })

  function mudar(
    campo: (typeof personalizacaoDosAssociados.camposDeFiltro)[number],
    valor: string,
  ) {
    const proximo = new URLSearchParams(filtros)
    if (!valor || (campo === 'meses' && valor === PERIODO_PADRAO))
      proximo.delete(campo)
    else proximo.set(campo, valor)
    setFiltros(proximo, { replace: true })
  }
  function limparFiltros() {
    setFiltros(new URLSearchParams(), { replace: true })
  }

  return (
    <div className={CORES}>
      <PageHeader
        titulo="Gráficos"
        descricao="O retrato do quadro de associados. Os números mudam com os filtros."
        trilha={[
          { rotulo: 'Associados', href: '/associados' },
          { rotulo: 'Gráficos' },
        ]}
      />

      <BarraDoPainel
        resumoDosFiltros={`${periodo.curto}${
          Object.keys(filtrosAtuais).some((c) => c !== 'meses') ? ' e mais' : ''
        }`}
        algumFiltro={algumFiltro}
        aoLimpar={limparFiltros}
        botaoPersonalizar={painel.botaoPersonalizar}
        aoPersonalizar={painel.abrir}
        personalizado={painel.personalizado}
        soDestaVez={!!painel.daSessao}
        mostrarFaixa={!rascunho}
        aoVoltarAoPadrao={painel.voltarAoPadraoPelaFaixa}
        aviso={painel.aviso}
        filtros={
          <>
            <Filtro
              rotulo="Período"
              valor={meses}
              aoMudar={(v) => mudar('meses', v)}
              opcoes={PERIODOS.map((p) => ({ valor: p.meses, nome: p.nome }))}
            />
            <Filtro
              rotulo="Situação"
              valor={situacao}
              aoMudar={(v) => mudar('situacao', v)}
              todas="Todas"
              opcoes={(data?.filtros_disponiveis.situacoes ?? []).map((s) => ({
                valor: s,
                nome: s,
              }))}
            />
            <Filtro
              rotulo="Categoria"
              valor={categoria}
              aoMudar={(v) => mudar('categoria', v)}
              todas="Todas"
              opcoes={(data?.filtros_disponiveis.categorias ?? []).map((c) => ({
                valor: c,
                nome: c,
              }))}
            />
            <Filtro
              rotulo="Bairro"
              valor={bairro}
              aoMudar={(v) => mudar('bairro', v)}
              todas="Todos"
              opcoes={(data?.filtros_disponiveis.bairros ?? []).map((b) => ({
                valor: b,
                nome: b,
              }))}
            />
          </>
        }
        acoes={
          <Button
            type="button"
            variant="outline"
            className="hidden sm:inline-flex sm:min-h-10"
            onClick={() => window.print()}
          >
            <Printer aria-hidden="true" />
            Imprimir
          </Button>
        }
      />

      {isLoading ? (
        <p className="text-sm text-muted-foreground">Carregando…</p>
      ) : isError || !data ? (
        <EmptyState
          titulo="Não foi possível carregar os gráficos"
          descricao="Confira a conexão e tente de novo daqui a pouco."
        />
      ) : data.numeros.cadastrados === 0 ? (
        <EmptyState
          titulo="Nenhum associado com estes filtros"
          descricao={
            algumFiltro
              ? 'Mude ou limpe os filtros para ver o quadro.'
              : 'Quando houver associados cadastrados, os números aparecem aqui.'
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
          {arranjo.numeros && <Numeros dados={data} periodo={periodo.curto} />}
          <div className="grid grid-flow-dense gap-4 md:grid-cols-2 xl:grid-cols-6">
            {arranjo.graficos
              .filter((g) => g.visivel)
              .map((g) => (
                <Grafico
                  key={g.id}
                  id={g.id}
                  dados={data}
                  periodo={periodo.curto}
                  situacao={situacao}
                  categoria={categoria}
                />
              ))}
          </div>
          {!arranjo.numeros && arranjo.graficos.every((g) => !g.visivel) && (
            <EmptyState
              titulo="Nada escolhido para aparecer"
              descricao='Use "Personalizar" para escolher os números e os gráficos.'
            />
          )}
        </div>
      )}

      {rascunho && (
        <Personalizar
          catalogo={CATALOGO_DE_GRAFICOS}
          rascunho={rascunho}
          mudar={painel.setRascunho}
          filtrosAtuais={filtrosAtuais}
          descreverFiltros={(f: FiltrosGuardados) =>
            descreverFiltros(nomeDoPeriodo(f.meses), f)
          }
          descricaoDosFiltros={descreverFiltros(periodo.nome, filtrosAtuais)}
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

function nomeDoPeriodo(meses: string | undefined): string {
  return (
    PERIODOS.find((p) => p.meses === (meses ?? PERIODO_PADRAO))?.nome ??
    'Últimos 12 meses'
  )
}

function descreverFiltros(nomeDoPeriodo: string, f: FiltrosGuardados): string {
  return [
    nomeDoPeriodo,
    f.situacao ?? 'todas as situações',
    f.categoria ?? 'todas as categorias',
    f.bairro ?? 'todos os bairros',
  ].join(' · ')
}

// ----------------------------------------------------------------------------------------------------------------------------------------------
// os 6 números do alto
// ----------------------------------------------------------------------------------------------------------------------------------------------
function Numeros({
  dados,
  periodo,
}: {
  dados: PainelDeGraficosDeAssociados
  periodo: string
}) {
  const n = dados.numeros
  const cartoes: {
    rotulo: string
    valor: string
    detalhe: string
    verde?: boolean
  }[] = [
    {
      rotulo: 'No quadro',
      valor: numero(n.no_quadro),
      detalhe: `${numero(n.cadastrados)} cadastrados`,
    },
    {
      rotulo: 'Em dia',
      valor: n.percentual_em_dia === null ? '—' : `${n.percentual_em_dia}%`,
      detalhe:
        n.ativos > 0
          ? `${numero(n.em_dia)} de ${numero(n.ativos)} ativos`
          : 'nenhum ativo',
      verde: true,
    },
    {
      rotulo: 'Entraram',
      valor: n.entraram > 0 ? `+${numero(n.entraram)}` : '0',
      detalhe: `em ${periodo}`,
    },
    { rotulo: 'Saíram', valor: numero(n.sairam), detalhe: `em ${periodo}` },
    {
      rotulo: 'Idade média',
      valor: n.idade_media === null ? '—' : `${n.idade_media} anos`,
      detalhe:
        n.idade_minima === null
          ? 'sem data de nascimento'
          : `de ${n.idade_minima} a ${n.idade_maxima} anos`,
    },
    {
      rotulo: 'Com acesso',
      valor: numero(n.com_acesso),
      detalhe: `ao painel${n.percentual_com_acesso === null ? '' : ` · ${n.percentual_com_acesso}%`}`,
    },
  ]
  return (
    <section aria-label="Números principais">
      <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6">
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
                'font-titulo text-2xl font-extrabold',
                c.verde && 'text-verde-texto',
              )}
            >
              {c.valor}
            </span>
            <span className="text-xs text-muted-foreground">{c.detalhe}</span>
          </li>
        ))}
      </ul>
    </section>
  )
}

function Grafico({
  id,
  dados,
  periodo,
  situacao,
  categoria,
}: {
  id: IdDoGrafico
  dados: PainelDeGraficosDeAssociados
  periodo: string
  situacao: string
  categoria: string
}) {
  const largo = CATALOGO_DE_GRAFICOS.find((g) => g.id === id)?.largo ?? false
  const titulo = CATALOGO_DE_GRAFICOS.find((g) => g.id === id)?.titulo ?? ''
  const n = dados.numeros
  // a lista de associados aceita situação e categoria no endereço: "Ver a lista" leva às pessoas daquele pedaço, com o outro filtro que estiver valendo
  const lista = (s: string, c: string) => {
    const p = new URLSearchParams()
    if (s) p.set('situacao', s)
    if (c) p.set('categoria', c)
    const texto = p.toString()
    return `/associados${texto ? `?${texto}` : ''}`
  }

  switch (id) {
    case 'mes': {
      const maiorDoMes = Math.max(
        1,
        ...dados.por_mes.map((m) => Math.max(m.entraram, m.sairam)),
      )
      return (
        <Cartao
          titulo={titulo}
          largo={largo}
          subtitulo={`${numero(n.entraram)} entraram e ${numero(n.sairam)} saíram em ${periodo}`}
          tabela={{
            colunas: ['Mês', 'Entraram', 'Saíram'],
            linhas: dados.por_mes.map((m) => [
              mesPorExtenso(m.mes),
              m.entraram,
              m.sairam,
            ]),
          }}
        >
          <Legenda
            itens={[
              { nome: 'Entraram', cor: 'var(--serie-1)' },
              { nome: 'Saíram', cor: 'var(--serie-2)' },
            ]}
          />
          {/* o desenho fica fora do leitor de tela (a tabela tem os mesmos números); sem a camada de teclado do gráfico (accessibilityLayer), nada
              dentro dele recebe foco - achado do robô de acessibilidade v9.1a-01 */}
          <div aria-hidden="true" className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart
                accessibilityLayer={false}
                data={dados.por_mes.map((m) => ({
                  ...m,
                  rotulo: mesCurto(m.mes),
                }))}
                barGap={2}
                margin={{ top: 8, right: 8, left: 0, bottom: 0 }}
              >
                <CartesianGrid vertical={false} stroke="hsl(var(--border))" />
                <XAxis
                  dataKey="rotulo"
                  tickLine={false}
                  axisLine={{ stroke: 'hsl(var(--border))' }}
                  tick={{ fontSize: 12, fill: 'hsl(var(--muted-foreground))' }}
                  interval="preserveStartEnd"
                  minTickGap={10}
                />
                <YAxis
                  allowDecimals={false}
                  tickLine={false}
                  axisLine={false}
                  width={larguraDoEixo(maiorDoMes)}
                  tick={{ fontSize: 12, fill: 'hsl(var(--muted-foreground))' }}
                />
                <Tooltip
                  content={<DicaDoMes />}
                  cursor={{ fill: 'hsl(var(--accent))', opacity: 0.6 }}
                />
                <Bar
                  dataKey="entraram"
                  name="Entraram"
                  fill="var(--serie-1)"
                  radius={[4, 4, 0, 0]}
                  maxBarSize={18}
                  isAnimationActive={false}
                />
                <Bar
                  dataKey="sairam"
                  name="Saíram"
                  fill="var(--serie-2)"
                  radius={[4, 4, 0, 0]}
                  maxBarSize={18}
                  isAnimationActive={false}
                />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Cartao>
      )
    }
    case 'quadro': {
      const serie = dados.quadro_por_mes
      const hoje = serie.at(-1)?.total ?? 0
      const variacao = hoje - (serie[0]?.total ?? 0)
      const minimo = Math.min(...serie.map((m) => m.total))
      const maximo = Math.max(...serie.map((m) => m.total))
      const folga = Math.max(1, Math.ceil((maximo - minimo) * 0.15))
      // o eixo começa num número redondo abaixo do menor valor e o gráfico escolhe os degraus (antes terminava em 762)
      const baseDoEixo = Math.max(0, Math.floor((minimo - folga) / 10) * 10)
      return (
        <Cartao
          titulo={titulo}
          largo={largo}
          subtitulo={
            <>
              <strong className="text-foreground">{numero(hoje)}</strong> hoje ·{' '}
              <strong className="text-foreground">
                {variacao > 0 ? '+' : ''}
                {numero(variacao)}
              </strong>{' '}
              em {periodo}
            </>
          }
          tabela={{
            colunas: ['Mês', 'No quadro no fim do mês'],
            linhas: serie.map((m) => [mesPorExtenso(m.mes), m.total]),
          }}
        >
          <div aria-hidden="true" className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart
                accessibilityLayer={false}
                data={serie.map((m) => ({ ...m, rotulo: mesCurto(m.mes) }))}
                margin={{ top: 12, right: 12, left: 0, bottom: 0 }}
              >
                <CartesianGrid vertical={false} stroke="hsl(var(--border))" />
                <XAxis
                  dataKey="rotulo"
                  tickLine={false}
                  axisLine={{ stroke: 'hsl(var(--border))' }}
                  tick={{ fontSize: 12, fill: 'hsl(var(--muted-foreground))' }}
                  interval="preserveStartEnd"
                  minTickGap={10}
                />
                <YAxis
                  allowDecimals={false}
                  domain={[baseDoEixo, 'auto']}
                  tickLine={false}
                  axisLine={false}
                  width={larguraDoEixo(maximo + folga)}
                  tick={{ fontSize: 12, fill: 'hsl(var(--muted-foreground))' }}
                />
                <Tooltip
                  content={<DicaDoQuadro />}
                  cursor={{
                    stroke: 'hsl(var(--muted-foreground))',
                    strokeWidth: 1,
                  }}
                />
                <Area
                  type="linear"
                  dataKey="total"
                  name="No quadro"
                  stroke="var(--serie-1)"
                  strokeWidth={2}
                  fill="var(--serie-1)"
                  fillOpacity={0.1}
                  isAnimationActive={false}
                  dot={false}
                  activeDot={{
                    r: 5,
                    stroke: 'hsl(var(--card))',
                    strokeWidth: 2,
                  }}
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </Cartao>
      )
    }
    case 'situacao': {
      const total = dados.por_situacao.reduce((s, x) => s + x.total, 0)
      return (
        <Cartao
          titulo={titulo}
          largo={largo}
          subtitulo="Clique numa situação para ver a lista"
          tabela={{
            colunas: ['Situação', 'Associados', '%'],
            linhas: dados.por_situacao.map((s) => [
              s.nome,
              s.total,
              porcento(s.total, total),
            ]),
          }}
        >
          <BarrasDeitadas
            itens={dados.por_situacao.map((s) => ({
              nome: s.nome,
              total: s.total,
              cor: COR_DA_SITUACAO[s.nome] ?? 'var(--serie-outras)',
              link: lista(s.nome, categoria),
            }))}
            total={total}
            larguraDoNome="sm:w-44"
          />
        </Cartao>
      )
    }
    case 'categoria': {
      const total = dados.por_categoria.reduce((s, x) => s + x.total, 0)
      const todas = dados.filtros_disponiveis.categorias
      const partes = dados.por_categoria.map((c) => {
        const i = todas.indexOf(c.nome)
        return {
          ...c,
          cor:
            i >= 0 && i < SERIES_DE_CATEGORIA.length
              ? SERIES_DE_CATEGORIA[i]!
              : 'var(--serie-outras)',
        }
      })
      return (
        <Cartao
          titulo={titulo}
          largo={largo}
          subtitulo={`${numero(total)} no quadro`}
          tabela={{
            colunas: ['Categoria', 'Associados', '%'],
            linhas: partes.map((c) => [
              c.nome,
              c.total,
              porcento(c.total, total),
            ]),
          }}
        >
          <div
            role="img"
            aria-label={partes
              .map((c) => `${c.nome}: ${c.total} (${porcento(c.total, total)})`)
              .join('; ')}
            className="flex h-7 w-full flex-nowrap gap-[2px] overflow-hidden rounded-[4px]"
          >
            {partes
              .filter((c) => c.total > 0)
              .map((c) => (
                <span
                  key={c.nome}
                  className="h-full rounded-[4px]"
                  style={{
                    width: `${(c.total / Math.max(total, 1)) * 100}%`,
                    background: c.cor,
                  }}
                />
              ))}
          </div>
          <ul className="flex flex-col">
            {partes.map((c) => (
              <li key={c.nome}>
                <Link
                  to={lista(situacao, c.nome)}
                  className="flex min-h-10 items-center gap-2 rounded-md px-1 text-sm hover:bg-accent"
                >
                  <span
                    aria-hidden="true"
                    className="h-3 w-3 shrink-0 rounded-[3px]"
                    style={{ background: c.cor }}
                  />
                  <span className="min-w-0 flex-1 break-words">{c.nome}</span>
                  <strong>{numero(c.total)}</strong>
                  <span className="w-11 text-right text-muted-foreground">
                    {porcento(c.total, total)}
                  </span>
                  <span className="sr-only">: ver a lista</span>
                </Link>
              </li>
            ))}
          </ul>
        </Cartao>
      )
    }
    case 'idade':
    case 'bairro':
    case 'tempo': {
      const itens =
        id === 'idade'
          ? dados.faixas_de_idade.map((f) => ({
              nome: f.faixa,
              total: f.total,
            }))
          : id === 'bairro'
            ? dados.por_bairro
            : dados.tempo_de_associacao.map((f) => ({
                nome: f.faixa,
                total: f.total,
              }))
      const total = itens.reduce((s, x) => s + x.total, 0)
      const cor =
        id === 'idade'
          ? 'var(--serie-3)'
          : id === 'bairro'
            ? 'var(--serie-1)'
            : 'var(--serie-2)'
      return (
        <Cartao
          titulo={titulo}
          largo={largo}
          subtitulo={`De quem está no quadro (${numero(total)})`}
          tabela={{
            colunas: [id === 'bairro' ? 'Bairro' : 'Faixa', 'Associados', '%'],
            linhas: itens.map((x) => [
              x.nome,
              x.total,
              porcento(x.total, total),
            ]),
          }}
        >
          <BarrasDeitadas
            itens={itens.map((x) => ({ ...x, cor }))}
            total={total}
            larguraDoNome="sm:w-36"
          />
        </Cartao>
      )
    }
    case 'filiacao': {
      const f = dados.filiacao
      const etapas = [
        { nome: 'Pedidos recebidos', total: f.pedidos, segue: true },
        { nome: 'Com os 3 sócios', total: f.com_os_3_socios, segue: true },
        { nome: 'Aprovados', total: f.aprovados, segue: true },
        { nome: 'Recusados', total: f.recusados, segue: false },
      ]
      return (
        <Cartao
          titulo={`Filiação em ${periodo}`}
          largo={largo}
          subtitulo={`${numero(f.em_andamento)} em andamento`}
          acao={
            <Link to="/associados/propostas" className={linkDaAcao}>
              Ver as propostas
            </Link>
          }
          tabela={{
            colunas: ['Etapa', 'Pedidos'],
            linhas: [
              ...etapas.map((e) => [e.nome, e.total]),
              ['Em andamento', f.em_andamento],
            ],
          }}
        >
          <ol className="flex flex-col gap-1.5">
            {etapas.map((e) => (
              <li
                key={e.nome}
                className="flex flex-nowrap items-center gap-2 text-sm"
              >
                <span
                  className={cn(
                    'flex h-7 min-w-10 shrink-0 items-center rounded-[4px] px-2.5 font-extrabold',
                    e.segue ? 'bg-verde-tinta' : 'bg-muted',
                  )}
                  style={{
                    width: `${f.pedidos > 0 ? Math.max(14, (e.total / f.pedidos) * 72) : 14}%`,
                  }}
                >
                  {numero(e.total)}
                </span>
                <span className="min-w-0">{e.nome}</span>
              </li>
            ))}
          </ol>
        </Cartao>
      )
    }
  }
}

type DadoDaDica = {
  active?: boolean
  payload?: {
    payload: { mes: string; entraram?: number; sairam?: number; total?: number }
  }[]
}

function DicaDoMes({ active, payload }: DadoDaDica) {
  const ponto = payload?.[0]?.payload
  if (!active || !ponto) return null
  return (
    <CaixaDaDica
      titulo={mesPorExtenso(ponto.mes)}
      linhas={[
        { cor: 'var(--serie-1)', valor: ponto.entraram ?? 0, nome: 'entraram' },
        { cor: 'var(--serie-2)', valor: ponto.sairam ?? 0, nome: 'saíram' },
      ]}
    />
  )
}

function DicaDoQuadro({ active, payload }: DadoDaDica) {
  const ponto = payload?.[0]?.payload
  if (!active || !ponto) return null
  return (
    <CaixaDaDica
      titulo={`Fim de ${mesPorExtenso(ponto.mes)}`}
      linhas={[
        { cor: 'var(--serie-1)', valor: ponto.total ?? 0, nome: 'no quadro' },
      ]}
    />
  )
}
