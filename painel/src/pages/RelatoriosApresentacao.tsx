import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { ChevronLeft, ChevronRight, Maximize, Minimize2 } from 'lucide-react'
import { useEffect, useEffectEvent, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  XAxis,
  YAxis,
} from 'recharts'

import { Legenda, Rosca } from '@/components/graficos/PainelDeGraficos'
import { Button } from '@/components/ui/button'
import {
  obterPainelFinanceiro,
  type PainelFinanceiro,
  type ValorNomeado,
} from '@/lib/api'
import { useEhCelular } from '@/lib/celular'
import {
  cabePorcentagem,
  COR_DA_FAIXA,
  fraseDoMovimento,
  reais,
  reaisNoEixo,
  ESTORNOS_NAS_ENTRADAS,
  ESTORNOS_NAS_SAIDAS,
  fraseDasSaidas,
  porQueFaltou,
} from '@/lib/graficos-do-financeiro'
import { mesDeHoje, mesValido, nomeDoMes, somarMeses } from '@/lib/meses'
import {
  CORES,
  mesCurto,
  mesPorExtenso,
  numero,
  porcento,
} from '@/lib/painel-de-graficos'
import { cn } from '@/lib/utils'

// v9.6c - Modo apresentação dos Relatórios do Financeiro (desenho escolhido pelo Presidente: "Um gráfico por vez, como slides"), para a reunião do
// Conselho Fiscal ou a Assembleia no notebook ou no telão: um assunto por tela, com uma frase calculada dos números; setas do teclado, os pontos e os
// botões trocam o assunto; Esc sai. Sem a coluna verde e sem a barra do alto do painel: a barra daqui tem o logotipo, o mês, a data, os filtros e o "Sair"
// em ouro. A tela tem sempre a altura da janela (nada para rolar: "Anterior" e "Próximo" ficam à vista); quem encolhe é o gráfico. O atraso aparece SÓ em
// números por tempo de atraso (nenhum nome). Os valores vêm prontos do servidor (GET /api/financeiro/painel): a tela não soma dinheiro.

type Assunto = {
  id: 'numeros' | 'mes' | 'despesas' | 'atraso'
  titulo: string
}

const MESES_NO_SELETOR = 24
const QUANTOS_ASSUNTOS = 4

function dataBrasileira(iso: string): string {
  const [ano, mes, dia] = iso.slice(0, 10).split('-')
  return `${dia}/${mes}/${ano}`
}

function hojeIso(): string {
  const agora = new Date()
  return `${agora.getFullYear()}-${String(agora.getMonth() + 1).padStart(2, '0')}-${String(agora.getDate()).padStart(2, '0')}`
}

function nomeMinusculo(mes: string): string {
  const nome = nomeDoMes(mes)
  return nome.charAt(0).toLowerCase() + nome.slice(1)
}

function nomeDoMesSozinho(mes: string): string {
  return nomeMinusculo(mes).split(' de ')[0] ?? ''
}

export function RelatoriosApresentacaoPage() {
  const celular = useEhCelular()
  if (celular)
    return (
      <main className="flex min-h-dvh flex-col items-start justify-center gap-4 bg-background px-4 py-8 text-foreground">
        <h1 className="font-titulo text-2xl font-extrabold">
          Modo apresentação
        </h1>
        <p className="text-base">
          O modo apresentação é para a tela do notebook ou do telão. No celular,
          os mesmos números estão nos Relatórios.
        </p>
        <Button asChild className="min-h-11">
          <Link to="/financeiro/relatorios">Voltar aos Relatórios</Link>
        </Button>
      </main>
    )
  return <Apresentacao />
}

