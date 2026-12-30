import {
  ArrowDown,
  ArrowUp,
  ChevronRight,
  Filter,
  SlidersHorizontal,
  X,
} from 'lucide-react'
import {
  useEffect,
  useId,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
  type RefObject,
} from 'react'
import { Link } from 'react-router'

import { Button } from '@/components/ui/button'
import type { ArranjoDe } from '@/lib/graficos-personalizados'
import { numero, porcento } from '@/lib/painel-de-graficos'
import { cn } from '@/lib/utils'

// v9.6c - as peças do painel de gráficos que o Presidente aprovou nos Associados (v9.5h: filtros no alto, os números, a grade de gráficos, "Ver em
// tabela" e o "Personalizar" guardado por pessoa), separadas da tela para servirem ao painel de cada módulo (os Relatórios do Financeiro foram os
// segundos). Cada módulo monta o seu: o catálogo de gráficos e os filtros ficam com ele (lib/graficos-personalizados.ts); a tela, o jeito e os textos
// ficam aqui, iguais em todos.

// ----------------------------------------------------------------------------------------------------------------------------------------------
// a barra do alto: no celular, o botão dos filtros (abre a lista) e o Personalizar ao lado; no computador, tudo numa linha só (desenho aprovado)
// ----------------------------------------------------------------------------------------------------------------------------------------------
export function BarraDoPainel({
  resumoDosFiltros,
  filtros,
  algumFiltro,
  aoLimpar,
  botaoPersonalizar,
  aoPersonalizar,
  acoes,
  personalizado,
  soDestaVez,
  mostrarFaixa,
  aoVoltarAoPadrao,
  aviso,
}: {
  resumoDosFiltros: string
  filtros: ReactNode
  algumFiltro: boolean
  aoLimpar: () => void
  botaoPersonalizar: RefObject<HTMLButtonElement | null>
  // sem ele, a tela não tem o que personalizar agora (os relatórios no celular): o botão não aparece
  aoPersonalizar?: () => void
  acoes?: ReactNode
  personalizado: boolean
  soDestaVez: boolean
  mostrarFaixa: boolean
  aoVoltarAoPadrao: () => void
  aviso: string
}) {
  const [filtrosAbertos, setFiltrosAbertos] = useState(false)
  return (
    <div className="mb-4 flex flex-col gap-3 print:hidden">
      <div className="flex flex-wrap items-stretch gap-2 sm:items-end sm:gap-3">
        <button
          type="button"
          aria-expanded={filtrosAbertos}
          aria-controls="filtros-dos-graficos"
          onClick={() => setFiltrosAbertos((a) => !a)}
          className="flex min-h-11 flex-1 items-center gap-2 rounded-lg border border-input bg-card px-3 text-left text-sm font-bold sm:hidden"
        >
          <Filter className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span className="min-w-0 flex-1 truncate">
            Filtros: {resumoDosFiltros}
          </span>
        </button>
        <div
          id="filtros-dos-graficos"
          className={cn(
            'order-last w-full flex-col gap-3 sm:order-none sm:contents',
            filtrosAbertos ? 'flex' : 'hidden',
          )}
        >
          {filtros}
          {algumFiltro && (
            <Button
              type="button"
              variant="ghost"
              className="min-h-11 sm:min-h-10"
              onClick={aoLimpar}
            >
              Limpar filtros
            </Button>
          )}
        </div>
        <span className="hidden flex-1 sm:block" />
        {aoPersonalizar && (
          <Button
            ref={botaoPersonalizar}
            type="button"
            variant="outline"
            className="min-h-11 min-w-11 px-3 sm:min-h-10"
            aria-haspopup="dialog"
            onClick={aoPersonalizar}
          >
            <SlidersHorizontal aria-hidden="true" />
            <span className="sr-only sm:not-sr-only">Personalizar</span>
          </Button>
        )}
        {acoes}
      </div>
      {personalizado && mostrarFaixa && (
        <p className="text-sm text-muted-foreground">
          Você está vendo o seu painel personalizado
          {soDestaVez ? ' (só desta vez)' : ''}.{' '}
          <button
            type="button"
            className="font-semibold text-foreground underline underline-offset-2"
            onClick={aoVoltarAoPadrao}
          >
            Voltar ao painel padrão
          </button>
        </p>
      )}
      <p role="status" className="text-sm font-semibold empty:hidden">
        {aviso}
      </p>
    </div>
  )
}

