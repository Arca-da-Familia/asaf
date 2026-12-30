import AxeBuilder from '@axe-core/playwright'
import { expect, test, type Page, type Response } from '@playwright/test'

import {
  abrirNoMenuDoModulo,
  API_HML,
  autorizacaoDaSessao,
  entrar,
  exigirHomologacao,
  menuDoModulo,
  ver,
  vigiar,
} from './apoio'

// v9.6c - OS RELATÓRIOS DO FINANCEIRO COMO PAINEL DE GRÁFICOS E O MODO APRESENTAÇÃO, no desenho escolhido pelo Presidente (rodada 7b: `fin-relatorios`
// "Painel de gráficos com filtros e 'Personalizar'", no celular "Assuntos que abrem e fecham"; `fin-apresentar` "Um gráfico por vez, como slides").
// Pelas telas da homologação:
//  1. o Tesoureiro: o painel (os 4 números batendo com GET /api/financeiro/painel, os 4 gráficos do padrão), os filtros pedindo ao servidor só aquela
//     parte, "Ver a tabela" levando ao relatório completo com o mesmo período e os mesmos filtros (e os mesmos números), o "Personalizar" (só desta
//     vez) e o Modo apresentação: um assunto por tela, setas do teclado, os pontos, o atraso só em números por tempo de atraso e o Esc saindo. No
//     tamanho do notebook (1280x800 e 1366x768), nada rola de lado e os quatro assuntos cabem na janela; no papel não vão o menu nem a barra do alto;
//  2. o Conselho Fiscal (só audita): o mesmo painel, as tabelas e a apresentação; quem não tem o Financeiro (a Secretária) é recusado na tela e na rota;
//  3. no celular: os relatórios do desenho abrem e fecham, os gráficos ficam a um toque, nada rola de lado e a apresentação explica que é para o
//     notebook.
// Nada é gravado: o robô só lê e navega (a leitura dos relatórios não vai para a Auditoria; quem abre a Auditoria geral é só o Presidente).
test.describe.configure({ mode: 'serial' })
test.beforeAll(() => exigirHomologacao())

const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']
const ROTA_DO_PAINEL = '/api/financeiro/painel'
const GRAFICOS_DO_PADRAO = [
  'Entradas e saídas por mês',
  'Para onde foi o dinheiro',
  'Atraso por tempo',
  'Projetos · saldo',
]

type PainelFinanceiro = {
  hoje: string
  periodo: { de: string; ate: string; meses: number }
  filtros_disponiveis: {
    contas_financeiras: { id: number; nome: string }[]
    centros_de_custo: { id: number; nome: string }[]
  }
  numeros: {
    saldo: number
    entrou: number
    saiu: number
    resultado: number
    em_atraso: { valor: number; associados: number; titulos: number }
  }
  por_mes: { mes: string }[]
  despesas_por_categoria: { nome: string; valor: number }[]
  atraso_por_faixa: { faixa: string; associados: number; valor: number }[]
}

const REAIS = new Intl.NumberFormat('pt-BR', {
  style: 'currency',
  currency: 'BRL',
})

/** O valor em reais como a tela escreve, com qualquer espaço (o Intl põe o espaço inseparável depois do "R$"). */
function emReais(valor: number): RegExp {
  const texto = REAIS.format(valor)
    .replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
    .replace(/\s/g, '\\s')
  return new RegExp(texto)
}

/** Quantos meses do mês inicial ao final, contando os dois ("2026-06" a "2026-11" = 6). */
function mesesDoPeriodo(de: string, ate: string): number {
  const [a1, m1] = de.split('-').map(Number) as [number, number]
  const [a2, m2] = ate.split('-').map(Number) as [number, number]
  return (a2 - a1) * 12 + (m2 - m1) + 1
}

const doPainel = (page: Page, condicao?: (url: URL) => boolean) =>
  page.waitForResponse((r) => {
    const url = new URL(r.url())
    return (
      url.pathname === ROTA_DO_PAINEL &&
      r.status() === 200 &&
      (condicao ? condicao(url) : true)
    )
  })

async function lerPainel(resposta: Response): Promise<PainelFinanceiro> {
  return (await resposta.json()) as PainelFinanceiro
}