function Apresentacao() {
  const navegar = useNavigate()
  const [parametros, setParametros] = useSearchParams()
  const mesDeAgora = mesDeHoje()
  const mes = mesValido(parametros.get('mes')) ?? mesDeAgora
  const conta = parametros.get('conta') ?? ''
  const centro = parametros.get('centro') ?? ''
  const idContaFinanceira = conta ? Number(conta) : undefined
  const idCentroCusto = centro ? Number(centro) : undefined
  const seisAntes = somarMeses(mes, -5)
  // o assunto também fica no endereço (`?assunto=3`): recarregar a página, ou a tela refeita, volta no mesmo
  const [atual, setAtual] = useState(() => {
    const pedido = Number(parametros.get('assunto'))
    return Number.isInteger(pedido) && pedido >= 1 && pedido <= QUANTOS_ASSUNTOS
      ? pedido - 1
      : 0
  })
  const [telaCheia, setTelaCheia] = useState(
    () => typeof document !== 'undefined' && !!document.fullscreenElement,
  )

  const doMes = useQuery({
    queryKey: ['financeiro', 'painel', mes, mes, conta, centro],
    queryFn: () =>
      obterPainelFinanceiro({
        de: mes,
        ate: mes,
        idContaFinanceira,
        idCentroCusto,
      }),
    placeholderData: keepPreviousData,
  })
  const deSeisMeses = useQuery({
    queryKey: ['financeiro', 'painel', seisAntes, mes, conta, centro],
    queryFn: () =>
      obterPainelFinanceiro({
        de: seisAntes,
        ate: mes,
        idContaFinanceira,
        idCentroCusto,
      }),
    placeholderData: keepPreviousData,
  })

  const assuntos: Assunto[] = [
    { id: 'numeros', titulo: 'O mês em quatro números' },
    { id: 'mes', titulo: 'Entradas e saídas, mês a mês' },
    {
      id: 'despesas',
      titulo: `Para onde foi o dinheiro em ${nomeDoMesSozinho(mes)}`,
    },
    { id: 'atraso', titulo: 'Quem está em atraso (só números)' },
  ]
  const ultimo = QUANTOS_ASSUNTOS - 1
  const assunto = assuntos[atual] ?? assuntos[0]!

  useEffect(() => {
    setParametros(
      (antes) => {
        const proximo = new URLSearchParams(antes)
        if (atual === 0) proximo.delete('assunto')
        else proximo.set('assunto', String(atual + 1))
        return proximo
      },
      { replace: true },
    )
  }, [atual, setParametros])

  // (o compilador do React guarda estas funções entre um desenho e outro: sem useCallback à mão)
  function sair() {
    try {
      if (document.fullscreenElement)
        void document.exitFullscreen?.()?.catch(() => {})
    } catch {
      // sem tela cheia: só sai
    }
    // volta aos Relatórios com os filtros que a pessoa tinha lá
    const volta = new URLSearchParams()
    for (const campo of ['periodo', 'conta', 'centro']) {
      const valor = parametros.get(campo)
      if (valor) volta.set(campo, valor)
    }
    const query = volta.toString()
    navegar(`/financeiro/relatorios${query ? `?${query}` : ''}`)
  }

  // as escutas do teclado e da tela cheia chamam sempre o "sair" de agora (com os filtros de agora), sem se refazer a cada desenho
  const sairPelaEscuta = useEffectEvent(sair)

  function irPara(indice: number) {
    setAtual(Math.max(0, Math.min(ultimo, indice)))
  }

  // o teclado: setas para os lados (e Page Up/Down, como num passador de slides), Início/Fim, espaço; Esc sai. Com o foco numa lista de escolha, as
  // setas para os lados continuam passando o assunto (o foco fica na lista depois da escolha, e elas trocariam o mês sem ninguém pedir); para cima e
  // para baixo, espaço, Início/Fim e as letras são da lista. Com a lista aberta, todas as teclas são dela.
  useEffect(() => {
    function teclas(e: KeyboardEvent) {
      const alvo = e.target as HTMLElement | null
      const tag = alvo?.tagName
      const emLista = tag === 'SELECT'
      if (emLista && listaAberta(alvo!)) return
      if (e.key === 'Escape') {
        e.preventDefault()
        sairPelaEscuta()
        return
      }
      if (e.altKey || e.ctrlKey || e.metaKey) return
      const emBotao = tag === 'BUTTON' || tag === 'A'
      if (e.key === 'ArrowRight' || e.key === 'PageDown') {
        e.preventDefault()
        setAtual((a) => Math.min(ultimo, a + 1))
      } else if (e.key === 'ArrowLeft' || e.key === 'PageUp') {
        e.preventDefault()
        setAtual((a) => Math.max(0, a - 1))
      } else if (emLista) {
        return
      } else if (e.key === ' ' && !emBotao) {
        e.preventDefault()
        setAtual((a) => Math.min(ultimo, a + 1))
      } else if (e.key === 'Home') {
        e.preventDefault()
        setAtual(0)
      } else if (e.key === 'End') {
        e.preventDefault()
        setAtual(ultimo)
      }
    }
    window.addEventListener('keydown', teclas)
    return () => window.removeEventListener('keydown', teclas)
  }, [ultimo])

  // na tela cheia, o Esc é do navegador (ele sai da tela cheia e não avisa a tecla): sair da tela cheia é sair da apresentação
  const estavaEmTelaCheia = useRef(
    typeof document !== 'undefined' && !!document.fullscreenElement,
  )
  useEffect(() => {
    function mudou() {
      const agora = !!document.fullscreenElement
      const antes = estavaEmTelaCheia.current
      estavaEmTelaCheia.current = agora
      setTelaCheia(agora)
      if (antes && !agora) sairPelaEscuta()
    }
    document.addEventListener('fullscreenchange', mudou)
    return () => document.removeEventListener('fullscreenchange', mudou)
  }, [])

  function pedirTelaCheia() {
    try {
      void document.documentElement.requestFullscreen?.()?.catch(() => {})
    } catch {
      // o navegador não deixou: a apresentação segue na janela
    }
  }

  function mudarFiltro(campo: 'mes' | 'conta' | 'centro', valor: string) {
    const proximo = new URLSearchParams(parametros)
    if (!valor || (campo === 'mes' && valor === mesDeAgora))
      proximo.delete(campo)
    else proximo.set(campo, valor)
    setParametros(proximo, { replace: true })
  }

  const meses = Array.from({ length: MESES_NO_SELETOR }, (_, i) =>
    somarMeses(mesDeAgora, -i),
  )
  const contas = doMes.data?.filtros_disponiveis.contas_financeiras ?? []
  const centros = doMes.data?.filtros_disponiveis.centros_de_custo ?? []
  const hoje = doMes.data?.hoje ?? hojeIso()
  const podeTelaCheia =
    typeof document !== 'undefined' && !!document.fullscreenEnabled

  return (
    <div
      className={cn(
        CORES,
        'flex h-dvh flex-col overflow-hidden bg-background text-foreground',
      )}
    >
      <header className="flex min-h-16 flex-none flex-wrap items-center gap-x-3 gap-y-2 bg-barra px-4 py-2 text-barra-foreground xl:px-6">
        <span className="flex items-center justify-center rounded-lg bg-white p-1">
          <img
            src="/asaf-logo-160.webp"
            alt="ASAF"
            width={39}
            height={32}
            className="h-8 w-auto"
          />
        </span>
        <div className="min-w-0 flex-1 leading-tight">
          <p className="font-titulo text-lg font-extrabold">
            Financeiro · {nomeMinusculo(mes)}
          </p>
          <p className="text-[13px] text-barra-suave">
            Apresentado em {dataBrasileira(hoje)}
          </p>
        </div>
        <ListaDaBarra
          rotulo="Mês da apresentação"
          valor={mes}
          aoMudar={(v) => mudarFiltro('mes', v)}
          opcoes={[
            ...(meses.includes(mes)
              ? []
              : [{ valor: mes, nome: nomeDoMes(mes) }]),
            ...meses.map((m) => ({ valor: m, nome: nomeDoMes(m) })),
          ]}
        />
        <ListaDaBarra
          rotulo="Conta financeira"
          valor={conta}
          aoMudar={(v) => mudarFiltro('conta', v)}
          opcoes={[
            { valor: '', nome: 'Todas as contas' },
            ...comAEscolhida(contas, conta, 'A conta escolhida'),
          ]}
        />
        {/* a destinação só aparece quando veio escolhida dos Relatórios: quem assiste precisa saber que os números são só dela */}
        {centro && (
          <ListaDaBarra
            rotulo="Destinação"
            valor={centro}
            aoMudar={(v) => mudarFiltro('centro', v)}
            opcoes={[
              { valor: '', nome: 'Todas as destinações' },
              ...comAEscolhida(centros, centro, 'A destinação escolhida'),
            ]}
          />
        )}
        {podeTelaCheia && !telaCheia && (
          <Button
            type="button"
            variant="ghost"
            className="min-h-10 px-3 font-bold text-barra-foreground hover:bg-barra-2 hover:text-barra-foreground"
            onClick={pedirTelaCheia}
          >
            <Maximize aria-hidden="true" />
            <span className="sr-only xl:not-sr-only">Tela cheia</span>
          </Button>
        )}
        <Button
          type="button"
          className="min-h-10 bg-brand-secondary px-3.5 font-extrabold text-brand-secondary-foreground hover:bg-brand-secondary/90"
          onClick={sair}
        >
          <Minimize2 aria-hidden="true" />
          Sair da apresentação (Esc)
        </Button>
      </header>

      <main className="flex min-h-0 flex-1 flex-col px-4 pt-4 lg:px-10 lg:pt-5">
        {/* a janela muito baixa rola só aqui dentro (com o teclado também), nunca a página */}
        <section
          aria-roledescription="assunto"
          aria-labelledby="titulo-do-assunto"
          tabIndex={0}
          className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto rounded-2xl border border-border bg-card px-6 py-5 shadow-card lg:gap-5 lg:px-8 lg:py-6"
        >
          <h1
            id="titulo-do-assunto"
            className="font-titulo text-[28px] leading-tight font-extrabold"
          >
            {assunto.titulo}
          </h1>
          {doMes.isLoading || deSeisMeses.isLoading ? (
            <p className="text-lg text-muted-foreground">Carregando…</p>
          ) : doMes.isError ||
            deSeisMeses.isError ||
            !doMes.data ||
            !deSeisMeses.data ? (
            <p role="alert" className="text-lg text-destructive">
              {erroDe(doMes.error ?? deSeisMeses.error)}
            </p>
          ) : (
            <ConteudoDoAssunto
              id={assunto.id}
              mes={mes}
              doMes={doMes.data}
              deSeisMeses={deSeisMeses.data}
              filtro={[
                conta
                  ? (contas.find((c) => String(c.id) === conta)?.nome ??
                    'a conta escolhida')
                  : 'banco, poupança e caixa',
                ...(centro
                  ? [
                      centros.find((c) => String(c.id) === centro)?.nome ??
                        'a destinação escolhida',
                    ]
                  : []),
              ].join(' · ')}
            />
          )}
        </section>
      </main>

      <nav
        aria-label="Assuntos da apresentação"
        className="flex flex-none flex-wrap items-center justify-center gap-4 px-4 py-4"
      >
        <Button
          type="button"
          variant="outline"
          className="min-h-12 text-base font-bold"
          disabled={atual === 0}
          onClick={() => irPara(atual - 1)}
        >
          <ChevronLeft aria-hidden="true" />
          Anterior
        </Button>
        <ol className="flex items-center gap-1">
          {assuntos.map((a, i) => (
            <li key={a.id}>
              <button
                type="button"
                aria-label={`Assunto ${i + 1}: ${a.titulo}`}
                aria-current={i === atual ? 'step' : undefined}
                onClick={() => irPara(i)}
                className="flex h-6 min-w-6 items-center justify-center rounded-full"
              >
                <span
                  aria-hidden="true"
                  className={cn(
                    'block h-3 rounded-full transition-all',
                    i === atual ? 'w-7 bg-primary' : 'w-3 bg-muted-foreground',
                  )}
                />
              </button>
            </li>
          ))}
        </ol>
        <span className="text-base font-bold tabular-nums">
          {atual + 1} de {assuntos.length}
        </span>
        <Button
          type="button"
          className="min-h-12 text-base font-bold"
          onClick={() => irPara(atual === ultimo ? 0 : atual + 1)}
        >
          {atual === ultimo ? (
            'Voltar ao começo'
          ) : (
            <>
              Próximo
              <ChevronRight aria-hidden="true" />
            </>
          )}
        </Button>
      </nav>
      <p aria-live="polite" className="sr-only">
        Assunto {atual + 1} de {assuntos.length}: {assunto.titulo}
      </p>
    </div>
  )
}

