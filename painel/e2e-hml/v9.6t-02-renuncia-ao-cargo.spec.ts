import { expect, test, type Locator, type Page } from '@playwright/test'

import {
  API_HML,
  autorizacaoDaSessao,
  diasDaSegundaPessoa,
  entrar,
  exigirHomologacao,
  RODADA,
  sair,
  senhaDe,
  ver,
  vigiar,
  type Papel,
} from './apoio'

// v9.6t - A RENÚNCIA AO PRÓPRIO CARGO (resposta do Presidente, 30/12/2026), pela tela da homologação:
//  1. um Conselheiro Fiscal renuncia em Meu perfil > Meus cargos: sem os avisos lidos não sai; feito, ele fica sem o cargo,
//     o 1º Secretário recebe o aviso no sino (sem o texto) e lê a declaração em Mandatos; o Vice-Presidente não lê;
//  2. a Presidente pede a renúncia, continua Presidente (a troca espera a segunda pessoa) e desiste; o texto some.
// No fim o Conselheiro volta ao cargo, com posse no dia da rodada: os três do Conselho são usados pelos roteiros da auditoria financeira.
test.describe.configure({ mode: 'serial' })
test.beforeAll(async ({ browser }) => {
  exigirHomologacao()
  await diasDaSegundaPessoa(browser, 0)
})
test.setTimeout(300_000)

const CONSELHEIRO = 'João Pedro Teixeira'
const TEXTO = `Texto de teste da renúncia ${RODADA}`

type Mandato = {
  id_mandato: number
  id_associado: number
  cargo_codigo: string
}

let conselheiro: Mandato | null = null

async function pedir(
  page: Page,
  autorizacao: string,
  metodo: 'GET' | 'POST',
  rota: string,
  corpo?: unknown,
) {
  const r = await page.request.fetch(`${API_HML}${rota}`, {
    method: metodo,
    headers: { Authorization: autorizacao },
    data: corpo,
  })
  return { status: r.status(), corpo: await r.json().catch(() => null) }
}

async function entrarComo(page: Page, papel: Papel): Promise<string> {
  await entrar(page, papel)
  return autorizacaoDaSessao(page, '/perfil?parte=cargos')
}

async function vigentesDe(
  page: Page,
  autorizacao: string,
  idAssociado: number,
): Promise<Mandato[]> {
  const { corpo } = await pedir(
    page,
    autorizacao,
    'GET',
    `/api/mandatos/?apenas_vigentes=true&id_associado=${idAssociado}`,
  )
  return corpo as Mandato[]
}

const meusCargos = (page: Page): Locator =>
  page.getByRole('region', { name: 'Meus cargos' })

async function preencherARenuncia(page: Page): Promise<Locator> {
  await meusCargos(page)
    .getByRole('button', { name: 'Renunciar ao cargo' })
    .click()
  const dialogo = page.getByRole('alertdialog')
  await dialogo.getByLabel('Por que você renuncia').fill(TEXTO)
  return dialogo
}

test.afterAll(({ browser }) => diasDaSegundaPessoa(browser, 30))

test.afterAll(async ({ browser }) => {
  if (!conselheiro) return
  const contexto = await browser.newContext({
    baseURL: process.env.HML_PAINEL_URL ?? 'https://hml-painel.asaf.org.br',
    locale: 'pt-BR',
    timezoneId: 'America/Belem',
  })
  try {
    const page = await contexto.newPage()
    const autorizacao = await entrarComo(page, 'secretario')
    if ((await vigentesDe(page, autorizacao, conselheiro.id_associado)).length)
      return
    const { status, corpo } = await pedir(
      page,
      autorizacao,
      'POST',
      '/api/mandatos/',
      {
        id_associado: conselheiro.id_associado,
        orgao_codigo: 'CONSELHO_FISCAL',
        cargo_codigo: conselheiro.cargo_codigo,
        data_inicio: new Intl.DateTimeFormat('en-CA', {
          timeZone: 'America/Belem',
        }).format(new Date()),
        data_fim_previsto: '2030-01-15',
      },
    )
    expect(status, JSON.stringify(corpo)).toBe(200)
  } finally {
    await contexto.close()
  }
})