export function Filtro({
  rotulo,
  valor,
  aoMudar,
  opcoes,
  todas,
}: {
  rotulo: string
  valor: string
  aoMudar: (valor: string) => void
  opcoes: { valor: string; nome: string }[]
  todas?: string
}) {
  const id = useId()
  // o valor escolhido continua na lista mesmo se o servidor ainda não o devolveu (endereço colado, filtro sem ninguém)
  const lista =
    valor && !opcoes.some((o) => o.valor === valor)
      ? [...opcoes, { valor, nome: valor }]
      : opcoes
  return (
    <div className="flex min-w-0 flex-col gap-1 sm:w-44">
      <label htmlFor={id} className="text-sm font-semibold">
        {rotulo}
      </label>
      <select
        id={id}
        value={valor}
        onChange={(e) => aoMudar(e.target.value)}
        className="min-h-11 w-full rounded-md border border-input bg-card px-3 text-sm sm:min-h-10"
      >
        {todas !== undefined && <option value="">{todas}</option>}
        {lista.map((o) => (
          <option key={o.valor} value={o.valor}>
            {o.nome}
          </option>
        ))}
      </select>
    </div>
  )
}

// ----------------------------------------------------------------------------------------------------------------------------------------------
// o cartão de cada gráfico: título, uma ação (ver a lista, ver a tabela), e a troca entre o gráfico e a tabela com os mesmos números. No celular do
// Financeiro (v9.6c, "Assuntos que abrem e fecham"), o cartão vira uma parte que abre e fecha (`sanfona`).
// ----------------------------------------------------------------------------------------------------------------------------------------------
/** A parte que abre e fecha no celular: o título é o botão, e só aberta ela mostra o conteúdo. */
export function ParteQueAbre({
  titulo,
  aberto,
  aoAlternar,
  children,
}: {
  titulo: string
  aberto: boolean
  aoAlternar: () => void
  children: ReactNode
}) {
  const id = useId()
  return (
    <section
      aria-labelledby={id}
      className="flex min-w-0 flex-col rounded-2xl border border-border bg-card shadow-card break-inside-avoid"
    >
      <h2 id={id} className="font-titulo text-base font-extrabold">
        <button
          type="button"
          aria-expanded={aberto}
          aria-controls={`${id}-conteudo`}
          onClick={aoAlternar}
          className="flex min-h-12 w-full items-center gap-3 rounded-2xl px-4 py-2 text-left"
        >
          <span className="min-w-0 flex-1 break-words">{titulo}</span>
          <ChevronRight
            aria-hidden="true"
            className={cn(
              'h-5 w-5 shrink-0 transition-transform',
              aberto && 'rotate-90',
            )}
          />
        </button>
      </h2>
      <div
        id={`${id}-conteudo`}
        hidden={!aberto}
        className="flex flex-col gap-3 px-4 pb-4"
      >
        {children}
      </div>
    </section>
  )
}

export type TabelaDoGrafico = {
  colunas: string[]
  linhas: (string | number)[][]
}

