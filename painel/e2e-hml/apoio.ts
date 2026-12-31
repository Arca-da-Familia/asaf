import fs from 'node:fs'
import path from 'node:path'

import {
  expect,
  test,
  type APIResponse,
  type Locator,
  type Page,
  type TestInfo,
} from '@playwright/test'
import textos from '../../site/src/data/textos-de-privacidade.json' with { type: 'json' }

// Apoio dos roteiros de conferência ao vivo na homologação (v5.4c em diante). Nada aqui conhece a produção: o endereço é conferido
// em playwright.hml.config.ts e de novo em `exigirHomologacao`.

export type Papel =
  | 'presidente'
  | 'secretario'
  | 'tesoureiro'
  // quem tem cargo de verdade na diretoria (Ana Lúcia = Presidente do cargo, Bruno = 1º Vice, Carla = 2ª Vice) e no Conselho Fiscal (Heitor):
  // existem para o que depende de várias pessoas (quórum de decisão da disciplina, parecer do Conselho Fiscal)
  | 'cargo_presidente'
  | 'vice_presidente'
  | 'vice_presidente_2'
  // v5.7e: o 2º Tesoureiro (Gisele): tem `financeiro` pelo cargo e NÃO tem o cargo das alçadas; é quem recebe uma delegação de aprovação (o Conselheiro Fiscal não opera mais)
  | 'vice_tesoureiro'
  | 'conselheiro'
  // os outros dois do Conselho Fiscal (Art. 24: três membros): a auditoria financeira só aprova e trava com a maioria, 2 de 3
  | 'conselheiro_2'
  | 'conselheiro_3'

// CPFs inventados (não são segredo; estão no HOMOLOGACAO.md). As senhas vêm do cofre pelo fluxo.
const CPF: Record<Papel, string> = {
  presidente: '111.000.111-88',
  secretario: '222.023.757-59',
  tesoureiro: '222.039.595-25',
  cargo_presidente: '222.000.000-14',
  vice_presidente: '222.007.919-84',
  vice_presidente_2: '222.015.838-11',
  vice_tesoureiro: '222.047.514-05',
  conselheiro: '222.055.433-34',
  conselheiro_2: '222.063.352-71',
  conselheiro_3: '222.071.271-09',
}

/** A senha de teste do papel (do cofre, pelo fluxo). Nunca é impressa nem anexada; só vai para a API de teste, quando o roteiro dá acesso a alguém. */
export function senhaDe(papel: Papel): string {
  const senha =
    papel === 'presidente'
      ? process.env.HML_ADMIN_SENHA
      : (
          JSON.parse(process.env.HML_USUARIOS_JSON ?? '{}') as Record<
            string,
            string
          >
        )[papel]
  if (!senha) {
    throw new Error(
      `Falta a senha de teste do papel ${papel}: o fluxo testar-homologacao.yml a lê do cofre.`,
    )
  }
  return senha
}

export function exigirHomologacao(): void {
  const alvo = process.env.HML_PAINEL_URL ?? 'https://hml-painel.asaf.org.br'
  if (new URL(alvo).hostname !== 'hml-painel.asaf.org.br') {
    throw new Error(`RECUSADO: só a homologação, não ${alvo}.`)
  }
}

/**
 * Entra pelo caminho de verdade (CPF e senha, na tela). O passo é "boxed": o relatório não mostra o que foi digitado,
 * então a senha de teste nunca aparece nos arquivos de resultado.
 */
/** v9.5b: os atalhos pessoais (Meu perfil, Meus avisos, Minhas assembleias, Petições...) ficam na lista suspensa do botão com o nome da pessoa, na barra verde
 * do alto (antes, na coluna da esquerda, que o Presidente tirou do Início e das telas pessoais). Abre a lista se estiver fechada. */
export async function abrirMenuPessoal(page: Page): Promise<void> {
  const botao = page.getByRole('button', { name: /menu pessoal/i })
  if ((await botao.getAttribute('aria-expanded')) !== 'true')
    await botao.click()
}

const comoTextoExato = (texto: string) =>
  texto.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

/** v9.6b: a coluna do módulo ("Telas de Financeiro", "Telas de Associados"...). Com a coluna recolhida no notebook, é a faixa de ícones. */
export function menuDoModulo(page: Page): Locator {
  return page.getByRole('navigation', { name: /^Telas de / })
}

/** v9.6b (o menu novo, padrão dos módulos com grupos): o link de uma tela DENTRO do grupo dela, com o grupo aberto ou fechado. Os "Seus mais usados"
 * repetem telas no alto e não contam aqui. Para conferir que a tela está (ou não está) no menu, use `toHaveCount(1)` / `toHaveCount(0)`: o grupo fechado
 * esconde o link. O número de pendência faz parte do texto do link ("Compras" + "2"). */
export function telaNoMenuDoModulo(page: Page, tela: string): Locator {
  return menuDoModulo(page)
    .locator('[role="group"] a')
    .filter({ hasText: new RegExp(`^${comoTextoExato(tela)}\\d*$`) })
}

/** v9.6b: abre uma tela pelo menu do módulo, como a pessoa faz: abre o grupo (se estiver fechado) e clica na tela dentro dele. Vale para a coluna aberta e
 * para a faixa recolhida (a lista abre ao lado). Insiste no botão do grupo até ele ficar aberto: a tela pode mudar enquanto isso (o Início do Financeiro leva
 * quem só audita ao Conselho Fiscal, e o grupo da tela aberta já vem aberto). */
export async function abrirNoMenuDoModulo(
  page: Page,
  grupo: string,
  tela: string,
): Promise<void> {
  const menu = menuDoModulo(page)
  const botao = menu.getByRole('button', {
    name: new RegExp(`^${comoTextoExato(grupo)}( |$)`),
  })
  await expect(async () => {
    if ((await botao.getAttribute('aria-expanded')) !== 'true')
      await botao.click()
    await expect(botao).toHaveAttribute('aria-expanded', 'true', {
      timeout: 1_000,
    })
  }).toPass({ timeout: 15_000 })
  await menu
    .getByRole('group', { name: grupo, exact: true })
    .getByRole('link', {
      name: new RegExp(`^${comoTextoExato(tela)}( \\d+ pendentes?)?$`),
    })
    .click()
}

