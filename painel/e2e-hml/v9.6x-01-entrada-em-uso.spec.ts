import fs from 'node:fs'

import { expect, test, type Locator, type Page } from '@playwright/test'

import {
  API_HML,
  autorizacaoDaSessao,
  campo,
  cpfValido,
  entrar,
  exigirHomologacao,
  garantirExercicio,
  preencherNovoAssociado,
  procurarContaFinanceira,
  RODADA,
  ver,
  vigiar,
} from './apoio'

// v9.6x - A ENTRADA EM USO: o que falta para a primeira carga, pelas telas da homologação (sem segundo passo, a decisão do Presidente para o banco de teste):
//  1. Contas financeiras: o saldo inicial (valor negativo recusado, conferência antes de gravar, uma vez por conta, correção por estorno), e o mês da
//     conta fechando com o extrato;
//  2. Novo associado e ficha: a data de entrada de quem já era associado, a do futuro recusada, a correção na Auditoria;
//  3. Importar: a categoria escrita de outro jeito é aceita; a que não existe, a pessoa repetida e o contato que não vale são apontados na prévia, com a linha
//     da planilha; a ficha de quem veio sem contato aceita a data de entrada; a cobrança começa no mês da regra do sistema e deixa de fora quem
//     entrou depois (só a prévia: nada é gerado).
// A conta financeira é só desta rodada: fechar o mês dela não trava nenhum outro roteiro.
test.describe.configure({ mode: 'serial' })
test.beforeAll(() => exigirHomologacao())

const CONTA = `Banco do robô ${RODADA}`
const PATRIMONIO = `Patrimônio do robô ${RODADA}`
const PESSOA = `Antiga Robo Entrada ${RODADA} de Teste`
const HOJE = new Intl.DateTimeFormat('en-CA', {
  timeZone: 'America/Belem',
}).format(new Date())
const MES = HOJE.slice(0, 7)
const br = (dia: string) => dia.split('-').reverse().join('/')
const mesAntes = (quantos: number) =>
  new Date(
    Date.UTC(Number(MES.slice(0, 4)), Number(MES.slice(5)) - 1 - quantos),
  )
    .toISOString()
    .slice(0, 7)
const MES_PASSADO = mesAntes(1)
// o mês passado só fecha a partir do dia combinado deste mês; o anterior a ele já fecha em qualquer dia
const MES_FECHAVEL = mesAntes(2)

let idConta = 0

async function naAuditoria(
  page: Page,
  tabela: string,
  acao: string,
  registro: number,
): Promise<Locator> {
  await page.goto(`/auditoria?tabela=${tabela}`)
  const linha = page
    .getByRole('row')
    .filter({ has: page.locator(`[data-acao="${acao}"]`) })
    .filter({
      has: page.getByRole('cell', { name: String(registro), exact: true }),
    })
    .first()
  await expect(linha, `a Auditoria registra ${acao}`).toBeVisible()
  return linha
}

