import { expect, test, type Locator, type Page } from '@playwright/test'

import {
  API_HML,
  cpfValido,
  entrar,
  escolherPorTexto,
  exigirHomologacao,
  irParaAParteDoEvento,
  RODADA,
  ver,
  vigiar,
} from './apoio'

// v5.4f-04 (12/2026) - o DINHEIRO de um evento pago depois que alguma coisa muda, ao vivo e pelas telas: cancelar quem não pagou encerra a cobrança; cancelar quem pagou
// avisa a secretaria; a isenção troca a cobrança de quem já está inscrito; quem desiste pelo link recebe a parte da regra do evento, e o estorno do pagamento ajusta a
// devolução; o evento cancelado encerra as cobranças e, se voltar, elas voltam; o fechamento conta o que entrou sem centro de custo. Mais as recusas da inscrição pública.
// O roteiro cria o SEU evento e as SUAS pessoas (nomes com a rodada) e não depende de nenhum outro. O que ele monta pela API: o evento com a cobrança e a política de
// devolução (as telas são provadas no v5.4f-02 e -03), a inscrição (o formulário do site não cobra) e o pagamento (a baixa pela tela é a do v5.4f-03).
test.describe.configure({ mode: 'serial', timeout: 300_000 })
test.beforeAll(() => exigirHomologacao())

const S = String(RODADA)
const TITULO = `Encontro pago do robô ${S}`
const LINK = `Pessoa Desistente ${S}`
const NAO_PAGOU = `Pessoa Sem Pagar ${S}`
const PAGOU = `Pessoa Pagante ${S}`
const ISENTA = `Pessoa Isenta ${S}`
const MOTIVO_DO_ESTORNO = `Teste do robô ${S}: o Pix não era desta inscrição`

type Resposta = { status: number; corpo: Record<string, unknown> }
type Participante = {
  nome_completo: string
  id_inscricao: number
  token_cancelamento: string
  valor_cobrado: number
}

let idEvento = 0
let caixa = 0
let autorizacao = ''
const inscrita: Record<string, Participante> = {}

function guardarSessao(page: Page): void {
  page.on('request', (r) => {
    const cab = r.headers()['authorization']
    if (cab && r.url().startsWith(API_HML)) autorizacao = cab
  })
}

async function entrarComoPresidente(page: Page): Promise<void> {
  autorizacao = ''
  guardarSessao(page)
  await entrar(page, 'presidente')
  await expect.poll(() => autorizacao, { timeout: 15_000 }).not.toBe('')
}

async function chamar(
  page: Page,
  metodo: 'GET' | 'POST' | 'PUT',
  caminho: string,
  dados?: object,
): Promise<Resposta> {
  const r = await page.request.fetch(`${API_HML}${caminho}`, {
    method: metodo,
    headers: caminho.startsWith('/api/publico')
      ? {}
      : { Authorization: autorizacao },
    ...(dados ? { data: dados } : {}),
  })
  return {
    status: r.status(),
    corpo: (await r.json()) as Record<string, unknown>,
  }
}

async function certo(
  page: Page,
  metodo: 'GET' | 'POST' | 'PUT',
  caminho: string,
  dados?: object,
): Promise<Record<string, unknown>> {
  const r = await chamar(page, metodo, caminho, dados)
  expect(r.status, `${metodo} ${caminho}: ${JSON.stringify(r.corpo)}`).toBe(200)
  return r.corpo
}

/** O corpo do formulário do site. `k` escolhe o CPF inventado; `extras` são os outros do grupo, o cupom ou a sessão. */
async function pedido(
  page: Page,
  nome: string,
  k: number,
  extras: object = {},
): Promise<object> {
  const { versao } = await certo(
    page,
    'GET',
    '/api/publico/eventos/consentimento-lgpd',
  )
  return {
    nome_completo: nome,
    cpf: cpfDa(k),
    email: `dinheiro.${k}.${S}@homologacao.example.com`,
    telefone: '91988887777',
    consentimento_lgpd: true,
    versao_texto_consentimento: versao,
    ...extras,
  }
}
const cpfDa = (k: number) =>
  cpfValido(300_000_000 + ((RODADA + k * 6007) % 190_000_000))