export function CartaoDoGrafico({
  titulo,
  largo,
  subtitulo,
  acao,
  tabela,
  verEmTabela = true,
  sanfona,
  children,
}: {
  titulo: string
  largo: boolean
  subtitulo?: ReactNode
  acao?: ReactNode
  tabela: TabelaDoGrafico
  // sem a troca na tela, a tabela com os mesmos números fica só para o leitor de tela (a ação leva à tabela completa)
  verEmTabela?: boolean
  sanfona?: { aberto: boolean; aoAlternar: () => void }
  children: ReactNode
}) {
  const id = useId()
  const [emTabela, setEmTabela] = useState(false)
  const tabelaNaTela = verEmTabela && emTabela
  const corpo = (
    <>
      {!tabelaNaTela && children}
      {/* escondida, a tabela é só do leitor de tela, e quem esconde é a CAIXA: numa tabela, o "sr-only" não vale para a largura (ela nunca fica mais
          estreita que o texto) e a página rolava de lado no notebook */}
      <div className={tabelaNaTela ? undefined : 'sr-only'}>
        <table className="w-full text-sm">
          <caption className="sr-only">{titulo}</caption>
          <thead>
            <tr className="border-b border-border text-left text-muted-foreground">
              {tabela.colunas.map((c, i) => (
                <th
                  key={c}
                  scope="col"
                  className={cn('py-1.5 font-semibold', i > 0 && 'text-right')}
                >
                  {c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {tabela.linhas.map((linha) => (
              <tr
                key={String(linha[0])}
                className="border-b border-border last:border-0"
              >
                {linha.map((celula, i) =>
                  i === 0 ? (
                    <th
                      key={i}
                      scope="row"
                      className="py-1.5 text-left font-normal"
                    >
                      {celula}
                    </th>
                  ) : (
                    <td key={i} className="py-1.5 text-right tabular-nums">
                      {typeof celula === 'number' ? numero(celula) : celula}
                    </td>
                  ),
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
  const acoes = (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm print:hidden">
      {acao}
      {verEmTabela && (
        <button
          type="button"
          aria-pressed={emTabela}
          onClick={() => setEmTabela((t) => !t)}
          className={linkDaAcao}
        >
          {emTabela ? 'Ver o gráfico' : 'Ver em tabela'}
        </button>
      )}
    </div>
  )

  if (sanfona)
    return (
      <ParteQueAbre titulo={titulo} {...sanfona}>
        {subtitulo && (
          <p className="text-sm text-muted-foreground">{subtitulo}</p>
        )}
        {corpo}
        {acoes}
      </ParteQueAbre>
    )

  return (
    <section
      aria-labelledby={id}
      className={cn(
        'flex min-w-0 flex-col gap-3 rounded-2xl border border-border bg-card p-4 shadow-card break-inside-avoid',
        largo ? 'xl:col-span-3' : 'xl:col-span-2',
      )}
    >
      <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
        {/* a frase quebra ao lado da ação, que fica no canto do título (só desce quando o cartão é muito estreito) */}
        <div className="min-w-0 flex-1 basis-40">
          <h2 id={id} className="font-titulo text-base font-extrabold">
            {titulo}
          </h2>
          {subtitulo && (
            <p className="text-sm text-muted-foreground">{subtitulo}</p>
          )}
        </div>
        {acoes}
      </div>
      {corpo}
    </section>
  )
}

// 44 px de toque no celular; no computador, a altura do texto do cartão
export const linkDaAcao =
  'inline-flex min-h-11 items-center font-semibold text-azul-texto underline-offset-2 hover:underline sm:min-h-8'

// barras deitadas com o nome, a barra (a maior enche o trilho) e o número com a porcentagem na ponta
export function BarrasDeitadas({
  itens,
  total,
  larguraDoNome,
  formatar = numero,
  mostrarPorcento = true,
  larguraDoValor = 'w-20',
}: {
  itens: { nome: string; total: number; cor: string; link?: string }[]
  total: number
  larguraDoNome: string
  formatar?: (n: number) => string
  mostrarPorcento?: boolean
  larguraDoValor?: string
}) {
  const maior = Math.max(1, ...itens.map((x) => Math.abs(x.total)))
  return (
    <ul className="flex flex-col">
      {itens.map((x) => {
        const conteudo = (
          <>
            <span
              className={cn(
                'w-full min-w-0 break-words sm:shrink-0',
                larguraDoNome,
              )}
            >
              {x.nome}
            </span>
            <span className="flex min-w-0 flex-1 items-center gap-3">
              <span
                aria-hidden="true"
                className="h-2.5 min-w-0 flex-1 overflow-hidden rounded-full bg-muted"
              >
                <span
                  className="block h-full rounded-full"
                  style={{
                    width: `${x.total > 0 ? Math.max(2, (x.total / maior) * 100) : 0}%`,
                    background: x.cor,
                  }}
                />
              </span>
              <span
                className={cn(
                  'shrink-0 text-right whitespace-nowrap',
                  larguraDoValor,
                )}
              >
                <strong>{formatar(x.total)}</strong>
                {mostrarPorcento && (
                  <>
                    {' '}
                    <span className="text-muted-foreground">
                      {porcento(x.total, total)}
                    </span>
                  </>
                )}
              </span>
            </span>
          </>
        )
        const classe =
          'flex min-h-10 flex-wrap items-center gap-x-3 gap-y-1 py-1.5 text-sm sm:flex-nowrap'
        return (
          <li key={x.nome} className="border-b border-border last:border-0">
            {x.link ? (
              <Link
                to={x.link}
                className={cn(classe, 'rounded-md px-1 hover:bg-accent')}
              >
                {conteudo}
                <span className="sr-only">: ver a lista</span>
              </Link>
            ) : (
              <div className={cn(classe, 'px-1')}>{conteudo}</div>
            )}
          </li>
        )
      })}
    </ul>
  )
}

export function Legenda({ itens }: { itens: { nome: string; cor: string }[] }) {
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-sm" aria-hidden="true">
      {itens.map((i) => (
        <li key={i.nome} className="flex items-center gap-1.5">
          <span
            className="h-3 w-3 rounded-[3px]"
            style={{ background: i.cor }}
          />
          {i.nome}
        </li>
      ))}
    </ul>
  )
}

export function CaixaDaDica({
  titulo,
  linhas,
  formatar = numero,
}: {
  titulo: string
  linhas: { cor: string; valor: number; nome: string }[]
  formatar?: (n: number) => string
}) {
  return (
    <div className="rounded-lg border border-border bg-card px-3 py-2 text-sm shadow-md">
      <p className="mb-1 text-muted-foreground first-letter:uppercase">
        {titulo}
      </p>
      {linhas.map((l) => (
        <p key={l.nome} className="flex items-center gap-2">
          <span
            aria-hidden="true"
            className="h-0.5 w-3 rounded-full"
            style={{ background: l.cor }}
          />
          <strong>{formatar(l.valor)}</strong>
          <span className="text-muted-foreground">{l.nome}</span>
        </p>
      ))}
    </div>
  )
}

// ----------------------------------------------------------------------------------------------------------------------------------------------
// Personalizar: a janela à direita (embaixo, no celular) com o que aparece, a ordem e "abrir sempre com os filtros de agora"
// ----------------------------------------------------------------------------------------------------------------------------------------------
export function Personalizar<Id extends string, Filtros extends object>({
  catalogo,
  rascunho,
  mudar,
  filtrosAtuais,
  descreverFiltros,
  descricaoDosFiltros,
  podeGuardar,
  aoGuardar,
  aoUsarSoAgora,
  aoVoltarAoPadrao,
  aoCancelar,
}: {
  catalogo: { id: Id; titulo: string; explica: string }[]
  rascunho: ArranjoDe<Id, Filtros>
  mudar: (a: ArranjoDe<Id, Filtros>) => void
  filtrosAtuais: Filtros
  descreverFiltros: (f: Filtros) => string
  descricaoDosFiltros: string
  podeGuardar: boolean
  aoGuardar: () => void
  aoUsarSoAgora: () => void
  aoVoltarAoPadrao: () => void
  aoCancelar: () => void
}) {
  const idDoTitulo = useId()
  const titulo = useRef<HTMLHeadingElement>(null)
  const janela = useRef<HTMLDivElement>(null)
  useEffect(() => {
    titulo.current?.focus()
  }, [])

  // o Tab não sai da janela; Esc fecha sem mudar nada
  function teclas(e: KeyboardEvent<HTMLDivElement>) {
    if (e.key === 'Escape') {
      e.preventDefault()
      aoCancelar()
      return
    }
    if (e.key !== 'Tab' || !janela.current) return
    const focaveis = Array.from(
      janela.current.querySelectorAll<HTMLElement>(
        'button, input, [tabindex="0"]',
      ),
    ).filter((el) => !el.hasAttribute('disabled'))
    const primeiro = focaveis[0]
    const ultimo = focaveis.at(-1)
    if (!primeiro || !ultimo) return
    if (
      e.shiftKey &&
      (document.activeElement === primeiro ||
        document.activeElement === titulo.current)
    ) {
      e.preventDefault()
      ultimo.focus()
    } else if (!e.shiftKey && document.activeElement === ultimo) {
      e.preventDefault()
      primeiro.focus()
    }
  }

  function mover(i: number, para: number) {
    const graficos = [...rascunho.graficos]
    const [item] = graficos.splice(i, 1)
    if (!item) return
    graficos.splice(para, 0, item)
    mudar({ ...rascunho, graficos })
  }

  return (
    <>
      <div
        aria-hidden="true"
        className="fixed inset-0 z-40 bg-black/25 print:hidden"
        onClick={aoCancelar}
      />
      <div
        ref={janela}
        role="dialog"
        aria-modal="true"
        aria-labelledby={idDoTitulo}
        onKeyDown={teclas}
        className="fixed inset-x-0 bottom-0 z-50 flex max-h-[92dvh] flex-col rounded-t-2xl border border-border bg-card shadow-2xl sm:inset-y-0 sm:right-0 sm:left-auto sm:max-h-none sm:w-[400px] sm:rounded-none sm:rounded-l-2xl print:hidden"
      >
        <div className="flex items-start gap-2 border-b border-border px-5 pt-5 pb-3">
          <div className="min-w-0 flex-1">
            <h2
              id={idDoTitulo}
              ref={titulo}
              tabIndex={-1}
              className="font-titulo text-lg font-extrabold outline-none"
            >
              Personalizar o painel
            </h2>
            <p className="text-sm text-muted-foreground">
              Marque o que aparece e mude a ordem. O painel muda na hora, para
              você conferir; o dos outros não muda.
            </p>
          </div>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label="Fechar sem mudar"
            onClick={aoCancelar}
          >
            <X aria-hidden="true" />
          </Button>
        </div>

        <div className="flex-1 overflow-y-auto px-5 py-4">
          <label className="flex min-h-11 flex-nowrap items-center gap-3 text-sm font-semibold">
            <input
              type="checkbox"
              className="h-5 w-5 accent-[hsl(var(--primary))]"
              checked={rascunho.numeros}
              onChange={(e) =>
                mudar({ ...rascunho, numeros: e.target.checked })
              }
            />
            Os números do alto
          </label>

          <h3 className="mt-3 mb-1 text-xs font-extrabold tracking-wide text-muted-foreground uppercase">
            Gráficos, na ordem do painel
          </h3>
          <ol className="flex flex-col">
            {rascunho.graficos.map((g, i) => {
              const info = catalogo.find((c) => c.id === g.id)!
              return (
                <li
                  key={g.id}
                  className="flex flex-nowrap items-center gap-2 border-b border-border py-1.5 last:border-0"
                >
                  <label className="flex min-h-11 min-w-0 flex-1 flex-nowrap items-center gap-3 text-sm">
                    <input
                      type="checkbox"
                      className="h-5 w-5 shrink-0 accent-[hsl(var(--primary))]"
                      checked={g.visivel}
                      onChange={(e) =>
                        mudar({
                          ...rascunho,
                          graficos: rascunho.graficos.map((x) =>
                            x.id === g.id
                              ? { ...x, visivel: e.target.checked }
                              : x,
                          ),
                        })
                      }
                    />
                    <span className="min-w-0">
                      <span className="block font-semibold">{info.titulo}</span>
                      <span className="block text-xs text-muted-foreground">
                        {info.explica}
                      </span>
                    </span>
                  </label>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    className="h-11 w-11 sm:h-9 sm:w-9"
                    aria-label={`Subir ${info.titulo}`}
                    disabled={i === 0}
                    onClick={() => mover(i, i - 1)}
                  >
                    <ArrowUp aria-hidden="true" />
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    className="h-11 w-11 sm:h-9 sm:w-9"
                    aria-label={`Descer ${info.titulo}`}
                    disabled={i === rascunho.graficos.length - 1}
                    onClick={() => mover(i, i + 1)}
                  >
                    <ArrowDown aria-hidden="true" />
                  </Button>
                </li>
              )
            })}
          </ol>

          <label className="mt-4 flex flex-nowrap items-start gap-3 rounded-lg bg-muted p-3 text-sm">
            <input
              type="checkbox"
              className="mt-0.5 h-5 w-5 shrink-0 accent-[hsl(var(--primary))]"
              checked={rascunho.filtros !== undefined}
              onChange={(e) =>
                mudar({
                  ...rascunho,
                  filtros: e.target.checked ? { ...filtrosAtuais } : undefined,
                })
              }
            />
            <span>
              <span className="block font-semibold">
                Abrir sempre com os filtros de agora
              </span>
              <span className="block text-muted-foreground">
                {rascunho.filtros
                  ? descreverFiltros(rascunho.filtros)
                  : descricaoDosFiltros}
              </span>
            </span>
          </label>
        </div>

        <div className="flex flex-col gap-2 border-t border-border px-5 py-4">
          {podeGuardar && (
            <Button type="button" className="min-h-11" onClick={aoGuardar}>
              Guardar para mim
            </Button>
          )}
          <Button
            type="button"
            variant="outline"
            className="min-h-11"
            onClick={aoUsarSoAgora}
          >
            Usar só desta vez
          </Button>
          <Button
            type="button"
            variant="ghost"
            className="min-h-11"
            onClick={aoVoltarAoPadrao}
          >
            Voltar ao painel padrão
          </Button>
          <p className="text-xs text-muted-foreground">
            Fica guardado só para você, neste navegador. Em outro computador ou
            celular, o painel abre no padrão até você guardar lá também.
          </p>
        </div>
      </div>
    </>
  )
}

// ----------------------------------------------------------------------------------------------------------------------------------------------
// v9.6c: a rosca (o "Atraso por tempo" do desenho aprovado). Desenhada à mão em SVG (um círculo por fatia), fora do leitor de tela: os mesmos
// números estão escritos ao lado e na tabela do cartão.
// ----------------------------------------------------------------------------------------------------------------------------------------------
export function Rosca({
  fatias,
  centro,
  className,
}: {
  fatias: { nome: string; valor: number; cor: string }[]
  centro?: ReactNode
  className?: string
}) {
  const total = fatias.reduce((soma, f) => soma + Math.max(0, f.valor), 0)
  const comValor = fatias.filter((f) => f.valor > 0)
  // um respiro entre as fatias quando há mais de uma
  const respiro = comValor.length > 1 ? 1 : 0
  let inicio = 0
  return (
    <div aria-hidden="true" className={cn('relative aspect-square', className)}>
      <svg viewBox="0 0 42 42" className="h-full w-full -rotate-90">
        <circle
          cx="21"
          cy="21"
          r="15.9155"
          fill="none"
          stroke="hsl(var(--muted))"
          strokeWidth="6"
        />
        {total > 0 &&
          comValor.map((f) => {
            const parte = (f.valor / total) * 100
            const desenho = (
              <circle
                key={f.nome}
                cx="21"
                cy="21"
                r="15.9155"
                fill="none"
                stroke={f.cor}
                strokeWidth="6"
                strokeDasharray={`${Math.max(0.5, parte - respiro)} ${100 - Math.max(0.5, parte - respiro)}`}
                strokeDashoffset={-inicio}
              />
            )
            inicio += parte
            return desenho
          })}
      </svg>
      {centro && (
        <div className="absolute inset-0 flex flex-col items-center justify-center text-center">
          {centro}
        </div>
      )}
    </div>
  )
}