test('saldo inicial: recusa valor negativo, confere antes de gravar, corrige por estorno, e o mês fecha com o extrato', async ({
  page,
}, info) => {
  test.setTimeout(300_000)
  const vigia = vigiar(page)
  await entrar(page, 'presidente')
  const autorizacao = await autorizacaoDaSessao(page, '/financeiro')
  const cab = { headers: { Authorization: autorizacao } }
  await garantirExercicio(page, autorizacao, Number(MES_FECHAVEL.slice(0, 4)))
  // preparo pela API: as telas do plano de contas e da conta financeira são do roteiro v5.4e-01
  const criarConta = async (sufixo: string, nome: string, tipo: string) => {
    const r = await page.request.post(`${API_HML}/plano-contas/`, {
      ...cab,
      data: {
        codigo_contabil: `9.${RODADA}.${sufixo}`,
        descricao_conta: nome,
        tipo,
      },
    })
    expect(r.status(), await r.text()).toBe(200)
    return ((await r.json()) as { id_conta: number }).id_conta
  }
  const patrimonio = await criarConta('2', PATRIMONIO, 'Patrimônio Líquido')
  const r = await page.request.post(`${API_HML}/api/contas-financeiras/`, {
    ...cab,
    data: {
      id_conta: await criarConta('1', CONTA, 'Ativo'),
      tipo_conta_financeira: 'Conta Corrente',
    },
  })
  expect(r.status(), await r.text()).toBe(200)
  idConta = ((await r.json()) as { id_conta_financeira: number })
    .id_conta_financeira

  await page.goto('/financeiro/contas-financeiras')
  await procurarContaFinanceira(page, String(RODADA))
  const lancarNaTela = page.getByRole('button', {
    name: new RegExp(`^Lançar saldo inicial: .*${RODADA}`),
  })
  const janela = page.getByRole('alertdialog')
  const lancar = async (valor: string) => {
    await lancarNaTela.click()
    await janela.getByLabel('Saldo inicial (R$)').fill(valor)
    await janela
      .getByLabel('Data de início dos lançamentos')
      .fill(`${MES_FECHAVEL}-01`)
    await janela
      .getByLabel('Conta de patrimônio')
      .selectOption(String(patrimonio))
    await janela
      .getByLabel('De onde vem este valor')
      .fill('Relatório inventado do robô')
    await janela.getByRole('button', { name: 'Conferir' }).click()
  }

  await lancar('-10')
  await expect(janela.getByText(/maior que zero/)).toBeVisible()
  await ver(page, info, 'saldo inicial negativo: recusado')
  await janela.getByRole('button', { name: 'Cancelar' }).click()

  await lancar('125,40')
  await expect(janela.getByText('Confira antes de lançar')).toBeVisible()
  await expect(janela).toContainText(
    `01/${MES_FECHAVEL.slice(5)}/${MES_FECHAVEL.slice(0, 4)}`,
  )
  await ver(page, info, 'saldo inicial: a conferencia antes de gravar')
  await janela.getByRole('button', { name: 'Lançar saldo inicial' }).click()
  await expect(page.getByText(/Saldo inicial: R\$\s125,40/)).toBeVisible()
  await expect(lancarNaTela).toHaveCount(0)

  // uma vez por conta: o servidor também recusa
  const repetido = await page.request.post(
    `${API_HML}/api/contas-financeiras/${idConta}/saldo-inicial`,
    {
      ...cab,
      data: {
        valor: '1.00',
        data: `${MES_FECHAVEL}-01`,
        id_conta_patrimonio: patrimonio,
        origem: 'Repetido',
      },
    },
  )
  expect(repetido.status()).toBe(409)

  await page
    .getByRole('button', {
      name: new RegExp(`^Corrigir saldo inicial: .*${RODADA}`),
    })
    .click()
  await janela.getByLabel('Motivo da correção').fill('Valor trocado pelo robô')
  await ver(page, info, 'corrigir o saldo inicial: o motivo do estorno')
  await janela.getByRole('button', { name: 'Estornar para corrigir' }).click()
  await expect(lancarNaTela).toBeVisible()
  await lancar('1.250,40')
  await janela.getByRole('button', { name: 'Lançar saldo inicial' }).click()
  await expect(page.getByText(/Saldo inicial: R\$\s1\.250,40/)).toBeVisible()
  await ver(page, info, 'saldo inicial corrigido')

  // não é receita nem despesa, e o mês da conta fecha com o extrato
  const relatorio = await page.request.get(
    `${API_HML}/api/relatorios/receitas-despesas?data_inicio=${MES_FECHAVEL}-01&data_fim=${HOJE}`,
    cab,
  )
  expect(relatorio.status()).toBe(200)
  expect(await relatorio.text()).not.toContain(String(RODADA))
  await page.goto('/financeiro/conciliacao')
  const form = page
    .locator('section')
    .filter({ has: page.getByRole('heading', { name: 'Fechamento mensal' }) })
    .locator('form')
  await form.getByPlaceholder('AAAA-MM').fill(MES_FECHAVEL)
  await expect(
    form.locator('option', { hasText: CONTA }),
    'a conta aparece na lista',
  ).toHaveCount(1)
  await form.locator('select').selectOption(String(idConta))
  await form.getByPlaceholder('Saldo do extrato (R$)').fill('1250.40')
  await form.getByRole('button', { name: 'Fechar mês' }).click()
  await expect(
    page.getByText(`${MES_FECHAVEL} — conta financeira #${idConta}`),
  ).toBeVisible()
  await ver(page, info, 'o mes fecha com o extrato', { paginaInteira: false })
  await naAuditoria(page, 'contas_financeiras', 'SALDO_INICIAL', idConta)
  await ver(page, info, 'auditoria: saldo inicial', { paginaInteira: false })
  expect(vigia.problemas()).toEqual([])
})

