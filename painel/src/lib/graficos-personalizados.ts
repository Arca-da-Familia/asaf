import { useMemo, useSyncExternalStore } from 'react'

// v9.5h: o "Personalizar" do painel de Gráficos dos associados (pedido do Presidente na rodada 5: "melhorar o personalizar"; e "não quero salvar,
// que toda vez que eu entre volte aos predefinidos" - por isso há "Usar só desta vez" e "Voltar ao painel padrão"). A escolha fica guardada NESTE
// navegador, separada por pessoa (a chave leva o número do login), como o menu recolhido; o painel dos outros não muda. O que está guardado é lido
// como dado desconhecido: o que não for reconhecido é ignorado e o padrão vale.
// v9.6c: o mesmo jeito vale para o painel de gráficos de cada módulo (os Relatórios do Financeiro foram os segundos): `criarPersonalizacao` monta a
// guarda de um painel com o catálogo e os filtros dele, numa chave própria do módulo. Os Gráficos dos associados continuam com a mesma chave.

export type GraficoDe<Id extends string> = {
  id: Id
  titulo: string
  explica: string
  // largo ocupa meia linha no computador; normal, um terço
  largo: boolean
  padrao: boolean
}

export type ArranjoDe<Id extends string, Filtros> = {
  numeros: boolean
  graficos: { id: Id; visivel: boolean }[]
  // os filtros com que o painel abre (só quando a pessoa pediu)
  filtros?: Filtros
}

export type Personalizacao<Id extends string, Campo extends string> = {
  catalogo: GraficoDe<Id>[]
  camposDeFiltro: readonly Campo[]
  arranjoPadrao: () => ArranjoDe<Id, Partial<Record<Campo, string>>>
  mesmoArranjo: (
    a: ArranjoDe<Id, Partial<Record<Campo, string>>>,
    b: ArranjoDe<Id, Partial<Record<Campo, string>>>,
  ) => boolean
  arranjoDoTexto: (
    texto: string | null,
  ) => ArranjoDe<Id, Partial<Record<Campo, string>>> | null
  useArranjoGuardado: (
    idUsuario: number | undefined,
  ) => ArranjoDe<Id, Partial<Record<Campo, string>>> | null
  guardarArranjo: (
    idUsuario: number,
    arranjo: ArranjoDe<Id, Partial<Record<Campo, string>>>,
  ) => boolean
  apagarArranjoGuardado: (idUsuario: number) => void
}

const EVENTO = 'asaf-graficos-personalizados'

function assinar(avisar: () => void): () => void {
  window.addEventListener(EVENTO, avisar)
  window.addEventListener('storage', avisar)
  return () => {
    window.removeEventListener(EVENTO, avisar)
    window.removeEventListener('storage', avisar)
  }
}

/** A guarda do "Personalizar" de um painel: `prefixo` é o começo da chave no navegador (o número do login vai no fim). */
export function criarPersonalizacao<Id extends string, Campo extends string>(
  prefixo: string,
  catalogo: GraficoDe<Id>[],
  camposDeFiltro: readonly Campo[],
): Personalizacao<Id, Campo> {
  type Filtros = Partial<Record<Campo, string>>
  type Arranjo = ArranjoDe<Id, Filtros>
  const chave = (idUsuario: number) => `${prefixo}.${idUsuario}`
  const ids = new Set<string>(catalogo.map((g) => g.id))

  function arranjoPadrao(): Arranjo {
    return {
      numeros: true,
      graficos: catalogo.map((g) => ({ id: g.id, visivel: g.padrao })),
    }
  }

  function mesmoArranjo(a: Arranjo, b: Arranjo): boolean {
    return (
      a.numeros === b.numeros &&
      a.graficos.length === b.graficos.length &&
      a.graficos.every(
        (g, i) =>
          g.id === b.graficos[i]?.id && g.visivel === b.graficos[i]?.visivel,
      ) &&
      JSON.stringify(a.filtros ?? null) === JSON.stringify(b.filtros ?? null)
    )
  }

  // o que veio do navegador vira um arranjo válido: gráficos desconhecidos ou repetidos saem; os que faltam (um gráfico novo numa versão futura) entram
  // no fim, com a visibilidade do padrão
  function limpar(dado: unknown): Arranjo | null {
    if (!dado || typeof dado !== 'object') return null
    const bruto = dado as Record<string, unknown>
    if (!Array.isArray(bruto.graficos)) return null
    const vistos = new Set<string>()
    const graficos: Arranjo['graficos'] = []
    for (const item of bruto.graficos) {
      if (!item || typeof item !== 'object') continue
      const { id, visivel } = item as Record<string, unknown>
      if (typeof id !== 'string' || !ids.has(id) || vistos.has(id)) continue
      vistos.add(id)
      graficos.push({ id: id as Id, visivel: visivel === true })
    }
    for (const g of catalogo)
      if (!vistos.has(g.id)) graficos.push({ id: g.id, visivel: g.padrao })
    const arranjo: Arranjo = { numeros: bruto.numeros !== false, graficos }
    if (bruto.filtros && typeof bruto.filtros === 'object') {
      const filtros: Filtros = {}
      for (const nome of camposDeFiltro) {
        const valor = (bruto.filtros as Record<string, unknown>)[nome]
        if (typeof valor === 'string' && valor) filtros[nome] = valor
      }
      arranjo.filtros = filtros
    }
    return arranjo
  }

  function arranjoDoTexto(texto: string | null): Arranjo | null {
    if (!texto) return null
    try {
      return limpar(JSON.parse(texto))
    } catch {
      // texto estragado: vale o padrão
      return null
    }
  }

  function lerTexto(idUsuario: number): string | null {
    try {
      return window.localStorage.getItem(chave(idUsuario))
    } catch {
      // navegador sem armazenamento (janela anônima, bloqueio): vale o padrão
      return null
    }
  }

  // o arranjo guardado por esta pessoa neste navegador (ou null); a tela se atualiza sozinha quando ele muda (inclusive em outra aba)
  function useArranjoGuardado(idUsuario: number | undefined): Arranjo | null {
    const texto = useSyncExternalStore(
      assinar,
      () => (idUsuario ? lerTexto(idUsuario) : null),
      () => null,
    )
    return useMemo(() => arranjoDoTexto(texto), [texto])
  }

  function guardarArranjo(idUsuario: number, arranjo: Arranjo): boolean {
    try {
      window.localStorage.setItem(chave(idUsuario), JSON.stringify(arranjo))
      window.dispatchEvent(new Event(EVENTO))
      return true
    } catch {
      return false
    }
  }

  function apagarArranjoGuardado(idUsuario: number): void {
    try {
      window.localStorage.removeItem(chave(idUsuario))
      window.dispatchEvent(new Event(EVENTO))
    } catch {
      // sem armazenamento: não há o que apagar
    }
  }

  return {
    catalogo,
    camposDeFiltro,
    arranjoPadrao,
    mesmoArranjo,
    arranjoDoTexto,
    useArranjoGuardado,
    guardarArranjo,
    apagarArranjoGuardado,
  }
}

