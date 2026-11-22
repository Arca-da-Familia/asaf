import { expect, test, type Page } from '@playwright/test'

import {
  API_HML,
  entrar,
  exigirHomologacao,
  RODADA,
  ver,
  vigiar,
  abrirNoMenuDoModulo,
  TODOS_OS_TITULOS,
} from './apoio'

// v5.4h - Títulos (as entradas e as saídas): filtro por MÊS, entradas e saídas em páginas próprias, categoria, busca por texto e paginação.
// Os títulos de teste vencem em 2088 (um ano que nenhum outro roteiro usa), então a contagem é exata mesmo com a homologação cheia.
// v9.6d: a tela nova (Entradas, Saídas e Todos na mesma tela, com os três botões do alto e o mês nas setas "‹ Maio de 2088 ›"); o mês de 2088 vem pelo
// endereço (`?mes=2088-05`, como o link que se manda), e as setas andam um mês. O resumo diz "31 títulos · Original ..." e a lista é uma tabela.
test.describe.configure({ mode: 'serial' })
test.setTimeout(600_000)

const S = String(RODADA)
const MES_SAIDAS = '2088-05'
const MES_ENTRADAS = '2088-06'
const QUANTIDADE_DE_SAIDAS = 31
const QUANTIDADE_DE_ENTRADAS = 3
const POR_PAGINA = 25

const descricaoSaida = (n: number) =>
  `Saída de teste ${S} nº ${String(n).padStart(2, '0')}`
const descricaoEntrada = (n: number) => `Entrada de teste ${S} nº ${n}`

/** O menu só mostra Entradas e Saídas dentro do módulo Financeiro: entra por ele, como o usuário faria. */
async function irParaAPaginaDoFinanceiro(
  page: Page,
  nome: 'Entradas' | 'Saídas',
) {
  await page.getByRole('link', { name: 'Financeiro' }).first().click()
  // v9.6b: Entradas e Saídas ficam no grupo "Dia a dia" do menu do módulo
  await abrirNoMenuDoModulo(page, 'Dia a dia', nome)
}

async function capturarToken(page: Page): Promise<() => string> {
  let token = ''
  page.on('request', (r) => {
    const cab = r.headers()['authorization']
    if (cab && r.url().startsWith(API_HML)) token = cab
  })
  return () => token
}

async function api(
  page: Page,
  token: () => string,
  metodo: 'GET' | 'POST',
  caminho: string,
  corpo?: unknown,
) {
  const r = await page.request.fetch(`${API_HML}${caminho}`, {
    method: metodo,
    headers: { Authorization: token(), 'Content-Type': 'application/json' },
    data: corpo === undefined ? undefined : JSON.stringify(corpo),
  })
  return {
    status: r.status(),
    corpo: (await r.json().catch(() => null)) as unknown,
  }
}

/** Só os títulos desta rodada: rodadas anteriores (e as que falharam) deixam os seus no mesmo mês de 2088. */
const buscarNaTela = (page: Page, texto: string) =>
  page.getByLabel('Buscar por descrição, nome ou fornecedor').fill(texto)

// v9.6d: as linhas da tabela de títulos
const cartoes = (page: Page, texto: RegExp) =>
  page.locator('table tbody tr').filter({ hasText: texto })

const MESES = [
  'Janeiro',
  'Fevereiro',
  'Março',
  'Abril',
  'Maio',
  'Junho',
  'Julho',
  'Agosto',
  'Setembro',
  'Outubro',
  'Novembro',
  'Dezembro',
]
/** "Maio de 2088", como o seletor do mês escreve. */
const nomeDoMes = (mes: string) =>
  `${MESES[Number(mes.slice(5, 7)) - 1]} de ${mes.slice(0, 4)}`
const seletorDoMes = (page: Page) => page.getByRole('group', { name: 'Mês' })

/** v9.6d: o resumo da lista ("31 títulos · Original R$ ... · Saldo em aberto R$ ..."). */
const resumo = (page: Page, quantos: number) =>
  page.getByText(
    new RegExp(
      `^${quantos} ${quantos === 1 ? 'título' : 'títulos'} · Original`,
    ),
  )

/** v9.6d: vai para o mês pelo endereço (o link que se manda), mantendo o resto dos filtros. */
async function irParaOMes(page: Page, mes: string) {
  const url = new URL(page.url())
  url.searchParams.set('mes', mes)
  url.searchParams.delete('periodo')
  await page.goto(url.toString())
  await expect(seletorDoMes(page)).toContainText(nomeDoMes(mes))
}