export async function entrar(page: Page, papel: Papel): Promise<void> {
  await test.step(
    `entrar como ${papel}`,
    async () => {
      await page.goto('/login')
      // a homologação dorme sem uso (a API desliga): a 1ª visita do dia fica em "Carregando…" até ela acordar (22/11/2026: passou dos 45 s e
      // derrubou o 1º robô da rodada). Espera a tela de entrar até 2 minutos; o resto do roteiro segue com o tempo de sempre.
      await expect(page.getByLabel('CPF')).toBeVisible({ timeout: 120_000 })
      await page.getByLabel('CPF').fill(CPF[papel])
      await page.getByLabel('Senha').fill(senhaDe(papel))
      await page.getByRole('button', { name: 'Entrar', exact: true }).click()
      await expect(page.getByRole('heading', { name: 'Início' })).toBeVisible()
    },
    { box: true },
  )
}

/** v9.5b: o Início saúda pelo primeiro nome ("Boa tarde, Daniel"); antes dizia "Bem-vindo, <nome completo>". O título continua começando por
 * "Início" para o leitor de tela. O nome só aparece depois que os dados de quem entrou (com as permissões) chegaram - sem `primeiroNome`, vale
 * qualquer nome, mas um nome tem de estar lá (o menu escondido nunca pode ser só por estar carregando). */
export function saudacaoDoInicio(page: Page, primeiroNome?: string): Locator {
  const nome = primeiroNome ? `, ${primeiroNome}$` : ', \\S+'
  return page.getByRole('heading', {
    level: 1,
    name: new RegExp(`^Início — (Bom dia|Boa tarde|Boa noite)${nome}`),
  })
}

export async function sair(page: Page): Promise<void> {
  await page.getByRole('button', { name: 'Sair' }).click()
  await expect(page).toHaveURL(/\/login$/)
}

/** Print da tela inteira, numerado, guardado em prints-hml/<roteiro>/ e anexado ao relatório. */
export async function ver(
  page: Page,
  info: TestInfo,
  nome: string,
  // `paginaInteira: false` tira o print só da parte visível: a tela do Conselho Fiscal lista TODOS os títulos e, na homologação cheia de dado, fica alta demais para o navegador fotografar
  { paginaInteira = true }: { paginaInteira?: boolean } = {},
): Promise<void> {
  // página recém-aberta ainda em branco também não prova nada: espera ter texto na tela
  await expect
    .poll(async () => (await page.locator('body').innerText()).trim(), {
      message: 'a tela ficou em branco',
      timeout: 45_000,
    })
    .not.toBe('')
  // print de tela "Carregando…" não prova nada: espera o dado chegar (uma tela travada nisso é defeito e reprova aqui); aviso escondido (`hidden`) não conta
  await expect(
    page.getByText(/^Carregando/).filter({ visible: true }),
  ).toHaveCount(0)
  const roteiro = path.basename(info.file).replace(/\.spec\.ts$/, '')
  const pasta = path.join('prints-hml', roteiro)
  fs.mkdirSync(pasta, { recursive: true })
  const numero = String(fs.readdirSync(pasta).length + 1).padStart(2, '0')
  const arquivo = path.join(
    pasta,
    `${numero}-${nome.replace(/[^a-zA-Z0-9À-ÿ]+/g, '-').slice(0, 70)}.png`,
  )
  try {
    await page.screenshot({ path: arquivo, fullPage: paginaInteira })
  } catch (erro) {
    // tela alta demais para o navegador fotografar inteira (a do Conselho Fiscal lista todos os títulos): fica o print da parte visível, e só se ESTE também falhar o roteiro reprova
    if (!paginaInteira) throw erro
    await page.screenshot({ path: arquivo, fullPage: false })
  }
  await info.attach(nome, { path: arquivo, contentType: 'image/png' })
}

/** Junta o que deu errado de verdade durante o roteiro: erro de página e resposta 5xx (4xx esperado é parte do teste). */
export function vigiar(page: Page): { problemas: () => string[] } {
  const achados: string[] = []
  page.on('pageerror', (erro) =>
    achados.push(`erro na página: ${erro.message}`),
  )
  page.on('response', (resposta) => {
    if (resposta.status() >= 500) {
      achados.push(
        `${resposta.status()} em ${resposta.request().method()} ${resposta.url()}`,
      )
    }
  })
  return { problemas: () => achados }
}

/** A API de TESTE (nunca a de produção). O robô só a usa onde o sistema ainda não tem tela de entrada (ex.: o formulário público do site). */
export const API_HML = 'https://hml-api.asaf.org.br'

/** O que todo pedido de filiação pela rota pública traz além dos dados da pessoa (v5.4h): maior de idade e aviso de privacidade aceito (a versão em vigor, v7.1a). */
export const PEDIDO_PUBLICO = {
  data_nascimento: '1990-05-10',
  consentimento_lgpd: true,
  versao_texto_consentimento: textos.FILIACAO.versao,
}

export type DadosDoNovoAssociado = {
  nome: string
  cpf: string
  email: string
  telefone?: string
  nascimento?: string
  numero?: string
}

/** v9.5e: o Novo associado é em 4 passos (Pessoa, Contato, Endereço, Conferir). Preenche os três primeiros e para no "Conferir", onde está o
 * botão "Cadastrar associado". Já precisa estar em /associados/novo, no passo 1. */
export async function preencherNovoAssociado(
  page: Page,
  d: DadosDoNovoAssociado,
) {
  await expect(page.getByText('Passo 1 de 4 · Pessoa')).toBeVisible()
  await campo(page, 'Nome completo *').fill(d.nome)
  await campo(page, 'CPF *').fill(d.cpf)
  await campo(page, 'Categoria *').selectOption({ index: 1 })
  if (d.nascimento) await campo(page, 'Data de nascimento').fill(d.nascimento)
  await page.getByRole('button', { name: 'Continuar' }).click()
  await expect(page.getByText('Passo 2 de 4 · Contato')).toBeVisible()
  await campo(page, 'E-mail *').fill(d.email)
  await campo(page, 'Telefone (WhatsApp) *').fill(d.telefone ?? '91911112222')
  await page.getByRole('button', { name: 'Continuar' }).click()
  await expect(page.getByText('Passo 3 de 4 · Endereço')).toBeVisible()
  await campo(page, 'CEP *').fill('68515000')
  await campo(page, 'Logradouro *').fill('Rua das Flores de Teste')
  await campo(page, 'Número *').fill(d.numero ?? '5')
  await campo(page, 'Bairro *').fill('Bairro de Teste')
  await campo(page, 'Cidade *').fill('Parauapebas')
  await campo(page, 'Estado (UF) *').fill('PA')
  await page.getByRole('button', { name: 'Continuar' }).click()
  await expect(page.getByText('Passo 4 de 4 · Conferir')).toBeVisible()
}

