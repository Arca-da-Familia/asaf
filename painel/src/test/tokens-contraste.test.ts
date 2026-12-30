import { readFileSync } from 'node:fs'
import path from 'node:path'
import { describe, expect, it } from 'vitest'

import { CORES, CORES_DAS_SERIES } from '@/lib/painel-de-graficos'

// Guarda do contraste (WCAG AA, 4,5:1 para texto) da identidade visual — lê a FONTE ÚNICA
// (`design/tokens.css`), a mesma que o site e o painel consomem, e calcula cada par texto/fundo
// nos dois temas. Existe porque o axe do painel roda em jsdom, que NÃO calcula contraste: o
// botão destrutivo (3,6:1) passou despercebido desde o começo (achado do agente do Lote 2,
// 2026-10-01). Trocou uma cor em tokens.css para um par que não passa = este teste reprova.

type Hsl = [number, number, number]

// O Vitest roda com a pasta do projeto (painel/) como diretório atual; `design/` fica ao lado.
const css = readFileSync(
  path.resolve(process.cwd(), '../design/tokens.css'),
  'utf-8',
)
const inicioEscuro = css.indexOf('.dark {')
// v9.1b: o tema de alto contraste do site vem depois do escuro
const inicioAlto = css.indexOf("[data-contraste='alto'] {")
// v9.5a: o novo visual do painel (só no painel: <html data-superficie="painel">) vem depois do alto contraste
const inicioPainel = css.indexOf("[data-superficie='painel'] {")
const inicioPainelEscuro = css.indexOf("[data-superficie='painel'].dark {")

function lerTokens(bloco: string): Record<string, Hsl> {
  const tokens: Record<string, Hsl> = {}
  for (const m of bloco.matchAll(
    /--([a-z0-9-]+):\s*([\d.]+)\s+([\d.]+)%\s+([\d.]+)%/g,
  )) {
    tokens[m[1]!] = [Number(m[2]), Number(m[3]), Number(m[4])]
  }
  return tokens
}

const temas = {
  claro: lerTokens(css.slice(css.indexOf(':root {'), inicioEscuro)),
  escuro: lerTokens(css.slice(inicioEscuro, inicioAlto)),
  alto: lerTokens(css.slice(inicioAlto, inicioPainel)),
  painel: lerTokens(css.slice(inicioPainel, inicioPainelEscuro)),
  'painel escuro': lerTokens(css.slice(inicioPainelEscuro)),
}

// v9.5a: os usos das cores novas do painel (barra verde, tintas das etiquetas) e as bordas dos campos (3:1, componente de interface)
const PARES_DO_PAINEL: Array<[string, string, number]> = [
  ['barra-foreground', 'barra', 4.5],
  ['barra-suave', 'barra', 4.5],
  ['barra-foreground', 'barra-2', 4.5],
  ['barra-suave', 'barra-2', 4.5],
  ['ouro-texto', 'ouro-tinta', 4.5],
  ['ouro-texto', 'card', 4.5],
  ['azul-texto', 'azul-tinta', 4.5],
  ['azul-texto', 'card', 4.5],
  ['verde-texto', 'verde-tinta', 4.5],
  ['verde-texto', 'card', 4.5],
  ['destructive', 'perigo-tinta', 4.5],
  ['foreground', 'ouro-tinta', 4.5],
  ['foreground', 'azul-tinta', 4.5],
  ['foreground', 'verde-tinta', 4.5],
  ['foreground', 'perigo-tinta', 4.5],
  ['muted-foreground', 'accent', 4.5],
  ['input', 'card', 3],
  ['input', 'background', 3],
  // v9.6b: o ícone ouro dos "Seus mais usados" sobre o verde da coluna, o número de pendência e a barra de cada conta no cartão do saldo (3:1, gráfico)
  ['brand-secondary', 'barra-2', 3],
  ['brand-secondary', 'barra', 3],
  // v9.6b: o ícone de cada lugar da Visão geral, a faixa vermelha do que está em atraso e o TEXTO vermelho do cartão
  // ("em atraso", o valor vencido): é texto, então 4,5:1 (achado da revisão de 23/11/2026; a lista PARES acima já cobra o mesmo)
  ['destructive', 'card', 4.5],
]

function rgb([h, s, l]: Hsl): [number, number, number] {
  const sat = s / 100
  const luz = l / 100
  const a = sat * Math.min(luz, 1 - luz)
  const f = (n: number) => {
    const k = (n + h / 30) % 12
    return luz - a * Math.max(-1, Math.min(k - 3, Math.min(9 - k, 1)))
  }
  return [f(0) * 255, f(8) * 255, f(4) * 255]
}