test('os títulos de teste são lançados (31 saídas em maio de 2088 e 3 entradas em junho de 2088)', async ({
  page,
}, info) => {
  exigirHomologacao()
  const vigia = vigiar(page)
  const token = await capturarToken(page)
  await entrar(page, 'tesoureiro')
  await page.goto('/financeiro/titulos')
  await expect(
    page.getByRole('heading', { name: TODOS_OS_TITULOS, level: 1 }),
  ).toBeVisible()

  // por padrão a tela abre no mês atual (o mês do navegador de quem usa); os três botões do alto marcam "Todos"
  const mesDoNavegador = await page.evaluate(() => {
    const h = new Date()
    return `${h.getFullYear()}-${String(h.getMonth() + 1).padStart(2, '0')}`
  })
  await expect(seletorDoMes(page)).toContainText(nomeDoMes(mesDoNavegador))
  const segmentos = page.getByRole('navigation', {
    name: 'Entradas, saídas ou todos',
  })
  await expect(segmentos.getByRole('link')).toHaveText([
    'Entradas',
    'Saídas',
    'Todos',
  ])
  await expect(segmentos.getByRole('link', { name: 'Todos' })).toHaveAttribute(
    'aria-current',
    'page',
  )
  await ver(page, info, 'titulos abre no mes atual')

  await expect.poll(() => token(), { timeout: 15_000 }).not.toBe('')
  const contas = (await api(page, token, 'GET', '/api/plano-contas/'))
    .corpo as { id_conta: number; tipo: string; sintetica?: boolean }[]
  const despesa = contas.find((c) => c.tipo === 'Despesa' && !c.sintetica)
  const receita = contas.find((c) => c.tipo === 'Receita' && !c.sintetica)
  expect(
    despesa && receita,
    'a homologação tem conta de despesa e de receita',
  ).toBeTruthy()
  for (let n = 1; n <= QUANTIDADE_DE_SAIDAS; n += 1) {
    const dia = String(1 + (n % 28)).padStart(2, '0')
    const r = await api(page, token, 'POST', '/titulos/', {
      tipo_titulo: 'A Pagar',
      id_conta_contabil: despesa!.id_conta,
      descricao: descricaoSaida(n),
      valor_original: 10 + n,
      data_vencimento: `${MES_SAIDAS}-${dia}T00:00:00`,
    })
    expect(r.status, `lançar a saída ${n}`).toBe(200)
  }
  for (let n = 1; n <= QUANTIDADE_DE_ENTRADAS; n += 1) {
    const r = await api(page, token, 'POST', '/titulos/', {
      tipo_titulo: 'A Receber',
      id_conta_contabil: receita!.id_conta,
      descricao: descricaoEntrada(n),
      valor_original: 100,
      data_vencimento: `${MES_ENTRADAS}-1${n}T00:00:00`,
    })
    expect(r.status, `lançar a entrada ${n}`).toBe(200)
  }
  expect(vigia.problemas()).toEqual([])
})

test('Saídas: o mês filtra, 31 títulos são 2 páginas de 25 e a segunda página tem os 6 que sobram', async ({
  page,
}, info) => {
  const vigia = vigiar(page)
  await entrar(page, 'tesoureiro')
  await irParaAPaginaDoFinanceiro(page, 'Saídas')
  await expect(
    page.getByRole('heading', { name: 'Saídas', level: 1 }),
  ).toBeVisible()
  // a página das saídas não oferece o filtro de tipo
  await expect(page.getByLabel('Tipo', { exact: true })).toHaveCount(0)

  await irParaOMes(page, MES_SAIDAS)
  await buscarNaTela(page, `Saída de teste ${S}`)
  await expect(resumo(page, QUANTIDADE_DE_SAIDAS)).toBeVisible()
  await expect(cartoes(page, new RegExp(`Saída de teste ${S}`))).toHaveCount(
    POR_PAGINA,
  )
  await expect(page.getByText('Página 1 de 2')).toBeVisible()
  await expect(
    page.getByRole('button', { name: 'Página anterior' }),
  ).toBeDisabled()
  await ver(page, info, 'saidas: mes de maio de 2088, pagina 1')

  await page.getByRole('button', { name: 'Próxima página' }).click()
  await expect(page.getByText('Página 2 de 2')).toBeVisible()
  await expect(cartoes(page, new RegExp(`Saída de teste ${S}`))).toHaveCount(
    QUANTIDADE_DE_SAIDAS - POR_PAGINA,
  )
  await expect(
    page.getByRole('button', { name: 'Próxima página' }),
  ).toBeDisabled()
  await ver(page, info, 'saidas: pagina 2')

  await page.getByRole('button', { name: 'Página anterior' }).click()
  await expect(page.getByText('Página 1 de 2')).toBeVisible()
  expect(vigia.problemas()).toEqual([])
})