/** O servidor só devolve somas e contagens: nenhum nome, CPF, e-mail ou telefone de associado. */
function semDadoPessoal(dados: PainelFinanceiro) {
  const texto = JSON.stringify(dados)
  for (const chave of [
    'nome_completo',
    'cpf',
    'email',
    'telefone',
    'id_associado',
  ])
    expect(texto, `o painel não traz "${chave}"`).not.toContain(`"${chave}"`)
  for (const faixa of dados.atraso_por_faixa)
    expect(Object.keys(faixa).sort()).toEqual(['associados', 'faixa', 'valor'])
}

async function semRolagemLateral(page: Page, onde: string) {
  const larguras = await page.evaluate(() => ({
    pagina: document.documentElement.scrollWidth,
    tela: window.innerWidth,
  }))
  expect(
    larguras.pagina,
    `${onde}: nada passa da largura da tela`,
  ).toBeLessThanOrEqual(larguras.tela)
}

/** Na apresentação, a página não rola e "Anterior", os pontos e "Próximo" ficam dentro da janela. */
async function cabeNaJanela(page: Page, onde: string) {
  const medidas = await page.evaluate(() => {
    const assunto = document.querySelector('[aria-roledescription="assunto"]')!
    return {
      pagina: document.documentElement.scrollHeight,
      janela: window.innerHeight,
      sobraNoCartao: assunto.scrollHeight - assunto.clientHeight,
    }
  })
  expect(medidas.pagina, `${onde}: a página não rola`).toBeLessThanOrEqual(
    medidas.janela,
  )
  expect(
    medidas.sobraNoCartao,
    `${onde}: o assunto cabe inteiro no cartão`,
  ).toBeLessThanOrEqual(1)
  await expect(
    page.getByRole('navigation', { name: 'Assuntos da apresentação' }),
    onde,
  ).toBeInViewport({ ratio: 1 })
}