/** Se a lista de escolha está aberta (o navegador antigo não sabe dizer: vale como fechada). */
function listaAberta(lista: HTMLElement): boolean {
  try {
    return lista.matches(':open')
  } catch {
    return false
  }
}

/** As opções de um filtro; a escolhida continua na lista enquanto o servidor não a devolve (endereço colado). */
function comAEscolhida(
  itens: { id: number; nome: string }[],
  escolhida: string,
  nome: string,
) {
  const opcoes = itens.map((x) => ({ valor: String(x.id), nome: x.nome }))
  return escolhida && !opcoes.some((o) => o.valor === escolhida)
    ? [...opcoes, { valor: escolhida, nome }]
    : opcoes
}

function ListaDaBarra({
  rotulo,
  valor,
  aoMudar,
  opcoes,
}: {
  rotulo: string
  valor: string
  aoMudar: (valor: string) => void
  opcoes: { valor: string; nome: string }[]
}) {
  return (
    <select
      aria-label={rotulo}
      value={valor}
      onChange={(e) => aoMudar(e.target.value)}
      className="min-h-10 w-44 rounded-full bg-barra-2 px-3 text-sm font-bold text-barra-foreground [&>option]:bg-card [&>option]:text-foreground"
    >
      {opcoes.map((o) => (
        <option key={o.valor} value={o.valor}>
          {o.nome}
        </option>
      ))}
    </select>
  )
}