// ----------------------------------------------------------------------------------------------------------------------------------------------
// os Gráficos dos associados (v9.5h)
// ----------------------------------------------------------------------------------------------------------------------------------------------
export type IdDoGrafico =
  | 'mes'
  | 'situacao'
  | 'quadro'
  | 'categoria'
  | 'idade'
  | 'filiacao'
  | 'bairro'
  | 'tempo'

export type GraficoDoCatalogo = GraficoDe<IdDoGrafico>

// na ordem do painel padrão (o desenho aprovado: entradas e saídas e a situação em cima; categoria, idade e filiação embaixo; depois o tamanho do quadro)
export const CATALOGO_DE_GRAFICOS: GraficoDoCatalogo[] = [
  {
    id: 'mes',
    titulo: 'Entradas e saídas por mês',
    explica: 'Quantos entraram e quantos saíram em cada mês do período',
    largo: true,
    padrao: true,
  },
  {
    id: 'situacao',
    titulo: 'Por situação',
    explica: 'Em dia, inadimplente, em experiência, licenciado...',
    largo: true,
    padrao: true,
  },
  {
    id: 'categoria',
    titulo: 'Por categoria',
    explica: 'A divisão do quadro entre as categorias',
    largo: false,
    padrao: true,
  },
  {
    id: 'idade',
    titulo: 'Faixa de idade',
    explica: 'Quantos em cada faixa de idade',
    largo: false,
    padrao: true,
  },
  {
    id: 'filiacao',
    titulo: 'Filiação: do pedido à aprovação',
    explica: 'Os pedidos recebidos no período e onde estão',
    largo: false,
    padrao: true,
  },
  {
    id: 'quadro',
    titulo: 'Tamanho do quadro',
    explica: 'Quantos estavam no quadro no fim de cada mês',
    largo: true,
    padrao: true,
  },
  {
    id: 'bairro',
    titulo: 'Onde moram',
    explica: 'Os bairros com mais associados',
    largo: false,
    padrao: false,
  },
  {
    id: 'tempo',
    titulo: 'Tempo de associação',
    explica: 'Há quanto tempo cada um entrou',
    largo: false,
    padrao: false,
  },
]

export const CAMPOS_DE_FILTRO_DOS_ASSOCIADOS = [
  'meses',
  'situacao',
  'categoria',
  'bairro',
] as const

export type FiltrosGuardados = {
  meses?: string
  situacao?: string
  categoria?: string
  bairro?: string
}

export type Arranjo = ArranjoDe<IdDoGrafico, FiltrosGuardados>

export const personalizacaoDosAssociados = criarPersonalizacao(
  'asaf.graficos-associados',
  CATALOGO_DE_GRAFICOS,
  CAMPOS_DE_FILTRO_DOS_ASSOCIADOS,
)

export const arranjoPadrao = personalizacaoDosAssociados.arranjoPadrao
export const mesmoArranjo = personalizacaoDosAssociados.mesmoArranjo
export const arranjoDoTexto = personalizacaoDosAssociados.arranjoDoTexto
export const useArranjoGuardado = personalizacaoDosAssociados.useArranjoGuardado
export const guardarArranjo = personalizacaoDosAssociados.guardarArranjo
export const apagarArranjoGuardado =
  personalizacaoDosAssociados.apagarArranjoGuardado
