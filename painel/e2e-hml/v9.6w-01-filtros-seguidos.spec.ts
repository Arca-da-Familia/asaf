import { expect, test, type Locator } from '@playwright/test'

import { entrar, exigirHomologacao, ver, vigiar } from './apoio'

// v9.6w - escolher um filtro logo depois do outro: valem os dois. As duas escolhas saem no mesmo instante, antes de a tela se redesenhar (o que acontecia com
// quem escolhe depressa num aparelho lento e apagava o primeiro filtro). Só LÊ: nada é criado nem mudado. Compras tem a sua prova no v9.6f-01.
test.setTimeout(300_000)

type Tela = {
  nome: string
  endereco: string
  filtros: [rotulo: string, chave: string][]
}
const TELAS: Tela[] = [
  {
    nome: 'Gráficos dos associados',
    endereco: '/associados/graficos',
    filtros: [
      ['Situação', 'situacao'],
      ['Categoria', 'categoria'],
    ],
  },
  {
    nome: 'Atendimentos',
    endereco: '/atendimentos',
    filtros: [
      ['Tipo', 'tipo'],
      ['Situação', 'situacao'],
    ],
  },
  {
    nome: 'Auditoria',
    endereco: '/auditoria',
    filtros: [
      ['Assunto', 'tabela'],
      ['O que aconteceu', 'acao'],
    ],
  },
  {
    nome: 'Auditoria financeira',
    endereco: '/financeiro/auditoria-financeira',
    filtros: [
      ['Tipo', 'tipo'],
      ['Situação na auditoria', 'situacao'],
    ],
  },
  {
    nome: 'Títulos',
    endereco: '/financeiro/titulos',
    filtros: [
      ['Situação', 'status'],
      ['Tipo', 'tipo'],
    ],
  },
]

/** A última opção da lista (nunca a "todas", que é a primeira e tira o filtro). */
async function ultimaOpcao(lista: Locator): Promise<string> {
  await expect
    .poll(() => lista.locator('option').count(), { timeout: 60_000 })
    .toBeGreaterThan(1)
  return (await lista.locator('option').last().getAttribute('value')) ?? ''
}

test('dois filtros escolhidos no mesmo instante ficam os dois no endereço e na tela', async ({
  page,
}, info) => {
  exigirHomologacao()
  const vigia = vigiar(page)
  await entrar(page, 'presidente')
  for (const { nome, endereco, filtros } of TELAS) {
    await page.goto(endereco)
    const listas = filtros.map(([rotulo]) =>
      page.getByRole('combobox', { name: rotulo, exact: true }),
    )
    const valores: string[] = []
    for (const lista of listas) valores.push(await ultimaOpcao(lista))
    const [primeira, segunda] = await Promise.all(
      listas.map((lista) => lista.elementHandle()),
    )
    await page.evaluate(
      ([a, b, valorA, valorB]) => {
        const escolher = (lista: HTMLSelectElement, valor: string) => {
          lista.value = valor
          lista.dispatchEvent(new Event('change', { bubbles: true }))
        }
        escolher(a as HTMLSelectElement, valorA)
        escolher(b as HTMLSelectElement, valorB)
      },
      [primeira!, segunda!, valores[0]!, valores[1]!] as const,
    )
    for (const [i, [rotulo, chave]] of filtros.entries()) {
      await expect
        .poll(() => new URL(page.url()).searchParams.get(chave), {
          message: `${nome}: o filtro "${rotulo}" no endereço`,
        })
        .toBe(valores[i])
      await expect(listas[i]!).toHaveValue(valores[i]!)
    }
    await ver(page, info, `filtros-${filtros.map(([, c]) => c).join('-')}`)
  }
  expect(vigia.problemas()).toEqual([])
})