test('data de entrada: a do futuro é recusada, a antiga fica na ficha, e a correção vai para a Auditoria', async ({
  page,
}, info) => {
  test.setTimeout(240_000)
  const vigia = vigiar(page)
  await entrar(page, 'presidente')
  await page.goto('/associados/novo')
  const entrada = page.getByLabel('Data de entrada na associação')
  await entrada.fill(`${Number(HOJE.slice(0, 4)) + 1}-01-01`)
  await page.getByRole('button', { name: 'Continuar' }).click()
  await expect(
    page.getByText('A data de entrada não pode estar no futuro.'),
  ).toBeVisible()
  await ver(page, info, 'data de entrada no futuro: recusada')
  await entrada.fill('2015-03-31')
  await preencherNovoAssociado(page, {
    nome: PESSOA,
    cpf: cpfValido(630000000 + (RODADA % 69000000)),
    email: `entrada.${RODADA}@homologacao.example.com`,
    telefone: `9193${String(RODADA).slice(-7)}`,
  })
  await expect(page.getByText('31/03/2015')).toBeVisible()
  await ver(page, info, 'novo associado: a data de entrada no resumo')
  await page.getByRole('button', { name: 'Cadastrar associado' }).click()
  await expect(page).toHaveURL(/\/associados$/)
  await page.getByLabel('Filtrar').fill(PESSOA)
  await page.getByRole('link', { name: PESSOA, exact: true }).click()
  await expect(entrada).toHaveValue('2015-03-31')
  const id = Number(new URL(page.url()).pathname.split('/').pop())
  await entrada.fill('2014-02-10')
  const gravado = page.waitForResponse(
    (r) =>
      r.request().method() === 'PUT' &&
      r.url().endsWith(`/api/associados/${id}`),
  )
  await page
    .getByRole('button', { name: /^Salvar/ })
    .first()
    .click()
  expect((await gravado).status()).toBe(200)
  await page.reload()
  await expect(entrada).toHaveValue('2014-02-10')
  await expect(campo(page, 'Nome completo *')).toHaveValue(PESSOA)
  await ver(page, info, 'ficha com a data de entrada corrigida')
  await naAuditoria(page, 'associados', 'UPDATE', id)
  await ver(page, info, 'auditoria: correcao da data de entrada', {
    paginaInteira: false,
  })
  expect(vigia.problemas()).toEqual([])
})

test('importar: a categoria escrita de outro jeito é aceita, a que não existe é apontada antes de gravar; a ficha de quem veio sem contato aceita a data de entrada', async ({
  page,
}, info) => {
  test.setTimeout(240_000)
  const vigia = vigiar(page)
  await entrar(page, 'presidente')
  await page.goto('/associados/importar')
  const cpf = (k: number) =>
    cpfValido(640000000 + ((RODADA + k * 130363) % 50000000))
  const nome = (k: string) => `Planilha ${k} Robo Entrada ${RODADA} de Teste`
  const linhas = [
    'Nome completo;CPF;E-mail;Telefone;Data de nascimento;Categoria;Data de entrada',
    `${nome('Um')};${cpf(1)};nao tem;99123;;FUNDADOR;10/03/2015`,
    `${nome('Dois')};${cpf(2)};;;;Sócio;10/03/2015`,
    ';;;;;;',
    `${nome('Três')};${cpf(3)};;;;;`,
    `${nome('Três')};${cpf(3)};;;;;`,
    `${nome('Quatro')};${cpf(4)};;;;;01/01/1890`,
  ]
  fs.mkdirSync('prints-hml/tmp', { recursive: true })
  const arquivo = `prints-hml/tmp/entrada-${RODADA}.csv`
  // como o Excel em português salva (ANSI): os acentos têm de chegar certos
  fs.writeFileSync(arquivo, linhas.join('\r\n'), 'latin1')
  await page.locator('input[type="file"]').setInputFiles(arquivo)
  await page.getByRole('button', { name: 'Continuar' }).click()
  const linha = (k: string) =>
    page.getByRole('row').filter({ hasText: nome(k) })
  await expect(linha('Um')).toContainText('Fundador')
  await expect(linha('Um')).toContainText('10/03/2015')
  await expect(linha('Dois')).toContainText('A categoria “Sócio” não existe')
  await expect(linha('Um')).toContainText('E-mail “nao tem” não vale')
  await expect(linha('Um')).toContainText('Telefone “99123” não vale')
  await expect(linha('Três').first()).toContainText('Efetivo')
  await expect(linha('Três').first()).toContainText('hoje')
  await expect(linha('Três').last()).toContainText(
    'É a mesma pessoa da linha 5.',
  )
  await expect(
    linha('Quatro').getByRole('cell', { name: '7', exact: true }),
  ).toBeVisible()
  await expect(linha('Quatro')).toContainText('antiga demais')
  await expect(
    page.getByText(/1 pessoa\(s\) sem a data de entrada/),
  ).toContainText(br(HOJE))
  await ver(page, info, 'importacao: categoria e entrada na previa')
  await page.getByRole('button', { name: 'Continuar' }).click()
  await page.getByRole('button', { name: 'Confirmar importação' }).click()
  await expect(page.getByText(/2 criado\(s\)/)).toBeVisible()
  await ver(page, info, 'importacao: so as duas certas foram criadas')

  // quem veio sem contato nem endereço: a ficha aceita só a data de entrada
  await page.goto('/associados')
  await page.getByLabel('Filtrar').fill(nome('Um'))
  await page.getByRole('link', { name: nome('Um'), exact: true }).click()
  const entrada = page.getByLabel('Data de entrada na associação')
  await expect(entrada).toHaveValue('2015-03-10')
  await entrada.fill('2014-03-10')
  const gravado = page.waitForResponse((r) => r.request().method() === 'PUT')
  await page.getByRole('button', { name: 'Salvar alterações' }).click()
  expect((await gravado).status()).toBe(200)
  await page.reload()
  await expect(entrada).toHaveValue('2014-03-10')
  await ver(page, info, 'ficha sem contato: a data de entrada corrigida')
  expect(vigia.problemas()).toEqual([])
})

