import AxeBuilder from '@axe-core/playwright'
import {
  expect,
  test,
  type Locator,
  type Page,
  type Response,
} from '@playwright/test'

import {
  abrirJanelaDaBaixa,
  API_HML,
  autorizacaoDaSessao,
  confirmarBaixa,
  entrar,
  escolherPorTexto,
  exigirHomologacao,
  formularioDoNovoTitulo,
  lancarTituloPelaTela,
  pedirDireto,
  preencherJanelaDaBaixa,
  procurarTitulo,
  RODADA,
  sair,
  ver,
  vigiar,
} from './apoio'
import { pdfComTexto } from './pdfs'

// v9.6d - TÍTULOS (as entradas e as saídas), no desenho escolhido pelo Presidente (rodada 7): Entradas, Saídas e Todos na mesma tela, o título numa
// página própria (com a origem e as baixas), o novo título numa página própria ("Já foi recebido?" / "Já foi pago?") e a baixa numa janela (no
// computador) ou numa tela própria (no celular). Pelas telas da homologação:
//  1. o Tesoureiro registra, numa tela só, uma entrada que JÁ ENTROU ("Sim, já entrou"): o sistema lança o título e dá a baixa de uma vez
//     (POST /api/entradas/registrar, um envio só); antes, o envio vazio é recusado na tela sem chegar ao servidor; a página do título mostra a
//     origem ("Entrada registrada já recebida"), a categoria, o saldo zerado e a baixa;
//  2. o Tesoureiro lança uma saída em aberto ("Criar título") e dá a baixa pela janela: sem o comprovante (a categoria de despesa exige) a janela
//     recusa sem enviar nada, e o servidor também recusa se o pedido chegar direto; com o comprovante a baixa entra, e a página do título mostra a
//     origem ("Lançado à mão") e a baixa com o comprovante;
//     nos dois casos, o mesmo envio mandado de novo (a mesma chave) é recusado com 409 e aponta para o título que já existe;
//  2b. numa entrada de associado, a janela da baixa tem as abas Pix e "Usar crédito": ir e voltar não apaga o que já foi escrito em "Dar baixa", e o
//     crédito de um pagamento a maior quita outro título do mesmo associado;
//  3. no celular: o novo título em 3 passos (o passo vazio é recusado), a página do título, a tela própria da baixa ("Confirmar baixa" no fim) e
//     o cartão da lista, sem nada rolar de lado;
//  4. o Presidente (só ele abre a Auditoria geral): a entrada registrada, as baixas e os títulos novos estão lá.
// Os dados são inventados e ficam só na homologação.
test.describe.configure({ mode: 'serial' })
test.beforeAll(() => exigirHomologacao())

const S = String(RODADA)
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']
const ENTRADA = { descricao: `Oferta já recebida do robô ${S}`, valor: '87,65' }
const SAIDA = { descricao: `Conta de luz do robô ${S}`, valor: '45,67' }
const ASSOCIADO = 'Leonardo Batista Reis' // da base inventada da homologação
const NO_CELULAR = {
  descricao: `Aluguel do salão do robô ${S}`,
  valor: '32,10',
}

// o que os testes de cima criaram e o da Auditoria confere (os testes rodam em série, no mesmo processo)
const criados = {
  entrada: 0,
  baixaDaEntrada: 0,
  saida: 0,
  baixaDaSaida: 0,
  noCelular: 0,
  baixaNoCelular: 0,
}

/** O dia de hoje em Belém (AAAA-MM-DD); o navegador do robô também está no horário de Belém. */
const hoje = () =>
  new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Belem' }).format(
    new Date(),
  )
/** "R$ 87,65" (o espaço depois do R$ é o inseparável). */
const reais = (valor: string) => new RegExp(`R\\$\\s${valor}`)

