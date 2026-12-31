import { expect, test, type Page } from '@playwright/test'

import { isolarDaProducao } from './apoio'

// v9.6v - o `color-scheme` diz ao navegador em que tema a tela está: é por ele que o calendário, a lista de escolha, o botão de arquivo e as barras de rolagem
// (que o navegador desenha) saem no escuro quando o painel está no escuro. Só um navegador de verdade calcula isso (o jsdom dos testes de componente não).

const esquema = (page: Page) =>
  page.evaluate(() => getComputedStyle(document.documentElement).colorScheme)

const json = (body: unknown, status = 200) => ({
  status,
  contentType: 'application/json',
  body: JSON.stringify(body),
})

async function abrirEntrada(page: Page) {
  await page.goto('/login')
  await expect(
    page.getByRole('heading', { name: 'Entrar no painel' }),
  ).toBeVisible()
}

test.beforeEach(async ({ page }) => {
  await isolarDaProducao(page)
  await page.route('**/auth/refresh', (rota) => rota.fulfill(json({}, 401)))
})

test('sem escolha, os campos do navegador seguem o aparelho, até quando ele muda com a tela aberta', async ({
  page,
}) => {
  await page.emulateMedia({ colorScheme: 'dark' })
  await abrirEntrada(page)
  expect(await esquema(page)).toBe('dark')
  // no papel, sempre claro
  await page.emulateMedia({ media: 'print' })
  expect(await esquema(page)).toBe('light')
  await page.emulateMedia({ media: 'screen' })
  expect(await esquema(page)).toBe('dark')

  await page.emulateMedia({ colorScheme: 'light' })
  await expect.poll(() => esquema(page)).toBe('light')
})

test('a escolha feita na tela vale por cima do aparelho, sem recarregar e também depois de recarregar', async ({
  page,
}) => {
  await page.route('**/auth/me', (rota) =>
    rota.fulfill(
      json({
        id_usuario: 1,
        id_associado: 1,
        nome_completo: 'Maria de Teste',
        email: 'maria@example.org',
        nivel: 'Associado',
        mfa_ativado: true,
        mfa_obrigatorio: false,
        mfa_pendente: false,
        permissoes: ['associados'],
      }),
    ),
  )
  await page.route('**/auth/login', (rota) =>
    rota.fulfill(
      json({
        access_token: 'token-de-teste',
        token_type: 'bearer',
        expires_in_minutos: 45,
        requer_mfa: false,
      }),
    ),
  )
  await page.emulateMedia({ colorScheme: 'light' })
  await abrirEntrada(page)
  await page.getByLabel('CPF').fill('529.982.247-25')
  await page.getByLabel('Senha').fill('senha-de-mentira')
  await page.getByRole('button', { name: 'Entrar', exact: true }).click()

  await page.getByRole('button', { name: 'Ativar modo escuro' }).click()
  await expect.poll(() => esquema(page)).toBe('dark')
  await page.getByRole('button', { name: 'Ativar modo claro' }).click()
  await expect.poll(() => esquema(page)).toBe('light')

  await page.getByRole('button', { name: 'Ativar modo escuro' }).click()
  await page.reload()
  await abrirEntrada(page)
  expect(await esquema(page)).toBe('dark')
})