test('início da cobrança: o mês anterior à regra não é cobrado; a cobrança do mês passado deixa de fora quem entrou depois', async ({
  page,
}, info) => {
  test.setTimeout(240_000)
  const vigia = vigiar(page)
  await entrar(page, 'presidente')
  const autorizacao = await autorizacaoDaSessao(page, '/regras')
  const cab = { headers: { Authorization: autorizacao } }
  const regra = page.locator('li[data-chave="INICIO_DA_COBRANCA"]')
  const campoDaRegra = regra.getByRole('textbox')
  await expect(campoDaRegra).toBeVisible()
  const antes = await campoDaRegra.inputValue()
  const gravar = async (valor: string) => {
    await page.goto('/regras')
    await expect(campoDaRegra).toBeVisible()
    if ((await campoDaRegra.inputValue()) === valor) return
    await campoDaRegra.fill(valor)
    await regra.getByRole('button', { name: 'Salvar' }).click()
    await expect(regra.getByText('Salvo.')).toBeVisible()
  }
  const mes = page.getByLabel('Mês da cobrança')
  const opcao = (valor: string) => mes.locator(`option[value="${valor}"]`)
  try {
    await campoDaRegra.fill('janeiro')
    await regra.getByRole('button', { name: 'Salvar' }).click()
    await expect(regra.getByRole('alert')).toContainText('2027-01')
    await ver(page, info, 'inicio da cobranca: so aceita um mes', {
      paginaInteira: false,
    })

    await gravar(MES)
    await page.goto('/financeiro/gerar-cobrancas')
    await expect(opcao(MES)).toHaveCount(1)
    await expect(opcao(MES_PASSADO)).toHaveCount(0)
    const recusada = await page.request.post(
      `${API_HML}/api/contribuicoes/gerar-cobrancas/`,
      { ...cab, data: { competencia: MES_PASSADO, confirmar: false } },
    )
    expect(recusada.status(), await recusada.text()).toBe(400)
    expect(await recusada.text()).toContain('a cobrança pelo sistema começa em')

    await gravar(`${Number(MES.slice(0, 4)) - 1}-01`)
    await page.goto('/financeiro/gerar-cobrancas')
    await expect(opcao(MES_PASSADO)).toHaveCount(1)
    await mes.selectOption(MES_PASSADO)
    await page.getByRole('button', { name: 'Ver prévia' }).click()
    await expect(
      page.getByText(
        /fora desta cobrança: a data de entrada é depois deste mês/,
      ),
    ).toBeVisible({ timeout: 60_000 })
    await expect(
      page.getByText(`Planilha Três Robo Entrada ${RODADA} de Teste`),
    ).toHaveCount(0)
    await ver(
      page,
      info,
      'cobranca do mes passado: quem entrou depois fica fora',
    )
  } finally {
    // a regra volta ao que era, para os outros roteiros
    await page.request.put(`${API_HML}/api/configuracoes/INICIO_DA_COBRANCA`, {
      ...cab,
      data: { valor: antes },
    })
  }
  expect(vigia.problemas()).toEqual([])
})