/** Manda de novo, direto ao servidor, o envio que a tela acabou de fazer (a mesma chave): tem de ser recusado e apontar para o que já existe. */
async function enviarDeNovo(
  page: Page,
  primeira: Response,
  idTitulo: number,
): Promise<void> {
  const pedido = primeira.request()
  const corpo = pedido.postDataJSON() as { chave_idempotencia?: string }
  expect(corpo.chave_idempotencia, 'a tela manda a chave de envio').toBeTruthy()
  const segunda = await page.request.post(pedido.url(), {
    headers: { Authorization: pedido.headers()['authorization'] ?? '' },
    data: corpo,
  })
  expect(segunda.status(), await segunda.text()).toBe(409)
  const { detail } = (await segunda.json()) as {
    detail: { mensagem: string; id_titulo: number }
  }
  expect(detail.mensagem).toContain('nada foi lançado de novo')
  expect(detail.id_titulo).toBe(idTitulo)
}

/** O valor de um dado da página do título (o rótulo em cima, o valor embaixo). */
const dado = (onde: Locator, rotulo: string) =>
  onde
    .locator('dl > div')
    .filter({
      has: onde.page().locator('dt', { hasText: new RegExp(`^${rotulo}$`) }),
    })
    .locator('dd')

/** A página do título: o artigo com a descrição como título. */
const paginaDoTitulo = (page: Page, descricao: string) =>
  page
    .locator('article')
    .filter({ has: page.getByRole('heading', { name: descricao, level: 2 }) })