test('Entradas: só as a receber; mês sem lançamento diz que não há; busca por texto acha um título só', async ({
  page,
}, info) => {
  const vigia = vigiar(page)
  await entrar(page, 'tesoureiro')
  await irParaAPaginaDoFinanceiro(page, 'Entradas')
  await expect(
    page.getByRole('heading', { name: 'Entradas', level: 1 }),
  ).toBeVisible()

  await irParaOMes(page, MES_ENTRADAS)
  await buscarNaTela(page, `Entrada de teste ${S}`)
  await expect(resumo(page, QUANTIDADE_DE_ENTRADAS)).toBeVisible()
  await expect(cartoes(page, new RegExp(`Entrada de teste ${S}`))).toHaveCount(
    QUANTIDADE_DE_ENTRADAS,
  )
  // nenhuma saída aparece na página das entradas
  await expect(cartoes(page, /Saída de teste/)).toHaveCount(0)
  await ver(page, info, 'entradas: junho de 2088')

  // a seta volta um mês (junho → maio de 2088), e a busca continua
  await seletorDoMes(page).getByRole('button', { name: 'Mês anterior' }).click()
  await expect(seletorDoMes(page)).toContainText(nomeDoMes(MES_SAIDAS))
  await expect(resumo(page, 0)).toBeVisible()
  await expect(page.getByText('Nenhum título encontrado.')).toBeVisible()
  await ver(page, info, 'entradas: mes so com saidas nao tem entrada')

  await seletorDoMes(page).getByRole('button', { name: 'Próximo mês' }).click()
  await expect(seletorDoMes(page)).toContainText(nomeDoMes(MES_ENTRADAS))
  await page
    .getByLabel('Buscar por descrição, nome ou fornecedor')
    .fill(descricaoEntrada(2))
  await expect(resumo(page, 1)).toBeVisible()
  await expect(cartoes(page, new RegExp(descricaoEntrada(2)))).toHaveCount(1)
  expect(vigia.problemas()).toEqual([])
})

test('Todos os títulos: tipo, situação e categoria combinam; "Todo o período" tira o mês; os filtros ficam no endereço', async ({
  page,
}, info) => {
  const vigia = vigiar(page)
  await entrar(page, 'tesoureiro')
  await page.goto(
    `/financeiro/titulos?mes=${MES_SAIDAS}&busca=${encodeURIComponent(`Saída de teste ${S}`)}`,
  )
  await expect(resumo(page, QUANTIDADE_DE_SAIDAS)).toBeVisible()

  await page.getByLabel('Tipo', { exact: true }).selectOption('A Receber')
  await expect(resumo(page, 0)).toBeVisible()
  await page.getByLabel('Tipo', { exact: true }).selectOption('A Pagar')
  await expect(resumo(page, QUANTIDADE_DE_SAIDAS)).toBeVisible()
  await page.getByLabel('Situação').selectOption('Pago')
  await expect(resumo(page, 0)).toBeVisible()
  await page.getByLabel('Situação').selectOption('Pendente')
  await expect(resumo(page, QUANTIDADE_DE_SAIDAS)).toBeVisible()
  // o endereço guarda o que foi escolhido (dá para mandar o link)
  await expect(page).toHaveURL(new RegExp(`mes=${MES_SAIDAS}`))
  await expect(page).toHaveURL(/tipo=A\+Pagar|tipo=A%20Pagar/)
  await expect(page).toHaveURL(/status=Pendente/)

  await page.getByRole('button', { name: 'Todo o período' }).click()
  await expect(seletorDoMes(page)).toHaveCount(0)
  await expect(
    page.getByRole('button', { name: 'Voltar ao mês atual' }),
  ).toBeVisible()
  await expect(page).toHaveURL(/periodo=todos/)
  // na lista de todo o período o vencimento vem com o ano
  await expect(
    cartoes(page, new RegExp(descricaoSaida(1))).first(),
  ).toContainText(/\/2088/)
  await ver(page, info, 'todo o periodo: o mes sai do filtro')
  await page.getByRole('button', { name: 'Voltar ao mês atual' }).click()
  await expect(seletorDoMes(page)).toBeVisible()
  expect(vigia.problemas()).toEqual([])
})

test('quem não tem o Financeiro (Secretário) é barrado nas páginas de Entradas e de Saídas', async ({
  page,
}) => {
  await entrar(page, 'secretario')
  for (const rota of [
    '/financeiro/entradas',
    '/financeiro/saidas',
    '/financeiro/titulos',
  ]) {
    await page.goto(rota)
    await expect(
      page.getByRole('heading', { name: 'Acesso negado' }),
    ).toBeVisible()
  }
})
