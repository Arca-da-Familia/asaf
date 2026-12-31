import {
  expect,
  test,
  type Locator,
  type Page,
  type TestInfo,
} from '@playwright/test'

import { entrar, exigirHomologacao, ver, vigiar } from './apoio'

// v9.6w - escolher um filtro logo depois do outro (ou logo depois de digitar na busca): valem os dois. As duas escolhas saem no mesmo instante, antes de a tela
// se redesenhar (o que acontecia com quem escolhe depressa num aparelho lento e apagava o primeiro filtro). E mudar um filtro na página 2 de Títulos volta à
// primeira página. Só LÊ: nada é criado nem mudado. Compras tem a sua prova no v9.6f-01.
test.setTimeout(300_000)

// `abas`: em Associados a situação é uma fila de botões, com a contagem ("Licenciado · 10"); nas outras telas o filtro é uma lista de escolher
type Filtro = { rotulo: string; chave: string; abas?: true }
type Tela = { nome: string; endereco: string; filtros: [Filtro, Filtro] }
const TELAS: Tela[] = [
  {
    nome: 'Associados',
    endereco: '/associados',
    filtros: [
      { rotulo: 'Situação', chave: 'situacao', abas: true },
      { rotulo: 'Categoria', chave: 'categoria' },
    ],
  },
  {
    nome: 'Gráficos dos associados',
    endereco: '/associados/graficos',
    filtros: [
      { rotulo: 'Situação', chave: 'situacao' },
      { rotulo: 'Categoria', chave: 'categoria' },
    ],
  },
  {
    nome: 'Atendimentos',
    endereco: '/atendimentos',
    filtros: [
      { rotulo: 'Tipo', chave: 'tipo' },
      { rotulo: 'Situação', chave: 'situacao' },
    ],
  },
  {
    nome: 'Auditoria',
    endereco: '/auditoria',
    filtros: [
      { rotulo: 'Assunto', chave: 'tabela' },
      { rotulo: 'O que aconteceu', chave: 'acao' },
    ],
  },
  {
    nome: 'Auditoria financeira',
    endereco: '/financeiro/auditoria-financeira',
    filtros: [
      { rotulo: 'Tipo', chave: 'tipo' },
      { rotulo: 'Situação na auditoria', chave: 'situacao' },
    ],
  },
  {
    nome: 'Títulos',
    endereco: '/financeiro/titulos',
    filtros: [
      { rotulo: 'Situação', chave: 'status' },
      { rotulo: 'Tipo', chave: 'tipo' },
    ],
  },
]
const COM_BUSCA: { nome: string; endereco: string; filtro: Filtro }[] = [
  {
    nome: 'Associados',
    endereco: '/associados',
    filtro: { rotulo: 'Categoria', chave: 'categoria' },
  },
  {
    nome: 'Atendimentos',
    endereco: '/atendimentos',
    filtro: { rotulo: 'Tipo', chave: 'tipo' },
  },
  {
    nome: 'Auditoria financeira',
    endereco: '/financeiro/auditoria-financeira',
    filtro: { rotulo: 'Tipo', chave: 'tipo' },
  },
  {
    nome: 'Títulos',
    endereco: '/financeiro/titulos',
    filtro: { rotulo: 'Situação', chave: 'status' },
  },
]

type Escolha = { onde: Locator; valor: string }

/** O filtro e a última opção dele (nunca a "todas", que é a primeira e tira o filtro). */
async function ultimaOpcao(page: Page, filtro: Filtro): Promise<Escolha> {
  const onde = filtro.abas
    ? page
        .getByRole('group', { name: filtro.rotulo, exact: true })
        .getByRole('button')
    : page.getByRole('combobox', { name: filtro.rotulo, exact: true })
  const opcoes = filtro.abas ? onde : onde.locator('option')
  await expect
    .poll(() => opcoes.count(), { timeout: 60_000 })
    .toBeGreaterThan(1)
  if (!filtro.abas)
    return {
      onde,
      valor: (await opcoes.last().getAttribute('value')) ?? '',
    }
  const valor = (await opcoes.last().innerText()).split(' · ')[0]!.trim()
  return { onde: onde.filter({ hasText: valor }).last(), valor }
}