const dataFutura = (dias: number) =>
  `${new Date(Date.now() + dias * 86_400_000).toISOString().slice(0, 10)}T19:00:00`

/** Os títulos que a tela acha com o texto (todos os períodos e situações). */
async function titulos(page: Page, busca: string): Promise<Locator> {
  await page.goto(
    `/financeiro/titulos?periodo=todos&busca=${encodeURIComponent(busca)}`,
  )
  await expect(
    page.getByRole('heading', { name: 'Títulos', level: 1 }),
  ).toBeVisible()
  const cartoes = page
    .locator('div.rounded-md.border')
    .filter({ hasText: busca })
  await expect(cartoes.first()).toBeVisible()
  return cartoes
}

const cobrancaDe = async (page: Page, nome: string): Promise<Locator> =>
  (await titulos(page, nome)).filter({ hasText: `Inscrição de ${nome}` })

async function parteDoEvento(page: Page, titulo: string): Promise<Locator> {
  await page.goto(`/eventos?evento=${idEvento}`)
  await expect(
    page.getByRole('heading', { name: TITULO, level: 2 }),
  ).toBeVisible()
  await irParaAParteDoEvento(page, titulo)
  return page
    .getByRole('heading', { name: titulo, level: 3, exact: true })
    .locator('xpath=(ancestor::div[count(.//h3)=1])[1]')
}

async function linhaDoInscrito(page: Page, nome: string): Promise<Locator> {
  const inscritos = await parteDoEvento(
    page,
    'Inscritos no evento (autoatendimento pelo painel)',
  )
  const linha = inscritos
    .locator('div.rounded-md.border.p-2')
    .filter({ hasText: nome })
  await expect(linha).toBeVisible()
  return linha
}

async function abrirASituacao(page: Page): Promise<Locator> {
  await page.goto(`/eventos?evento=${idEvento}`)
  const situacao = page.getByRole('region', { name: 'Situação do evento' })
  await expect(situacao).toBeVisible()
  return situacao
}

/** A linha da Auditoria da ação naquele registro (a mais recente). */
async function naAuditoria(
  page: Page,
  tabela: string,
  acao: string,
  registro: number,
): Promise<void> {
  await page.goto(`/auditoria?tabela=${encodeURIComponent(tabela)}`)
  await expect(
    page
      .getByRole('row')
      .filter({ has: page.locator(`[data-acao="${acao}"]`) })
      .filter({
        has: page.getByRole('cell', { name: String(registro), exact: true }),
      })
      .first(),
    `${acao} de ${tabela} nº ${registro} na Auditoria`,
  ).toBeVisible()
}

async function idDaCobranca(page: Page, nome: string): Promise<number> {
  const lista = (await certo(
    page,
    'GET',
    `/api/inscricoes/?contexto_tipo=Evento&id_contexto=${idEvento}`,
  )) as unknown as { id_inscricao: number; id_titulo_cobranca: number }[]
  const achada = lista.find(
    (i) => i.id_inscricao === inscrita[nome]?.id_inscricao,
  )
  expect(achada?.id_titulo_cobranca, `cobrança de ${nome}`).toBeTruthy()
  return achada!.id_titulo_cobranca
}

/** A tesouraria registra o pagamento sem escolher centro de custo, como a tela manda por padrão. */
async function pagar(page: Page, nome: string, valor: number): Promise<void> {
  await certo(page, 'POST', '/baixar-titulo/', {
    id_titulo: await idDaCobranca(page, nome),
    valor_pago: valor,
    forma_pagamento: 'Pix de teste',
    id_conta_contabil_contrapartida: caixa,
  })
}