/** Cadastra um associado pelo formulário (Novo associado); com `forcar`, aperta "cadastrar mesmo assim" depois do aviso de cadastro parecido. */
export async function cadastrarPelaTela(
  page: Page,
  d: DadosDoNovoAssociado & { forcar?: boolean },
) {
  await page.goto('/associados/novo')
  await preencherNovoAssociado(page, d)
  await page.getByRole('button', { name: 'Cadastrar associado' }).click()
  if (d.forcar) {
    await expect(page.getByRole('alert').first()).toContainText(
      'Já existe um cadastro parecido',
    )
    await page.getByRole('button', { name: /Cadastrar mesmo assim/ }).click()
  }
  await expect(page).toHaveURL(/\/associados$/)
}

/** O aviso de sucesso de uma tela (a faixa AMBIENTE DE TESTE também tem papel de aviso: por isso a busca é pelo <p>). */
export const AVISO = 'p[role="status"]'

/** A faixa fixa "AMBIENTE DE TESTE" (painel/src/components/layout/AvisoDeAmbiente.tsx). */
export const FAIXA_DE_TESTE = '[data-ambiente="homologacao"]'

/** Campo de formulário pelo texto do rótulo (os formulários do painel não ligam `label` ao `input`, então `getByLabel` não acha). */
export function campo(page: Page, rotulo: string): Locator {
  return page.locator(
    `label:text-is("${rotulo}") + :is(input, select, textarea)`,
  )
}

/** CPF com dígitos verificadores certos, no formato 000.000.000-00, a partir de um número de 9 dígitos (inventado). */
export function cpfValido(base: number): string {
  const digitos = String(base).padStart(9, '0').split('').map(Number)
  for (const tamanho of [9, 10]) {
    const soma = digitos
      .slice(0, tamanho)
      .reduce((acc, d, i) => acc + d * (tamanho + 1 - i), 0)
    digitos.push(((soma * 10) % 11) % 10)
  }
  const t = digitos.join('')
  return `${t.slice(0, 3)}.${t.slice(3, 6)}.${t.slice(6, 9)}-${t.slice(9)}`
}

/** Um número que muda a cada rodada: nomes e CPFs novos para o roteiro poder rodar de novo sem reiniciar o banco de teste. */
export const RODADA = Date.now()

/** Foto de verdade (JPEG gerado pelo próprio navegador), para subir pela tela. */
export async function fotoDeTeste(page: Page, rotulo: string): Promise<Buffer> {
  const base64 = await page.evaluate((texto) => {
    const tela = document.createElement('canvas')
    tela.width = 640
    tela.height = 480
    const c = tela.getContext('2d')!
    c.fillStyle = '#2563eb'
    c.fillRect(0, 0, 640, 480)
    c.fillStyle = '#ffffff'
    c.font = '28px sans-serif'
    c.fillText(`FOTO DE TESTE (inventada) - ${texto}`, 24, 240)
    return tela.toDataURL('image/jpeg', 0.85).split(',')[1] ?? ''
  }, rotulo)
  return Buffer.from(base64, 'base64')
}

/**
 * Inventário da tela atual (títulos, botões, links, campos com o rótulo, cabeçalhos de tabela), gravado em prints-hml/<roteiro>/inventario-<nome>.txt
 * e anexado ao relatório. Serve para conhecer, na homologação de verdade, o que cada tela oferece antes de escrever o roteiro dela; e, como o
 * robô só chega à tela se ela abre sem erro, vira também uma conferência de que a tela abre.
 */
export async function inventariar(
  page: Page,
  info: TestInfo,
  nome: string,
): Promise<string> {
  await expect(page.getByText(/^Carregando/)).toHaveCount(0)
  const dados = await page.evaluate(() => {
    const texto = (el: Element | null) =>
      (el?.textContent ?? '').replace(/\s+/g, ' ').trim()
    const unicos = (lista: string[]) => [...new Set(lista.filter(Boolean))]
    const rotuloDe = (campo: Element): string => {
      const id = campo.getAttribute('id')
      const porId = id ? document.querySelector(`label[for="${id}"]`) : null
      const anterior = campo.previousElementSibling
      return (
        campo.getAttribute('aria-label') ||
        texto(porId) ||
        (anterior?.tagName === 'LABEL' ? texto(anterior) : '') ||
        texto(campo.closest('label')) ||
        campo.getAttribute('placeholder') ||
        campo.getAttribute('name') ||
        ''
      )
    }
    // campo SEM rótulo de verdade: o navegador (`labels`) é quem diz o que um leitor de tela vai ler. Rótulo parado AO LADO, sem `for` nem envolver
    // o campo, não conta; o `name` técnico também não.
    const semRotuloReal = (campo: Element): boolean => {
      if (campo.getAttribute('type') === 'hidden') return false
      const controle = campo as HTMLInputElement
      return !(
        (controle.labels && controle.labels.length > 0) ||
        campo.getAttribute('aria-label') ||
        campo.getAttribute('aria-labelledby') ||
        campo.getAttribute('placeholder') ||
        campo.getAttribute('title')
      )
    }
    const semRotulo = [...document.querySelectorAll('input, select, textarea')]
      .filter(semRotuloReal)
      .map(
        (c) =>
          `${c.tagName.toLowerCase()} name=${c.getAttribute('name') ?? ''}`,
      )
    const campos = [
      ...document.querySelectorAll('input, select, textarea'),
    ].map(
      (c) =>
        `${c.tagName.toLowerCase()}${c.getAttribute('type') ? `[${c.getAttribute('type')}]` : ''}: ${rotuloDe(c)}`,
    )
    return {
      titulos: unicos([...document.querySelectorAll('h1, h2, h3')].map(texto)),
      botoes: unicos(
        [...document.querySelectorAll('button')].map(
          (b) => texto(b) || b.getAttribute('aria-label') || '',
        ),
      ),
      links: unicos(
        [...document.querySelectorAll('main a, aside a')].map(
          (a) => `${texto(a)} -> ${a.getAttribute('href')}`,
        ),
      ),
      campos: unicos(campos),
      colunas: unicos([...document.querySelectorAll('th')].map(texto)),
      avisos: unicos(
        [...document.querySelectorAll('[role="alert"], p[role="status"]')].map(
          texto,
        ),
      ),
      semRotulo,
    }
  })
  const linhas = [
    `URL: ${page.url()}`,
    `TÍTULOS: ${dados.titulos.join(' | ')}`,
    `BOTÕES: ${dados.botoes.join(' | ')}`,
    `CAMPOS: ${dados.campos.join(' | ')}`,
    `COLUNAS: ${dados.colunas.join(' | ')}`,
    `LINKS: ${dados.links.slice(0, 40).join(' | ')}`,
    `AVISOS: ${dados.avisos.join(' | ')}`,
    `SEM RÓTULO: ${dados.semRotulo.join(' | ')}`,
  ].join('\n')
  const roteiro = path.basename(info.file).replace(/\.spec\.ts$/, '')
  const pasta = path.join('prints-hml', roteiro)
  fs.mkdirSync(pasta, { recursive: true })
  const arquivo = path.join(
    pasta,
    `inventario-${nome.replace(/[^a-zA-Z0-9]+/g, '-')}.txt`,
  )
  fs.writeFileSync(arquivo, linhas, 'utf-8')
  await info.attach(`inventario ${nome}`, {
    path: arquivo,
    contentType: 'text/plain',
  })
  expect(
    dados.semRotulo,
    `campo(s) sem rótulo acessível em "${nome}": quem usa leitor de tela não sabe o que preencher`,
  ).toEqual([])
  return linhas
}

