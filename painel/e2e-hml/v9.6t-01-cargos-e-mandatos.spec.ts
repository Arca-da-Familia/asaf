import { expect, test, type Locator, type Page } from '@playwright/test'

import {
  API_HML,
  diasDaSegundaPessoa,
  entrar,
  escolherPorTexto,
  exigirHomologacao,
  fotoDeTeste,
  RODADA,
  sair,
  senhaDe,
  ver,
  versaoDoTermo,
  vigiar,
  type Papel,
} from './apoio'

// v9.6t - CARGOS E MANDATOS (decisões do Presidente, 25/11/2026), pela tela e pela API da homologação:
//  1. só o Presidente e o 1º Secretário EM EXERCÍCIO registram e encerram mandato: o nível Presidente sem cargo, o Vice, o Tesoureiro e o Conselheiro
//     recebem a mesma recusa, para o mandato que existe e o que não existe, e a tela não mostra os botões a eles;
//  2. ninguém registra o próprio mandato;
//  3. a Presidência nunca fica vaga: encerrar o mandato do Presidente sem dizer quem assume é recusado e nada muda; com o 1º Vice, interino, no mesmo
//     ato, ela troca de mãos; a volta (a Ana Lúcia, eleita) usa o mesmo caminho e devolve o estado do começo. A troca é feita por duas pessoas (resposta
//     do Presidente, 30/12/2026): o 1º Secretário pede, nada muda, e o Tesoureiro confirma em Meu perfil > Meus cargos, com o login e a senha dele;
//  4. quem fica sem mandato perde a foto do site na hora: a da Ana Lúcia sai quando o Vice assume e o roteiro a repõe quando ela volta (o v5.7d-02
//     confere a foto dela).
// O segundo passo (MFA) de quem tem cargo não existe na homologação (decisão do Presidente, 05/10/2026): é provado pela suíte do servidor.
test.describe.configure({ mode: 'serial' })
test.beforeAll(async ({ browser }) => {
  exigirHomologacao()
  await diasDaSegundaPessoa(browser, 0)
})
test.setTimeout(300_000)

const PRESIDENTE = 'Ana Lúcia Ferreira'
const VICE = 'Bruno Carvalho Lima'
const RECUSA = /Só o Presidente ou o 1º Secretário em exercício/
const RECUSA_DO_PROPRIO = /Ninguém registra o próprio mandato/
const NAO_EXISTE = 987654321

type Mandato = {
  id_mandato: number
  id_associado: number
  orgao_codigo: string
  cargo_codigo: string
  vigente: boolean
}

let autorizacao = ''

/** Entra e guarda o cabeçalho de acesso que a própria tela usa, para os pedidos diretos à API de teste. */
async function entrarOuvindo(page: Page, papel: Papel): Promise<void> {
  autorizacao = ''
  page.on('request', (r) => {
    const cab = r.headers()['authorization']
    if (cab && r.url().startsWith(API_HML)) autorizacao = cab
  })
  await entrar(page, papel)
  await expect.poll(() => autorizacao, { timeout: 30_000 }).not.toBe('')
}

async function pedir(
  page: Page,
  metodo: 'GET' | 'POST',
  rota: string,
  corpo?: unknown,
): Promise<{ status: number; corpo: unknown }> {
  const r = await page.request.fetch(`${API_HML}${rota}`, {
    method: metodo,
    headers: { Authorization: autorizacao },
    data: corpo,
  })
  return { status: r.status(), corpo: await r.json().catch(() => null) }
}

async function oDoCargo(page: Page, cargo: string): Promise<Mandato> {
  const { corpo } = await pedir(
    page,
    'GET',
    '/api/mandatos/?apenas_vigentes=true&orgao_codigo=DIRETORIA_EXECUTIVA',
  )
  const dele = (corpo as Mandato[]).filter((m) => m.cargo_codigo === cargo)
  expect(dele, `um só titular vigente de ${cargo}`).toHaveLength(1)
  return dele[0]!
}

const linhaDoPresidente = (page: Page): Locator =>
  page
    .locator('section')
    .filter({
      has: page.getByRole('heading', { name: 'Mandatos por órgão e cargo' }),
    })
    .locator('div.rounded-md')
    .filter({ hasText: /Diretoria Executiva · Presidente/ })