test('evento de R$ 100 que devolve 50% fora do prazo: quatro pessoas inscritas e uma cobrança para cada uma, com o número da inscrição', async ({
  page,
}, info) => {
  const vigia = vigiar(page)
  await entrarComoPresidente(page)
  const plano = (await certo(page, 'GET', '/api/plano-contas/')) as unknown as {
    id_conta: number
    tipo: string
    sintetica: boolean
  }[]
  const conta = (tipo: string) =>
    plano.find((c) => c.tipo === tipo && !c.sintetica)?.id_conta ?? 0
  caixa = conta('Ativo')
  expect(
    caixa * conta('Receita'),
    'as contas de teste existem',
  ).toBeGreaterThan(0)

  idEvento = Number(
    (
      await certo(page, 'POST', '/api/eventos/', {
        titulo: TITULO,
        categoria: 'PALESTRA',
        visibilidade: 'Pública',
        vagas: 10,
        data_hora_inicio: dataFutura(20),
      })
    )['id_evento'],
  )
  await certo(page, 'PUT', `/api/eventos/${idEvento}/cobranca-config`, {
    valor_base: 100,
    id_conta_contabil_receita: conta('Receita'),
  })
  // o evento é daqui a 20 dias e o prazo pede 60: quem desistir hoje já está fora do prazo
  await certo(page, 'PUT', `/api/eventos/${idEvento}/reembolso-config`, {
    prazo_cancelamento_horas: 60 * 24,
    percentual_reembolso_cancelamento: 50,
  })
  const inscrevendo = await certo(
    page,
    'POST',
    `/api/publico/eventos/${idEvento}/inscrever-se`,
    await pedido(page, LINK, 1, {
      participantes_adicionais: [NAO_PAGOU, PAGOU, ISENTA].map((nome, i) => ({
        nome_completo: nome,
        cpf: cpfDa(2 + i),
      })),
    }),
  )
  for (const p of inscrevendo['participantes'] as Participante[]) {
    expect(Number(p.valor_cobrado), p.nome_completo).toBe(100)
    inscrita[p.nome_completo] = p
  }
  expect(Object.keys(inscrita)).toHaveLength(4)

  const cartoes = await titulos(page, `em '${TITULO}'`)
  await expect(cartoes).toHaveCount(4)
  for (const nome of [LINK, NAO_PAGOU, PAGOU, ISENTA]) {
    const cartao = cartoes.filter({ hasText: `Inscrição de ${nome}` })
    await expect(cartao).toContainText('Pendente')
    await expect(cartao).toContainText(
      `(inscrição nº ${inscrita[nome]?.id_inscricao})`,
    )
  }
  await ver(page, info, 'quatro cobrancas com o numero da inscricao')
  expect(vigia.problemas()).toEqual([])
})

test('inscrição pública: sessão de outro evento e cupom que não existe são recusados', async ({
  page,
}) => {
  const vigia = vigiar(page)
  await entrarComoPresidente(page)
  const outro = Number(
    (
      await certo(page, 'POST', '/api/eventos/', {
        titulo: `Outro encontro do robô ${S}`,
        categoria: 'PALESTRA',
        visibilidade: 'Interna',
        data_hora_inicio: dataFutura(30),
      })
    )['id_evento'],
  )
  const { id_sessao } = await certo(
    page,
    'POST',
    `/api/eventos/${outro}/sessoes`,
    { titulo: 'Sessão do outro encontro', data_hora_inicio: dataFutura(30) },
  )
  const rota = `/api/publico/eventos/${idEvento}/inscrever-se`
  const deOutro = await chamar(
    page,
    'POST',
    rota,
    await pedido(page, `Pessoa Recusada ${S}`, 11, { id_sessao }),
  )
  const inexistente = await chamar(
    page,
    'POST',
    rota,
    await pedido(page, `Pessoa Recusada ${S}`, 11, { id_sessao: 987654321 }),
  )
  expect(deOutro.status).toBe(404)
  expect(deOutro, 'a mesma resposta da sessão que não existe').toEqual(
    inexistente,
  )
  const semCupom = await chamar(
    page,
    'POST',
    rota,
    await pedido(page, `Pessoa Recusada ${S}`, 11, {
      codigo_cupom: `NAOEXISTE${S}`,
    }),
  )
  expect(semCupom.status, JSON.stringify(semCupom.corpo)).toBe(404)
  const lista = await certo(
    page,
    'GET',
    `/api/inscricoes/?contexto_tipo=Evento&id_contexto=${idEvento}`,
  )
  expect(lista, 'ninguém ficou inscrito pela metade').toHaveLength(4)
  expect(vigia.problemas()).toEqual([])
})