function erroDe(erro: unknown): string {
  return erro instanceof Error && erro.message
    ? erro.message
    : 'Não foi possível carregar os números. Confira a conexão e tente de novo.'
}

// ----------------------------------------------------------------------------------------------------------------------------------------------
// as frases: escritas a partir dos números (a mesma conta do servidor, só em palavras)
// ----------------------------------------------------------------------------------------------------------------------------------------------
function fraseDoMes(mes: string, d: PainelFinanceiro): string {
  const n = d.numeros
  const nome = nomeMinusculo(mes)
  if (n.entrou === 0 && n.saiu === 0)
    return `Em ${nome} não houve entradas nem saídas.`
  if (n.resultado === 0) return `Em ${nome} entrou o mesmo que saiu.`
  return n.resultado > 0
    ? `Em ${nome} sobraram ${reais(n.resultado)}: entrou mais do que saiu.`
    : `Em ${nome} faltaram ${reais(-n.resultado)}: ${porQueFaltou(n)}.`
}

function fraseDosSeisMeses(mes: string, d: PainelFinanceiro): string {
  const intervalo = `De ${nomeMinusculo(somarMeses(mes, -5))} a ${nomeMinusculo(mes)}`
  if (d.numeros.entrou === 0 && d.numeros.saiu === 0)
    return `${intervalo} não houve entradas nem saídas.`
  let frase = `${intervalo} ${fraseDoMovimento(d.numeros)}.`
  const maior = d.por_mes.reduce<PainelFinanceiro['por_mes'][number] | null>(
    (m, x) => (!m || x.entradas > m.entradas ? x : m),
    null,
  )
  if (maior && maior.entradas > 0)
    frase += ` O mês com mais entradas foi ${nomeDoMesSozinho(maior.mes)} (${reais(maior.entradas)}).`
  return frase
}

