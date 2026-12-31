import { devices, expect, test, type Page } from '@playwright/test'

import { isolarDaProducao } from './apoio'

// v9.6d — "Novo título" no celular é passo a passo (O que é → Valor e de quem → Já foi recebido?). O "Continuar" só anda um passo: nada vai ao
// servidor antes do último botão, qualquer que seja o jeito de apertar (clique, toque, Enter ou dois toques seguidos). Só um navegador de verdade prova
// isto: quem decide se um botão envia o formulário é ele, no fim do clique (o jsdom dos testes de unidade não reproduz). API simulada, dados inventados.
const { userAgent, viewport, deviceScaleFactor, isMobile, hasTouch } =
  devices['Pixel 7']
test.use({
  userAgent,
  viewport,
  deviceScaleFactor,
  isMobile,
  hasTouch,
  locale: 'pt-BR',
  timezoneId: 'America/Belem',
})

const json = (corpo: unknown, status = 200) => ({
  status,
  contentType: 'application/json',
  body: JSON.stringify(corpo),
})

const conta = (
  id_conta: number,
  codigo_contabil: string,
  descricao_conta: string,
  tipo: string,
) => ({
  id_conta,
  codigo_contabil,
  descricao_conta,
  tipo,
  codigo_contabil_pai: null,
  sintetica: false,
})

/** Os pedidos que gravam (tudo que não é leitura), na ordem em que saíram do navegador. */
async function abrirNovaEntrada(page: Page) {
  const envios: { caminho: string; corpo: Record<string, unknown> }[] = []
  await isolarDaProducao(page)
  await page.route('**/auth/refresh', (rota) =>
    rota.fulfill(
      json({
        access_token: 'token-de-teste',
        token_type: 'bearer',
        expires_in_minutos: 45,
        requer_mfa: false,
      }),
    ),
  )
  await page.route('**/auth/me', (rota) =>
    rota.fulfill(
      json({
        id_usuario: 1,
        id_associado: 1,
        nome_completo: 'Ana de Teste',
        email: 'ana@example.org',
        nivel: 'Tesoureiro',
        mfa_ativado: true,
        mfa_obrigatorio: false,
        mfa_pendente: false,
        permissoes: ['financeiro'],
      }),
    ),
  )
  await page.route(/\/plano-contas\/?(\?|$)/, (rota) =>
    rota.fulfill(
      json([
        conta(1, '4.1.1', 'Doações', 'Receita'),
        conta(3, '1.1.1', 'Banco do Brasil', 'Ativo'),
      ]),
    ),
  )
  await page.route(
    /\/(centros-custo|fornecedores)\/?(\?|$)|busca-simples/,
    (rota) => rota.fulfill(json([])),
  )
  await page.route(/\/api\/(titulos|entradas\/registrar)\/?(\?|$)/, (rota) => {
    const pedido = rota.request()
    if (pedido.method() !== 'POST') return rota.fulfill(json([]))
    envios.push({
      caminho: new URL(pedido.url()).pathname,
      corpo: pedido.postDataJSON() as Record<string, unknown>,
    })
    return rota.fulfill(
      json({ mensagem: 'ok', id_titulo: 77, numero_sequencial: 1 }),
    )
  })

  await page.goto('/financeiro/titulos/novo?tipo=entrada')
  await expect(
    page.getByRole('heading', { name: /^Passo 1 de 3/ }),
  ).toBeVisible()
  await page.getByLabel('Descrição *').fill('Oferta de teste do celular')
  await page.getByLabel(/^Categoria/).selectOption({ label: '4.1.1 — Doações' })
  return envios
}

async function chegarAoFimDoPasso2(page: Page) {
  await page.getByRole('button', { name: 'Continuar' }).click()
  await expect(
    page.getByRole('heading', { name: /^Passo 2 de 3/ }),
  ).toBeVisible()
  await page.getByLabel('Valor (R$) *').fill('30,00')
  await page.getByLabel('Vencimento *').fill('2061-03-10')
}

const passo3 = (page: Page) =>
  page.getByRole('heading', { name: /^Passo 3 de 3 · Já foi recebido\?/ })

const jeitos: Record<string, (page: Page) => Promise<void>> = {
  clique: (page) => page.getByRole('button', { name: 'Continuar' }).click(),
  toque: (page) => page.getByRole('button', { name: 'Continuar' }).tap(),
  Enter: (page) =>
    page.getByRole('button', { name: 'Continuar' }).press('Enter'),
}