test('cancelar pelo painel: quem não pagou deixa de dever; quem pagou aparece com o aviso do valor', async ({
  page,
}, info) => {
  const vigia = vigiar(page)
  await entrarComoPresidente(page)
  const semPagar = await linhaDoInscrito(page, NAO_PAGOU)
  await semPagar.locator('select').selectOption('Cancelado')
  await expect(
    semPagar.locator('span').filter({ hasText: /^Cancelado$/ }),
  ).toBeVisible()
  await expect(semPagar.getByRole('status')).toHaveCount(0)
  const encerrada = await cobrancaDe(page, NAO_PAGOU)
  await expect(encerrada).toHaveCount(1)
  await expect(encerrada).toContainText('Cancelado')
  await expect(encerrada).toContainText(/Saldo R\$\s0,00/)
  await ver(page, info, 'cobranca de quem nao pagou encerrada')

  await pagar(page, PAGOU, 100)
  const pagante = await linhaDoInscrito(page, PAGOU)
  await pagante.locator('select').selectOption('Cancelado')
  await expect(pagante.getByRole('status')).toContainText(
    /Devolução de R\$\s100,00 pedida: o Financeiro foi avisado e confirma ao registrar o pagamento\./,
  )
  await ver(page, info, 'aviso de quem ja pagou')
  await expect(await cobrancaDe(page, PAGOU)).toContainText('Pago')
  await naAuditoria(
    page,
    'inscricoes',
    'UPDATE',
    inscrita[PAGOU]?.id_inscricao ?? 0,
  )
  expect(vigia.problemas()).toEqual([])
})

test('isenção de 50% pela tela: a cobrança de quem já está inscrito passa para R$ 50,00, e a antiga é encerrada', async ({
  page,
}, info) => {
  const vigia = vigiar(page)
  await entrarComoPresidente(page)
  const lista = (await certo(
    page,
    'GET',
    `/api/inscricoes/?contexto_tipo=Evento&id_contexto=${idEvento}`,
  )) as unknown as { id_inscricao: number; id_pessoa: number }[]
  const idPessoa = lista.find(
    (i) => i.id_inscricao === inscrita[ISENTA]?.id_inscricao,
  )?.id_pessoa
  const isencoes = await parteDoEvento(
    page,
    'Isenções justificadas de taxa de inscrição',
  )
  await isencoes
    .getByPlaceholder('ou número da pessoa (avançado)')
    .fill(String(idPessoa))
  const motivo = isencoes.locator('select').nth(1)
  await expect(motivo.locator('option').nth(1)).toBeAttached()
  await escolherPorTexto(motivo, 'Outro')
  await isencoes.getByPlaceholder('% isento').fill('50')
  await isencoes.getByRole('button', { name: 'Conceder isenção' }).click()
  await expect(isencoes.getByRole('status')).toContainText(
    /A cobrança desta pessoa passou para R\$\s50,00\./,
  )
  await ver(page, info, 'isencao concedida com a mudanca da cobranca')
  const cartoes = await cobrancaDe(page, ISENTA)
  await expect(cartoes).toHaveCount(2)
  await expect(cartoes.filter({ hasText: 'Pendente' })).toContainText(
    /Original R\$\s50,00/,
  )
  await expect(cartoes.filter({ hasText: 'Cancelado' })).toContainText(
    /Original R\$\s100,00/,
  )
  await ver(page, info, 'cobranca trocada pela isencao')
  expect(vigia.problemas()).toEqual([])
})