function luminancia(cor: Hsl): number {
  const [r, g, b] = rgb(cor).map((v) => {
    const c = v / 255
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  }) as [number, number, number]
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

function contraste(a: Hsl, b: Hsl): number {
  const [claro, escuro] = [luminancia(a), luminancia(b)].sort((x, y) => y - x)
  return (claro! + 0.05) / (escuro! + 0.05)
}

// [texto, fundo]: cada par é um uso real do painel/site. Desde a v9.1a `muted-foreground` sobre `muted` também entra (o painel usa em etiquetas).
const PARES: Array<[string, string]> = [
  ['foreground', 'background'],
  ['card-foreground', 'card'],
  ['popover-foreground', 'popover'],
  ['primary-foreground', 'primary'], // botão e hero
  ['primary', 'background'], // link / texto verde
  ['secondary-foreground', 'secondary'],
  ['accent-foreground', 'accent'],
  ['muted-foreground', 'background'], // texto auxiliar
  ['muted-foreground', 'card'],
  ['muted-foreground', 'muted'], // v9.1a: etiqueta cinza sobre o cinza-claro (achado do robô no painel)
  ['destructive-foreground', 'destructive'], // botão destrutivo
  ['destructive', 'background'], // mensagem de erro (text-destructive)
  ['destructive', 'card'],
  ['brand-foreground', 'brand'],
  ['brand-secondary-foreground', 'brand-secondary'], // texto sobre o ouro
  ['brand-tertiary-foreground', 'brand-tertiary'], // texto sobre o azul claro
]

describe('contraste dos tokens de design (WCAG AA 4,5:1)', () => {
  it('o leitor de tokens achou os três temas completos', () => {
    expect(inicioAlto).toBeGreaterThan(inicioEscuro)
    expect(inicioPainel).toBeGreaterThan(inicioAlto)
    expect(inicioPainelEscuro).toBeGreaterThan(inicioPainel)
    for (const tema of Object.values(temas)) {
      expect(Object.keys(tema).length).toBeGreaterThanOrEqual(25)
      expect(tema.primary).toBeDefined()
      expect(tema.destructive).toBeDefined()
    }
  })

  it('o calculador confere com valores conhecidos (teste do teste)', () => {
    // Preto sobre branco = 21:1; o verde da marca sobre branco foi medido em 9,16:1.
    expect(contraste([0, 0, 0], [0, 0, 100])).toBeCloseTo(21, 0)
    expect(contraste([154.8, 60.8, 20], [0, 0, 100])).toBeCloseTo(9.16, 1)
  })

  for (const [nomeTema, tokens] of Object.entries(temas)) {
    for (const [texto, fundo] of PARES) {
      it(`${nomeTema}: ${texto} sobre ${fundo}`, () => {
        const c = contraste(tokens[texto]!, tokens[fundo]!)
        expect(
          c,
          `${texto} sobre ${fundo} no tema ${nomeTema}: ${c.toFixed(2)}:1`,
          // o alto contraste existe para quem enxerga pouco: exige o nível AAA (7:1), não só o AA
        ).toBeGreaterThanOrEqual(nomeTema === 'alto' ? 7 : 4.5)
      })
    }
  }

  for (const nomeTema of ['painel', 'painel escuro'] as const) {
    for (const [texto, fundo, minimo] of PARES_DO_PAINEL) {
      it(`${nomeTema}: ${texto} sobre ${fundo}`, () => {
        const tokens = temas[nomeTema]
        const c = contraste(tokens[texto]!, tokens[fundo]!)
        expect(
          c,
          `${texto} sobre ${fundo} no tema ${nomeTema}: ${c.toFixed(2)}:1`,
        ).toBeGreaterThanOrEqual(minimo)
      })
    }
  }
})

// v9.6c: as cores das séries dos gráficos (os painéis dos Associados e dos Relatórios do Financeiro e o Modo apresentação) contra o cartão e o fundo
// do painel, nos dois temas: 3:1 (WCAG 1.4.11, parte gráfica; o número vai sempre escrito ao lado ou na tabela). E a lista usada nas telas (CORES, que o
// Tailwind precisa ver por extenso) tem de ser a mesma conferida aqui.
function hexParaHsl(hex: string): Hsl {
  const [r, g, b] = [1, 3, 5].map(
    (i) => parseInt(hex.slice(i, i + 2), 16) / 255,
  ) as [number, number, number]
  const maior = Math.max(r, g, b)
  const menor = Math.min(r, g, b)
  const l = (maior + menor) / 2
  if (maior === menor) return [0, 0, l * 100]
  const d = maior - menor
  const s = l > 0.5 ? d / (2 - maior - menor) : d / (maior + menor)
  const h =
    maior === r
      ? ((g - b) / d + (g < b ? 6 : 0)) * 60
      : maior === g
        ? ((b - r) / d + 2) * 60
        : ((r - g) / d + 4) * 60
  return [h, s * 100, l * 100]
}

describe('as cores das séries dos gráficos (3:1 contra o cartão e o fundo do painel)', () => {
  const casos = [
    ['claro', 'painel', CORES_DAS_SERIES.claro],
    ['escuro', 'painel escuro', CORES_DAS_SERIES.escuro],
  ] as const
  for (const [nome, tema, cores] of casos) {
    for (const [serie, hex] of Object.entries(cores)) {
      for (const fundo of ['card', 'background'] as const) {
        it(`${nome}: ${serie} (${hex}) sobre ${fundo}`, () => {
          const c = contraste(hexParaHsl(hex), temas[tema][fundo]!)
          expect(
            c,
            `${serie} sobre ${fundo} no tema ${nome}: ${c.toFixed(2)}:1`,
          ).toBeGreaterThanOrEqual(3)
        })
      }
      it(`${nome}: ${serie} está na lista das telas`, () => {
        const prefixo = nome === 'escuro' ? 'dark:' : ' '
        expect(` ${CORES}`).toContain(`${prefixo}[--${serie}:${hex}]`)
      })
    }
  }

  it('o conversor de cor confere com valores conhecidos (teste do teste)', () => {
    expect(contraste(hexParaHsl('#000000'), hexParaHsl('#ffffff'))).toBeCloseTo(
      21,
      0,
    )
    expect(hexParaHsl('#ff0000')).toEqual([0, 100, 50])
  })
})