/** Conta os envios (POST) para uma rota da API, para provar que a recusa da tela não chegou ao servidor e que nada foi enviado duas vezes. */
function contarEnvios(page: Page, caminho: string): () => number {
  let envios = 0
  page.on('request', (r) => {
    if (r.method() === 'POST' && new URL(r.url()).pathname === caminho) envios++
  })
  return () => envios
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

async function semViolacoesDoAxe(page: Page, onde: string) {
  // as cores mudam com uma transição curta ao abrir a tela ou a janela: o contraste é medido depois dela
  await page.waitForTimeout(400)
  const { violations } = await new AxeBuilder({ page }).withTags(TAGS).analyze()
  expect(
    violations.map(
      (v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`,
    ),
    `${onde}: sem violações do axe (WCAG 2.2 AA)`,
  ).toEqual([])
}

async function escolherOPrimeiro(lista: Locator): Promise<string> {
  await expect(lista.locator('option').nth(1)).toBeAttached()
  await lista.selectOption({ index: 1 })
  return (await lista.locator('option:checked').textContent())!.trim()
}

// ------------------------------------------------------------------------------------------------ 1. a entrada que já entrou
test('a entrada que já entrou: lançada e baixada de uma vez, numa tela só; a página do título mostra a origem e a baixa', async ({
  page,
}, info) => {
  const vigia = vigiar(page)
  await entrar(page, 'tesoureiro')
  await page.goto('/financeiro/entradas')
  await expect(
    page.getByRole('heading', { name: 'Entradas', level: 1 }),
  ).toBeVisible()
  await page.getByRole('link', { name: 'Novo título' }).click()
  await expect(page).toHaveURL(/\/financeiro\/titulos\/novo\?tipo=entrada$/)
  await expect(
    page.getByRole('heading', { name: 'Novo título', level: 1 }),
  ).toBeVisible()
  const form = formularioDoNovoTitulo(page)
  // quem veio das Entradas já encontra "A receber" marcado
  await expect(
    form
      .getByRole('radiogroup', { name: 'Tipo do título' })
      .getByRole('radio', { name: /^A receber/ }),
  ).toBeChecked()

  await form
    .getByRole('radiogroup', { name: 'Já foi recebido?' })
    .getByText('Sim, já entrou', { exact: true })
    .click()
  const enviar = form.getByRole('button', { name: 'Registrar entrada' })
  await expect(enviar).toBeVisible()
  // o envio vazio é recusado na tela, sem chegar ao servidor
  const envios = contarEnvios(page, '/api/entradas/registrar')
  await enviar.click()
  for (const mensagem of [
    'Descreva o título (pelo menos 3 letras).',
    'Escolha a categoria.',
    'Escreva o valor em reais, por exemplo 240,00.',
    'Escolha o vencimento.',
  ])
    await expect(form.getByText(mensagem)).toBeVisible()
  await ver(page, info, 'novo titulo: entrada ja recebida vazia e recusada')
  expect(envios(), 'a recusa da tela não chega ao servidor').toBe(0)

  await form.locator('#novo-descricao').fill(ENTRADA.descricao)
  const categoria = await escolherOPrimeiro(form.locator('#novo-categoria'))
  await form.locator('#novo-valor').fill(ENTRADA.valor)
  await form.locator('#novo-vencimento').fill(hoje())
  await expect(form.locator('#novo-data-pagamento')).toHaveValue(hoje())
  // sem a forma e sem a conta que recebeu, ainda não vai
  await enviar.click()
  await expect(form.getByText('Escolha a forma de pagamento.')).toBeVisible()
  await expect(form.getByText('Escolha a conta que recebeu.')).toBeVisible()
  expect(envios(), 'a recusa da tela não chega ao servidor').toBe(0)
  await form.locator('#novo-forma').selectOption('Pix')
  await escolherOPrimeiro(form.locator('#novo-contrapartida'))
  await semViolacoesDoAxe(page, 'novo título: entrada já recebida')
  await ver(page, info, 'novo titulo: entrada ja recebida preenchida')

  const [resposta] = await Promise.all([
    page.waitForResponse(
      (r) =>
        r.request().method() === 'POST' &&
        new URL(r.url()).pathname === '/api/entradas/registrar',
    ),
    enviar.click(),
  ])
  expect(resposta.status(), await resposta.text()).toBe(200)
  const corpo = (await resposta.json()) as {
    id_titulo: number
    id_lancamento: number
    numero_sequencial: number
  }
  criados.entrada = corpo.id_titulo
  criados.baixaDaEntrada = corpo.id_lancamento
  expect(envios(), 'um envio só: o título e a baixa juntos').toBe(1)
  await enviarDeNovo(page, resposta, corpo.id_titulo)

  // a página do título: a origem, a categoria, o saldo zerado e a baixa
  await expect(page).toHaveURL(
    new RegExp(`/financeiro/titulos/${corpo.id_titulo}$`),
  )
  await expect(
    page.getByRole('heading', {
      name: `Título nº ${corpo.id_titulo}`,
      level: 1,
    }),
  ).toBeVisible()
  await expect(
    page.getByText(
      `Entrada registrada: lançada e baixada de uma vez (lançamento nº ${corpo.numero_sequencial}).`,
    ),
  ).toBeVisible()
  const titulo = paginaDoTitulo(page, ENTRADA.descricao)
  await expect(
    titulo.locator('header').getByText('Pago', { exact: true }),
  ).toBeVisible()
  await expect(dado(titulo, 'Origem')).toContainText(
    'Entrada registrada já recebida',
  )
  await expect(dado(titulo, 'Origem')).toContainText(
    'Lançada e baixada de uma vez.',
  )
  await expect(dado(titulo, 'Categoria')).toHaveText(categoria)
  await expect(dado(titulo, 'Valor original')).toContainText(
    reais(ENTRADA.valor),
  )
  await expect(dado(titulo, 'Saldo')).toContainText(reais('0,00'))
  const baixas = titulo.getByRole('region', { name: 'Baixas' })
  await expect(baixas.getByRole('listitem')).toHaveCount(1)
  await expect(baixas.getByRole('listitem')).toContainText('Pix')
  await expect(baixas.getByRole('listitem')).toContainText(reais(ENTRADA.valor))
  await expect(baixas.getByRole('listitem')).toContainText('Entrou em')
  await expect(baixas.getByRole('listitem')).toContainText(
    `lançamento nº ${corpo.numero_sequencial}`,
  )
  await expect(
    titulo.getByRole('button', { name: 'Dar baixa', exact: true }),
  ).toHaveCount(0)
  await expect(
    titulo.getByRole('region', { name: 'Auditoria do Conselho Fiscal' }),
  ).toContainText('Ainda não auditado')
  await semViolacoesDoAxe(page, 'página do título (entrada registrada)')
  await ver(
    page,
    info,
    'pagina do titulo: entrada registrada com origem e baixa',
  )

  // na lista das Entradas: pago, com o valor e sem o botão de baixa
  const linha = await procurarTitulo(
    page,
    ENTRADA.descricao,
    '/financeiro/entradas',
  )
  await expect(linha).toHaveCount(1)
  await expect(linha).toContainText('Pago')
  await expect(linha).toContainText(reais(ENTRADA.valor))
  await expect(linha).not.toContainText('falta')
  await expect(linha.getByRole('button', { name: /^Baixar: / })).toHaveCount(0)
  await ver(page, info, 'entradas: a entrada registrada aparece paga')
  expect(vigia.problemas()).toEqual([])
})

// ------------------------------------------------------------------------------------------------ 2. a saída em aberto e a baixa pela janela
test('a saída em aberto: o novo título, a baixa pela janela recusada sem o comprovante (na tela e no servidor) e aceita com ele', async ({
  page,
}, info) => {
  const vigia = vigiar(page)
  await entrar(page, 'tesoureiro')
  const autorizacao = await autorizacaoDaSessao(page, '/financeiro/saidas')
  await expect(
    page.getByRole('heading', { name: 'Saídas', level: 1 }),
  ).toBeVisible()
  await page.getByRole('link', { name: 'Novo título' }).click()
  await expect(page).toHaveURL(/\/financeiro\/titulos\/novo\?tipo=saida$/)
  const form = formularioDoNovoTitulo(page)
  await form.locator('#novo-descricao').fill(SAIDA.descricao)
  await escolherOPrimeiro(form.locator('#novo-categoria'))
  await form.locator('#novo-valor').fill(SAIDA.valor)
  await form.locator('#novo-vencimento').fill(hoje())
  // "Já foi pago?" fica em "Não, vai vencer": o título nasce em aberto
  await expect(
    form
      .getByRole('radiogroup', { name: 'Já foi pago?' })
      .getByRole('radio', { name: 'Não, vai vencer' }),
  ).toBeChecked()
  const [criacao] = await Promise.all([
    page.waitForResponse(
      (r) =>
        r.request().method() === 'POST' &&
        new URL(r.url()).pathname === '/api/titulos/',
    ),
    form.getByRole('button', { name: 'Criar título' }).click(),
  ])
  expect(criacao.status(), await criacao.text()).toBe(200)
  const { id_titulo } = (await criacao.json()) as { id_titulo: number }
  criados.saida = id_titulo
  await expect(page).toHaveURL(new RegExp(`/financeiro/titulos/${id_titulo}$`))
  await expect(
    page.getByText(
      'Título criado. Quando o dinheiro entrar ou sair, use "Dar baixa".',
    ),
  ).toBeVisible()
  let titulo = paginaDoTitulo(page, SAIDA.descricao)
  await expect(
    titulo.locator('header').getByText('Pendente', { exact: true }),
  ).toBeVisible()
  await expect(dado(titulo, 'Origem')).toContainText('Lançado à mão')
  await expect(dado(titulo, 'Saldo')).toContainText(reais(SAIDA.valor))
  await expect(titulo.getByRole('region', { name: 'Baixas' })).toContainText(
    'Nenhuma baixa ainda.',
  )
  await expect(
    titulo.getByRole('button', { name: 'Dar baixa', exact: true }),
  ).toBeVisible()
  await ver(page, info, 'pagina do titulo: saida em aberto')

  // a baixa pela janela, a partir da lista das Saídas
  const linha = await procurarTitulo(
    page,
    SAIDA.descricao,
    '/financeiro/saidas',
  )
  await expect(linha).toHaveCount(1)
  await expect(linha).toContainText('Pendente')
  await expect(linha).toContainText(reais(SAIDA.valor))
  const janela = await abrirJanelaDaBaixa(linha)
  await expect(janela).toHaveAccessibleName('Pagar: dar baixa')
  // a janela já traz o saldo, em reais com vírgula
  await expect(janela.getByLabel('Valor pago (R$) *')).toHaveValue(SAIDA.valor)
  await expect(janela.getByText('Comprovante *', { exact: true })).toBeVisible()
  await janela.getByLabel('Forma de pagamento *').selectOption('Pix')
  const conta = janela.getByLabel('De onde saiu o dinheiro *')
  await escolherOPrimeiro(conta)
  const idConta = Number(await conta.inputValue())

  // sem o comprovante: a janela recusa e nada chega ao servidor
  const envios = contarEnvios(page, '/baixar-titulo/')
  await janela.getByRole('button', { name: 'Confirmar baixa' }).click()
  await expect(
    janela.getByText('Anexe o comprovante: a categoria deste título exige.'),
  ).toBeVisible()
  await expect(janela).toBeVisible()
  expect(envios(), 'a recusa da janela não chega ao servidor').toBe(0)
  await semViolacoesDoAxe(page, 'janela da baixa (sem o comprovante)')
  await ver(page, info, 'janela da baixa: sem o comprovante, recusada')

  // e o servidor recusa o mesmo pedido mandado direto (a regra não mora só na tela)
  const recusa = await page.request.post(`${API_HML}/baixar-titulo/`, {
    headers: { Authorization: autorizacao },
    data: {
      id_titulo,
      valor_pago: SAIDA.valor.replace(',', '.'),
      forma_pagamento: 'Pix',
      id_conta_contabil_contrapartida: idConta,
      data_competencia: `${hoje()}T00:00:00`,
    },
  })
  expect(recusa.status(), await recusa.text()).toBe(400)
  expect(((await recusa.json()) as { detail: string }).detail).toContain(
    'Comprovante obrigatório',
  )

  // com o comprovante, a baixa entra
  await janela.getByLabel('Comprovante *').setInputFiles({
    name: 'comprovante-do-robo.pdf',
    mimeType: 'application/pdf',
    buffer: pdfComTexto(['Comprovante de teste do robo', `Rodada ${S}`]),
  })
  await expect(janela.getByText('Comprovante: anexado.')).toBeVisible()
  const pago = await confirmarBaixa(janela)
  expect(pago.status(), await pago.text()).toBe(200)
  const baixa = (await pago.json()) as {
    id_lancamento: number
    numero_sequencial: number
    saldo_restante: number | string
  }
  criados.baixaDaSaida = baixa.id_lancamento
  expect(Number(baixa.saldo_restante)).toBe(0)
  expect(envios(), 'um envio só').toBe(1)
  await enviarDeNovo(page, pago, id_titulo)
  await expect(janela).toHaveCount(0)
  await expect(
    page.getByText(
      `Baixa registrada (lançamento nº ${baixa.numero_sequencial}). Saldo do título:`,
    ),
  ).toBeVisible()
  await expect(linha).toContainText('Pago')
  await expect(linha).not.toContainText('falta')

  // a página do título: a baixa com o comprovante
  await linha.getByRole('link', { name: SAIDA.descricao }).click()
  await expect(page).toHaveURL(new RegExp(`/financeiro/titulos/${id_titulo}$`))
  titulo = paginaDoTitulo(page, SAIDA.descricao)
  await expect(
    titulo.locator('header').getByText('Pago', { exact: true }),
  ).toBeVisible()
  await expect(dado(titulo, 'Origem')).toContainText('Lançado à mão')
  await expect(dado(titulo, 'Origem')).toContainText('Criado em Novo título.')
  await expect(dado(titulo, 'Saldo')).toContainText(reais('0,00'))
  const baixas = titulo.getByRole('region', { name: 'Baixas' })
  await expect(baixas.getByRole('listitem')).toHaveCount(1)
  await expect(baixas.getByRole('listitem')).toContainText('Saiu de')
  await expect(baixas.getByRole('listitem')).toContainText(reais(SAIDA.valor))
  await expect(
    baixas.getByRole('link', { name: 'Ver comprovante' }),
  ).toBeVisible()
  await semViolacoesDoAxe(page, 'página do título (saída paga)')
  await ver(page, info, 'pagina do titulo: saida paga com o comprovante')
  expect(vigia.problemas()).toEqual([])
})

// ------------------------------------------------------------------------------------------------ 2b. as abas Pix e "Usar crédito"
test('a janela da baixa de uma entrada de associado: Pix e "Usar crédito", sem perder o que já foi escrito em "Dar baixa"', async ({
  page,
}, info) => {
  const vigia = vigiar(page)
  await entrar(page, 'tesoureiro')
  // a conta de adiantamento (Passivo) da rodada, onde a sobra fica guardada
  const adiantamento = `Adiantamento do robô ${S}`
  const conta = await pedirDireto(page, '/plano-contas/', {
    codigo_contabil: `9.6.${S}`,
    descricao_conta: adiantamento,
    tipo: 'Passivo',
  })
  expect(conta.ok, conta.corpo).toBe(true)

  const lancar = (descricao: string, valor: string) =>
    lancarTituloPelaTela(page, {
      tipo: 'A Receber',
      categoria: ' — ', // a primeira categoria da lista
      descricao,
      valor,
      vencimento: hoje(),
      associado: ASSOCIADO,
    })
  // o associado paga 40,00 num título de 30,00: a sobra de 10,00 vira crédito dele
  const PAGO_A_MAIS = `Oferta paga a mais do robô ${S}`
  const COM_CREDITO = `Oferta com crédito do robô ${S}`
  const idPagoAMais = await lancar(PAGO_A_MAIS, '30,00')
  const primeira = await abrirJanelaDaBaixa(
    await procurarTitulo(page, PAGO_A_MAIS, '/financeiro/entradas'),
  )
  await preencherJanelaDaBaixa(primeira, {
    valor: '40,00',
    conta: ' — ', // a primeira conta de banco ou caixa
    adiantamento,
  })
  const aMais = await confirmarBaixa(primeira)
  expect(aMais.status(), await aMais.text()).toBe(200)

  await lancar(COM_CREDITO, '10,00')
  const linha = await procurarTitulo(page, COM_CREDITO, '/financeiro/entradas')
  const janela = await abrirJanelaDaBaixa(linha)
  await expect(janela).toHaveAccessibleName('Receber: dar baixa')
  await janela.getByLabel('Valor pago (R$) *').fill('4,32')
  await janela.getByLabel('Forma de pagamento *').selectOption('Dinheiro')

  await janela.getByRole('tab', { name: 'Pix' }).click()
  await expect(
    janela.locator('svg title', { hasText: 'QR do Pix' }),
  ).toBeAttached()
  await expect(
    janela.getByRole('button', { name: 'Copiar código Pix' }),
  ).toBeVisible()
  await semViolacoesDoAxe(page, 'janela da baixa, aba Pix')
  await ver(page, info, 'janela da baixa: a aba Pix')

  await janela.getByRole('tab', { name: 'Dar baixa' }).click()
  await expect(janela.getByLabel('Valor pago (R$) *')).toHaveValue('4,32')
  await expect(janela.getByLabel('Forma de pagamento *')).toHaveValue(
    'Dinheiro',
  )

  await janela.getByRole('tab', { name: /^Usar crédito · R\$/ }).click()
  await escolherPorTexto(
    janela.getByLabel('Crédito *'),
    `título #${idPagoAMais} — ${PAGO_A_MAIS}`,
  )
  await escolherPorTexto(
    janela.getByLabel('Conta de adiantamento (Passivo) *'),
    adiantamento,
  )
  await semViolacoesDoAxe(page, 'janela da baixa, aba Usar crédito')
  await ver(page, info, 'janela da baixa: a aba Usar credito')
  await janela.getByRole('button', { name: 'Aplicar crédito' }).click()
  await expect(janela).toHaveCount(0)
  await expect(
    page.getByText(
      /^Crédito usado: R\$\s10,00\. Saldo do título: R\$\s0,00\.$/,
    ),
  ).toBeVisible()
  await expect(linha).toContainText('Pago')
  await ver(page, info, 'entradas: o titulo quitado com o credito')
  expect(vigia.problemas()).toEqual([])
})

// ------------------------------------------------------------------------------------------------ 3. no celular
test.describe('no celular', () => {
  test.use({
    viewport: { width: 360, height: 740 },
    isMobile: true,
    hasTouch: true,
    deviceScaleFactor: 2,
  })

  test('o novo título em 3 passos, a página do título, a tela da baixa e o cartão da lista, sem nada rolar de lado', async ({
    page,
  }, info) => {
    const vigia = vigiar(page)
    await entrar(page, 'tesoureiro')
    await page.goto('/financeiro/titulos/novo?tipo=entrada')
    const form = page.getByRole('main').locator('form')
    const passo = (texto: string) =>
      page.getByRole('heading', { name: texto, level: 2 })
    await expect(passo('Passo 1 de 3 · O que é')).toBeVisible()
    await semRolagemLateral(page, 'novo título no celular, passo 1')
    // o passo vazio não avança
    await form.getByRole('button', { name: 'Continuar' }).click()
    await expect(
      form.getByText('Descreva o título (pelo menos 3 letras).'),
    ).toBeVisible()
    await expect(passo('Passo 1 de 3 · O que é')).toBeVisible()
    await ver(page, info, 'celular: novo titulo, passo 1 vazio recusado')

    await form.locator('#novo-descricao').fill(NO_CELULAR.descricao)
    await escolherOPrimeiro(form.locator('#novo-categoria'))
    await form.getByRole('button', { name: 'Continuar' }).click()
    await expect(passo('Passo 2 de 3 · Valor e de quem')).toBeVisible()
    await form.locator('#novo-valor').fill(NO_CELULAR.valor)
    await form.locator('#novo-vencimento').fill(hoje())
    await semRolagemLateral(page, 'novo título no celular, passo 2')
    await form.getByRole('button', { name: 'Continuar' }).click()
    await expect(passo('Passo 3 de 3 · Já foi recebido?')).toBeVisible()
    await semRolagemLateral(page, 'novo título no celular, passo 3')
    await ver(page, info, 'celular: novo titulo, passo 3')
    // nenhuma resposta vem marcada: um toque a mais no "Continuar" não cria nada, e o botão só funciona depois da escolha
    const resposta = form.getByRole('radiogroup', { name: 'Já foi recebido?' })
    await expect(resposta.getByRole('radio', { checked: true })).toHaveCount(0)
    await expect(
      form.getByRole('button', { name: 'Criar título' }),
    ).toBeDisabled()
    await resposta.getByText('Não, vai vencer', { exact: true }).click()
    const [criacao] = await Promise.all([
      page.waitForResponse(
        (r) =>
          r.request().method() === 'POST' &&
          new URL(r.url()).pathname === '/api/titulos/',
      ),
      form.getByRole('button', { name: 'Criar título' }).click(),
    ])
    expect(criacao.status(), await criacao.text()).toBe(200)
    const { id_titulo } = (await criacao.json()) as { id_titulo: number }
    criados.noCelular = id_titulo

    // a página do título e a tela própria da baixa
    await expect(page).toHaveURL(
      new RegExp(`/financeiro/titulos/${id_titulo}$`),
    )
    await expect(
      dado(paginaDoTitulo(page, NO_CELULAR.descricao), 'Origem'),
    ).toContainText('Lançado à mão')
    await semRolagemLateral(page, 'página do título no celular')
    await ver(page, info, 'celular: pagina do titulo em aberto')
    await page.getByRole('button', { name: 'Dar baixa', exact: true }).click()
    await expect(page).toHaveURL(
      new RegExp(`/financeiro/titulos/${id_titulo}/baixa$`),
    )
    await expect(
      page.getByRole('heading', { name: 'Dar baixa', level: 1 }),
    ).toBeVisible()
    const baixa = page.getByRole('main').locator('form')
    await expect(baixa.getByLabel('Valor pago (R$) *')).toHaveValue(
      NO_CELULAR.valor,
    )
    await baixa.getByLabel('Forma de pagamento *').selectOption('Pix')
    await escolherOPrimeiro(baixa.getByLabel('Conta que recebeu *'))
    await semRolagemLateral(page, 'tela da baixa no celular')
    await semViolacoesDoAxe(page, 'tela da baixa no celular')
    await ver(page, info, 'celular: tela da baixa preenchida')
    const pago = await confirmarBaixa(baixa)
    expect(pago.status(), await pago.text()).toBe(200)
    criados.baixaNoCelular = (
      (await pago.json()) as { id_lancamento: number }
    ).id_lancamento
    await expect(page).toHaveURL(
      new RegExp(`/financeiro/titulos/${id_titulo}$`),
    )
    await expect(
      page.getByText(/^Baixa registrada \(lançamento nº/),
    ).toBeVisible()
    await expect(
      paginaDoTitulo(page, NO_CELULAR.descricao)
        .locator('header')
        .getByText('Pago', { exact: true }),
    ).toBeVisible()
    await semRolagemLateral(page, 'página do título pago no celular')

    // o cartão da lista das Entradas
    const cartao = await procurarTitulo(
      page,
      NO_CELULAR.descricao,
      '/financeiro/entradas',
    )
    await expect(cartao).toHaveCount(1)
    await expect(cartao).toContainText('Pago')
    await expect(cartao).toContainText(reais(NO_CELULAR.valor))
    await semRolagemLateral(page, 'lista das entradas no celular')
    await ver(page, info, 'celular: o cartao da entrada paga')
    expect(vigia.problemas()).toEqual([])
  })
})

// ------------------------------------------------------------------------------------------------ 4. a Auditoria
test('a Auditoria (o Presidente): a entrada registrada, as baixas e os títulos novos', async ({
  page,
}, info) => {
  const vigia = vigiar(page)
  await entrar(page, 'presidente')
  const naAuditoria = async (tabela: string, acao: string, id: number) => {
    await page.goto(`/auditoria?tabela=${tabela}&acao=${acao}`)
    await expect(
      page.getByRole('heading', { name: 'Auditoria', level: 1 }),
    ).toBeVisible()
    const linha = page
      .getByRole('row')
      .filter({ has: page.locator(`[data-acao="${acao}"]`) })
      .filter({
        has: page.getByRole('cell', { name: String(id), exact: true }),
      })
    await expect(linha, `${acao} nº ${id} na Auditoria`).toHaveCount(1)
    return linha
  }

  const entrada = await naAuditoria(
    'titulos_financeiros',
    'REGISTRAR_ENTRADA',
    criados.entrada,
  )
  await expect(entrada).toContainText('Entrada registrada')
  await ver(page, info, 'auditoria: entrada registrada', {
    paginaInteira: false,
  })
  for (const id of [
    criados.baixaDaEntrada,
    criados.baixaDaSaida,
    criados.baixaNoCelular,
  ]) {
    const baixa = await naAuditoria('lancamentos_contabeis', 'BAIXA_TITULO', id)
    await expect(baixa).toContainText('Pagamento de título registrado')
  }
  await ver(page, info, 'auditoria: as baixas', { paginaInteira: false })
  for (const id of [criados.saida, criados.noCelular])
    await naAuditoria('titulos_financeiros', 'CREATE', id)
  await ver(page, info, 'auditoria: os titulos novos', { paginaInteira: false })
  await sair(page)
  expect(vigia.problemas()).toEqual([])
})
