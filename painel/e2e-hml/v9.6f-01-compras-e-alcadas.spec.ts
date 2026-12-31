import {
  expect,
  test,
  type Browser,
  type BrowserContextOptions,
  type Locator,
  type Page,
  type TestInfo,
} from '@playwright/test'

import {
  API_HML,
  autorizacaoDaSessao,
  campo,
  entrar,
  escolherPorTexto,
  exigirHomologacao,
  RODADA,
  sair,
  ver,
  vigiar,
  type Papel,
} from './apoio'

// v9.6f - COMPRAS E ALÇADAS no desenho escolhido pelo Presidente (`fin-compras-2` opção 1 no computador, `fin-compras` opção 2 no celular e `fin-alcadas`
// opção 1). A despesa com segregação de funções (cotações, conflito de interesse, dupla assinatura e as faixas no computador, reembolso) já é do
// v5.4e-03, e o antifraude, do v5.4e-04. Aqui fica o que eles não provam:
//  1. no computador: os filtros do quadro (quem pediu, faixa, "Só a minha assinatura", busca) guardados no endereço, a faixa amarela dos pedidos de meses
//     anteriores e "Arquivadas";
//  2. no celular: a faixa de alçada (criar, editar tocando no cartão, inativar, reativar);
//  3. no celular: pedir, assinar até aprovar, a recusa de quem pediu e de quem já assinou, reprovar, e o quadro inteiro com os filtros;
//  4. no celular: a delegação com o último dia HOJE vale até o fim do dia no relógio de Belém, mas não para a compra que quem delegou pediu.
// Em cada história, a Auditoria mostra quem fez o quê (aberta no computador, pela Presidente do cargo).
//
// O que o roteiro sabe do ambiente (scripts/popular_homologacao.py): quem assina é o CARGO em mandato vigente. A Marta (nível Presidente, sem mandato) só
// prepara; assinam a Ana (Presidente) e o Fábio (1º Tesoureiro); a Gisele (2ª Tesoureira) só assina por delegação. O v5.4e-03 deixa uma delegação da Ana
// para a Gisele: por isso a história da delegação usa uma faixa que só o 1º Tesoureiro assina.
//
// Nenhum pedido antigo é preciso: o quadro do MÊS QUE VEM mostra os de hoje como "de meses anteriores". Os valores ficam entre R$ 60,00 e R$ 89,99, longe
// das faixas dos vizinhos e abaixo de R$ 1.000,00 (sem cotações). Cada história é independente e começa inativando as faixas dela que sobraram; no fim,
// as faixas ficam inativas e os pedidos que sobraram, reprovados (`arrumar`). A delegação não se revoga pela tela: vence sozinha no fim do dia.
test.beforeAll(() => exigirHomologacao())

const COMPUTADOR: BrowserContextOptions = {
  baseURL: process.env.HML_PAINEL_URL ?? 'https://hml-painel.asaf.org.br',
  locale: 'pt-BR',
  timezoneId: 'America/Belem',
  viewport: { width: 1366, height: 900 },
}
const CELULAR = {
  viewport: { width: 360, height: 740 },
  isMobile: true,
  hasTouch: true,
  deviceScaleFactor: 2,
}

// o começo dos nomes do semeador
const MARTA = 'Marta Souza'
const FABIO = 'Fábio Henrique Dias'
const ANA = 'Ana Lúcia Ferreira'
const GISELE = 'Gisele Moraes Pinto'

const MARCA = 'Robô v9.6f'
const descricaoDe = (historia: string, item: string) =>
  `${MARCA} ${RODADA} ${historia}: ${item}`

type Pedido = {
  id_solicitacao: number
  descricao: string
}
type Alcada = {
  id_alcada: number
  valor_minimo: number
  valor_maximo: number | null
  ativo: boolean
}
type Delegacao = {
  id_delegacao: number
  nome_delegante: string | null
  nome_delegado: string | null
  data_fim: string
}