/** Escolhe, num <select>, a opção cujo texto contém `trecho` (as opções de associado têm o nome completo). */
export async function escolherPorTexto(
  seletor: Locator,
  trecho: string,
): Promise<void> {
  const procurar = () =>
    seletor.evaluate((el, t) => {
      const opcao = [...(el as HTMLSelectElement).options].find((o) =>
        o.textContent?.includes(t),
      )
      return opcao?.value ?? null
    }, trecho)
  // a lista de opções chega do servidor depois de a tela abrir: espera a opção aparecer antes de dizer que ela não existe
  let valor = (await procurar()) as string | null
  for (let tentativa = 0; valor === null && tentativa < 30; tentativa += 1) {
    await seletor.page().waitForTimeout(500)
    valor = await procurar()
  }
  if (valor === null)
    throw new Error(`opção com "${trecho}" não existe neste campo`)
  await seletor.selectOption(valor)
}

/**
 * Na sessão de assembleia, credencia (marca presença) quem faltar até o quórum de instalação ser atingido. Lê "credenciados / mínimo exigido"
 * da própria tela, então serve para qualquer tamanho de base. Devolve o mínimo exigido.
 */
export async function atingirQuorum(page: Page): Promise<number> {
  const placar = page.getByText(/^\d+ \/ \d+$/).first()
  // a homologação ganha associados inventados a cada rodada dos robôs (06/11: 150 já não bastavam para a metade); 1.000 cobre anos de rodadas
  for (let i = 0; i < 1000; i += 1) {
    const [credenciados, minimo] = (await placar.innerText())
      .split('/')
      .map((n) => Number(n.trim())) as [number, number]
    if (credenciados >= minimo) return minimo
    await page.getByRole('button', { name: 'Marcar presença' }).first().click()
    await expect(placar).toHaveText(new RegExp(`^${credenciados + 1} / `))
  }
  throw new Error(
    'o quórum não foi atingido nem credenciando todos os faltantes',
  )
}

/**
 * Um sócio entra pelo caminho de verdade e PROPÕE os candidatos pedidos (Estatuto Art. 12, par. único VI: o pedido de filiação tem de ser proposto
 * por 3 sócios). Cada candidato aparece em "Pedidos de filiação" (a tela que o sino do topo abre); depois do clique a tela confirma a decisão.
 */
export async function socioPropoe(
  page: Page,
  papel: Papel,
  candidatos: string[],
): Promise<void> {
  await entrar(page, papel)
  await page.goto('/filiacao/para-propor')
  await expect(
    page.getByRole('heading', { name: 'Pedidos de filiação', level: 1 }),
  ).toBeVisible()
  for (const nome of candidatos) {
    await procurarPedido(page, nome)
    const cartao = page.getByRole('listitem', { name: `Pedido de ${nome}` })
    await expect(cartao).toBeVisible()
    await cartao.getByRole('button', { name: `Propor ${nome}` }).click()
    await expect(cartao.getByRole('status')).toContainText(
      'Você propôs este candidato.',
    )
  }
  await sair(page)
}

// Uma ata ASSINADA, sem retificação, de assembleia já REALIZADA (só ela tem a tela da ata; a retificada não vai ao site). Se a homologação não tiver
// nenhuma (o povoamento até 22/10 assinava a ata com a sessão ainda em andamento), o robô monta uma pelas rotas de verdade: cria, convoca, abre e
// encerra a sessão, gera e assina a ata. `nova: true` (v6.3b) monta sempre uma nova (a Assembleia de hoje: a das contas do ano passado, com os
// lançamentos registrados até agora).
export async function ataAssinadaDeAssembleiaRealizada(
  page: Page,
  autorizacao: string,
  opcoes: { nova?: boolean } = {},
): Promise<{ id_ata: number; id_assembleia: number }> {
  const cab = { headers: { Authorization: autorizacao } }
  const json = async <T>(r: Promise<APIResponse>) => {
    const resposta = await r
    expect(resposta.ok(), await resposta.text()).toBe(true)
    return (await resposta.json()) as T
  }
  const atas = await json<
    Array<{
      id_ata: number
      id_assembleia: number
      status: string
      id_ata_retificada: number | null
    }>
  >(page.request.get(`${API_HML}/api/atas/`, cab))
  const retificadas = new Set(
    atas.map((a) => a.id_ata_retificada).filter(Boolean),
  )
  for (const a of atas
    .filter(() => !opcoes.nova)
    .filter((x) => x.status === 'Assinada' && !retificadas.has(x.id_ata))
    .sort((x, y) => x.id_ata - y.id_ata)) {
    const assembleia = await json<{ status: string }>(
      page.request.get(`${API_HML}/api/assembleias/${a.id_assembleia}`, cab),
    )
    if (assembleia.status === 'Realizada')
      return { id_ata: a.id_ata, id_assembleia: a.id_assembleia }
  }
  const quando = new Date(Date.now() + 20 * 86_400_000)
    .toISOString()
    .slice(0, 19)
  const { id_assembleia } = await json<{ id_assembleia: number }>(
    page.request.post(`${API_HML}/api/assembleias/`, {
      ...cab,
      data: {
        tipo: 'Ordinária',
        pauta: `Assembleia de teste do robô (${RODADA})`,
        data_hora_convocacao: quando,
        local_fisico: 'Sede de teste',
      },
    }),
  )
  for (const passo of ['convocar', 'abrir-sessao', 'encerrar-sessao'])
    await json(
      page.request.post(
        `${API_HML}/api/assembleias/${id_assembleia}/${passo}`,
        cab,
      ),
    )
  const { id_ata } = await json<{ id_ata: number }>(
    page.request.post(`${API_HML}/api/assembleias/${id_assembleia}/ata`, cab),
  )
  await json(page.request.post(`${API_HML}/api/atas/${id_ata}/assinar`, cab))
  return { id_ata, id_assembleia }
}