test('desistir pelo link devolve 50%; estornar o pagamento no Razão cancela a devolução, não recria a dívida, e tudo fica na Auditoria', async ({
  page,
}, info) => {
  const vigia = vigiar(page)
  await entrarComoPresidente(page)
  await pagar(page, LINK, 100)
  const idCobranca = await idDaCobranca(page, LINK)
  const rota = `/api/publico/inscricoes/${inscrita[LINK]?.token_cancelamento}/cancelar`
  const cancelada = await certo(page, 'POST', rota)
  const reembolso = cancelada['reembolso'] as {
    id_titulo: number
    valor: number
  }
  expect(Number(reembolso.valor)).toBe(50)
  expect(
    (await chamar(page, 'POST', rota)).status,
    'o segundo clique no link não devolve de novo',
  ).toBeGreaterThanOrEqual(400)

  const devolucao = async () =>
    (await titulos(page, `título original #${idCobranca}`)).filter({
      hasText: 'Reembolso (50.00%)',
    })
  let cartao = await devolucao()
  await expect(cartao).toHaveCount(1)
  await expect(cartao).toContainText('A Pagar')
  await expect(cartao).toContainText('Pendente')
  await expect(cartao).toContainText(/Original R\$\s50,00/)
  await ver(page, info, 'devolucao de metade registrada')

  await page.goto('/financeiro/razao-contabil')
  const busca = page.getByPlaceholder(
    'Buscar pelo histórico ou pelo número (#123)',
  )
  await busca.fill(`Baixa do título #${idCobranca} `)
  const lancamento = page
    .locator('div.rounded-md.border')
    .filter({ hasText: `— Baixa do título #${idCobranca} ` })
  await expect(lancamento).toHaveCount(1)
  await lancamento
    .getByRole('button', { name: 'Estornar', exact: true })
    .click()
  await lancamento.getByPlaceholder('Motivo do estorno').fill(MOTIVO_DO_ESTORNO)
  await lancamento.getByRole('button', { name: 'Confirmar estorno' }).click()
  await expect(lancamento).toContainText('Estornado')
  await ver(page, info, 'pagamento estornado no razao')

  cartao = await devolucao()
  await expect(cartao).toContainText('Cancelado')
  await expect(cartao).toContainText(/Saldo R\$\s0,00/)
  const cobranca = await cobrancaDe(page, LINK)
  await expect(cobranca).toHaveCount(1)
  await expect(cobranca).toContainText('Cancelado')
  await expect(cobranca).toContainText(/Saldo R\$\s0,00/)
  await ver(page, info, 'cobranca e devolucao encerradas depois do estorno')

  await naAuditoria(page, 'titulos_financeiros', 'ESTORNO', idCobranca)
  await naAuditoria(
    page,
    'titulos_financeiros',
    'CANCELAMENTO',
    reembolso.id_titulo,
  )
  await ver(page, info, 'auditoria da devolucao cancelada pelo estorno')
  expect(vigia.problemas()).toEqual([])
})

test('evento cancelado encerra a cobrança em aberto e, reativado, ela volta; o fechamento conta o que entrou sem centro de custo', async ({
  page,
}, info) => {
  const vigia = vigiar(page)
  await entrarComoPresidente(page)
  let situacao = await abrirASituacao(page)
  await situacao.getByRole('button', { name: 'Cancelar evento' }).click()
  const form = situacao.getByRole('form', { name: 'Cancelar o evento' })
  await form
    .getByLabel('Motivo do cancelamento')
    .fill('O salão ficou indisponível (evento de teste do robô)')
  await form.getByRole('button', { name: 'Continuar' }).click()
  await form.getByRole('button', { name: 'Sim, cancelar o evento' }).click()
  await expect(situacao.getByRole('status')).toContainText('Evento cancelado.')
  await expect(
    (await cobrancaDe(page, ISENTA)).filter({ hasText: 'Pendente' }),
  ).toHaveCount(0)
  await ver(page, info, 'evento cancelado: nenhuma cobranca em aberto')

  situacao = await abrirASituacao(page)
  await situacao.getByRole('button', { name: 'Reativar o evento' }).click()
  await situacao.getByRole('button', { name: 'Confirmar reativação' }).click()
  await expect(situacao.getByText('Programado', { exact: true })).toBeVisible()
  const deVolta = (await cobrancaDe(page, ISENTA)).filter({
    hasText: 'Pendente',
  })
  await expect(deVolta).toHaveCount(1)
  await expect(deVolta).toContainText(/Saldo R\$\s50,00/)
  await ver(page, info, 'evento reativado: a cobranca voltou')

  // entrou R$ 100,00 (de quem pagou e foi cancelado pelo painel, com a devolução pedida e ainda não paga); o pagamento estornado não conta
  const fechamento = await parteDoEvento(page, 'Fechamento financeiro')
  await fechamento
    .getByRole('button', { name: 'Gerar fechamento agora' })
    .click()
  await expect(
    fechamento.getByText(/arrecadado R\$\s100,00/).first(),
  ).toBeVisible()
  await ver(page, info, 'fechamento sem centro de custo')
  expect(vigia.problemas()).toEqual([])
})