async function semViolacoesDoAxe(page: Page, onde: string) {
  // as cores do menu mudam com uma transição curta (150 ms) ao trocar de tela: o contraste é medido depois dela
  await page.waitForTimeout(400)
  const { violations } = await new AxeBuilder({ page }).withTags(TAGS).analyze()
  expect(
    violations.map(
      (v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`,
    ),
    `${onde}: sem violações do axe (WCAG 2.2 AA)`,
  ).toEqual([])
}

const titulosDosGraficos = (page: Page) =>
  page.locator('main section h2').allTextContents()

async function conferirNumeros(page: Page, dados: PainelFinanceiro) {
  const numeros = page.getByRole('region', { name: 'Números principais' })
  await expect(numeros).toBeVisible()
  const n = dados.numeros
  await expect(numeros).toContainText(emReais(n.entrou))
  await expect(numeros).toContainText(emReais(n.saiu))
  await expect(numeros).toContainText(emReais(Math.abs(n.resultado)))
  await expect(numeros).toContainText(n.resultado >= 0 ? 'Sobrou' : 'Faltou')
  await expect(numeros).toContainText(emReais(n.em_atraso.valor))
  await expect(numeros).toContainText(
    n.em_atraso.associados === 0
      ? 'nenhum associado'
      : `${n.em_atraso.associados} associado`,
  )
  await expect(numeros).toContainText(emReais(n.saldo))
}

test('1. o Tesoureiro: o painel, os filtros, "Ver a tabela", o Personalizar e o Modo apresentação', async ({
  page,
}, info) => {
  test.setTimeout(300_000)
  const vigia = vigiar(page)
  await entrar(page, 'tesoureiro')
  await page.goto('/financeiro')
  const primeira = doPainel(page)
  await abrirNoMenuDoModulo(page, 'Relatórios', 'Relatórios')
  const dados = await lerPainel(await primeira)
  await expect(page).toHaveURL(/\/financeiro\/relatorios$/)
  await expect(
    page.getByRole('heading', { name: 'Relatórios', level: 1 }),
  ).toBeVisible()
  // o padrão: os últimos 6 meses
  expect(mesesDoPeriodo(dados.periodo.de, dados.periodo.ate)).toBe(6)
  semDadoPessoal(dados)
  await conferirNumeros(page, dados)
  expect(await titulosDosGraficos(page)).toEqual(GRAFICOS_DO_PADRAO)
  // nada de gerar relatório aqui (o gerador é a v9.6n) nem de exportar arquivo; só imprimir o painel
  await expect(
    page.getByRole('button', {
      name: /gerar|exportar|baixar|pdf|csv|planilha/i,
    }),
  ).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Imprimir' })).toBeVisible()
  await semViolacoesDoAxe(page, 'painel dos Relatórios')
  await ver(page, info, 'relatorios: o painel de graficos do Tesoureiro')

  // os filtros pedem ao servidor só aquela parte
  const doze = doPainel(
    page,
    (u) =>
      mesesDoPeriodo(
        u.searchParams.get('de') ?? '',
        u.searchParams.get('ate') ?? '',
      ) === 12,
  )
  await page.getByLabel('Período').selectOption({ label: 'Últimos 12 meses' })
  await conferirNumeros(page, await lerPainel(await doze))
  await expect(page).toHaveURL(/periodo=12/)
  // sem conta ou sem destinação na homologação, o roteiro reprova: pular em silêncio deixaria os filtros sem conferência
  const conta = dados.filtros_disponiveis.contas_financeiras[0]!
  expect(conta, 'a homologação tem uma conta financeira').toBeTruthy()
  const daConta = doPainel(
    page,
    (u) => u.searchParams.get('id_conta_financeira') === String(conta.id),
  )
  await page.getByLabel('Conta financeira').selectOption(String(conta.id))
  const soDaConta = await lerPainel(await daConta)
  await conferirNumeros(page, soDaConta)
  await ver(page, info, 'relatorios: 12 meses de uma conta')
  const centro = dados.filtros_disponiveis.centros_de_custo[0]!
  expect(centro, 'a homologação tem uma destinação').toBeTruthy()
  const doCentro = doPainel(
    page,
    (u) => u.searchParams.get('id_centro_custo') === String(centro.id),
  )
  await page.getByLabel('Destinação').selectOption(String(centro.id))
  const soDoCentro = await lerPainel(await doCentro)
  await conferirNumeros(page, soDoCentro)
  // a tabela do gráfico leva os mesmos filtros e soma o mesmo que ele
  const daTabela = page.waitForResponse(
    (r) =>
      new URL(r.url()).pathname === '/api/relatorios/receitas-despesas' &&
      r.status() === 200,
  )
  await page
    .getByRole('link', { name: 'Ver a tabela: Entradas e saídas por mês' })
    .click()
  const resposta = await daTabela
  expect(new URL(resposta.url()).searchParams.get('id_centro_custo')).toBe(
    String(centro.id),
  )
  const linhas = (await resposta.json()) as {
    tipo: string
    valor_periodo: number
  }[]
  const somar = (tipo: string) =>
    linhas
      .filter((l) => l.tipo === tipo)
      .reduce((s, l) => s + l.valor_periodo, 0)
  expect(somar('Receita')).toBeCloseTo(soDoCentro.numeros.entrou, 2)
  expect(somar('Despesa')).toBeCloseTo(soDoCentro.numeros.saiu, 2)
  await expect(page.getByText(/^Só os lançamentos de/)).toBeVisible()
  await ver(page, info, 'relatorios: a tabela com os filtros do grafico')
  await page.goBack()
  await conferirNumeros(page, soDoCentro)
  await page.getByRole('button', { name: 'Limpar filtros' }).first().click()
  await expect(page).toHaveURL(/\/financeiro\/relatorios$/)
  await conferirNumeros(page, dados)

  // "Ver a tabela" leva ao relatório completo, com o mesmo período
  await page
    .getByRole('link', { name: 'Ver a tabela: Atraso por tempo' })
    .click()
  await expect(page).toHaveURL(
    /\/financeiro\/relatorios\/tabela\/inadimplencia\?de=\d{4}-\d{2}-01&ate=\d{4}-\d{2}-\d{2}/,
  )
  await expect(
    page.getByRole('heading', { name: 'Relatórios em tabela', level: 1 }),
  ).toBeVisible()
  await expect(
    page.getByRole('tab', { name: 'Inadimplência', selected: true }),
  ).toBeVisible()
  // no alto, os mesmos números do gráfico
  const porTempo = page.getByRole('table', { name: /^Atraso por tempo, hoje/ })
  await expect(porTempo).toContainText(emReais(dados.numeros.em_atraso.valor))
  for (const f of dados.atraso_por_faixa)
    await expect(
      porTempo.getByRole('row').filter({ hasText: f.faixa }),
    ).toContainText(emReais(f.valor))
  await ver(page, info, 'relatorios: a tabela da inadimplencia')
  await page.goBack()
  await expect(
    page.getByRole('region', { name: 'Números principais' }),
  ).toBeVisible()

  // Personalizar: liga o saldo só desta vez e volta ao padrão
  await page.getByRole('button', { name: 'Personalizar' }).click()
  const janela = page.getByRole('dialog', { name: 'Personalizar o painel' })
  await expect(janela).toBeVisible()
  await janela
    .getByRole('checkbox', { name: /Saldo no fim de cada mês/ })
    .check()
  await ver(page, info, 'relatorios: a janela do Personalizar')
  await janela.getByRole('button', { name: 'Usar só desta vez' }).click()
  await expect(
    page.getByRole('heading', { name: 'Saldo no fim de cada mês', level: 2 }),
  ).toBeVisible()
  await page.getByRole('button', { name: 'Voltar ao painel padrão' }).click()
  expect(await titulosDosGraficos(page)).toEqual(GRAFICOS_DO_PADRAO)

  // o Modo apresentação: um assunto por tela, sem o menu do painel
  const doMes = doPainel(
    page,
    (u) => u.searchParams.get('de') === u.searchParams.get('ate'),
  )
  await page.getByRole('button', { name: 'Apresentar' }).click()
  await expect(page).toHaveURL(/\/financeiro\/relatorios\/apresentar$/)
  const mes = await lerPainel(await doMes)
  semDadoPessoal(mes)
  await expect(
    page.getByRole('heading', { name: 'O mês em quatro números', level: 1 }),
  ).toBeVisible()
  await expect(page.getByText('1 de 4', { exact: true })).toBeVisible()
  await expect(page.getByText(/^Financeiro · /)).toBeVisible()
  await expect(
    page.getByText(/^Apresentado em \d{2}\/\d{2}\/\d{4}$/),
  ).toBeVisible()
  await expect(menuDoModulo(page)).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Abrir menu' })).toHaveCount(0)
  for (const valor of [
    mes.numeros.saldo,
    mes.numeros.entrou,
    mes.numeros.saiu,
    mes.numeros.em_atraso.valor,
  ])
    await expect(page.getByRole('main')).toContainText(emReais(valor))
  await semViolacoesDoAxe(page, 'Modo apresentação')
  await ver(page, info, 'apresentacao: o mes em numeros')
  await page.keyboard.press('ArrowRight')
  await expect(
    page.getByRole('heading', {
      name: 'Entradas e saídas, mês a mês',
      level: 1,
    }),
  ).toBeVisible()
  await ver(page, info, 'apresentacao: entradas e saidas em 6 meses')
  await page.keyboard.press('ArrowRight')
  await expect(
    page.getByRole('heading', {
      name: /^Para onde foi o dinheiro em /,
      level: 1,
    }),
  ).toBeVisible()
  await ver(page, info, 'apresentacao: para onde foi o dinheiro')
  await page.keyboard.press('End')
  await expect(
    page.getByRole('heading', {
      name: 'Quem está em atraso (só números)',
      level: 1,
    }),
  ).toBeVisible()
  // o atraso só em números, por tempo de atraso
  if (mes.numeros.em_atraso.associados > 0)
    for (const f of mes.atraso_por_faixa) {
      const linha = page
        .getByRole('main')
        .getByRole('listitem')
        .filter({ hasText: f.faixa })
      await expect(linha).toContainText(
        `${f.associados} ${f.associados === 1 ? 'associado' : 'associados'}`,
      )
      await expect(linha).toContainText(emReais(f.valor))
    }
  await expect(page.getByText('4 de 4', { exact: true })).toBeVisible()
  await ver(page, info, 'apresentacao: mensalidades em atraso')
  // os pontos levam a cada assunto
  await page.getByRole('button', { name: /^Assunto 2:/ }).click()
  await expect(
    page.getByRole('button', { name: /^Assunto 2:/ }),
  ).toHaveAttribute('aria-current', 'step')
  // Esc sai e volta aos Relatórios
  await page.keyboard.press('Escape')
  await expect(page).toHaveURL(/\/financeiro\/relatorios$/)
  await expect(
    page.getByRole('heading', { name: 'Relatórios', level: 1 }),
  ).toBeVisible()

  // no tamanho do notebook: nada rola de lado e os quatro assuntos cabem na janela
  for (const [width, height] of [
    [1280, 800],
    [1366, 768],
  ] as const) {
    const tamanho = `${width}x${height}`
    await page.setViewportSize({ width, height })
    await page.goto('/financeiro/relatorios')
    await expect(
      page.getByRole('region', { name: 'Números principais' }),
    ).toBeVisible()
    await semRolagemLateral(page, `Relatórios em ${tamanho}`)
    await page.goto('/financeiro/relatorios/apresentar')
    for (const assunto of [1, 2, 3, 4]) {
      await expect(
        page.getByText(`${assunto} de 4`, { exact: true }),
      ).toBeVisible()
      await expect(page.getByText('Carregando…')).toHaveCount(0)
      await cabeNaJanela(page, `assunto ${assunto} em ${tamanho}`)
      await page.keyboard.press('ArrowRight')
    }
  }

  // no papel, só a tela: sem a barra do alto (com o nome de quem está logado) e sem o menu
  await page.goto('/financeiro/relatorios')
  await expect(
    page.getByRole('region', { name: 'Números principais' }),
  ).toBeVisible()
  await expect(menuDoModulo(page)).toBeVisible()
  await page.emulateMedia({ media: 'print' })
  await expect(menuDoModulo(page)).toBeHidden()
  await expect(page.getByRole('button', { name: 'Sair' })).toBeHidden()
  await expect(
    page.getByRole('region', { name: 'Números principais' }),
  ).toBeVisible()
  await page.emulateMedia({ media: 'screen' })
  expect(vigia.problemas()).toEqual([])
})

test('2. o Conselho Fiscal lê o mesmo painel, as tabelas e a apresentação; quem não tem o Financeiro é recusado', async ({
  page,
}, info) => {
  test.setTimeout(240_000)
  const vigia = vigiar(page)
  await entrar(page, 'conselheiro')
  await page.goto('/financeiro')
  await expect(page).toHaveURL(/\/financeiro\/conselho-fiscal$/)
  const primeira = doPainel(page)
  await abrirNoMenuDoModulo(page, 'Relatórios', 'Relatórios')
  const dados = await lerPainel(await primeira)
  await conferirNumeros(page, dados)
  expect(await titulosDosGraficos(page)).toEqual(GRAFICOS_DO_PADRAO)
  await ver(page, info, 'relatorios: o painel do Conselho Fiscal')
  await page.getByRole('link', { name: 'Ver as tabelas' }).click()
  await expect(
    page.getByRole('heading', { name: 'Relatórios em tabela', level: 1 }),
  ).toBeVisible()
  await page.getByRole('tab', { name: 'Prestação de contas' }).click()
  await expect(
    page.getByRole('button', { name: 'Gerar nova versão' }),
  ).toHaveCount(0)
  await page.goto('/financeiro/relatorios/apresentar')
  await expect(
    page.getByRole('heading', { name: 'O mês em quatro números', level: 1 }),
  ).toBeVisible()
  await ver(page, info, 'apresentacao do Conselho Fiscal')

  // a rota: quem audita lê
  const cab = await autorizacaoDaSessao(page, '/financeiro/relatorios')
  const r = await page.request.get(`${API_HML}${ROTA_DO_PAINEL}`, {
    headers: { Authorization: cab },
  })
  expect(r.status()).toBe(200)
  semDadoPessoal((await r.json()) as PainelFinanceiro)
  expect(vigia.problemas()).toEqual([])
})

test('3. quem não tem o Financeiro (a Secretária) não abre os Relatórios nem a apresentação, e a rota o recusa', async ({
  page,
}) => {
  const vigia = vigiar(page)
  await entrar(page, 'secretario')
  for (const destino of [
    '/financeiro/relatorios',
    '/financeiro/relatorios/tabela/balancete',
    '/financeiro/relatorios/apresentar',
  ]) {
    await page.goto(destino)
    await expect(
      page.getByRole('heading', { name: 'Acesso negado' }),
      destino,
    ).toBeVisible()
  }
  const cab = await autorizacaoDaSessao(page, '/')
  const r = await page.request.get(`${API_HML}${ROTA_DO_PAINEL}`, {
    headers: { Authorization: cab },
  })
  expect(r.status()).toBe(403)
  expect(await r.text()).toContain('financeiro_auditar')
  expect(vigia.problemas()).toEqual([])
})

test.describe('no celular', () => {
  test.use({
    viewport: { width: 360, height: 740 },
    isMobile: true,
    hasTouch: true,
    deviceScaleFactor: 2,
  })

  test('os relatórios abrem e fecham, os gráficos ficam a um toque, nada rola de lado e a apresentação explica que é para o notebook', async ({
    page,
  }, info) => {
    const vigia = vigiar(page)
    await entrar(page, 'tesoureiro')
    const primeira = doPainel(page)
    await page.goto('/financeiro/relatorios')
    const dados = await lerPainel(await primeira)
    // as partes do desenho aprovado, só a primeira aberta
    expect(await titulosDosGraficos(page)).toEqual([
      'Receitas x despesas',
      'Balancete',
      'Inadimplência',
      'Padrões suspeitos',
      'Prestação de contas',
    ])
    const receitas = page.getByRole('region', { name: 'Receitas x despesas' })
    await expect(receitas).toContainText(emReais(dados.numeros.entrou))
    await expect(receitas).toContainText(emReais(dados.numeros.saiu))
    const doBalancete = page.waitForResponse(
      (r) =>
        new URL(r.url()).pathname === '/api/relatorios/balancete' &&
        r.status() === 200,
    )
    await page.getByRole('button', { name: 'Balancete' }).click()
    await doBalancete
    await expect(
      page.getByRole('list', { name: 'Contas do balancete' }),
    ).toBeVisible()
    await page.getByRole('button', { name: 'Inadimplência' }).click()
    await expect(
      page.getByRole('table', { name: /^Atraso por tempo, hoje/ }),
    ).toBeVisible()
    await page.getByRole('button', { name: 'Padrões suspeitos' }).click()
    await expect(page.getByLabel('Competência')).toBeVisible()
    await semRolagemLateral(page, 'Relatórios no celular')
    await semViolacoesDoAxe(page, 'Relatórios no celular')
    await ver(page, info, 'relatorios no celular: partes que abrem e fecham')

    // os números e os gráficos, a um toque
    await page.getByRole('link', { name: 'Gráficos' }).click()
    await expect(page).toHaveURL(/\?ver=graficos$/)
    await conferirNumeros(page, dados)
    const mes = page.getByRole('button', { name: 'Entradas e saídas por mês' })
    const despesas = page.getByRole('button', {
      name: 'Para onde foi o dinheiro',
    })
    await expect(mes).toHaveAttribute('aria-expanded', 'true')
    await expect(despesas).toHaveAttribute('aria-expanded', 'false')
    await despesas.click()
    await expect(despesas).toHaveAttribute('aria-expanded', 'true')
    await expect(
      page.getByRole('link', {
        name: 'Ver a tabela: Para onde foi o dinheiro',
      }),
    ).toBeVisible()
    // altura de toque
    expect(
      (
        await page
          .getByRole('link', { name: 'Ver a tabela: Para onde foi o dinheiro' })
          .boundingBox()
      )?.height,
    ).toBeGreaterThanOrEqual(44)
    // no celular, a apresentação não é oferecida
    await expect(page.getByRole('button', { name: 'Apresentar' })).toBeHidden()
    await semRolagemLateral(page, 'os gráficos no celular')
    await semViolacoesDoAxe(page, 'os gráficos no celular')
    await ver(page, info, 'relatorios no celular: os graficos')
    await page.goto('/financeiro/relatorios/apresentar')
    await expect(
      page.getByText(
        /O modo apresentação é para a tela do notebook ou do telão/,
      ),
    ).toBeVisible()
    await semRolagemLateral(page, 'apresentação no celular')
    await page.getByRole('link', { name: 'Voltar aos Relatórios' }).click()
    await expect(page).toHaveURL(/\/financeiro\/relatorios$/)
    expect(vigia.problemas()).toEqual([])
  })
})
