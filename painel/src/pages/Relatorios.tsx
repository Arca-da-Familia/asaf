import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate, useParams, useSearchParams } from 'react-router'
import { useId, useState, type ReactNode } from 'react'

import { PageHeader } from '@/components/layout/PageHeader'
import { Button } from '@/components/ui/button'
import { formatarVigencia } from '@/lib/datas'
import { MES_DE_CADA_VALOR } from '@/lib/graficos-do-financeiro'
import { mesDeHoje } from '@/lib/meses'
import { useMe } from '@/lib/use-me'
import {
  gerarPrestacaoDeContas,
  listarContasFinanceiras,
  listarPrestacoesDeContas,
  obterBalancete,
  obterExtratoContaFinanceira,
  obterPadroesSuspeitos,
  obterPainelFinanceiro,
  obterReceitasDespesas,
  obterReceitasDespesasPorCentroCusto,
  obterRelatorioInadimplencia,
  obterRelatorioPorProjeto,
} from '@/lib/api'
import { nomeDoAlerta, nomeDaPartida } from '@/lib/nomes-financeiros'
import { cn } from '@/lib/utils'
import { Abas } from '@/components/ui/abas'

// v3.6 (FASE 3 - Financeiro) - demonstrativos financeiros (balancete, receitas x despesas por
// conta/centro de custo, inadimplência, extrato por conta financeira, por projeto) e prestação de
// contas do exercício, versionada, com o parecer do Conselho Fiscal (v2.6) já emitido anexado.
// Exportação contábil pro contador é a FASE 17, já contemplada no desenho desde a v3.0; versão
// pública em /transparencia/ é a FASE 5/12.7, ainda não existe - por ora só a gestão interna.
// v9.6c: os Relatórios viraram um painel de gráficos (RelatoriosPainel.tsx); estas são as tabelas completas, uma por aba, no endereço
// /financeiro/relatorios/tabela/<relatório>. O "Ver a tabela" de cada gráfico chega aqui com o mesmo período (`?de=AAAA-MM-DD&ate=AAAA-MM-DD`) e a
// conta (`?conta=`), que viram o período e a conta de partida de cada tabela (dali em diante, a pessoa muda como antes). A conta e a destinação
// (`?centro=`) também filtram "Receitas x despesas" e "Por projeto" (os números são os do gráfico); a faixa no alto diz isso e tira os filtros.
function formatarReais(valor: number): string {
  return new Intl.NumberFormat('pt-BR', {
    style: 'currency',
    currency: 'BRL',
  }).format(valor)
}

function primeiroDiaDoAno(): string {
  return `${new Date().getFullYear()}-01-01T00:00:00`
}

function hojeIso(): string {
  return new Date().toISOString().slice(0, 19)
}

// a data que veio no endereço (só AAAA-MM-DD; o resto é ignorado e vale o período de sempre)
function dataDoEndereco(valor: string | null): string | null {
  return valor && /^\d{4}-\d{2}-\d{2}$/.test(valor) ? valor : null
}

// v9.6c: no celular, cada relatório é uma parte que abre e fecha em /financeiro/relatorios (RelatoriosPainel.tsx). Ali o título é o da parte e o período
// (`periodo`, do primeiro ao último dia) é o do alto da tela
type NaParte = { periodo?: { inicio: string; fim: string } }

function useFiltroPeriodo(periodo?: NaParte['periodo']) {
  const [parametros] = useSearchParams()
  const de = dataDoEndereco(parametros.get('de'))
  const ate = dataDoEndereco(parametros.get('ate'))
  const [dataInicio, setDataInicio] = useState(
    de ? `${de}T00:00:00` : primeiroDiaDoAno(),
  )
  const [dataFim, setDataFim] = useState(ate ? `${ate}T23:59:59` : hojeIso())
  if (periodo)
    return {
      dataInicio: `${periodo.inicio}T00:00:00`,
      dataFim: `${periodo.fim}T23:59:59`,
    }
  return { dataInicio, setDataInicio, dataFim, setDataFim }
}

function idDoEndereco(valor: string | null): number | undefined {
  const id = Number(valor)
  return valor && Number.isInteger(id) && id > 0 ? id : undefined
}

