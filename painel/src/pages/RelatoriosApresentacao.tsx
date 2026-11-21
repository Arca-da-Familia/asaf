import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { ChevronLeft, ChevronRight, Maximize, X } from 'lucide-react'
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

import { Legenda } from '@/components/graficos/PainelDeGraficos'
import { Button } from '@/components/ui/button'
import { obterPainelFinanceiro, type PainelFinanceiro } from '@/lib/api'
import { useEhCelular } from '@/lib/celular'
import { reais, reaisNoEixo } from '@/lib/graficos-do-financeiro'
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
// botões trocam o assunto; Esc sai. Sem a coluna verde e sem a barra do alto do painel; no alto, só o mês e a data. O atraso aparece SÓ em números por
// tempo de atraso (nenhum nome). Os valores vêm prontos do servidor (GET /api/financeiro/painel).

type Assunto = {
  id: 'numeros' | 'mes' | 'despesas' | 'atraso'
  titulo: string
}

const MESES_NO_SELETOR = 24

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
  const idConta = conta ? Number(conta) : undefined
  const [atual, setAtual] = useState(0)
  const [telaCheia, setTelaCheia] = useState(
    () => typeof document !== 'undefined' && !!document.fullscreenElement,
  )

  const doMes = useQuery({
    queryKey: ['financeiro', 'painel', mes, mes, conta, ''],
    queryFn: () =>
      obterPainelFinanceiro({ de: mes, ate: mes, idContaFinanceira: idConta }),
    placeholderData: keepPreviousData,
  })
  const deSeisMeses = useQuery({
    queryKey: ['financeiro', 'painel', somarMeses(mes, -5), mes, conta, ''],
    queryFn: () =>
      obterPainelFinanceiro({
        de: somarMeses(mes, -5),
        ate: mes,
        idContaFinanceira: idConta,
      }),
    placeholderData: keepPreviousData,
  })

  const assuntos: Assunto[] = [
    { id: 'numeros', titulo: 'O mês em números' },
    { id: 'mes', titulo: 'Entradas e saídas nos últimos 6 meses' },
    {
      id: 'despesas',
      titulo: `Para onde foi o dinheiro em ${nomeDoMesSozinho(mes)}`,
    },
    { id: 'atraso', titulo: 'Mensalidades em atraso' },
  ]
  const ultimo = assuntos.length - 1
  const assunto = assuntos[atual] ?? assuntos[0]!

  // (o compilador do React guarda estas funções entre um desenho e outro: sem useCallback à mão)
  function sair() {
    try {
      if (document.fullscreenElement)
        void document.exitFullscreen?.()?.catch(() => {})
    } catch {
      // sem tela cheia: só sai
    }
    navegar(
      `/financeiro/relatorios${conta ? `?conta=${encodeURIComponent(conta)}` : ''}`,
    )
  }

  // as escutas do teclado e da tela cheia chamam sempre o "sair" de agora (com a conta de agora), sem se refazer a cada desenho
  const sairPelaEscuta = useEffectEvent(sair)

  function irPara(indice: number) {
    setAtual(Math.max(0, Math.min(ultimo, indice)))
  }

  // o teclado: setas (e Page Up/Down, como num passador de slides), Início/Fim, espaço; Esc sai. Nos campos de escolha, as setas são do campo.
  useEffect(() => {
    function teclas(e: KeyboardEvent) {
      const alvo = e.target as HTMLElement | null
      const tag = alvo?.tagName
      if (e.key === 'Escape') {
        e.preventDefault()
        sairPelaEscuta()
        return
      }
      if (tag === 'SELECT' || tag === 'INPUT' || tag === 'TEXTAREA') return
      if (e.altKey || e.ctrlKey || e.metaKey) return
      const emBotao = tag === 'BUTTON' || tag === 'A'
      if (e.key === 'ArrowRight' || e.key === 'PageDown') {
        e.preventDefault()
        setAtual((a) => Math.min(ultimo, a + 1))
      } else if (e.key === ' ' && !emBotao) {
        e.preventDefault()
        setAtual((a) => Math.min(ultimo, a + 1))
      } else if (e.key === 'ArrowLeft' || e.key === 'PageUp') {
        e.preventDefault()
        setAtual((a) => Math.max(0, a - 1))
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

  function mudarFiltro(campo: 'mes' | 'conta', valor: string) {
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
  const hoje = doMes.data?.hoje ?? hojeIso()
  const podeTelaCheia =
    typeof document !== 'undefined' && !!document.fullscreenEnabled

  return (
    <div
      className={cn(
        CORES,
        'flex min-h-dvh flex-col bg-background text-foreground',
      )}
    >
      <header className="flex flex-wrap items-center gap-3 border-b border-border px-6 py-4 lg:px-10">
        <div className="min-w-0 flex-1">
          <p className="font-titulo text-xl font-extrabold">
            Financeiro · {nomeMinusculo(mes)}
          </p>
          <p className="text-sm text-muted-foreground">
            Apresentado em {dataBrasileira(hoje)}
          </p>
        </div>
        <label className="sr-only" htmlFor="apresentacao-mes">
          Mês da apresentação
        </label>
        <select
          id="apresentacao-mes"
          value={mes}
          onChange={(e) => mudarFiltro('mes', e.target.value)}
          className="min-h-10 rounded-full border border-input bg-card px-4 text-sm font-semibold"
        >
          {!meses.includes(mes) && (
            <option value={mes}>{nomeDoMes(mes)}</option>
          )}
          {meses.map((m) => (
            <option key={m} value={m}>
              {nomeDoMes(m)}
            </option>
          ))}
        </select>
        <label className="sr-only" htmlFor="apresentacao-conta">
          Conta financeira
        </label>
        <select
          id="apresentacao-conta"
          value={conta}
          onChange={(e) => mudarFiltro('conta', e.target.value)}
          className="min-h-10 rounded-full border border-input bg-card px-4 text-sm font-semibold"
        >
          <option value="">Todas as contas</option>
          {conta && !contas.some((c) => String(c.id) === conta) && (
            <option value={conta}>A conta escolhida</option>
          )}
          {contas.map((c) => (
            <option key={c.id} value={String(c.id)}>
              {c.nome}
            </option>
          ))}
        </select>
        {podeTelaCheia && !telaCheia && (
          <Button
            type="button"
            variant="outline"
            className="min-h-10"
            onClick={pedirTelaCheia}
          >
            <Maximize aria-hidden="true" />
            Tela cheia
          </Button>
        )}
        <Button
          type="button"
          variant="outline"
          className="min-h-10"
          onClick={sair}
        >
          <X aria-hidden="true" />
          Sair da apresentação (Esc)
        </Button>
      </header>

      <main className="flex min-h-0 flex-1 flex-col px-6 py-6 lg:px-10 lg:py-8">
        <section
          aria-roledescription="assunto"
          aria-labelledby="titulo-do-assunto"
          className="mx-auto flex w-full max-w-6xl flex-1 flex-col gap-5"
        >
          <p className="text-sm font-bold text-muted-foreground">
            Assunto {atual + 1} de {assuntos.length}
          </p>
          <h1
            id="titulo-do-assunto"
            className="font-titulo text-3xl font-extrabold lg:text-4xl"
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
            />
          )}
        </section>
      </main>

      <nav
        aria-label="Assuntos da apresentação"
        className="flex flex-wrap items-center justify-between gap-3 border-t border-border px-6 py-4 lg:px-10"
      >
        <Button
          type="button"
          variant="outline"
          className="min-h-10"
          disabled={atual === 0}
          onClick={() => irPara(atual - 1)}
        >
          <ChevronLeft aria-hidden="true" />
          Anterior
        </Button>
        <div className="flex items-center gap-3">
          <ol className="flex items-center gap-1">
            {assuntos.map((a, i) => (
              <li key={a.id}>
                <button
                  type="button"
                  aria-label={`Assunto ${i + 1}: ${a.titulo}`}
                  aria-current={i === atual ? 'step' : undefined}
                  onClick={() => irPara(i)}
                  className="flex h-6 w-6 items-center justify-center rounded-full"
                >
                  <span
                    aria-hidden="true"
                    className={cn(
                      'block rounded-full transition-all',
                      i === atual
                        ? 'h-3 w-6 bg-foreground'
                        : 'h-3 w-3 border-2 border-muted-foreground',
                    )}
                  />
                </button>
              </li>
            ))}
          </ol>
          <span className="text-sm font-semibold tabular-nums">
            {atual + 1} de {assuntos.length}
          </span>
        </div>
        <Button
          type="button"
          variant="outline"
          className="min-h-10"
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
  const resto =
    n.resultado >= 0
      ? `sobraram ${reais(n.resultado)}`
      : `faltaram ${reais(-n.resultado)}`
  return `Em ${nome} entraram ${reais(n.entrou)} e saíram ${reais(n.saiu)}: ${resto}.`
}

function fraseDosSeisMeses(mes: string, d: PainelFinanceiro): string {
  const inicio = somarMeses(mes, -5)
  const intervalo = `De ${nomeMinusculo(inicio)} a ${nomeMinusculo(mes)}`
  const entradas = d.por_mes.reduce((s, m) => s + m.entradas, 0)
  const saidas = d.por_mes.reduce((s, m) => s + m.saidas, 0)
  if (entradas === 0 && saidas === 0)
    return `${intervalo} não houve entradas nem saídas.`
  let frase = `${intervalo} entraram ${reais(entradas)} e saíram ${reais(saidas)}.`
  const maior = d.por_mes.reduce<PainelFinanceiro['por_mes'][number] | null>(
    (m, x) => (!m || x.entradas > m.entradas ? x : m),
    null,
  )
  if (maior && maior.entradas > 0)
    frase += ` O mês com mais entradas foi ${nomeDoMesSozinho(maior.mes)} (${reais(maior.entradas)}).`
  return frase
}

function fraseDasDespesas(mes: string, d: PainelFinanceiro): string {
  const nome = nomeMinusculo(mes)
  const maior = d.despesas_por_categoria[0]
  const total = d.despesas_por_categoria.reduce((s, x) => s + x.valor, 0)
  if (!maior || total === 0) return `Em ${nome} não houve despesas.`
  return `A maior despesa de ${nomeDoMesSozinho(mes)} foi ${maior.nome}: ${reais(maior.valor)}, ${porcento(maior.valor, total)} do que saiu.`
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
function ConteudoDoAssunto({
  id,
  mes,
  doMes,
  deSeisMeses,
}: {
  id: Assunto['id']
  mes: string
  doMes: PainelFinanceiro
  deSeisMeses: PainelFinanceiro
}) {
  switch (id) {
    case 'numeros': {
      const n = doMes.numeros
      return (
        <>
          <p className="text-xl lg:text-2xl">{fraseDoMes(mes, doMes)}</p>
          <ul className="grid grid-cols-2 gap-4 xl:grid-cols-4">
            <NumeroGrande rotulo="Entrou" valor={reais(n.entrou)} />
            <NumeroGrande rotulo="Saiu" valor={reais(n.saiu)} />
            {n.resultado >= 0 ? (
              <NumeroGrande rotulo="Sobrou" valor={reais(n.resultado)} />
            ) : (
              <NumeroGrande rotulo="Faltou" valor={reais(-n.resultado)} />
            )}
            <NumeroGrande
              rotulo="Saldo nas contas"
              valor={reais(n.saldo)}
              detalhe={`no fim de ${nomeMinusculo(mes)}`}
            />
          </ul>
        </>
      )
    }
    case 'mes':
      return (
        <>
          <p className="text-xl lg:text-2xl">
            {fraseDosSeisMeses(mes, deSeisMeses)}
          </p>
          <Legenda
            itens={[
              { nome: 'Entradas', cor: 'var(--serie-1)' },
              { nome: 'Saídas', cor: 'var(--serie-2)' },
            ]}
          />
          <div aria-hidden="true" className="h-[min(50vh,440px)] min-h-56">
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
                  tick={{ fontSize: 16, fill: 'hsl(var(--muted-foreground))' }}
                />
                <YAxis
                  tickLine={false}
                  axisLine={false}
                  width={96}
                  tickFormatter={reaisNoEixo}
                  tick={{ fontSize: 16, fill: 'hsl(var(--muted-foreground))' }}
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
          <table className="sr-only">
            <caption>Entradas e saídas nos últimos 6 meses</caption>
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
        </>
      )
    case 'despesas': {
      const itens = doMes.despesas_por_categoria
      const total = itens.reduce((s, x) => s + x.valor, 0)
      const maior = Math.max(1, ...itens.map((x) => x.valor))
      return (
        <>
          <p className="text-xl lg:text-2xl">{fraseDasDespesas(mes, doMes)}</p>
          {itens.length > 0 && (
            <ul className="flex flex-col gap-3">
              {itens.map((x) => (
                <li
                  key={x.nome}
                  className="grid grid-cols-[minmax(0,14rem)_1fr_auto] items-center gap-4 text-lg"
                >
                  <span className="min-w-0 break-words">{x.nome}</span>
                  <span
                    aria-hidden="true"
                    className="h-4 overflow-hidden rounded-full bg-muted"
                  >
                    <span
                      className="block h-full rounded-full"
                      style={{
                        width: `${Math.max(2, (x.valor / maior) * 100)}%`,
                        background: 'var(--serie-2)',
                      }}
                    />
                  </span>
                  <span className="text-right whitespace-nowrap tabular-nums">
                    <strong>{reais(x.valor)}</strong>{' '}
                    <span className="text-muted-foreground">
                      {porcento(x.valor, total)}
                    </span>
                  </span>
                </li>
              ))}
            </ul>
          )}
        </>
      )
    }
    case 'atraso':
      return (
        <>
          <p className="text-xl lg:text-2xl">{fraseDoAtraso(doMes)}</p>
          <ul className="grid gap-4 md:grid-cols-3">
            {doMes.atraso_por_faixa.map((f) => (
              <NumeroGrande
                key={f.faixa}
                rotulo={f.faixa === '1 mês' ? 'Há 1 mês' : `Há ${f.faixa}`}
                valor={`${numero(f.associados)} ${f.associados === 1 ? 'associado' : 'associados'}`}
                detalhe={reais(f.valor)}
                perigo={f.faixa === '4 meses ou mais' && f.associados > 0}
              />
            ))}
          </ul>
          <p className="text-base text-muted-foreground">
            A situação de hoje, {dataBrasileira(doMes.hoje)}, em todas as
            contas: só os números, sem nomes.
          </p>
        </>
      )
  }
}

function NumeroGrande({
  rotulo,
  valor,
  detalhe,
  perigo,
}: {
  rotulo: string
  valor: string
  detalhe?: string
  perigo?: boolean
}) {
  return (
    <li className="flex min-w-0 flex-col gap-1 rounded-2xl border border-border bg-card px-5 py-4 shadow-card">
      <span className="text-base font-bold text-muted-foreground">
        {rotulo}
      </span>
      <span
        className={cn(
          'font-titulo text-3xl font-extrabold break-words tabular-nums lg:text-4xl',
          perigo && 'text-destructive',
        )}
      >
        {valor}
      </span>
      {detalhe && (
        <span className="text-base text-muted-foreground">{detalhe}</span>
      )}
    </li>
  )
}