/** As duas escolhas no mesmo instante, dentro da página: a tela não tem tempo de se redesenhar entre uma e outra. */
async function escolherDeUmaVez(page: Page, a: Escolha, b: Escolha) {
  const elementos = [await a.onde.elementHandle(), await b.onde.elementHandle()]
  await page.evaluate(
    ([primeiro, segundo, valorA, valorB]) => {
      const escolher = (onde: Element, valor: string) => {
        if (onde instanceof HTMLButtonElement) return onde.click()
        const tipo =
          onde instanceof HTMLSelectElement
            ? HTMLSelectElement
            : HTMLInputElement
        Object.getOwnPropertyDescriptor(tipo.prototype, 'value')!.set!.call(
          onde,
          valor,
        )
        onde.dispatchEvent(
          new Event(onde instanceof HTMLSelectElement ? 'change' : 'input', {
            bubbles: true,
          }),
        )
      }
      escolher(primeiro as Element, valorA)
      escolher(segundo as Element, valorB)
    },
    [elementos[0]!, elementos[1]!, a.valor, b.valor] as const,
  )
}

async function noEndereco(page: Page, chave: string, valor: string, o: string) {
  await expect
    .poll(() => new URL(page.url()).searchParams.get(chave), {
      message: `${o}: "${chave}" no endereço`,
    })
    .toBe(valor)
}

async function comecar(page: Page) {
  exigirHomologacao()
  const vigia = vigiar(page)
  await entrar(page, 'presidente')
  return vigia
}

async function fotografar(page: Page, info: TestInfo, nome: string) {
  await ver(page, info, nome, { paginaInteira: false })
}

test('dois filtros escolhidos no mesmo instante ficam os dois no endereço e na tela', async ({
  page,
}, info) => {
  const vigia = await comecar(page)
  for (const { nome, endereco, filtros } of TELAS) {
    await page.goto(endereco)
    const a = await ultimaOpcao(page, filtros[0])
    const b = await ultimaOpcao(page, filtros[1])
    await escolherDeUmaVez(page, a, b)
    for (const [i, escolha] of [a, b].entries()) {
      const filtro = filtros[i]!
      await noEndereco(page, filtro.chave, escolha.valor, nome)
      if (filtro.abas)
        await expect(escolha.onde).toHaveAttribute('aria-pressed', 'true')
      else await expect(escolha.onde).toHaveValue(escolha.valor)
    }
    await fotografar(page, info, `dois filtros: ${nome}`)
  }
  expect(vigia.problemas()).toEqual([])
})

test('digitar na busca e escolher um filtro em seguida mantém os dois', async ({
  page,
}, info) => {
  const vigia = await comecar(page)
  for (const { nome, endereco, filtro } of COM_BUSCA) {
    await page.goto(endereco)
    const escolha = await ultimaOpcao(page, filtro)
    // a do topo do painel, se houver, fica fora do conteúdo da tela
    const busca = page.getByRole('main').getByRole('searchbox')
    await escolherDeUmaVez(page, { onde: busca, valor: 'teste' }, escolha)
    // a busca só vai ao endereço quando a pessoa para de digitar: é ela que podia apagar o filtro
    await noEndereco(page, 'busca', 'teste', nome)
    await noEndereco(page, filtro.chave, escolha.valor, nome)
    await expect(busca).toHaveValue('teste')
    await expect(escolha.onde).toHaveValue(escolha.valor)
    await fotografar(page, info, `busca e filtro: ${nome}`)
  }
  expect(vigia.problemas()).toEqual([])
})

test('Títulos: mudar um filtro na página 2 volta à primeira página', async ({
  page,
}, info) => {
  const vigia = await comecar(page)
  await page.goto('/financeiro/titulos?periodo=todos')
  await page.getByRole('button', { name: 'Próxima página' }).click()
  await noEndereco(page, 'pagina', '2', 'Títulos')
  await expect(page.getByText(/^Página 2 de \d+$/)).toBeVisible()
  await fotografar(page, info, 'titulos: pagina 2')

  const pedido = page.waitForRequest(
    (r) => {
      const { pathname, searchParams } = new URL(r.url())
      return (
        pathname === '/api/titulos/' &&
        searchParams.get('tipo_titulo') === 'A Receber'
      )
    },
    { timeout: 60_000 },
  )
  await page
    .getByRole('combobox', { name: 'Tipo', exact: true })
    .selectOption('A Receber')
  expect(new URL((await pedido).url()).searchParams.get('pagina')).toBe('1')
  await noEndereco(page, 'tipo', 'A Receber', 'Títulos')
  expect(new URL(page.url()).searchParams.has('pagina')).toBe(false)
  await expect(page.getByText(/^Página 2 de \d+$/)).toHaveCount(0)
  await fotografar(page, info, 'titulos: filtro na pagina 2 volta a primeira')
  expect(vigia.problemas()).toEqual([])
})