// a conta financeira e a destinação escolhidas nos gráficos
function useFiltrosDoPainel() {
  const [parametros] = useSearchParams()
  return {
    idContaFinanceira: idDoEndereco(parametros.get('conta')),
    idCentroCusto: idDoEndereco(parametros.get('centro')),
  }
}

// o painel do mês de hoje: daqui saem o atraso por tempo (os números do gráfico) e os nomes dos filtros escolhidos
function usePainelDeHoje() {
  const { idContaFinanceira, idCentroCusto } = useFiltrosDoPainel()
  const mes = mesDeHoje()
  return useQuery({
    queryKey: [
      'financeiro',
      'painel',
      mes,
      mes,
      String(idContaFinanceira ?? ''),
      String(idCentroCusto ?? ''),
    ],
    queryFn: () =>
      obterPainelFinanceiro({
        de: mes,
        ate: mes,
        idContaFinanceira,
        idCentroCusto,
      }),
  })
}

// v9.6c: quem chega de um gráfico filtrado lê, em cada tabela, se os filtros valem nela
const TABELAS_COM_OS_FILTROS = ['receitas-despesas', 'por-projeto']

function FaixaDosFiltros({ aba }: { aba: string }) {
  const { idContaFinanceira, idCentroCusto } = useFiltrosDoPainel()
  const [, setParametros] = useSearchParams()
  const { data } = usePainelDeHoje()
  if (!idContaFinanceira && !idCentroCusto) return null
  const disponiveis = data?.filtros_disponiveis
  const nomes = [
    idContaFinanceira &&
      (disponiveis?.contas_financeiras.find((c) => c.id === idContaFinanceira)
        ?.nome ??
        'a conta escolhida'),
    idCentroCusto &&
      (disponiveis?.centros_de_custo.find((c) => c.id === idCentroCusto)
        ?.nome ??
        'a destinação escolhida'),
  ].filter(Boolean)
  return (
    <p className="mb-4 rounded-lg border border-border bg-card px-4 py-2 text-sm">
      {TABELAS_COM_OS_FILTROS.includes(aba) ? (
        <>
          Só os lançamentos de <strong>{nomes.join(' · ')}</strong>, como no
          gráfico.
        </>
      ) : (
        <>
          O filtro dos gráficos (<strong>{nomes.join(' · ')}</strong>) vale em
          "Receitas x despesas" e em "Por projeto" (e a conta, no "Extrato por
          conta"); os outros relatórios mostram tudo.
        </>
      )}{' '}
      <button
        type="button"
        className="inline-flex min-h-11 items-center font-semibold text-azul-texto underline-offset-2 hover:underline sm:min-h-8"
        onClick={() =>
          setParametros(
            (antes) => {
              const proximo = new URLSearchParams(antes)
              proximo.delete('conta')
              proximo.delete('centro')
              return proximo
            },
            { replace: true },
          )
        }
      >
        Tirar o filtro
      </button>
    </p>
  )
}

/** O relatório num cartão com o título; na parte que abre e fecha do celular, só o conteúdo (o título e o cartão são os da parte). */
function Relatorio({
  titulo,
  classeDoTitulo = 'mb-2',
  naParte,
  children,
}: {
  titulo: string
  classeDoTitulo?: string
  naParte: boolean
  children: ReactNode
}) {
  if (naParte) return children
  return (
    <section className="mb-6 rounded-xl border border-border bg-card p-6">
      <h2 className={cn('font-semibold', classeDoTitulo)}>{titulo}</h2>
      {children}
    </section>
  )
}

// A consulta que falhou (período invertido, mês inválido...) aparece onde o relatório estaria, em vez de uma lista vazia que parece "sem movimento".
function ErroDaConsulta({ erro }: { erro: unknown }) {
  if (!erro) return null
  return (
    <p role="alert" className="mb-2 text-sm text-destructive">
      {erro instanceof Error ? erro.message : 'Não foi possível carregar.'}
    </p>
  )
}

function FiltroPeriodo({
  dataInicio,
  dataFim,
  onAlterarInicio,
  onAlterarFim,
}: {
  dataInicio: string
  dataFim: string
  onAlterarInicio?: (v: string) => void
  onAlterarFim?: (v: string) => void
}) {
  const id = useId()
  // o período é o do alto da tela: não há o que escolher aqui
  if (!onAlterarInicio || !onAlterarFim) return null
  // data apagada no campo: fica o período que já estava (uma data vazia não é período)
  return (
    <div className="mb-4 flex flex-wrap items-end gap-2">
      <div>
        <label
          htmlFor={`${id}-de`}
          className="mb-1 block text-xs text-muted-foreground"
        >
          De
        </label>
        <input
          id={`${id}-de`}
          type="date"
          value={dataInicio.slice(0, 10)}
          onChange={(e) =>
            e.target.value && onAlterarInicio(`${e.target.value}T00:00:00`)
          }
          className="h-9 rounded-md border border-input bg-background px-3 text-sm"
        />
      </div>
      <div>
        <label
          htmlFor={`${id}-ate`}
          className="mb-1 block text-xs text-muted-foreground"
        >
          Até
        </label>
        <input
          id={`${id}-ate`}
          type="date"
          value={dataFim.slice(0, 10)}
          onChange={(e) =>
            e.target.value && onAlterarFim(`${e.target.value}T23:59:59`)
          }
          className="h-9 rounded-md border border-input bg-background px-3 text-sm"
        />
      </div>
    </div>
  )
}

export function SecaoBalancete({ periodo }: NaParte) {
  const { dataInicio, setDataInicio, dataFim, setDataFim } =
    useFiltroPeriodo(periodo)
  const {
    data: balancete,
    isLoading,
    error,
  } = useQuery({
    queryKey: ['relatorio-balancete', dataInicio, dataFim],
    queryFn: () => obterBalancete({ dataInicio, dataFim }),
  })
  const comMovimento = (balancete ?? []).filter(
    (l) =>
      l.saldo_atual !== 0 ||
      l.debitos_periodo !== 0 ||
      l.creditos_periodo !== 0,
  )

  return (
    <Relatorio titulo="Balancete por período" naParte={!!periodo}>
      <FiltroPeriodo
        dataInicio={dataInicio}
        dataFim={dataFim}
        onAlterarInicio={setDataInicio}
        onAlterarFim={setDataFim}
      />
      <ErroDaConsulta erro={error} />
      <div
        role="region"
        aria-label="Relatório"
        tabIndex={0}
        className="relative overflow-x-auto"
      >
        {/* v9.3z2 (no celular o balancete tinha 81 alturas de tela: cada conta virava um cartão de cinco linhas): no celular, cada conta em duas
            linhas — o saldo atual em destaque e o movimento embaixo; a partir do tablet, a tabela de sempre */}
        <ul
          aria-label="Contas do balancete"
          className="divide-y divide-border/50 text-sm sm:hidden"
        >
          {comMovimento.map((l) => (
            <li key={l.id_conta} className="py-2">
              <div className="flex items-start justify-between gap-2">
                <span>
                  {l.codigo_contabil} — {l.descricao_conta}
                </span>
                <span className="shrink-0 font-semibold tabular-nums">
                  {formatarReais(l.saldo_atual)}
                </span>
              </div>
              <p className="text-xs text-muted-foreground">
                Anterior {formatarReais(l.saldo_anterior)} · débitos{' '}
                {formatarReais(l.debitos_periodo)} · créditos{' '}
                {formatarReais(l.creditos_periodo)}
              </p>
            </li>
          ))}
        </ul>
        <table data-sem-cartao className="hidden w-full text-sm sm:table">
          <thead>
            <tr className="border-b border-border text-left text-muted-foreground">
              <th className="py-1 pr-2">Conta</th>
              <th className="py-1 pr-2 text-right">Saldo anterior</th>
              <th className="py-1 pr-2 text-right">Débitos</th>
              <th className="py-1 pr-2 text-right">Créditos</th>
              <th className="py-1 text-right">Saldo atual</th>
            </tr>
          </thead>
          <tbody>
            {comMovimento.map((l) => (
              <tr key={l.id_conta} className="border-b border-border/50">
                <td className="py-1 pr-2">
                  {l.codigo_contabil} — {l.descricao_conta}
                </td>
                <td className="py-1 pr-2 text-right">
                  {formatarReais(l.saldo_anterior)}
                </td>
                <td className="py-1 pr-2 text-right">
                  {formatarReais(l.debitos_periodo)}
                </td>
                <td className="py-1 pr-2 text-right">
                  {formatarReais(l.creditos_periodo)}
                </td>
                <td className="py-1 text-right font-medium">
                  {formatarReais(l.saldo_atual)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!isLoading &&
          !error &&
          (balancete ?? []).every(
            (l) =>
              l.saldo_atual === 0 &&
              l.debitos_periodo === 0 &&
              l.creditos_periodo === 0,
          ) && (
            <p className="text-sm text-muted-foreground">
              Sem movimento no período.
            </p>
          )}
      </div>
    </Relatorio>
  )
}

function SecaoReceitasDespesas() {
  const { dataInicio, setDataInicio, dataFim, setDataFim } = useFiltroPeriodo()
  const filtros = { dataInicio, dataFim, ...useFiltrosDoPainel() }
  const [agruparPorCentroCusto, setAgruparPorCentroCusto] = useState(false)
  const {
    data: porConta,
    isLoading: carregandoPorConta,
    error: erroPorConta,
  } = useQuery({
    queryKey: ['relatorio-receitas-despesas', filtros],
    queryFn: () => obterReceitasDespesas(filtros),
    enabled: !agruparPorCentroCusto,
  })
  const {
    data: porCentroCusto,
    isLoading: carregandoPorCentro,
    error: erroPorCentro,
  } = useQuery({
    queryKey: ['relatorio-receitas-despesas-centro-custo', filtros],
    queryFn: () => obterReceitasDespesasPorCentroCusto(filtros),
    enabled: agruparPorCentroCusto,
  })

  const totalReceitas = (porConta ?? [])
    .filter((l) => l.tipo === 'Receita')
    .reduce((s, l) => s + l.valor_periodo, 0)
  const totalDespesas = (porConta ?? [])
    .filter((l) => l.tipo === 'Despesa')
    .reduce((s, l) => s + l.valor_periodo, 0)

  return (
    <section className="mb-6 rounded-xl border border-border bg-card p-6">
      <div className="mb-2 flex items-center justify-between">
        <h2 className="font-semibold">Receitas x despesas</h2>
        <Button
          variant="outline"
          size="sm"
          onClick={() => setAgruparPorCentroCusto((v) => !v)}
        >
          {agruparPorCentroCusto ? 'Ver por conta' : 'Ver por centro de custo'}
        </Button>
      </div>
      <FiltroPeriodo
        dataInicio={dataInicio}
        dataFim={dataFim}
        onAlterarInicio={setDataInicio}
        onAlterarFim={setDataFim}
      />
      <p className="mb-3 text-sm text-muted-foreground">{MES_DE_CADA_VALOR}</p>
      <ErroDaConsulta
        erro={agruparPorCentroCusto ? erroPorCentro : erroPorConta}
      />
      {!agruparPorCentroCusto && (
        <>
          <div className="v3-space-y-1">
            {(porConta ?? []).map((l) => (
              <div
                key={l.id_conta}
                className="flex items-center justify-between text-sm"
              >
                <span>
                  [{l.tipo}] {l.codigo_contabil} — {l.descricao_conta}
                </span>
                <span
                  className={
                    l.tipo === 'Receita'
                      ? 'text-green-700 dark:text-green-400'
                      : 'text-destructive'
                  }
                >
                  {formatarReais(l.valor_periodo)}
                </span>
              </div>
            ))}
            {!carregandoPorConta &&
              !erroPorConta &&
              (porConta ?? []).length === 0 && (
                <p className="text-sm text-muted-foreground">
                  Sem receitas/despesas no período.
                </p>
              )}
          </div>
          <p className="mt-2 border-t border-border pt-2 text-sm font-medium">
            Receitas: {formatarReais(totalReceitas)} · Despesas:{' '}
            {formatarReais(totalDespesas)} · Resultado:{' '}
            {formatarReais(totalReceitas - totalDespesas)}
          </p>
        </>
      )}
      {agruparPorCentroCusto && (
        <div className="v3-space-y-1">
          {(porCentroCusto ?? []).map((l) => (
            <div
              key={l.id_centro_custo ?? 'sem-centro'}
              className="flex items-center justify-between text-sm"
            >
              <span>{l.nome_centro_custo}</span>
              <span
                className={
                  l.resultado >= 0
                    ? 'text-green-700 dark:text-green-400'
                    : 'text-destructive'
                }
              >
                {formatarReais(l.receitas)} − {formatarReais(l.despesas)} ={' '}
                {formatarReais(l.resultado)}
              </span>
            </div>
          ))}
          {!carregandoPorCentro &&
            !erroPorCentro &&
            (porCentroCusto ?? []).length === 0 && (
              <p className="text-sm text-muted-foreground">
                Sem movimento no período.
              </p>
            )}
        </div>
      )}
    </section>
  )
}

// v9.6c: os números do gráfico "Atraso por tempo", em tabela ("Ver a tabela" do gráfico chega aqui): só somas, nenhum nome
function AtrasoPorTempo() {
  const { data, error } = usePainelDeHoje()
  const atraso = data?.numeros.em_atraso
  return (
    <div className="mb-6">
      <ErroDaConsulta erro={error} />
      {data && atraso && (
        <table data-sem-cartao className="w-full max-w-xl text-sm">
          <caption className="mb-2 text-left">
            <span className="block font-semibold">Atraso por tempo, hoje</span>
            <span className="text-muted-foreground">
              As mensalidades vencidas e não pagas, desde o primeiro dia de
              atraso, em todas as contas.
            </span>
          </caption>
          <thead>
            <tr className="border-b border-border text-left text-muted-foreground">
              <th className="py-1 pr-2">Tempo de atraso</th>
              <th className="py-1 pr-2 text-right">Associados</th>
              <th className="py-1 text-right">Valor</th>
            </tr>
          </thead>
          <tbody>
            {data.atraso_por_faixa.map((f) => (
              <tr key={f.faixa} className="border-b border-border/50">
                <td className="py-1 pr-2">{f.faixa}</td>
                <td className="py-1 pr-2 text-right tabular-nums">
                  {f.associados}
                </td>
                <td className="py-1 text-right tabular-nums">
                  {formatarReais(f.valor)}
                </td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr className="font-medium">
              <td className="py-1 pr-2">Total</td>
              <td className="py-1 pr-2 text-right tabular-nums">
                {atraso.associados}
              </td>
              <td className="py-1 text-right tabular-nums">
                {formatarReais(atraso.valor)}
              </td>
            </tr>
          </tfoot>
        </table>
      )}
    </div>
  )
}

export function SecaoInadimplencia({ naParte = false }: { naParte?: boolean }) {
  const {
    data: inadimplencia,
    isLoading,
    error,
  } = useQuery({
    queryKey: ['relatorio-inadimplencia'],
    queryFn: obterRelatorioInadimplencia,
  })

  return (
    <Relatorio titulo="Inadimplência" classeDoTitulo="mb-4" naParte={naParte}>
      <AtrasoPorTempo />
      <h3 className="mb-1 text-sm font-semibold">
        Quem está na situação "Inadimplente"
      </h3>
      <p className="mb-3 text-sm text-muted-foreground">
        O valor soma tudo o que a pessoa deve e já venceu, também os títulos
        avulsos. Por isso o total pode ser diferente do atraso por tempo.
      </p>
      <ErroDaConsulta erro={error} />
      <div className="v3-space-y-2">
        {(inadimplencia ?? []).map((l) => (
          <div
            key={l.id_associado}
            className="rounded-md border border-border p-3 text-sm"
          >
            <div className="flex items-center justify-between">
              <p className="font-medium">{l.nome_completo}</p>
              <span className="text-destructive">
                {formatarReais(l.total_devido)}
              </span>
            </div>
            <p className="text-muted-foreground">
              {l.quantidade_titulos_vencidos} título(s) vencido(s) · até{' '}
              {l.dias_atraso_maximo} dias de atraso
            </p>
          </div>
        ))}
        {!isLoading && !error && (inadimplencia ?? []).length === 0 && (
          <p className="text-sm text-muted-foreground">
            Nenhum associado inadimplente no momento.
          </p>
        )}
      </div>
    </Relatorio>
  )
}

function SecaoExtratoContaFinanceira() {
  const { data: contas } = useQuery({
    queryKey: ['contas-financeiras'],
    queryFn: listarContasFinanceiras,
  })
  const [parametros] = useSearchParams()
  const [idContaFinanceira, setIdContaFinanceira] = useState<number>(() => {
    const conta = Number(parametros.get('conta'))
    return Number.isInteger(conta) && conta > 0 ? conta : 0
  })
  const { data: extrato, error: erroExtrato } = useQuery({
    queryKey: ['relatorio-extrato-conta-financeira', idContaFinanceira],
    queryFn: () => obterExtratoContaFinanceira(idContaFinanceira),
    enabled: idContaFinanceira > 0,
  })

  return (
    <section className="mb-6 rounded-xl border border-border bg-card p-6">
      <h2 className="mb-2 font-semibold">Extrato por Conta Financeira</h2>
      <select
        aria-label="Conta financeira"
        value={idContaFinanceira}
        onChange={(e) => setIdContaFinanceira(Number(e.target.value))}
        className="mb-4 h-9 w-full max-w-sm rounded-md border border-input bg-background px-3 text-sm"
      >
        <option value="0">Selecione uma conta financeira…</option>
        {(contas ?? []).map((c) => (
          <option key={c.id_conta_financeira} value={c.id_conta_financeira}>
            {c.codigo_contabil} — {c.descricao_conta}
          </option>
        ))}
      </select>
      <ErroDaConsulta erro={erroExtrato} />
      {extrato && (
        <>
          <p className="mb-2 text-sm font-medium">
            Saldo atual: {formatarReais(extrato.saldo_atual)}
          </p>
          <div className="v3-space-y-1">
            {extrato.movimentos.map((m, i) => (
              <div
                key={i}
                className="flex items-center justify-between text-sm"
              >
                <span>
                  {formatarVigencia(m.data)} · {nomeDaPartida(m.tipo_partida)}
                </span>
                <span>
                  {formatarReais(m.valor)} · saldo {formatarReais(m.saldo_apos)}
                </span>
              </div>
            ))}
            {extrato.movimentos.length === 0 && (
              <p className="text-sm text-muted-foreground">Sem movimentos.</p>
            )}
          </div>
        </>
      )}
    </section>
  )
}

function SecaoPorProjeto() {
  const { dataInicio, setDataInicio, dataFim, setDataFim } = useFiltroPeriodo()
  const filtros = { dataInicio, dataFim, ...useFiltrosDoPainel() }
  const {
    data: relatorio,
    isLoading,
    error,
  } = useQuery({
    queryKey: ['relatorio-por-projeto', filtros],
    queryFn: () => obterRelatorioPorProjeto(filtros),
  })

  return (
    <section className="mb-6 rounded-xl border border-border bg-card p-6">
      <h2 className="mb-2 font-semibold">Por projeto</h2>
      <FiltroPeriodo
        dataInicio={dataInicio}
        dataFim={dataFim}
        onAlterarInicio={setDataInicio}
        onAlterarFim={setDataFim}
      />
      <p className="mb-3 text-sm text-muted-foreground">
        Só o que entrou e saiu nestas datas. O gráfico "Projetos · saldo" soma
        desde o começo de cada projeto; por isso o número dele pode ser outro.
      </p>
      <ErroDaConsulta erro={error} />
      <div className="v3-space-y-1">
        {(relatorio ?? []).map((l) => (
          <div
            key={l.id_centro_custo}
            className="flex items-center justify-between text-sm"
          >
            <span>{l.nome_projeto}</span>
            <span
              className={
                l.resultado >= 0
                  ? 'text-green-700 dark:text-green-400'
                  : 'text-destructive'
              }
            >
              {formatarReais(l.receitas)} − {formatarReais(l.despesas)} ={' '}
              {formatarReais(l.resultado)}
            </span>
          </div>
        ))}
        {!isLoading && !error && (relatorio ?? []).length === 0 && (
          <p className="text-sm text-muted-foreground">
            Nenhum projeto com centro de custo vinculado e movimento no período.
          </p>
        )}
      </div>
    </section>
  )
}

export function SecaoPrestacaoDeContas({
  naParte = false,
}: {
  naParte?: boolean
}) {
  const queryClient = useQueryClient()
  // gerar a prestação de contas é de quem opera (`financeiro`): quem só audita (Conselho Fiscal) LÊ as versões geradas
  const { data: eu } = useMe()
  const podeGerar = !!eu?.permissoes.includes('financeiro')
  const [ano, setAno] = useState(new Date().getFullYear())
  const [aberta, setAberta] = useState<number | null>(null)
  const {
    data: prestacoes,
    isLoading,
    error,
  } = useQuery({
    queryKey: ['prestacoes-de-contas'],
    queryFn: () => listarPrestacoesDeContas(),
  })

  const gerar = useMutation({
    mutationFn: (anoExercicio: number) => gerarPrestacaoDeContas(anoExercicio),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: ['prestacoes-de-contas'] }),
  })

  return (
    <Relatorio
      titulo="Prestação de contas do exercício"
      classeDoTitulo="mb-4"
      naParte={naParte}
    >
      {podeGerar && (
        <div className="mb-4 flex flex-wrap items-end gap-2">
          <div>
            <label
              htmlFor="prestacao-ano"
              className="mb-1 block text-xs text-muted-foreground"
            >
              Ano do exercício
            </label>
            <input
              id="prestacao-ano"
              type="number"
              value={ano}
              onChange={(e) => setAno(Number(e.target.value))}
              className="h-9 w-32 rounded-md border border-input bg-background px-3 text-sm"
            />
          </div>
          <Button
            size="sm"
            disabled={gerar.isPending}
            onClick={() => gerar.mutate(ano)}
          >
            {gerar.isPending ? 'Gerando…' : 'Gerar nova versão'}
          </Button>
        </div>
      )}
      {gerar.isError && (
        <p className="mb-2 text-sm text-destructive">
          {(gerar.error as Error).message}
        </p>
      )}
      <ErroDaConsulta erro={error} />
      <div className="v3-space-y-2">
        {(prestacoes ?? []).map((p) => (
          <div
            key={p.id_prestacao}
            className="rounded-md border border-border p-3 text-sm"
          >
            <div className="flex items-center justify-between">
              <p className="font-medium">
                Exercício {p.ano_exercicio} — versão {p.versao}
                {p.id_parecer && ' · com parecer do Conselho Fiscal anexado'}
              </p>
              <Button
                variant="outline"
                size="sm"
                onClick={() =>
                  setAberta((v) =>
                    v === p.id_prestacao ? null : p.id_prestacao,
                  )
                }
              >
                {aberta === p.id_prestacao ? 'Fechar' : 'Ver'}
              </Button>
            </div>
            {aberta === p.id_prestacao && (
              <pre className="mt-2 whitespace-pre-wrap rounded-md border border-border bg-muted/20 p-3 text-xs">
                {p.conteudo}
              </pre>
            )}
          </div>
        ))}
        {!isLoading && !error && (prestacoes ?? []).length === 0 && (
          <p className="text-sm text-muted-foreground">
            Nenhuma prestação de contas gerada ainda.
          </p>
        )}
      </div>
    </Relatorio>
  )
}

function competenciaAtualPadroesSuspeitos(): string {
  const hoje = new Date()
  return `${hoje.getFullYear()}-${String(hoje.getMonth() + 1).padStart(2, '0')}`
}

// v3.7 (FASE 3) - relatório de exceção mensal para o Conselho Fiscal: padrões suspeitos NUNCA
// bloqueiam nada sozinhos, são achados pra revisão humana (lançamento fora do horário, valor
// perto do teto de alçada, fornecedor novo com pagamento alto, sequência de estornos, pagamento
// logo após troca de dados bancários do fornecedor).
export function SecaoPadroesSuspeitos({ periodo }: NaParte) {
  // na parte do celular, chega no último mês do período do alto da tela
  const [competencia, setCompetencia] = useState(
    periodo?.fim.slice(0, 7) ?? competenciaAtualPadroesSuspeitos(),
  )
  const {
    data: achados,
    isLoading,
    error,
  } = useQuery({
    queryKey: ['padroes-suspeitos', competencia],
    queryFn: () => obterPadroesSuspeitos(competencia),
  })

  return (
    <Relatorio titulo="Padrões suspeitos (Conselho Fiscal)" naParte={!!periodo}>
      <div className="mb-4">
        <input
          type="month"
          aria-label="Competência"
          value={competencia}
          onChange={(e) => e.target.value && setCompetencia(e.target.value)}
          className="h-9 rounded-md border border-input bg-background px-3 text-sm"
        />
      </div>
      <ErroDaConsulta erro={error} />
      <div className="v3-space-y-2">
        {(achados ?? []).map((a, i) => (
          <div key={i} className="rounded-md border border-border p-3 text-sm">
            <p
              data-alerta={a.tipo}
              className="text-xs font-medium text-muted-foreground"
            >
              {nomeDoAlerta(a.tipo)}
            </p>
            <p>{a.descricao}</p>
          </div>
        ))}
        {!isLoading && !error && (achados ?? []).length === 0 && (
          <p className="text-sm text-muted-foreground">
            Nenhum padrão suspeito encontrado nesta competência.
          </p>
        )}
      </div>
    </Relatorio>
  )
}

const RELATORIOS_EM_TABELA = [
  'balancete',
  'receitas-despesas',
  'inadimplencia',
  'extrato',
  'por-projeto',
  'padroes-suspeitos',
  'prestacao-de-contas',
]

export function RelatoriosPage() {
  const [parametros] = useSearchParams()
  const { relatorio } = useParams()
  const navegar = useNavigate()
  // v9.6c: o relatório vem do endereço (/financeiro/relatorios/tabela/inadimplencia); o `?relatorio=` de antes ainda vale
  const pedido = relatorio ?? parametros.get('relatorio') ?? 'balancete'
  const aba = RELATORIOS_EM_TABELA.includes(pedido) ? pedido : 'balancete'
  function mudarDeAba(chave: string) {
    const resto = new URLSearchParams(parametros)
    resto.delete('relatorio')
    const query = resto.toString()
    navegar(
      `/financeiro/relatorios/tabela/${chave}${query ? `?${query}` : ''}`,
      {
        replace: true,
      },
    )
  }
  return (
    <>
      <PageHeader
        titulo="Relatórios em tabela"
        descricao="Balancete, receitas x despesas, inadimplência, extrato por conta financeira, por projeto, padrões suspeitos e prestação de contas do exercício."
        trilha={[
          { rotulo: 'Financeiro', href: '/financeiro' },
          { rotulo: 'Relatórios', href: '/financeiro/relatorios' },
          { rotulo: 'Em tabela' },
        ]}
      />
      {/* v9.3o (a tela tinha 16 alturas de notebook): um relatório por aba, com a aba no endereço (`?relatorio=inadimplencia`). As abas ficam todas
          montadas (cada relatório já carrega ao abrir a tela, como antes) e só a escolhida aparece */}
      <FaixaDosFiltros aba={aba} />
      <Abas
        rotulo="Relatórios"
        atual={aba}
        aoMudar={mudarDeAba}
        manterMontado
        abas={[
          {
            chave: 'balancete',
            rotulo: 'Balancete',
            conteudo: <SecaoBalancete />,
          },
          {
            chave: 'receitas-despesas',
            rotulo: 'Receitas x despesas',
            conteudo: <SecaoReceitasDespesas />,
          },
          {
            chave: 'inadimplencia',
            rotulo: 'Inadimplência',
            conteudo: <SecaoInadimplencia />,
          },
          {
            chave: 'extrato',
            rotulo: 'Extrato por conta',
            conteudo: <SecaoExtratoContaFinanceira />,
          },
          {
            chave: 'por-projeto',
            rotulo: 'Por projeto',
            conteudo: <SecaoPorProjeto />,
          },
          {
            chave: 'padroes-suspeitos',
            rotulo: 'Padrões suspeitos',
            conteudo: <SecaoPadroesSuspeitos />,
          },
          {
            chave: 'prestacao-de-contas',
            rotulo: 'Prestação de contas',
            conteudo: <SecaoPrestacaoDeContas />,
          },
        ]}
      />
    </>
  )
}