async function abrirMandatos(page: Page): Promise<void> {
  await page.goto('/governanca/mandatos')
  await expect(linhaDoPresidente(page)).toHaveCount(1)
  await expect(page.getByText(/^Associado #\d+$/)).toHaveCount(0)
}

const trocaAEspera = (page: Page): Locator =>
  page.getByRole('region', { name: 'Troca do Presidente à espera' })

/** A segunda pessoa: o Tesoureiro, noutro navegador, confirma a troca com a senha dele. */
async function outraPessoaConfirma(page: Page, quem: string): Promise<string> {
  const contexto = await page
    .context()
    .browser()!
    .newContext({
      baseURL: process.env.HML_PAINEL_URL ?? 'https://hml-painel.asaf.org.br',
      locale: 'pt-BR',
      timezoneId: 'America/Belem',
    })
  try {
    const outra = await contexto.newPage()
    await entrar(outra, 'tesoureiro')
    await outra.goto('/perfil?parte=cargos')
    await expect(trocaAEspera(outra)).toContainText(quem)
    await trocaAEspera(outra)
      .getByRole('button', { name: 'Confirmar a troca' })
      .click()
    const dialogo = outra.getByRole('alertdialog')
    await dialogo.getByLabel('A sua senha').fill(senhaDe('tesoureiro'))
    await dialogo.getByRole('button', { name: 'Confirmar a troca' }).click()
    const resultado = outra
      .getByRole('status')
      .filter({ hasText: 'Troca confirmada' })
    await expect(resultado).toContainText(quem)
    return await resultado.innerText()
  } finally {
    await contexto.close()
  }
}

/** Pede a troca do Presidente pela tela, dizendo quem assume no mesmo ato, e a segunda pessoa confirma. Devolve o que a tela disse a ela. */
async function trocarOPresidente(
  page: Page,
  como: 'Vice-Presidente interino' | 'Novo Presidente eleito',
  quem: string,
  fim?: string,
): Promise<string> {
  const linha = linhaDoPresidente(page)
  await linha.getByRole('button', { name: 'Encerrar mandato' }).click()
  await linha
    .getByPlaceholder('Referência do ato (opcional)')
    .fill(`Ata de teste ${RODADA}`)
  await linha
    .getByLabel('Como assume a Presidência')
    .selectOption({ label: como })
  await escolherPorTexto(linha.getByLabel('Quem assume a Presidência'), quem)
  if (fim) await linha.locator('input[type="date"]').fill(fim)
  const [resposta] = await Promise.all([
    page.waitForResponse((r) =>
      /\/api\/mandatos\/\d+\/encerrar$/.test(new URL(r.url()).pathname),
    ),
    linha.getByRole('button', { name: 'Pedir a troca' }).click(),
  ])
  expect(resposta.status(), await resposta.text()).toBe(200)
  // o pedido não muda nada: quem pediu só pode cancelar
  await expect(trocaAEspera(page)).toContainText(quem)
  await expect(
    trocaAEspera(page).getByRole('button', { name: 'Confirmar a troca' }),
  ).toHaveCount(0)
  await expect(linhaDoPresidente(page)).not.toContainText(quem)
  const resultado = await outraPessoaConfirma(page, quem)
  await abrirMandatos(page)
  await expect(linhaDoPresidente(page)).toContainText(quem)
  await expect(trocaAEspera(page)).toHaveCount(0)
  return resultado
}

const rotaDaFoto = (m: Mandato) =>
  `/api/mandatos/associados/${m.id_associado}/foto-publica`

async function temFoto(page: Page, m: Mandato): Promise<boolean> {
  const { status, corpo } = await pedir(page, 'GET', rotaDaFoto(m))
  expect(status).toBe(200)
  return (corpo as { foto: unknown }).foto !== null
}

let fotoDoComeco: Buffer | null = null

/** A Presidente de teste sempre termina o roteiro com foto: a que ela tinha ou, se uma rodada interrompida a deixou sem, uma de teste. */
async function reporAFoto(page: Page): Promise<void> {
  const presidente = await oDoCargo(page, 'PRESIDENTE')
  if (await temFoto(page, presidente)) return
  const r = await page.request.post(`${API_HML}${rotaDaFoto(presidente)}`, {
    headers: { Authorization: autorizacao },
    multipart: {
      autorizacao_imagem: 'true',
      meio: 'termo_em_papel',
      // ontem: depois das 21h em Belém o dia de hoje em UTC já é amanhã, e o servidor recusa a data futura
      assinado_em: new Date(Date.now() - 86_400_000).toISOString().slice(0, 10),
      versao_do_termo: await versaoDoTermo(
        page,
        autorizacao,
        'foto_da_diretoria',
      ),
      arquivo: {
        name: 'foto.jpg',
        mimeType: 'image/jpeg',
        buffer: fotoDoComeco ?? (await fotoDeTeste(page, 'Presidente')),
      },
    },
  })
  expect(r.status(), await r.text()).toBe(201)
  expect(await temFoto(page, presidente)).toBe(true)
}

/** Se o roteiro parou no meio, o Vice ainda está na Presidência: a Ana Lúcia volta, com a foto. */
async function devolverAPresidencia(page: Page): Promise<void> {
  await abrirMandatos(page)
  const { corpo } = await pedir(
    page,
    'GET',
    '/api/mandatos/troca-da-presidencia',
  )
  if ((corpo as { troca: unknown }).troca) {
    await trocaAEspera(page)
      .getByRole('button', { name: 'Cancelar o pedido' })
      .click()
    await page
      .getByRole('alertdialog')
      .getByRole('button', { name: 'Cancelar o pedido' })
      .click()
    await expect(trocaAEspera(page)).toHaveCount(0)
  }
  if (await linhaDoPresidente(page).filter({ hasText: VICE }).count()) {
    await trocarOPresidente(
      page,
      'Novo Presidente eleito',
      PRESIDENTE,
      '2030-01-15',
    )
  }
  await reporAFoto(page)
}

test.afterAll(async ({ browser }) => {
  const contexto = await browser.newContext({
    baseURL: process.env.HML_PAINEL_URL ?? 'https://hml-painel.asaf.org.br',
    locale: 'pt-BR',
    timezoneId: 'America/Belem',
  })
  try {
    const page = await contexto.newPage()
    await entrarOuvindo(page, 'secretario')
    await devolverAPresidencia(page)
  } finally {
    await contexto.close()
    await diasDaSegundaPessoa(browser, 30)
  }
})

for (const papel of [
  'presidente', // o NÍVEL Presidente, sem cargo
  'vice_presidente',
  'tesoureiro',
  'conselheiro',
] as const satisfies readonly Papel[]) {
  test(`${papel}: não registra nem encerra mandato, com a mesma recusa para o que existe e o que não existe`, async ({
    page,
  }, info) => {
    const vigia = vigiar(page)
    await entrarOuvindo(page, papel)
    const presidente = await oDoCargo(page, 'PRESIDENTE')
    const recusas = [
      await pedir(page, 'POST', '/api/mandatos/', {
        id_associado: presidente.id_associado,
        orgao_codigo: 'CONSELHO_FISCAL',
        cargo_codigo: 'CONSELHO_FISCAL',
        data_inicio: '2026-01-15',
      }),
      await pedir(
        page,
        'POST',
        `/api/mandatos/${presidente.id_mandato}/encerrar`,
        { motivo: 'Renúncia' },
      ),
      await pedir(page, 'POST', `/api/mandatos/${NAO_EXISTE}/encerrar`, {
        motivo: 'Renúncia',
      }),
    ]
    for (const r of recusas) {
      expect(r.status).toBe(403)
      expect((r.corpo as { detail: string }).detail).toMatch(RECUSA)
    }
    expect((await oDoCargo(page, 'PRESIDENTE')).id_mandato).toBe(
      presidente.id_mandato,
    )
    if (papel === 'presidente' || papel === 'vice_presidente') {
      // quem tem a Governança abre a tela, mas sem os botões
      await abrirMandatos(page)
      await expect(
        page.getByText(/registram e encerram mandatos/),
      ).toBeVisible()
      await expect(
        page.getByRole('button', { name: 'Registrar mandato' }),
      ).toHaveCount(0)
      await expect(
        page.getByRole('button', { name: 'Encerrar mandato' }),
      ).toHaveCount(0)
      await ver(page, info, `${papel}: mandatos sem os botoes`)
    }
    expect(vigia.problemas()).toEqual([])
  })
}

test('ninguém registra o próprio mandato, nem o Presidente nem o 1º Secretário', async ({
  page,
}) => {
  for (const [papel, cargo] of [
    ['cargo_presidente', 'PRESIDENTE'],
    ['secretario', 'SECRETARIO'],
  ] as const) {
    await entrarOuvindo(page, papel)
    const { id_associado } = await oDoCargo(page, cargo)
    const r = await pedir(page, 'POST', '/api/mandatos/', {
      id_associado,
      orgao_codigo: 'DIRETORIA_EXECUTIVA',
      cargo_codigo: cargo,
      data_inicio: '2030-01-16',
    })
    expect(r.status).toBe(403)
    expect((r.corpo as { detail: string }).detail).toMatch(RECUSA_DO_PROPRIO)
    await sair(page)
  }
})

test('a Presidência não fica vaga: sem quem assume é recusado; o 1º Vice assume, interino, no mesmo ato; a eleita volta', async ({
  page,
}, info) => {
  const vigia = vigiar(page)
  await entrarOuvindo(page, 'secretario')
  const antes = await oDoCargo(page, 'PRESIDENTE')
  const recusa = await pedir(
    page,
    'POST',
    `/api/mandatos/${antes.id_mandato}/encerrar`,
    { motivo: 'Renúncia' },
  )
  expect(recusa.status).toBe(400)
  expect((recusa.corpo as { detail: string }).detail).toMatch(
    /A Presidência não pode ficar vaga/,
  )
  expect((await oDoCargo(page, 'PRESIDENTE')).id_mandato).toBe(antes.id_mandato)

  // pela tela, sem escolher quem assume, nem sai daqui
  await abrirMandatos(page)
  const linha = linhaDoPresidente(page)
  await linha.getByRole('button', { name: 'Encerrar mandato' }).click()
  await linha.getByRole('button', { name: 'Pedir a troca' }).click()
  await expect(
    linha.getByText('Selecione quem assume a Presidência.'),
  ).toBeVisible()
  // interino, só os Vice-Presidentes aparecem
  await expect(
    linha.getByLabel('Quem assume a Presidência').locator('option'),
  ).toHaveCount(3)
  await ver(page, info, 'encerrar o presidente pede quem assume')
  await linha.getByRole('button', { name: 'Cancelar' }).click()

  await reporAFoto(page) // para a saída dela provar alguma coisa
  const arquivo = await page.request.get(
    `${API_HML}${rotaDaFoto(antes)}/arquivo`,
    { headers: { Authorization: autorizacao } },
  )
  expect(arquivo.status()).toBe(200)
  fotoDoComeco = await arquivo.body()

  expect(
    await trocarOPresidente(page, 'Vice-Presidente interino', VICE),
  ).toContain('A foto de quem saiu foi apagada do site')
  expect(await temFoto(page, antes)).toBe(false)
  await ver(page, info, 'o 1o vice assumiu interinamente')
  const interino = await oDoCargo(page, 'PRESIDENTE')
  expect(interino.id_associado).not.toBe(antes.id_associado)

  await trocarOPresidente(
    page,
    'Novo Presidente eleito',
    PRESIDENTE,
    '2030-01-15',
  )
  await reporAFoto(page)
  await ver(page, info, 'a presidente eleita assumiu')
  const depois = await oDoCargo(page, 'PRESIDENTE')
  expect(depois.id_associado).toBe(antes.id_associado)

  // a Auditoria (quem a lê é o Presidente): o encerramento, a posse de quem assumiu e a recusa
  await sair(page)
  await entrarOuvindo(page, 'cargo_presidente')
  for (const [tabela, acao, id] of [
    ['mandatos', 'ENCERRADO', antes.id_mandato], // só depois da confirmação da segunda pessoa
    ['mandatos', 'CREATE', interino.id_mandato],
    ['mandatos', 'ENCERRADO', interino.id_mandato],
    ['mandatos', 'CREATE', depois.id_mandato],
  ] as const) {
    const { corpo } = await pedir(
      page,
      'GET',
      `/api/auditoria/?tabela_afetada=${tabela}&acao=${acao}&por_pagina=200`,
    )
    const { entradas } = corpo as {
      entradas: { id_registro_afetado: number | string }[]
    }
    expect(
      entradas.filter((e) => Number(e.id_registro_afetado) === id),
      `${acao} do mandato ${id} na Auditoria, uma vez só`,
    ).toHaveLength(1)
  }
  const { corpo } = await pedir(
    page,
    'GET',
    '/api/auditoria/?tabela_afetada=recusas&por_pagina=200',
  )
  expect(JSON.stringify(corpo)).toContain(
    `/api/mandatos/${antes.id_mandato}/encerrar`,
  )
  expect(vigia.problemas()).toEqual([])
})