/** v7.1b - o termo de imagem no formulário de foto: quem autorizou (nas fotos de atividade) e como (termo em papel). Espera o termo carregar do servidor. */
export async function preencherOTermoDeImagem(
  escopo: Locator,
  quem = 'Responsável de teste (termo assinado em papel)',
): Promise<void> {
  const meio = escopo.getByLabel('Como a autorização foi dada')
  await expect(meio).toBeVisible({ timeout: 30_000 })
  const campoQuem = escopo.getByLabel('Quem autorizou (quem assinou o termo)')
  if (await campoQuem.count()) await campoQuem.fill(quem)
  await meio.selectOption('termo_em_papel')
}

/** v7.1b - a versão em vigor do termo de imagem, para quem envia a foto pela rota (como a tela faria). */
export async function versaoDoTermo(
  page: Page,
  autorizacao: string,
  origem: 'foto_da_diretoria' | 'foto_de_evento' | 'foto_de_etapa_de_parceria',
): Promise<string> {
  const r = await page.request.get(
    `${API_HML}/api/consentimentos/termo-da-tela/${origem}`,
    { headers: { Authorization: autorizacao } },
  )
  expect(r.status()).toBe(200)
  return ((await r.json()) as { versao: string }).versao
}

/** v7.1c - na tela Beneficiários, registra o termo do atendimento social assinado pela própria pessoa (adulta), como a secretaria faria. */
export async function registrarConsentimentoDoBeneficiario(
  page: Page,
  nome: string,
  nascimento = '1990-03-04',
): Promise<void> {
  await page.goto('/beneficiarios')
  // espera a busca responder (a lista muda depois da digitação) antes de abrir o bloco
  const respondeu = page.waitForResponse(
    (r) =>
      new URL(r.url()).pathname === '/api/beneficiarios/' &&
      new URL(r.url()).searchParams.get('busca') === nome,
  )
  await campo(page, 'Buscar por nome').fill(nome)
  await respondeu
  await page
    .getByRole('row')
    .filter({ hasText: nome })
    .first()
    .getByRole('button', { name: `Consentimento de ${nome}` })
    .click()
  const bloco = page.getByRole('region', {
    name: `Consentimento do atendimento social de ${nome}`,
  })
  // sem a data de nascimento não se registra o termo (é ela que diz quem consente): informa a de um adulto, como a secretaria faria em Editar
  const registrar = bloco.getByRole('button', {
    name: /^Registrar (o termo assinado|um termo novo)$/,
  })
  const semNascimento = bloco.locator('[data-sem-nascimento]')
  await expect(registrar.or(semNascimento)).toBeVisible()
  if (await semNascimento.isVisible()) {
    await page
      .getByRole('row')
      .filter({ hasText: nome })
      .first()
      .getByRole('button', { name: 'Editar' })
      .click()
    await campo(page, 'Nascimento').fill(nascimento)
    const edicao = page.locator('div.rounded-md.border').filter({
      has: page.getByRole('heading', { name: /^Editar beneficiário #/ }),
    })
    await edicao.getByRole('button', { name: 'Salvar', exact: true }).click()
    await expect(edicao).toHaveCount(0)
  }
  await registrar.click()
  await bloco.getByRole('radio', { name: 'A própria pessoa atendida' }).check()
  await preencherOTermoDeImagem(bloco)
  await bloco.getByRole('button', { name: 'Registrar o consentimento' }).click()
  await expect(bloco.getByRole('status')).toContainText(
    'Consentimento registrado',
  )
  await expect(bloco.locator('[data-consentimento-vigente]')).toBeVisible()
}

/** v7.1c - o mesmo pela rota, para quem monta o cenário pela API: sem o consentimento o prontuário e o encaminhamento não gravam. */
export async function consentimentoPelaRota(
  page: Page,
  autorizacao: string,
  idBeneficiario: unknown,
): Promise<void> {
  const cab = { Authorization: autorizacao }
  const termo = await page.request.get(
    `${API_HML}/api/consentimentos/termo-da-tela/beneficiario`,
    { headers: cab },
  )
  expect(termo.status()).toBe(200)
  const r = await page.request.post(
    `${API_HML}/api/beneficiarios/${String(idBeneficiario)}/consentimento`,
    {
      headers: cab,
      data: {
        dado_por: 'titular',
        nome_responsavel: null,
        vinculo: null,
        meio: 'termo_em_papel',
        id_documento: null,
        assinado_em: new Date(Date.now() - 86_400_000)
          .toISOString()
          .slice(0, 10),
        versao_do_termo: ((await termo.json()) as { versao: string }).versao,
      },
    },
  )
  expect(r.status(), await r.text()).toBe(200)
}

/**
 * v9.3c: a tela do evento mostra as 15 partes em 4 abas. Antes de procurar uma parte pelo título, o robô abre a aba onde ela fica (se a parte
 * está na 1ª aba, "Programação", ou não é de evento, não faz nada). `onde` é a página ou o quadro do evento aberto.
 */
const ABA_DA_PARTE_DO_EVENTO: readonly [string, string][] = [
  ['Inscritos no evento', 'Inscritos'],
  ['Cobrança de inscrição', 'Cobrança'],
  ['Faixas de preço', 'Cobrança'],
  ['Cupons de desconto', 'Cobrança'],
  ['Isenções justificadas de taxa de inscrição', 'Cobrança'],
  ['Política de reembolso', 'Cobrança'],
  ['Fechamento financeiro', 'Cobrança'],
  ['Portaria', 'Presença e certificado'],
  ['Elegibilidade, crachá', 'Presença e certificado'],
  ['Exportar presença', 'Presença e certificado'],
  ['Pesquisa de satisfação', 'Presença e certificado'],
]

export async function abrirAbaDoEvento(
  onde: Page | Locator,
  aba: string,
): Promise<void> {
  const botao = onde.getByRole('tab', { name: aba, exact: true })
  await expect(botao).toBeVisible()
  if ((await botao.getAttribute('aria-selected')) !== 'true')
    await botao.click()
  await expect(botao).toHaveAttribute('aria-selected', 'true')
}

export async function irParaAParteDoEvento(
  onde: Page | Locator,
  tituloDaParte: string,
): Promise<void> {
  const aba = ABA_DA_PARTE_DO_EVENTO.find(([inicio]) =>
    tituloDaParte.startsWith(inicio),
  )?.[1]
  if (aba) await abrirAbaDoEvento(onde, aba)
}

/** v9.3c: a lista de eventos tem páginas de 10; para achar um evento que pode estar noutra página, o robô o procura pelo título (a busca só
 * aparece quando há mais de 10 eventos — na homologação, sempre). */
export async function procurarEvento(
  page: Page,
  titulo: string,
): Promise<void> {
  // espera a lista chegar (a busca só aparece depois dela)
  await expect(
    page.locator('div[role="button"][aria-pressed]').first(),
  ).toBeVisible()
  const campo = page.getByLabel('Procurar evento', { exact: true })
  if ((await campo.count()) === 0) return
  await campo.fill(titulo)
  await expect(page.getByText(/eventos? encontrados?\./)).toBeVisible()
}

/** v9.3n: a lista de projetos tem páginas de 10; o robô procura o projeto (ou os da rodada, pelo número dela) antes de olhar a lista. A busca só
 * aparece com mais de 10 projetos (na homologação, sempre). Espera a lista chegar antes. */
export async function procurarProjeto(
  page: Page,
  texto: string,
): Promise<void> {
  await expect(
    page.locator('div[role="button"][aria-pressed]').first(),
  ).toBeVisible()
  const campo = page.getByLabel('Procurar projeto', { exact: true })
  if ((await campo.count()) === 0) return
  await campo.fill(texto)
  await expect(page.getByText(/projetos? encontrados?\./)).toBeVisible()
}

/** v9.3s: a lista de Fornecedores tem páginas de 10 e uma busca (que aparece com mais de 10): procura o fornecedor pelo nome antes de olhar a lista.
 * A lista não tem estado "carregando": espera o primeiro cartão (cada um tem "Editar"). */
export async function procurarFornecedor(
  page: Page,
  texto: string,
): Promise<void> {
  await expect(
    page.getByRole('button', { name: 'Editar', exact: true }).first(),
  ).toBeVisible()
  const campo = page.getByLabel('Procurar fornecedor', { exact: true })
  if ((await campo.count()) === 0) return
  await campo.fill(texto)
  await expect(page.getByText(/fornecedor(es)? encontrados?\./)).toBeVisible()
}

/** v9.3w: os Centros de Custo mostram 10 por página com uma busca (que aparece com mais de 10): procura pelo código ou nome antes de olhar a lista.
 * A lista não tem estado "carregando": espera o primeiro cartão (cada um tem "Inativar" ou "Ativar"). */
export async function procurarCentro(page: Page, texto: string): Promise<void> {
  await expect(
    page.getByRole('button', { name: /^(Inativar|Ativar)$/ }).first(),
  ).toBeVisible()
  const campo = page.getByLabel('Procurar centro de custo', { exact: true })
  if ((await campo.count()) === 0) return
  await campo.fill(texto)
  await expect(page.getByText(/centros? encontrados?\./)).toBeVisible()
}

/** v9.3x: as Contas Financeiras mostram 10 por página com uma busca (que aparece com mais de 10): procura pelo código ou nome antes de olhar.
 * A lista não tem estado "carregando": espera o primeiro cartão (cada um tem o saldo em reais). */
export async function procurarContaFinanceira(
  page: Page,
  texto: string,
): Promise<void> {
  await expect(page.getByText(/R\$\s/).first()).toBeVisible()
  const campo = page.getByLabel('Procurar conta financeira', { exact: true })
  if ((await campo.count()) === 0) return
  await campo.fill(texto)
  await expect(page.getByText(/contas? encontradas?\./)).toBeVisible()
}

/** v9.3o: a tela de Relatórios do Financeiro mostra um relatório por aba (todos carregados; um aparece por vez). Abre a aba do relatório pelo título
 * do bloco ("Balancete por período" fica na aba "Balancete"). */
const ABA_DO_RELATORIO: Record<string, string> = {
  'Balancete por período': 'Balancete',
  'Receitas x despesas': 'Receitas x despesas',
  Inadimplência: 'Inadimplência',
  'Extrato por Conta Financeira': 'Extrato por conta',
  'Por projeto': 'Por projeto',
  'Padrões suspeitos (Conselho Fiscal)': 'Padrões suspeitos',
  'Prestação de contas do exercício': 'Prestação de contas',
}

export async function abrirRelatorio(
  page: Page,
  tituloDoBloco: string,
): Promise<void> {
  const aba = ABA_DO_RELATORIO[tituloDoBloco]
  if (aba) await abrirAbaDoEvento(page, aba)
}

/** v9.3p: a fila de revisão da Qualidade da base tem páginas de 10; o robô procura a pessoa pelo nome antes de olhar a fila (a busca só aparece com
 * mais de 10 itens; na homologação, sempre). */
export async function procurarNaFila(page: Page, nome: string): Promise<void> {
  const campo = page.getByLabel('Procurar na fila', { exact: true })
  await expect(
    campo.or(page.getByText('Nada na fila de revisão')).first(),
  ).toBeVisible()
  if ((await campo.count()) === 0) return
  await campo.fill(nome)
}

/** v9.5g: as Propostas de filiação são em três colunas - a lista (por etapa) e o pedido aberto ao lado. Abre o pedido pelo nome na lista (pedindo
 * "Todas" quando ele já foi decidido) e devolve o quadro do pedido aberto, onde ficam os dados, as abas e a decisão. */
export async function abrirProposta(
  page: Page,
  nome: string,
  todas = false,
): Promise<Locator> {
  if (todas)
    await page
      .getByLabel('Situação da proposta')
      .selectOption({ label: 'Todas' })
  const item = page.getByRole('listitem', { name: `Pedido de ${nome}` })
  await item.getByRole('button').click()
  const quadro = page.getByRole('region', { name: `Proposta de ${nome}` })
  await expect(quadro).toBeVisible()
  return quadro
}

/** v9.3p: os pedidos de filiação (para propor) têm páginas de 10; o robô procura o candidato pelo nome (a busca só aparece com mais de 10 pedidos). */
export async function procurarPedido(page: Page, nome: string): Promise<void> {
  const campo = page.getByLabel('Procurar pedido', { exact: true })
  await expect(
    campo
      .or(page.getByRole('listitem').first())
      .or(page.getByText('Nenhum pedido em aberto'))
      .first(),
  ).toBeVisible()
  if ((await campo.count()) === 0) return
  await campo.fill(nome)
}

/**
 * v9.6a: o cabeçalho de acesso da sessão de quem está logado (lido de uma chamada que a própria tela faz à API de teste), para as arrumações do
 * banco de teste que não são o que o robô confere. Abre a tela `rota` e espera a primeira chamada autenticada.
 */
export async function autorizacaoDaSessao(
  page: Page,
  rota: string,
): Promise<string> {
  let autorizacao = ''
  const ouvir = (r: {
    headers: () => Record<string, string>
    url: () => string
  }) => {
    const cab = r.headers()['authorization']
    if (cab && r.url().startsWith(API_HML)) autorizacao = cab
  }
  page.on('request', ouvir)
  await page.goto(rota)
  await expect.poll(() => autorizacao, { timeout: 30_000 }).not.toBe('')
  page.off('request', ouvir)
  return autorizacao
}

/** Manda o pedido direto ao servidor, com a sessão de quem está na tela: prova a recusa DO SERVIDOR quando a tela já não deixa o pedido sair dela. */
export async function pedirDireto(
  page: Page,
  rota: string,
  data: Record<string, unknown>,
): Promise<{ ok: boolean; status: number; corpo: string }> {
  const Authorization = await autorizacaoDaSessao(page, '/financeiro/titulos')
  const r = await page.request.post(`${API_HML}${rota}`, {
    headers: { Authorization },
    data,
  })
  return { ok: r.ok(), status: r.status(), corpo: await r.text() }
}

type PlanoNaApi = {
  id_plano: number
  categoria: string
  periodicidade: string
  ativo: boolean
}

/**
 * v9.6a: cada categoria tem UM plano de contribuição ativo por forma de pagamento (o cadastro recusa o segundo; dois ativos deixariam a categoria
 * sem cobrança). O banco de teste acumula um plano por rodada de robô: antes de cadastrar o da rodada, os ativos da mesma categoria e forma de
 * pagamento são desativados (nada é apagado; os títulos já gerados continuam). Com `manterOMaisNovo`, fica ativo só o mais novo (o que
 * outro roteiro deixou). Devolve quantos foram desativados.
 */
export async function arrumarPlanosAtivos(
  page: Page,
  autorizacao: string,
  categoria: string,
  periodicidade: string,
  { manterOMaisNovo = false }: { manterOMaisNovo?: boolean } = {},
): Promise<number> {
  const cab = { headers: { Authorization: autorizacao } }
  const lista = await page.request.get(
    `${API_HML}/api/planos-contribuicao/`,
    cab,
  )
  expect(lista.status(), await lista.text()).toBe(200)
  const iguais = ((await lista.json()) as PlanoNaApi[])
    .filter(
      (p) =>
        p.ativo &&
        p.categoria === categoria &&
        p.periodicidade.toLowerCase() === periodicidade.toLowerCase(),
    )
    .sort((a, b) => b.id_plano - a.id_plano)
  const desativar = manterOMaisNovo ? iguais.slice(1) : iguais
  for (const p of desativar) {
    const r = await page.request.put(
      `${API_HML}/api/planos-contribuicao/${p.id_plano}/ativo?ativo=false`,
      cab,
    )
    expect(r.status(), await r.text()).toBe(200)
  }
  return desativar.length
}

// ------------------------------------------------------------------------------------------------------------------------------------------------
// v9.6d - a tela nova de Títulos (escolhas do Presidente, rodada 7): Entradas, Saídas e Todos na mesma tela (os três botões do alto e o mês com as
// setas), o título numa página própria (/financeiro/titulos/<n>), o novo título numa página própria (/financeiro/titulos/novo?tipo=entrada|saida) e a
// baixa numa janela (no computador; no celular, uma tela própria), com os campos pelo rótulo. Antes, o formulário do novo título e o da baixa abriam
// dentro da lista, com os campos achados pelo texto de dentro deles ("Valor original", "Valor pago", "Forma de pagamento").
// ------------------------------------------------------------------------------------------------------------------------------------------------

/** v9.6d: o título da tela com todos os títulos (antes, "Títulos"). Entradas e Saídas continuam com esses nomes. */
export const TODOS_OS_TITULOS = 'Todos os títulos'

/** v9.6d: a linha do título na lista (a tabela, no computador) ou o cartão dele (no celular), pelo texto: a descrição é única da rodada. */
export function tituloNaLista(page: Page, texto: string): Locator {
  return page
    .locator('table tbody tr, ul[aria-label="Títulos do mês"] > li')
    .filter({ hasText: texto })
}

/** v9.6d: abre a lista de todo o período já buscando o texto (a lista começa no mês atual e é paginada) e devolve a linha do título. */
export async function procurarTitulo(
  page: Page,
  texto: string,
  rota = '/financeiro/titulos',
): Promise<Locator> {
  await page.goto(`${rota}?periodo=todos&busca=${encodeURIComponent(texto)}`)
  const linha = tituloNaLista(page, texto)
  await expect(linha.first()).toBeVisible()
  return linha
}

export type TituloNovoPelaTela = {
  tipo: 'A Receber' | 'A Pagar'
  /** um pedaço do texto da categoria (as opções são "código — nome": "5.1.1" ou "Energia" servem) */
  categoria: string
  descricao: string
  /** como a pessoa escreve: "123,45" (o ponto decimal também vale: "123.45") */
  valor: string
  /** AAAA-MM-DD */
  vencimento: string
  associado?: string
  fornecedor?: string
}

/** v9.6d: o formulário da página do novo título. */
export function formularioDoNovoTitulo(page: Page): Locator {
  return page.locator('form').filter({ has: page.locator('#novo-descricao') })
}

/** v9.6d: abre a página do novo título (já no tipo certo) e preenche; não envia. Devolve o formulário. */
export async function preencherNovoTitulo(
  page: Page,
  d: TituloNovoPelaTela,
): Promise<Locator> {
  await page.goto(
    `/financeiro/titulos/novo?tipo=${d.tipo === 'A Receber' ? 'entrada' : 'saida'}`,
  )
  await expect(
    page.getByRole('heading', { name: 'Novo título', level: 1 }),
  ).toBeVisible()
  const form = formularioDoNovoTitulo(page)
  await form.locator('#novo-descricao').fill(d.descricao)
  await escolherPorTexto(form.locator('#novo-categoria'), d.categoria)
  await form.locator('#novo-valor').fill(d.valor)
  await form.locator('#novo-vencimento').fill(d.vencimento)
  if (d.associado) {
    await form
      .getByRole('radiogroup', { name: /^(De|Para) quem$/ })
      .getByText('Associado', { exact: true })
      .click()
    await escolherPorTexto(form.locator('#novo-associado'), d.associado)
  } else if (d.fornecedor) {
    await form
      .getByRole('radiogroup', { name: /^(De|Para) quem$/ })
      .getByText('Fornecedor', { exact: true })
      .click()
    await escolherPorTexto(form.locator('#novo-fornecedor'), d.fornecedor)
  }
  return form
}

/** v9.6d: lança o título em aberto pela página própria ("Criar título", POST /api/titulos/) e devolve o número dele; a tela vai para a página do título. */
export async function lancarTituloPelaTela(
  page: Page,
  d: TituloNovoPelaTela,
): Promise<number> {
  const form = await preencherNovoTitulo(page, d)
  const [resposta] = await Promise.all([
    page.waitForResponse(
      (r) =>
        r.request().method() === 'POST' &&
        new URL(r.url()).pathname === '/api/titulos/',
    ),
    form.getByRole('button', { name: 'Criar título' }).click(),
  ])
  expect(
    resposta.status(),
    `lançar o título "${d.descricao}": ${await resposta.text()}`,
  ).toBe(200)
  const { id_titulo } = (await resposta.json()) as { id_titulo: number }
  await expect(page).toHaveURL(new RegExp(`/financeiro/titulos/${id_titulo}$`))
  return id_titulo
}

/** v9.6d: a janela da baixa ("Receber: dar baixa" numa entrada, "Pagar: dar baixa" numa saída). */
export function janelaDaBaixa(page: Page): Locator {
  return page.getByRole('alertdialog', {
    name: /^(Receber|Pagar): dar baixa$/,
  })
}

/** v9.6d: abre a janela da baixa pelo botão "Baixar" da linha do título na lista (computador). */
export async function abrirJanelaDaBaixa(linha: Locator): Promise<Locator> {
  await linha.getByRole('button', { name: /^Baixar: / }).click()
  const janela = janelaDaBaixa(linha.page())
  await expect(janela.getByLabel('Valor pago (R$) *')).toBeVisible()
  return janela
}

/** v9.6d: abre a janela da baixa pela página do título (o botão "Dar baixa"). */
export async function abrirBaixaPeloTitulo(
  page: Page,
  idTitulo: number,
): Promise<Locator> {
  await page.goto(`/financeiro/titulos/${idTitulo}`)
  await page.getByRole('button', { name: 'Dar baixa', exact: true }).click()
  const janela = janelaDaBaixa(page)
  await expect(janela.getByLabel('Valor pago (R$) *')).toBeVisible()
  return janela
}

export type BaixaPelaTela = {
  /** como a pessoa escreve ("123,45"); sem ele, fica o saldo que a janela já traz */
  valor?: string
  /** uma das opções da lista: Pix (o padrão), Transferência bancária, Boleto, Dinheiro, Cartão de débito, Cartão de crédito */
  forma?: string
  /** um pedaço do texto da conta de banco ou caixa ("código — nome") */
  conta: string
  /** um pedaço do texto da destinação (centro de custo) */
  centro?: string
  /** AAAA-MM-DD; vazia = hoje */
  data?: string
  comprovante?: { name: string; mimeType: string; buffer: Buffer }
  /** a conta de adiantamento (Passivo), quando o valor passa do saldo */
  adiantamento?: string
}

/** v9.6d: preenche a janela da baixa (ou a tela da baixa do celular) pelos rótulos. Não envia. */
export async function preencherJanelaDaBaixa(
  janela: Locator,
  d: BaixaPelaTela,
): Promise<void> {
  if (d.valor !== undefined)
    await janela.getByLabel('Valor pago (R$) *').fill(d.valor)
  await janela.getByLabel('Forma de pagamento *').selectOption(d.forma ?? 'Pix')
  if (d.data) await janela.getByLabel('Data (vazia = hoje)').fill(d.data)
  await escolherPorTexto(
    janela.getByLabel(/^(Conta que recebeu|De onde saiu o dinheiro) \*$/),
    d.conta,
  )
  if (d.centro)
    await escolherPorTexto(
      janela.getByLabel('Destinação (centro de custo)'),
      d.centro,
    )
  if (d.comprovante) {
    await janela.getByLabel(/^Comprovante/).setInputFiles(d.comprovante)
    await expect(janela.getByText('Comprovante: anexado.')).toBeVisible()
  }
  if (d.adiantamento)
    await escolherPorTexto(
      janela.getByLabel('Conta de adiantamento (Passivo) *'),
      d.adiantamento,
    )
}

/** v9.6d: "Confirmar baixa" e a resposta do servidor (POST /baixar-titulo/, o mesmo de antes). */
export async function confirmarBaixa(
  janela: Locator,
): Promise<Awaited<ReturnType<Page['waitForResponse']>>> {
  const page = janela.page()
  const [resposta] = await Promise.all([
    page.waitForResponse(
      (r) =>
        r.request().method() === 'POST' &&
        new URL(r.url()).pathname === '/baixar-titulo/',
    ),
    janela.getByRole('button', { name: 'Confirmar baixa' }).click(),
  ])
  return resposta
}

/**
 * Cada lançamento entra no exercício do ano da data dele: o roteiro que lança em meses à frente precisa do exercício do ano seguinte aberto (de
 * outubro a dezembro, com o deste ano, como na virada de verdade). Abre o do `ano` se ele ainda não existe; não fecha nada.
 */
export async function garantirExercicio(
  page: Page,
  autorizacao: string,
  ano: number,
): Promise<void> {
  const rota = `${API_HML}/api/exercicios/`
  const cab = { headers: { Authorization: autorizacao } }
  const lista = await page.request.get(rota, cab)
  expect(lista.status(), await lista.text()).toBe(200)
  const existente = (
    (await lista.json()) as { ano: number; status: string }[]
  ).find((e) => e.ano === ano)
  if (!existente) {
    const r = await page.request.post(rota, { ...cab, data: { ano } })
    expect(r.status(), await r.text()).toBe(200)
    return
  }
  expect(existente.status, `o exercício de ${ano} na homologação`).toBe(
    'Aberto',
  )
}