function fraseDasDespesas(mes: string, d: PainelFinanceiro): string {
  const maior = d.despesas_por_categoria[0]
  if (!maior) return `Em ${nomeMinusculo(mes)} não houve despesas.`
  if (maior.valor <= 0)
    return `Em ${nomeMinusculo(mes)} ${fraseDasSaidas(d.numeros.saiu)}.`
  const parte = cabePorcentagem(d.despesas_por_categoria)
    ? `, ${porcento(maior.valor, d.numeros.saiu)} do que saiu`
    : ''
  return `A maior despesa de ${nomeDoMesSozinho(mes)} foi ${maior.nome}: ${reais(maior.valor)}${parte}.`
}

function fraseDoAtraso(d: PainelFinanceiro): string {
  const a = d.numeros.em_atraso
  if (a.associados === 0)
    return 'Hoje nenhum associado tem mensalidade em atraso.'
  const quem =
    a.associados === 1
      ? '1 associado tem'
      : `${numero(a.associados)} associados têm`
  let frase = `Hoje ${quem} mensalidade em atraso, somando ${reais(a.valor)}.`
  const longo = d.atraso_por_faixa.find((f) => f.faixa === '4 meses ou mais')
  if (longo && longo.associados > 0)
    frase +=
      longo.associados === a.associados
        ? ' Todos há 4 meses ou mais.'
        : ` ${numero(longo.associados)} deles há 4 meses ou mais.`
  return frase
}

// ----------------------------------------------------------------------------------------------------------------------------------------------
// o conteúdo de cada assunto (grande, para ler de longe)
// ----------------------------------------------------------------------------------------------------------------------------------------------
/** De onde veio (ou para onde foi) o dinheiro do mês, em poucas palavras: as três maiores contas. */
function asMaiores(itens: ValorNomeado[], semNada: string): string {
  return (
    itens
      .slice(0, 3)
      .map((x) => x.nome)
      .join(', ') || semNada
  )
}