for (const [nome, apertar] of Object.entries(jeitos)) {
  test(`"Continuar" do passo 2 (${nome}) só mostra a pergunta "Já foi recebido?" e não envia nada`, async ({
    page,
  }) => {
    const envios = await abrirNovaEntrada(page)
    await chegarAoFimDoPasso2(page)
    await apertar(page)
    await expect(passo3(page)).toBeVisible()
    // o envio indevido saía logo depois do clique: um tempo parado, sem tocar em mais nada
    await page.waitForTimeout(1500)
    expect(envios).toEqual([])
    await expect(passo3(page)).toBeVisible()

    // e a resposta da pessoa vale: "Sim, já entrou" lança e dá a baixa de uma vez, num envio só
    await page.getByText('Sim, já entrou').click()
    await page.getByLabel('Forma de pagamento *').selectOption('Pix')
    await page.getByLabel('Conta que recebeu *').selectOption('3')
    await page.getByRole('button', { name: 'Registrar entrada' }).click()
    await expect(page).toHaveURL(/\/financeiro\/titulos\/77$/)
    expect(envios.map((e) => e.caminho)).toEqual(['/api/entradas/registrar'])
    expect(envios[0]!.corpo).toMatchObject({
      descricao: 'Oferta de teste do celular',
      valor: '30.00',
      forma_pagamento: 'Pix',
    })
  })
}

// o segundo toque cai no lugar onde estava o "Continuar" (lá nasce o botão de criar): sem a resposta da pessoa ele não cria nada, demore quanto demorar
for (const espera of [100, 500, 1000, 2000]) {
  test(`um segundo toque ${espera} ms depois do "Continuar" do passo 2 não cria o título`, async ({
    page,
  }) => {
    const envios = await abrirNovaEntrada(page)
    await chegarAoFimDoPasso2(page)
    const caixa = (await page
      .getByRole('button', { name: 'Continuar' })
      .boundingBox())!
    const [x, y] = [caixa.x + caixa.width / 2, caixa.y + caixa.height / 2]
    await page.touchscreen.tap(x, y)
    await page.waitForTimeout(espera)
    await page.touchscreen.tap(x, y)
    await expect(passo3(page)).toBeVisible()
    await page.waitForTimeout(1500)
    expect(envios).toEqual([])
    await expect(passo3(page)).toBeVisible()

    const resposta = page.getByRole('radiogroup', { name: 'Já foi recebido?' })
    await expect(resposta.getByRole('radio', { checked: true })).toHaveCount(0)
    const criar = page.getByRole('button', { name: 'Criar título' })
    await expect(criar).toBeDisabled()

    // só com a resposta o botão funciona, e cria uma vez
    await resposta.getByText('Não, vai vencer').tap()
    await criar.tap()
    await expect(page).toHaveURL(/\/financeiro\/titulos\/77$/)
    expect(envios.map((e) => e.caminho)).toEqual(['/api/titulos/'])
  })
}

test('voltar e continuar de novo pergunta outra vez "Já foi recebido?"', async ({
  page,
}) => {
  const envios = await abrirNovaEntrada(page)
  await chegarAoFimDoPasso2(page)
  await page.getByRole('button', { name: 'Continuar' }).tap()
  await page.getByText('Não, vai vencer').tap()
  await page.getByRole('button', { name: 'Voltar' }).tap()
  await page.getByRole('button', { name: 'Continuar' }).tap()
  await expect(passo3(page)).toBeVisible()
  await expect(page.getByRole('radio', { checked: true })).toHaveCount(0)
  await expect(
    page.getByRole('button', { name: 'Criar título' }),
  ).toBeDisabled()
  expect(envios).toEqual([])
})

test('Enter num campo do passo 1 ou 2 continua, mesmo com tudo já preenchido', async ({
  page,
}) => {
  const envios = await abrirNovaEntrada(page)
  await chegarAoFimDoPasso2(page)
  await page.getByLabel('Valor (R$) *').press('Enter')
  await expect(passo3(page)).toBeVisible()
  await page.getByRole('button', { name: 'Voltar' }).click()
  await page.getByRole('button', { name: 'Voltar' }).click()
  await page.getByLabel('Descrição *').press('Enter')
  await expect(
    page.getByRole('heading', { name: /^Passo 2 de 3/ }),
  ).toBeVisible()
  await page.waitForTimeout(500)
  expect(envios).toEqual([])
})