/** O dia (AAAA-MM-DD) daqui a `dias`, no relógio de Belém. */
const diaEmBelem = (dias = 0): string =>
  new Intl.DateTimeFormat('en-CA', {
    timeZone: 'America/Belem',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(new Date(Date.now() + dias * 86_400_000))

const emBr = (iso: string): string => iso.split('-').reverse().join('/')

/** "dezembro" do mês de hoje em Belém. */
const nomeDoMesDeHoje = (): string =>
  new Intl.DateTimeFormat('pt-BR', {
    timeZone: 'America/Belem',
    month: 'long',
  }).format(new Date())

// ------------------------------------------------------------------------------------------------ rede e telas
/** Clica, espera a resposta do servidor a esse pedido, confere o código e devolve o corpo. */
async function acionar<T = { mensagem: string }>(
  page: Page,
  metodo: 'POST' | 'PUT',
  caminho: RegExp,
  botao: Locator,
): Promise<T> {
  const [resposta] = await Promise.all([
    page.waitForResponse(
      (r) =>
        r.request().method() === metodo &&
        caminho.test(new URL(r.url()).pathname),
    ),
    botao.click(),
  ])
  const texto = await resposta.text()
  expect(resposta.status(), texto).toBe(200)
  return JSON.parse(texto) as T
}

/** Lê da API de teste, com a sessão de quem está na tela. */
async function ler<T>(
  page: Page,
  autorizacao: string,
  rota: string,
  params?: Record<string, string>,
): Promise<T> {
  const resposta = await page.request.get(`${API_HML}${rota}`, {
    headers: { Authorization: autorizacao },
    params,
  })
  expect(resposta.status(), await resposta.text()).toBe(200)
  return (await resposta.json()) as T
}

/** Entra como `papel`, faz o que tem de fazer e sai. */
async function como(
  page: Page,
  papel: Papel,
  fazer: () => Promise<void>,
): Promise<void> {
  await entrar(page, papel)
  await fazer()
  await sair(page)
}

async function abrirTela(
  page: Page,
  rota: string,
  titulo: string,
): Promise<void> {
  await page.goto(rota)
  await expect(
    page.getByRole('heading', { name: titulo, level: 1 }),
  ).toBeVisible()
}

const abrirCompras = (page: Page, busca = '') =>
  abrirTela(
    page,
    `/financeiro/compras${busca ? `?${new URLSearchParams({ todos: '1', busca })}` : ''}`,
    'Compras',
  )
const abrirAlcadas = (page: Page) =>
  abrirTela(page, '/financeiro/alcadas-aprovacao', 'Alçadas de aprovação')

async function semRolagemLateral(page: Page, onde: string): Promise<void> {
  const larguras = await page.evaluate(() => ({
    pagina: document.documentElement.scrollWidth,
    tela: window.innerWidth,
  }))
  expect(
    larguras.pagina,
    `${onde}: nada passa da largura da tela`,
  ).toBeLessThanOrEqual(larguras.tela)
}

/** O print do celular, com a conferência de que nada rola de lado. */
async function verNoCelular(
  page: Page,
  info: TestInfo,
  nome: string,
): Promise<void> {
  await semRolagemLateral(page, nome)
  await ver(page, info, `celular: ${nome}`)
}

// ------------------------------------------------------------------------------------------------ as faixas de alçada
type Faixa = {
  minimo: string
  maximo: string
  cargos: string[]
  dupla?: boolean
}

const avisoDasAlcadas = (page: Page) => page.locator('[data-aviso-alcada]')
const naRegua = (page: Page, id: number) =>
  page.locator(`ol [data-alcada="${id}"]`)

/** Preenche a janela da faixa ("Nova alçada" e "Editar alçada" têm os mesmos campos). */
async function preencherFaixa(janela: Locator, f: Faixa): Promise<void> {
  await janela.getByLabel('Valor mínimo (R$)').fill(f.minimo)
  await janela.getByLabel('Valor máximo (R$)').fill(f.maximo)
  for (const cargo of f.cargos)
    await janela.getByLabel(cargo, { exact: true }).check()
  await janela
    .getByLabel(/^Exige dupla assinatura/)
    .setChecked(f.dupla ?? false)
}

/** Cadastra a faixa pela tela (no computador, "Nova alçada"; no celular, "Novo") e devolve o número dela. */
async function criarFaixa(page: Page, f: Faixa): Promise<number> {
  await abrirAlcadas(page)
  await page.getByRole('button', { name: /^(Nova alçada|Novo)$/ }).click()
  const janela = page.getByRole('alertdialog', { name: 'Nova alçada' })
  await preencherFaixa(janela, f)
  const { id_alcada } = await acionar<{ id_alcada: number }>(
    page,
    'POST',
    /\/api\/alcadas-aprovacao\/$/,
    janela.getByRole('button', { name: 'Cadastrar alçada' }),
  )
  await expect(janela).toHaveCount(0)
  await expect(avisoDasAlcadas(page)).toContainText(
    /^Faixa de .* cadastrada\.$/,
  )
  await expect(naRegua(page, id_alcada)).toBeVisible()
  return id_alcada
}

// ------------------------------------------------------------------------------------------------ os pedidos de compra
const pedidoDe = (dentro: Page | Locator, descricao: string): Locator =>
  dentro.locator('[data-pedido]').filter({ hasText: descricao })
const coluna = (page: Page, titulo: string): Locator =>
  page.getByRole('region', { name: titulo, exact: true })
const avisoDeCompras = (page: Page) => page.locator('[data-aviso-compras]')
const botaoAprovar = (cartao: Locator) =>
  cartao.getByRole('button', { name: /^Aprovar / })

/** Faz o pedido pela tela aberta (no computador, "Nova solicitação"; no celular, "Novo") e devolve o número dele. */
async function pedirCompra(
  page: Page,
  descricao: string,
  valor: string,
): Promise<number> {
  await page.getByRole('button', { name: /^(Nova solicitação|Novo)$/ }).click()
  const janela = page.getByRole('alertdialog', {
    name: 'Nova solicitação de compra',
  })
  await janela.getByLabel('O que comprar').fill(descricao)
  await janela.getByLabel('Valor estimado (R$)').fill(valor)
  const conta = janela.getByLabel('Conta contábil (Despesa)')
  // a primeira opção é "Escolha…": espera as contas chegarem e fica com a primeira de despesa
  await expect(conta.locator('option')).not.toHaveCount(1)
  await conta.selectOption({ index: 1 })
  const { id_solicitacao } = await acionar<{ id_solicitacao: number }>(
    page,
    'POST',
    /\/api\/solicitacoes-compra\/$/,
    janela.getByRole('button', { name: 'Criar solicitação' }),
  )
  await expect(janela).toHaveCount(0)
  await expect(avisoDeCompras(page)).toContainText(
    'Solicitação de compra criada.',
  )
  return id_solicitacao
}

/** "Aprovar" no cartão, com a resposta do servidor no aviso do alto da tela. */
async function aprovar(
  page: Page,
  cartao: Locator,
  mensagem: string,
): Promise<void> {
  await acionar(
    page,
    'POST',
    /\/api\/solicitacoes-compra\/\d+\/aprovar$/,
    botaoAprovar(cartao),
  )
  await expect(avisoDeCompras(page)).toContainText(mensagem)
}

/** O motivo da reprovação, na janela que o botão "Reprovar" do cartão abre. */
async function reprovar(
  page: Page,
  cartao: Locator,
  motivo: string,
): Promise<void> {
  await cartao.getByRole('button', { name: /^Reprovar/ }).click()
  const janela = page.getByRole('alertdialog', { name: 'Reprovar o pedido' })
  await janela.getByLabel('Motivo da reprovação').fill(motivo)
  await acionar(
    page,
    'POST',
    /\/api\/solicitacoes-compra\/\d+\/reprovar$/,
    janela.getByRole('button', { name: 'Confirmar reprovação' }),
  )
  await expect(janela).toHaveCount(0)
}

/** Quem não pode assinar: o cartão não oferece "Aprovar", e o mesmo pedido mandado direto à API é recusado com a mensagem certa. */
async function recusado(
  page: Page,
  id: number,
  descricao: string,
  codigo: number,
  mensagem: string,
): Promise<void> {
  const autorizacao = await autorizacaoDaSessao(
    page,
    `/financeiro/compras?${new URLSearchParams({ todos: '1', busca: descricao })}`,
  )
  const cartao = pedidoDe(coluna(page, 'Esperando assinatura'), descricao)
  await expect(cartao).toBeVisible()
  await expect(botaoAprovar(cartao)).toHaveCount(0)
  const resposta = await page.request.post(
    `${API_HML}/api/solicitacoes-compra/${id}/aprovar`,
    { headers: { Authorization: autorizacao } },
  )
  expect(resposta.status(), await resposta.text()).toBe(codigo)
  expect(await resposta.text()).toContain(mensagem)
}

/** A faixa amarela com este começo de frase; "Ver" abre os cartões dela. */
async function abrirFaixaAmarela(page: Page, frase: RegExp): Promise<Locator> {
  const amarela = page.getByRole('region', {
    name: 'Pedidos de meses anteriores que esperam assinatura',
  })
  await expect(amarela).toContainText(frase)
  await amarela.getByRole('button', { name: 'Ver', exact: true }).click()
  return amarela
}

/** No quadro do mês que vem, "Arquivadas" oferece o mês de hoje (e não o que está aberto); escolhê-lo volta ao quadro de hoje. */
async function voltarPorArquivadas(
  page: Page,
  tirarPrint: () => Promise<void>,
): Promise<void> {
  const mes = page.getByRole('group', { name: 'Mês' })
  const aberto = (await mes.innerText()).trim()
  await page.getByRole('button', { name: 'Arquivadas', exact: true }).click()
  const janela = page.getByRole('alertdialog', { name: 'Arquivadas' })
  const deHoje = janela.getByRole('button', {
    name: new RegExp(
      `^${nomeDoMesDeHoje()} de ${diaEmBelem().slice(0, 4)}\\s*\\d+ pedidos?$`,
      'i',
    ),
  })
  await expect(deHoje).toBeVisible()
  await expect(janela.getByRole('button', { name: aberto })).toHaveCount(0)
  await tirarPrint()
  await deHoje.click()
  await expect(janela).toHaveCount(0)
  await expect(mes).toContainText(new RegExp(nomeDoMesDeHoje(), 'i'))
  await expect(page).not.toHaveURL(/[?&]mes=/)
}

// ------------------------------------------------------------------------------------------------ a Auditoria
type Registro = {
  tabela: 'solicitacoes_compra' | 'alcadas_aprovacao' | 'delegacoes_aprovacao'
  acao: 'CREATE' | 'UPDATE' | 'APROVACAO' | 'REPROVACAO'
  id: number
  quem: string
  vezes?: number
}

/** A Presidente do cargo abre a Auditoria no computador e acha cada registro: a ação, o número do registro e quem fez. */
async function conferirAuditoria(
  browser: Browser,
  info: TestInfo,
  registros: Registro[],
): Promise<void> {
  const contexto = await browser.newContext(COMPUTADOR)
  try {
    const page = await contexto.newPage()
    const vigia = vigiar(page)
    await entrar(page, 'cargo_presidente')
    for (const { tabela, acao, id, quem, vezes = 1 } of registros) {
      await abrirTela(page, `/auditoria?tabela=${tabela}`, 'Auditoria')
      await campo(page, 'O que aconteceu').selectOption(acao)
      const linhas = page
        .getByRole('row')
        .filter({ has: page.locator(`[data-acao="${acao}"]`) })
        .filter({
          has: page.getByRole('cell', { name: String(id), exact: true }),
        })
        .filter({ hasText: quem })
      await expect(
        linhas,
        `Auditoria: ${acao} de ${tabela} nº ${id} por ${quem}`,
      ).toHaveCount(vezes)
      await ver(page, info, `auditoria: ${acao} ${tabela} por ${quem}`)
    }
    expect(vigia.problemas()).toEqual([])
  } finally {
    await contexto.close()
  }
}

// ------------------------------------------------------------------------------------------------ o que o roteiro deixa para trás
/** Inativa as faixas deste roteiro que estiverem em vigor; com `pedidos`, reprova também os pedidos dele que ainda esperam assinatura. */
async function arrumar(
  page: Page,
  { pedidos }: { pedidos: boolean },
): Promise<string> {
  const autorizacao = await autorizacaoDaSessao(
    page,
    '/financeiro/alcadas-aprovacao',
  )
  const headers = { Authorization: autorizacao }
  const faixas = (
    await ler<Alcada[]>(page, autorizacao, '/api/alcadas-aprovacao/')
  ).filter(
    (a) =>
      a.ativo &&
      a.valor_minimo >= 60 &&
      a.valor_maximo !== null &&
      a.valor_maximo <= 89.99,
  )
  for (const { id_alcada } of faixas) {
    const r = await page.request.put(
      `${API_HML}/api/alcadas-aprovacao/${id_alcada}/ativo`,
      { headers, params: { ativo: 'false' } },
    )
    expect(r.status(), await r.text()).toBe(200)
  }
  const esquecidos = pedidos
    ? await ler<Pedido[]>(page, autorizacao, '/api/solicitacoes-compra/', {
        status: 'Aguardando Aprovação',
        busca: MARCA,
      })
    : []
  for (const { id_solicitacao } of esquecidos) {
    const r = await page.request.post(
      `${API_HML}/api/solicitacoes-compra/${id_solicitacao}/reprovar`,
      { headers, data: { motivo: 'Pedido de teste que sobrou do robô' } },
    )
    expect(r.status(), await r.text()).toBe(200)
  }
  return `${faixas.length} faixa(s) inativada(s), ${esquecidos.length} pedido(s) reprovado(s)`
}

test.afterAll(async ({ browser }) => {
  test.setTimeout(180_000)
  exigirHomologacao()
  const contexto = await browser.newContext(COMPUTADOR)
  try {
    const page = await contexto.newPage()
    await entrar(page, 'presidente')
    test.info().annotations.push({
      type: 'restauro',
      description: await arrumar(page, { pedidos: true }),
    })
  } finally {
    await contexto.close()
  }
})

// =====================================================================================================================================
// 1. COMPUTADOR: os filtros, a faixa amarela e "Arquivadas"
// =====================================================================================================================================
test('No computador: os filtros do quadro ficam no endereço, a faixa amarela mostra o que espera de meses anteriores e "Arquivadas" leva ao outro mês', async ({
  page,
  browser,
}, info) => {
  test.setTimeout(600_000)
  const vigia = vigiar(page)
  const historia = descricaoDe('quadro', '')
  const papel = descricaoDe('quadro', 'papel')
  const cadeiras = descricaoDe('quadro', 'cadeiras')
  const foraDaFaixa = descricaoDe('quadro', 'canetas')
  let idFaixa = 0
  let idPapel = 0
  let idCadeiras = 0
  let idCanetas = 0

  await como(page, 'presidente', async () => {
    await arrumar(page, { pedidos: false })
    idFaixa = await criarFaixa(page, {
      minimo: '60',
      maximo: '69,99',
      cargos: ['Presidente', '1º Tesoureiro'],
    })
    await abrirCompras(page)
    idPapel = await pedirCompra(page, papel, '61.11')
    idCanetas = await pedirCompra(page, foraDaFaixa, '55.55')
  })

  await como(page, 'tesoureiro', async () => {
    await abrirCompras(page)
    idCadeiras = await pedirCompra(page, cadeiras, '64.44')
    const esperando = coluna(page, 'Esperando assinatura')
    const so = async (...descricoes: string[]) => {
      for (const d of [papel, cadeiras, foraDaFaixa])
        await expect(pedidoDe(esperando, d)).toHaveCount(
          descricoes.includes(d) ? 1 : 0,
        )
    }

    await test.step('a busca digitada mostra só os pedidos dela e vai para o endereço', async () => {
      await page
        .getByRole('searchbox', { name: /^Procurar pelo pedido/ })
        .fill(historia.trim())
      await expect(page).toHaveURL(/[?&]busca=/)
      await expect(esperando.locator('[data-pedido]')).toHaveCount(3)
      await so(papel, cadeiras, foraDaFaixa)
      await expect(pedidoDe(esperando, papel)).toContainText(
        '0 de 1 assinatura',
      )
      await expect(pedidoDe(esperando, papel)).toContainText(
        'Pode ser você: Presidente ou 1º Tesoureiro',
      )
      await expect(pedidoDe(esperando, cadeiras)).toContainText(
        'Você pediu; quem assina é Presidente ou 1º Tesoureiro',
      )
      await ver(page, info, 'quadro com a busca: os tres pedidos da rodada')
    })

    await test.step('a faixa de valor tira o pedido de fora dela', async () => {
      const faixa = page.getByLabel('Faixa de valor', { exact: true })
      await faixa.selectOption('60-69.99')
      await expect(page).toHaveURL(/[?&]faixa=60-69\.99/)
      await so(papel, cadeiras)
      await ver(page, info, 'filtro da faixa de valor')
      await faixa.selectOption('')
      await so(papel, cadeiras, foraDaFaixa)
    })

    await test.step('"Quem pediu" separa os pedidos de cada pessoa', async () => {
      const quem = page.getByLabel('Quem pediu', { exact: true })
      await escolherPorTexto(quem, FABIO)
      await expect(page).toHaveURL(/[?&]quem=\d+/)
      await so(cadeiras)
      await escolherPorTexto(quem, MARTA)
      await so(papel, foraDaFaixa)
      await ver(page, info, 'filtro de quem pediu')
      await quem.selectOption('')
    })

    await test.step('"Só a minha assinatura" mostra o que ele pode assinar, nunca o pedido dele, e continua ligada ao recarregar', async () => {
      const chave = page.getByRole('switch', { name: 'Só a minha assinatura' })
      await chave.click()
      await expect(chave).toHaveAttribute('aria-checked', 'true')
      await expect(pedidoDe(esperando, cadeiras)).toHaveCount(0)
      await expect(botaoAprovar(pedidoDe(esperando, papel))).toBeVisible()
      await page.reload()
      await expect(chave).toHaveAttribute('aria-checked', 'true')
      await expect(pedidoDe(esperando, papel)).toBeVisible()
      await expect(pedidoDe(esperando, cadeiras)).toHaveCount(0)
      await ver(page, info, 'so a minha assinatura depois de recarregar')
      await chave.click()
      await so(papel, cadeiras, foraDaFaixa)
    })

    await test.step('no mês que vem, os pedidos de hoje estão na faixa amarela, e "Arquivadas" volta para eles', async () => {
      await page.getByRole('button', { name: 'Próximo mês' }).click()
      await expect(page).toHaveURL(/[?&]mes=\d{4}-\d{2}/)
      await so()
      const amarela = await abrirFaixaAmarela(
        page,
        new RegExp(
          `3 pedidos de ${nomeDoMesDeHoje()}.* ainda esperam assinatura \\(R\\$\\s181,10\\)`,
          'i',
        ),
      )
      await expect(amarela.locator('[data-pedido]')).toHaveCount(3)
      await ver(page, info, 'faixa amarela aberta no mes que vem')
      await amarela.getByRole('button', { name: 'Esconder' }).click()
      await expect(amarela.locator('[data-pedido]')).toHaveCount(0)

      await voltarPorArquivadas(page, () =>
        ver(page, info, 'arquivadas: os outros meses'),
      )
      await so(papel, cadeiras, foraDaFaixa)
      await expect(amarela).toHaveCount(0)
    })

    await test.step('assinado na faixa amarela, o pedido sai dela', async () => {
      await page.getByRole('button', { name: 'Próximo mês' }).click()
      const amarela = await abrirFaixaAmarela(page, /3 pedidos de/)
      await aprovar(
        page,
        pedidoDe(amarela, papel),
        'Solicitação aprovada - título gerado.',
      )
      await expect(amarela).toContainText('2 pedidos de')
      await expect(pedidoDe(amarela, papel)).toHaveCount(0)
      await ver(page, info, 'assinado na faixa amarela: sobram dois')
    })
  })

  await como(page, 'cargo_presidente', async () => {
    await abrirCompras(page, historia.trim())
    const aprovadas = coluna(page, 'Aprovadas')
    await expect(pedidoDe(aprovadas, papel)).toContainText(
      'Virou título a pagar',
    )
    await aprovar(
      page,
      pedidoDe(page, cadeiras),
      'Solicitação aprovada - título gerado.',
    )
    await expect(pedidoDe(aprovadas, cadeiras)).toBeVisible()
    await ver(page, info, 'quadro com os dois aprovados')
  })

  await conferirAuditoria(browser, info, [
    { tabela: 'alcadas_aprovacao', acao: 'CREATE', id: idFaixa, quem: MARTA },
    { tabela: 'solicitacoes_compra', acao: 'CREATE', id: idPapel, quem: MARTA },
    {
      tabela: 'solicitacoes_compra',
      acao: 'CREATE',
      id: idCanetas,
      quem: MARTA,
    },
    {
      tabela: 'solicitacoes_compra',
      acao: 'CREATE',
      id: idCadeiras,
      quem: FABIO,
    },
    {
      tabela: 'solicitacoes_compra',
      acao: 'APROVACAO',
      id: idPapel,
      quem: FABIO,
    },
    {
      tabela: 'solicitacoes_compra',
      acao: 'APROVACAO',
      id: idCadeiras,
      quem: ANA,
    },
  ])
  expect(vigia.problemas()).toEqual([])
})

test.describe('no celular', () => {
  test.use(CELULAR)

  // ===================================================================================================================================
  // 2. CELULAR: a faixa de alçada
  // ===================================================================================================================================
  test('A faixa de alçada: criar em "Novo", editar tocando no cartão, inativar e reativar', async ({
    page,
    browser,
  }, info) => {
    test.setTimeout(420_000)
    const vigia = vigiar(page)
    let id = 0

    await como(page, 'presidente', async () => {
      await arrumar(page, { pedidos: false })
      id = await criarFaixa(page, {
        minimo: '70',
        maximo: '74,50',
        cargos: ['1º Tesoureiro'],
      })
      const cartao = naRegua(page, id)
      await expect(cartao).toContainText('R$ 70,00 a R$ 74,50')
      await expect(cartao).toContainText('1º Tesoureiro')
      await expect(cartao).toContainText('uma assinatura')
      await verNoCelular(page, info, 'a faixa nova na lista')

      // o cartão inteiro abre a faixa, como no desenho
      await cartao.click()
      const janela = page.getByRole('alertdialog', { name: 'Editar alçada' })
      await expect(janela.getByLabel('Valor máximo (R$)')).toHaveValue('74,50')
      await preencherFaixa(janela, {
        minimo: '70',
        maximo: '75,50',
        cargos: ['Presidente'],
        dupla: true,
      })
      await verNoCelular(page, info, 'editar a faixa')
      await acionar(
        page,
        'PUT',
        /\/api\/alcadas-aprovacao\/\d+$/,
        janela.getByRole('button', { name: 'Salvar alçada' }),
      )
      await expect(avisoDasAlcadas(page)).toContainText(
        'Faixa de R$ 70,00 a R$ 75,50 atualizada.',
      )
      await expect(cartao).toContainText('Presidente e 1º Tesoureiro')
      await expect(cartao).toContainText('dupla assinatura')
      await verNoCelular(page, info, 'a faixa editada')

      const alternar = /\/api\/alcadas-aprovacao\/\d+\/ativo$/
      const inativar = async () => {
        await cartao.click()
        await acionar(
          page,
          'PUT',
          alternar,
          janela.getByRole('button', { name: 'Inativar', exact: true }),
        )
        await expect(avisoDasAlcadas(page)).toContainText(
          'Faixa de R$ 70,00 a R$ 75,50 inativada: ela agora está em Faixas inativas.',
        )
        await expect(cartao).toHaveCount(0)
      }
      await inativar()
      await page.getByRole('button', { name: /^Faixas inativas/ }).click()
      // a mais recente vem primeiro: a desta rodada está na primeira página
      const inativa = page.locator(`ul [data-alcada="${id}"]`)
      await expect(inativa).toBeVisible()
      await verNoCelular(page, info, 'faixas inativas')
      await acionar(
        page,
        'PUT',
        alternar,
        inativa.getByRole('button', { name: /^Reativar a faixa de/ }),
      )
      await expect(avisoDasAlcadas(page)).toContainText(
        'Faixa de R$ 70,00 a R$ 75,50 reativada: ela voltou para a régua.',
      )
      await expect(cartao).toBeVisible()
      await inativar()
    })

    await conferirAuditoria(browser, info, [
      { tabela: 'alcadas_aprovacao', acao: 'CREATE', id, quem: MARTA },
      // editar, inativar, reativar e inativar de novo
      {
        tabela: 'alcadas_aprovacao',
        acao: 'UPDATE',
        id,
        quem: MARTA,
        vezes: 4,
      },
    ])
    expect(vigia.problemas()).toEqual([])
  })

  // ===================================================================================================================================
  // 3. CELULAR: do pedido à segunda assinatura
  // ===================================================================================================================================
  test('O pedido: "Novo", a recusa de quem pediu e de quem já assinou, as duas assinaturas, a reprovação e o quadro inteiro com os filtros', async ({
    page,
    browser,
  }, info) => {
    test.setTimeout(720_000)
    const vigia = vigiar(page)
    const lampadas = descricaoDe('celular', 'lâmpadas')
    const tapete = descricaoDe('celular', 'tapete')
    const motivo = `Fora do orçamento (robô ${RODADA})`
    let idLampadas = 0
    let idTapete = 0

    await como(page, 'presidente', async () => {
      await arrumar(page, { pedidos: false })
      await criarFaixa(page, {
        minimo: '76',
        maximo: '79,99',
        cargos: ['Presidente', '1º Tesoureiro'],
        dupla: true,
      })
      await abrirCompras(page)
      await expect(
        page.getByRole('heading', { name: /^Esperando a sua assinatura/ }),
      ).toBeVisible()
      idLampadas = await pedirCompra(page, lampadas, '77.77')
      idTapete = await pedirCompra(page, tapete, '78.88')
      // o pedido dela não espera a assinatura dela: só está em "Ver todos os pedidos"
      await expect(pedidoDe(page, lampadas)).toHaveCount(0)
      await page.getByRole('button', { name: 'Ver todos os pedidos' }).click()
      await expect(pedidoDe(page, lampadas)).toContainText(
        'Você pediu; quem assina é Presidente ou 1º Tesoureiro',
      )
      await recusado(
        page,
        idLampadas,
        lampadas,
        403,
        'Quem solicitou a compra não pode aprová-la (segregação de funções).',
      )
      await verNoCelular(page, info, 'quem pediu nao assina')
    })

    await como(page, 'tesoureiro', async () => {
      await abrirCompras(page)
      const cartao = pedidoDe(page, lampadas)
      await expect(cartao).toContainText('R$ 77,77')
      await expect(cartao).toContainText('0 de 2 assinaturas')
      await verNoCelular(page, info, 'cartoes com Aprovar e Reprovar')
      await aprovar(
        page,
        cartao,
        'Aprovação registrada (1/2) - aguardando mais aprovações.',
      )
      await expect(cartao).toHaveCount(0)

      await reprovar(page, pedidoDe(page, tapete), motivo)
      await expect(pedidoDe(page, tapete)).toHaveCount(0)
      await verNoCelular(page, info, 'assinado e reprovado: saem da lista')

      await recusado(
        page,
        idLampadas,
        lampadas,
        400,
        'Este usuário já aprovou esta solicitação.',
      )
      await expect(pedidoDe(page, lampadas)).toContainText('1 de 2 assinaturas')
      await verNoCelular(page, info, 'quem ja assinou nao assina de novo')
    })

    await como(page, 'cargo_presidente', async () => {
      await abrirCompras(page)
      await page.getByRole('button', { name: 'Ver todos os pedidos' }).click()
      const esperando = coluna(page, 'Esperando assinatura')
      const reprovadas = coluna(page, 'Reprovadas')
      await page
        .getByRole('searchbox', { name: /^Procurar pelo pedido/ })
        .fill(descricaoDe('celular', '').trim())
      await expect(esperando.locator('[data-pedido]')).toHaveCount(1)
      await expect(pedidoDe(reprovadas, tapete)).toContainText(
        `Motivo: ${motivo}`,
      )
      await verNoCelular(page, info, 'todos os pedidos com a busca')

      await page
        .getByLabel('Faixa de valor', { exact: true })
        .selectOption('76-79.99')
      await escolherPorTexto(
        page.getByLabel('Quem pediu', { exact: true }),
        MARTA,
      )
      await page.getByRole('switch', { name: 'Só a minha assinatura' }).click()
      // escolhidos um logo depois do outro, os quatro ficam no endereço
      for (const filtro of [/busca=/, /faixa=76-79\.99/, /quem=\d+/, /minha=1/])
        await expect(page).toHaveURL(filtro)
      await expect(pedidoDe(esperando, lampadas)).toBeVisible()
      await expect(pedidoDe(reprovadas, tapete)).toHaveCount(0)
      await verNoCelular(page, info, 'os quatro filtros juntos')

      await page.getByRole('button', { name: 'Próximo mês' }).click()
      const amarela = await abrirFaixaAmarela(
        page,
        new RegExp(
          `1 pedido de ${nomeDoMesDeHoje()}.* ainda espera assinatura \\(.*lâmpadas, R\\$\\s77,77\\)`,
          'i',
        ),
      )
      await expect(botaoAprovar(pedidoDe(amarela, lampadas))).toBeVisible()
      await verNoCelular(page, info, 'faixa amarela')
      await voltarPorArquivadas(page, () =>
        verNoCelular(page, info, 'arquivadas'),
      )

      await page
        .getByRole('button', { name: 'Só o que espera a minha assinatura' })
        .click()
      await aprovar(
        page,
        pedidoDe(page, lampadas),
        'Solicitação aprovada - título gerado.',
      )
      await expect(pedidoDe(page, lampadas)).toHaveCount(0)
      await abrirCompras(page, lampadas)
      const aprovada = pedidoDe(coluna(page, 'Aprovadas'), lampadas)
      await expect(aprovada).toContainText('2 de 2 assinaturas')
      await expect(aprovada).toContainText('Virou título a pagar')
      await verNoCelular(page, info, 'a compra aprovada')
    })

    await conferirAuditoria(browser, info, [
      {
        tabela: 'solicitacoes_compra',
        acao: 'CREATE',
        id: idLampadas,
        quem: MARTA,
      },
      {
        tabela: 'solicitacoes_compra',
        acao: 'APROVACAO',
        id: idLampadas,
        quem: FABIO,
      },
      {
        tabela: 'solicitacoes_compra',
        acao: 'APROVACAO',
        id: idLampadas,
        quem: ANA,
      },
      {
        tabela: 'solicitacoes_compra',
        acao: 'REPROVACAO',
        id: idTapete,
        quem: FABIO,
      },
    ])
    expect(vigia.problemas()).toEqual([])
  })

  // ===================================================================================================================================
  // 4. CELULAR: a delegação que termina hoje
  // ===================================================================================================================================
  test('A delegação com o último dia hoje vale até o fim do dia em Belém: a delegada assina no lugar do Tesoureiro', async ({
    page,
    browser,
  }, info) => {
    test.setTimeout(600_000)
    const vigia = vigiar(page)
    const toner = descricaoDe('delegação', 'toner')
    const cabo = descricaoDe('delegação', 'cabo')
    const pasta = descricaoDe('delegação', 'pasta')
    let idToner = 0
    let idPasta = 0
    let idCabo = 0
    let idDelegacao = 0
    let jaDelegada = false

    await como(page, 'presidente', async () => {
      await arrumar(page, { pedidos: false })
      await criarFaixa(page, {
        minimo: '80',
        maximo: '84,99',
        cargos: ['1º Tesoureiro'],
      })
      // a faixa de um cargo que ninguém delega à Gisele: a recusa de quem não pode assinar se confere em toda rodada
      await criarFaixa(page, {
        minimo: '85',
        maximo: '89,99',
        cargos: ['1º Secretário'],
      })
      await abrirCompras(page)
      idToner = await pedirCompra(page, toner, '81.81')
      idPasta = await pedirCompra(page, pasta, '86.86')
      // outra rodada no mesmo dia já deixou a delegação do Tesoureiro valendo: aí, antes dela, só a outra faixa recusa
      const autorizacao = await autorizacaoDaSessao(page, '/financeiro/compras')
      jaDelegada = (
        await ler<Delegacao[]>(page, autorizacao, '/api/delegacoes-aprovacao/')
      ).some(
        (d) =>
          d.nome_delegante?.startsWith(FABIO) &&
          d.nome_delegado?.startsWith(GISELE) &&
          new Date(`${d.data_fim}Z`) > new Date(),
      )
    })

    await como(page, 'vice_tesoureiro', async () => {
      await recusado(
        page,
        idPasta,
        pasta,
        403,
        'Aprovador não tem o cargo exigido para esta alçada (1º Secretário).',
      )
      if (!jaDelegada)
        await recusado(
          page,
          idToner,
          toner,
          403,
          'Aprovador não tem o cargo exigido para esta alçada (1º Tesoureiro).',
        )
      await verNoCelular(page, info, 'sem o cargo nem a delegacao, nao assina')
    })

    await como(page, 'tesoureiro', async () => {
      await abrirAlcadas(page)
      await page.getByRole('button', { name: 'Nova delegação' }).click()
      const janela = page.getByRole('alertdialog', { name: 'Nova delegação' })
      await escolherPorTexto(janela.getByLabel('Quem delega'), FABIO)
      await escolherPorTexto(
        janela.getByLabel('Para quem (vai aprovar)'),
        GISELE,
      )
      const hoje = diaEmBelem()
      const amanha = diaEmBelem(1)
      await janela.getByLabel('Até quando vale').fill(hoje)
      await janela.getByLabel('Motivo').fill(`Viagem de teste, robô ${RODADA}`)
      await verNoCelular(page, info, 'nova delegacao com o ultimo dia hoje')
      ;({ id_delegacao: idDelegacao } = await acionar<{ id_delegacao: number }>(
        page,
        'POST',
        /\/api\/delegacoes-aprovacao\/$/,
        janela.getByRole('button', { name: 'Registrar delegação' }),
      ))
      await expect(janela).toHaveCount(0)
      const linha = page.locator(`[data-delegacao="${idDelegacao}"]`)
      await expect(linha).toContainText(GISELE)
      await expect(linha).toContainText(`${emBr(hoje)} a ${emBr(hoje)}`)
      await expect(linha).toContainText('Vigente')
      await linha.scrollIntoViewIfNeeded()
      await verNoCelular(page, info, 'a delegacao na lista')

      // 23h59min59s de hoje em Belém (UTC-3) são 2h59min59s de amanhã em UTC, que é como o servidor guarda
      const autorizacao = await autorizacaoDaSessao(
        page,
        '/financeiro/alcadas-aprovacao',
      )
      const registrada = (
        await ler<Delegacao[]>(page, autorizacao, '/api/delegacoes-aprovacao/')
      ).find((d) => d.id_delegacao === idDelegacao)
      expect(registrada?.data_fim).toMatch(new RegExp(`^${amanha}T02:59:59`))

      await abrirCompras(page)
      idCabo = await pedirCompra(page, cabo, '82.82')
    })

    await como(page, 'vice_tesoureiro', async () => {
      // a delegação não serve para a compra que o próprio Tesoureiro pediu
      await recusado(
        page,
        idCabo,
        cabo,
        403,
        'Quem lhe delegou a aprovação foi quem pediu esta compra, e quem pede não aprova, nem por delegação.',
      )
      await verNoCelular(page, info, 'a delegacao nao serve para o pedido dele')
      await abrirCompras(page)
      await expect(pedidoDe(page, cabo)).toHaveCount(0)
      const cartao = pedidoDe(page, toner)
      await expect(cartao).toBeVisible()
      await verNoCelular(page, info, 'a delegada pode assinar')
      await aprovar(page, cartao, 'Solicitação aprovada - título gerado.')
      await abrirCompras(page, toner)
      await pedidoDe(coluna(page, 'Aprovadas'), toner)
        .getByRole('button', { name: `Abrir ${toner}` })
        .click()
      const assinaturas = page
        .getByRole('alertdialog', { name: toner })
        .getByRole('region', { name: 'Assinaturas' })
      await expect(
        assinaturas
          .getByRole('listitem')
          .filter({ hasText: GISELE })
          .filter({ hasText: '(por delegação)' }),
      ).toBeVisible()
      await verNoCelular(page, info, 'assinado por delegacao')
      await page.getByRole('button', { name: 'Fechar', exact: true }).click()
    })

    await conferirAuditoria(browser, info, [
      {
        tabela: 'delegacoes_aprovacao',
        acao: 'CREATE',
        id: idDelegacao,
        quem: FABIO,
      },
      {
        tabela: 'solicitacoes_compra',
        acao: 'APROVACAO',
        id: idToner,
        quem: GISELE,
      },
    ])
    expect(vigia.problemas()).toEqual([])
  })
})