test('o Conselheiro renuncia com o motivo, os avisos lidos e a senha; o 1º Secretário é avisado e lê o texto; o Vice, não', async ({
  page,
}, info) => {
  const vigia = vigiar(page)
  let autorizacao = await entrarComo(page, 'conselheiro_3')
  const { corpo: eu } = await pedir(page, autorizacao, 'GET', '/auth/me')
  const [meu] = await vigentesDe(
    page,
    autorizacao,
    (eu as { id_associado: number }).id_associado,
  )
  conselheiro = meu!

  const dialogo = await preencherARenuncia(page)
  await dialogo.getByLabel('A sua senha').fill(senhaDe('conselheiro_3'))
  await ver(page, info, 'renunciar ao cargo: os avisos')
  await dialogo.getByRole('button', { name: 'Renunciar ao cargo' }).click()
  await expect(
    dialogo.getByText('Marque que você leu os avisos.'),
  ).toBeVisible()
  await dialogo.getByLabel('Li os avisos acima').check()
  await dialogo.getByRole('button', { name: 'Renunciar ao cargo' }).click()
  await expect(
    page.getByRole('status').filter({ hasText: 'você deixou o cargo' }),
  ).toBeVisible()
  await expect(
    meusCargos(page).getByText('Você não ocupa nenhum cargo agora.'),
  ).toBeVisible()
  await ver(page, info, 'renuncia registrada')
  await sair(page)

  autorizacao = await entrarComo(page, 'secretario')
  const { corpo: sino } = await pedir(
    page,
    autorizacao,
    'GET',
    '/api/minhas-notificacoes/',
  )
  expect(JSON.stringify(sino)).toContain(CONSELHEIRO)
  expect(JSON.stringify(sino)).not.toContain(TEXTO)
  await page.goto('/governanca/mandatos')
  await page.getByLabel('Só vigentes').uncheck()
  await page
    .locator('div.rounded-md')
    .filter({ hasText: CONSELHEIRO })
    .getByRole('button', { name: 'Ler a declaração de renúncia' })
    .first()
    .click()
  await expect(
    page.getByText(/Texto de teste da renúncia/).first(),
  ).toBeVisible()
  // o banco de teste guarda as rodadas anteriores: a desta é conferida pelo número do mandato
  const declaracao = `/api/mandatos/${conselheiro.id_mandato}/declaracao-de-renuncia`
  const { corpo: lidaPelo1o } = await pedir(
    page,
    autorizacao,
    'GET',
    declaracao,
  )
  expect(lidaPelo1o).toEqual({ declaracao: TEXTO })
  await ver(page, info, 'o 1o secretario le a declaracao')
  await sair(page)

  autorizacao = await entrarComo(page, 'vice_presidente')
  const lida = await pedir(page, autorizacao, 'GET', declaracao)
  expect(lida.status).toBe(403)
  expect(vigia.problemas()).toEqual([])
})

test('a Presidente pede a renúncia, continua no cargo até a segunda pessoa confirmar e pode desistir', async ({
  page,
}, info) => {
  const vigia = vigiar(page)
  const autorizacao = await entrarComo(page, 'cargo_presidente')
  const { corpo: eu } = await pedir(page, autorizacao, 'GET', '/auth/me')
  const minhaFicha = (eu as { id_associado: number }).id_associado
  const [antes] = await vigentesDe(page, autorizacao, minhaFicha)

  const dialogo = await preencherARenuncia(page)
  await expect(
    dialogo.getByText(/Quem assume é .+, interinamente/),
  ).toBeVisible()
  await dialogo.getByLabel('Li os avisos acima').check()
  await dialogo.getByLabel('A sua senha').fill(senhaDe('cargo_presidente'))
  await dialogo.getByRole('button', { name: 'Pedir a renúncia' }).click()
  const troca = page.getByRole('region', {
    name: 'Troca do Presidente à espera',
  })
  await expect(troca).toBeVisible()
  await expect(
    troca.getByRole('button', { name: 'Confirmar a troca' }),
  ).toHaveCount(0)
  await ver(page, info, 'a renuncia da presidente espera a segunda pessoa')
  expect(await vigentesDe(page, autorizacao, minhaFicha)).toEqual([
    { ...antes, tem_declaracao_de_renuncia: true },
  ])

  await troca.getByRole('button', { name: 'Cancelar o pedido' }).click()
  await page
    .getByRole('alertdialog')
    .getByRole('button', { name: 'Cancelar o pedido' })
    .click()
  await expect(troca).toHaveCount(0)
  expect(await vigentesDe(page, autorizacao, minhaFicha)).toEqual([antes])
  expect(vigia.problemas()).toEqual([])
})