// a frase do assunto, com os valores em destaque (desenho aprovado: "Em novembro **sobraram R$ 4.544,80**: ...")
const VALOR_NA_FRASE = /((?:sobraram |faltaram )?R\$\s[\d.]+,\d{2})/

function Frase({ texto }: { texto: string }) {
  return (
    <p className="flex-none text-lg lg:text-xl">
      {texto
        .split(VALOR_NA_FRASE)
        .map((parte, i) =>
          i % 2 === 1 ? <strong key={i}>{parte}</strong> : parte,
        )}
    </p>
  )
}

function ConteudoDoAssunto({
  id,
  mes,
  doMes,
  deSeisMeses,
  filtro,
}: {
  id: Assunto['id']
  mes: string
  doMes: PainelFinanceiro
  deSeisMeses: PainelFinanceiro
  filtro: string
}) {
  switch (id) {
    case 'numeros': {
      const n = doMes.numeros
      const atraso = n.em_atraso
      const nome = nomeDoMesSozinho(mes)
      return (
        <>
          <ul className="grid grid-cols-2 gap-4">
            <NumeroGrande
              rotulo="Saldo nas contas"
              valor={reais(n.saldo)}
              detalhe={`${filtro}, no fim de ${nome}`}
            />
            <NumeroGrande
              rotulo={`Entrou em ${nome}`}
              valor={reais(n.entrou)}
              detalhe={
                n.entrou < 0
                  ? ESTORNOS_NAS_ENTRADAS
                  : asMaiores(doMes.receitas_por_origem, 'nenhuma entrada')
              }
              cor={n.entrou < 0 ? undefined : 'text-verde-texto'}
            />
            <NumeroGrande
              rotulo={`Saiu em ${nome}`}
              valor={reais(n.saiu)}
              detalhe={
                n.saiu < 0
                  ? ESTORNOS_NAS_SAIDAS
                  : asMaiores(doMes.despesas_por_categoria, 'nenhuma saída')
              }
            />
            <NumeroGrande
              rotulo="Em atraso"
              valor={reais(atraso.valor)}
              detalhe={
                atraso.associados === 0
                  ? 'hoje, nenhum associado'
                  : `hoje, ${numero(atraso.associados)} ${atraso.associados === 1 ? 'associado' : 'associados'} (sem os nomes)`
              }
              cor={atraso.valor > 0 ? 'text-destructive' : undefined}
            />
          </ul>
          <Frase texto={fraseDoMes(mes, doMes)} />
        </>
      )
    }
    case 'mes':
      return (
        <>
          <div className="flex-none [&_ul]:text-base">
            <Legenda
              itens={[
                { nome: 'Entradas', cor: 'var(--serie-1)' },
                { nome: 'Saídas', cor: 'var(--serie-2)' },
              ]}
            />
          </div>
          {/* o gráfico fica com a altura que sobrar na janela */}
          <div aria-hidden="true" className="relative min-h-40 flex-1">
            <div className="absolute inset-0">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart
                  accessibilityLayer={false}
                  data={deSeisMeses.por_mes.map((m) => ({
                    ...m,
                    rotulo: mesCurto(m.mes),
                  }))}
                  barGap={4}
                  margin={{ top: 8, right: 8, left: 0, bottom: 0 }}
                >
                  <CartesianGrid vertical={false} stroke="hsl(var(--border))" />
                  <XAxis
                    dataKey="rotulo"
                    tickLine={false}
                    axisLine={{ stroke: 'hsl(var(--border))' }}
                    tick={{
                      fontSize: 16,
                      fill: 'hsl(var(--muted-foreground))',
                    }}
                  />
                  <YAxis
                    tickLine={false}
                    axisLine={false}
                    width={96}
                    tickFormatter={reaisNoEixo}
                    tick={{
                      fontSize: 16,
                      fill: 'hsl(var(--muted-foreground))',
                    }}
                  />
                  <Bar
                    dataKey="entradas"
                    fill="var(--serie-1)"
                    radius={[6, 6, 0, 0]}
                    maxBarSize={48}
                    isAnimationActive={false}
                  />
                  <Bar
                    dataKey="saidas"
                    fill="var(--serie-2)"
                    radius={[6, 6, 0, 0]}
                    maxBarSize={48}
                    isAnimationActive={false}
                  />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
          <div className="sr-only">
            <table>
              <caption>Entradas e saídas, mês a mês</caption>
              <thead>
                <tr>
                  <th scope="col">Mês</th>
                  <th scope="col">Entradas</th>
                  <th scope="col">Saídas</th>
                </tr>
              </thead>
              <tbody>
                {deSeisMeses.por_mes.map((m) => (
                  <tr key={m.mes}>
                    <th scope="row">{mesPorExtenso(m.mes)}</th>
                    <td>{reais(m.entradas)}</td>
                    <td>{reais(m.saidas)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Frase texto={fraseDosSeisMeses(mes, deSeisMeses)} />
        </>
      )
    case 'despesas': {
      const itens = doMes.despesas_por_categoria
      const comPorcento = cabePorcentagem(itens)
      const maior = Math.max(1, ...itens.map((x) => x.valor))
      return (
        <>
          {itens.length > 0 && (
            <ul className="flex flex-col gap-4">
              {itens.map((x) => (
                <li
                  key={x.nome}
                  className="grid grid-cols-[minmax(0,15rem)_1fr_13rem] items-center gap-4 text-lg"
                >
                  <span className="min-w-0 break-words">{x.nome}</span>
                  <span
                    aria-hidden="true"
                    className="h-[22px] overflow-hidden rounded-full bg-muted"
                  >
                    <span
                      className="block h-full rounded-full"
                      style={{
                        width: `${x.valor > 0 ? Math.max(2, (x.valor / maior) * 100) : 0}%`,
                        background: 'var(--serie-2)',
                      }}
                    />
                  </span>
                  <span className="text-right whitespace-nowrap tabular-nums">
                    <strong>{reais(x.valor)}</strong>
                    {comPorcento && (
                      <span className="text-muted-foreground">
                        {' '}
                        {porcento(x.valor, doMes.numeros.saiu)}
                      </span>
                    )}
                  </span>
                </li>
              ))}
            </ul>
          )}
          <Frase texto={fraseDasDespesas(mes, doMes)} />
        </>
      )
    }
    case 'atraso': {
      const total = doMes.numeros.em_atraso.associados
      return (
        <>
          {total > 0 && (
            <div className="flex flex-wrap items-center gap-x-10 gap-y-4">
              <Rosca
                className="w-52 flex-none xl:w-64"
                fatias={doMes.atraso_por_faixa.map((f) => ({
                  nome: f.faixa,
                  valor: f.associados,
                  cor: COR_DA_FAIXA[f.faixa] ?? 'var(--serie-5)',
                }))}
                centro={
                  <>
                    <strong className="font-titulo text-5xl font-extrabold">
                      {numero(total)}
                    </strong>
                    <span className="text-base text-muted-foreground">
                      {total === 1 ? 'associado' : 'associados'}
                    </span>
                  </>
                }
              />
              <ul className="flex min-w-0 flex-1 flex-col text-xl">
                {doMes.atraso_por_faixa.map((f) => (
                  <li
                    key={f.faixa}
                    className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-border py-3 last:border-0"
                  >
                    <span
                      aria-hidden="true"
                      className="h-4 w-4 flex-none rounded"
                      style={{
                        background: COR_DA_FAIXA[f.faixa] ?? 'var(--serie-5)',
                      }}
                    />
                    <span className="min-w-40">{f.faixa}</span>
                    <strong className="min-w-40">
                      {`${numero(f.associados)} ${f.associados === 1 ? 'associado' : 'associados'}`}
                    </strong>
                    <span className="text-muted-foreground tabular-nums">
                      {reais(f.valor)}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          <Frase texto={fraseDoAtraso(doMes)} />
          <p className="text-base text-muted-foreground">
            Na apresentação os nomes não aparecem: a tela é vista por várias
            pessoas. A situação é a de hoje, {dataBrasileira(doMes.hoje)}, em
            todas as contas.
          </p>
        </>
      )
    }
  }
}

function NumeroGrande({
  rotulo,
  valor,
  detalhe,
  cor,
}: {
  rotulo: string
  valor: string
  detalhe: string
  cor?: string
}) {
  return (
    <li className="flex min-w-0 flex-col gap-1 rounded-2xl border border-border bg-card px-5 py-4">
      <span className="text-base font-bold text-muted-foreground">
        {rotulo}
      </span>
      <span
        className={cn(
          'font-titulo text-3xl font-extrabold break-words tabular-nums lg:text-4xl',
          cor,
        )}
      >
        {valor}
      </span>
      <span className="line-clamp-2 text-[15px] text-muted-foreground">
        {detalhe}
      </span>
    </li>
  )
}
