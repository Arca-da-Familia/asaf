import { z } from 'zod'
import {
  anexarConsentimento,
  corpoDeApagar,
  type ComoApagar,
  type DadosDoConsentimento,
  type ResumoDoConsentimento,
} from './consentimento-da-foto'

import { clearSession, getAccessToken, setAccessToken } from './auth'
import type { Desenho } from './credencial-desenho'
import { finalizarRequisicao, iniciarRequisicao } from './network-status'
import { meResponseSchema, perfilResponseSchema } from './schemas'

// Em produção, aponte para a origem da API (mesmo site do painel para o cookie SameSite=Strict
// funcionar — ex.: https://api.asaf.org.br). Em dev, deixe vazio: o Vite faz proxy de /auth.
const API_BASE_URL = import.meta.env.VITE_API_URL ?? ''

// v2.5.4c (achado do usuário 2026-09-16, ponto de revisão) - qualquer caminho `/uploads/...`
// devolvido pelo backend (foto do associado, documento anexado da ata) é relativo À API, não
// ao painel - em produção são domínios DIFERENTES (api.asaf.org.br vs painel.asaf.org.br), então
// usar o caminho puro como `src`/`href` sempre resolvia contra a origem ERRADA (painel) e dava
// 404. Todo lugar que renderiza um caminho de upload deve passar por aqui, nunca usar o campo
// bruto direto.
export function urlArquivo(caminho: string): string {
  return `${API_BASE_URL}${caminho}`
}

type ErrorPayload = {
  detail?:
    | string
    | { loc: (string | number)[]; msg: string; type: string }[]
    // v5.4a - erro com corpo estruturado (ex.: a verificação da versão pública devolve os achados)
    | { mensagem?: string; resultado?: unknown }
}

export type ErroCampo422 = { campo: string; mensagem: string }

export class ApiError extends Error {
  status: number
  detail: string
  retryAfter?: number
  errosCampos: ErroCampo422[]
  // Corpo estruturado do `detail` quando o backend devolve objeto em vez de texto (v5.4a).
  dados?: Record<string, unknown>

  constructor(
    status: number,
    detail: string,
    errosCampos: ErroCampo422[] = [],
    retryAfter?: number,
    dados?: Record<string, unknown>,
  ) {
    super(detail)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
    this.errosCampos = errosCampos
    this.retryAfter = retryAfter
    this.dados = dados
  }
}

// Envolve toda chamada de rede do painel (v0.2.7): alimenta o `network-status` para o
// `StatusBar` mostrar "acordando o servidor" (scale-to-zero) ou "sem conexão", sem duplicar
// essa lógica nos três pontos que hoje chamam `fetch` diretamente.
async function fetchInstrumentado(
  input: string,
  init?: RequestInit,
): Promise<Response> {
  iniciarRequisicao()
  try {
    const res = await fetch(input, init)
    finalizarRequisicao(true)
    return res
  } catch (erro) {
    finalizarRequisicao(false)
    throw erro
  }
}

// Teste de contrato (v0.2.8): valida a resposta contra o schema Zod ANTES do resto do painel
// confiar no formato. Se o backend renomear/remover um campo, quebra aqui — com mensagem
// específica de qual campo — em vez de um `undefined` silencioso estourando em algum componente
// três telas depois.
function validarResposta<T>(
  schema: z.ZodType<T>,
  dados: unknown,
  origem: string,
): T {
  const resultado = schema.safeParse(dados)
  if (!resultado.success) {
    throw new Error(
      `Resposta de ${origem} não bate com o contrato esperado: ${resultado.error.issues
        .map((i) => `${i.path.join('.') || '(raiz)'}: ${i.message}`)
        .join('; ')}`,
    )
  }
  return resultado.data
}

async function parseError(res: Response): Promise<ApiError> {
  let detail = `Erro inesperado (${res.status}).`
  const retryAfter = res.headers.get('retry-after')
  const errosCampos: ErroCampo422[] = []
  let dados: Record<string, unknown> | undefined
  try {
    const payload = (await res.json()) as ErrorPayload
    if (Array.isArray(payload.detail)) {
      // Erro 422 do FastAPI: detail é uma lista de { loc, msg, type }. Extrai o campo
      // (loc sem o prefixo "body") para o FormShell mapear de volta no react-hook-form.
      errosCampos.push(
        ...payload.detail.map((d) => ({
          campo: d.loc.filter((p) => p !== 'body').join('.'),
          // O Pydantic prefixa a frase dos validadores com "Value error, ": jargão técnico (e em inglês) que o usuário não precisa ler.
          mensagem: d.msg.replace(/^(Value error|Assertion failed),\s*/i, ''),
        })),
      )
      detail = errosCampos[0]?.mensagem ?? 'Dados inválidos.'
    } else if (typeof payload.detail === 'object' && payload.detail) {
      dados = payload.detail as Record<string, unknown>
      detail =
        typeof payload.detail.mensagem === 'string'
          ? payload.detail.mensagem
          : 'Operação recusada.'
    } else if (payload.detail) {
      detail = payload.detail
    }
  } catch {
    // corpo sem JSON — mantém a mensagem genérica
  }
  return new ApiError(
    res.status,
    detail,
    errosCampos,
    retryAfter ? Number(retryAfter) : undefined,
    dados,
  )
}

// ---------------------------------------------------------------------------
// Refresh com fila de espera: nunca dois refresh concorrentes. Enquanto um está
// em voo, as demais requisições 401 aguardam o MESMO Promise.
// ---------------------------------------------------------------------------
let refreshInFlight: Promise<boolean> | null = null

async function doRefresh(): Promise<boolean> {
  try {
    const res = await fetchInstrumentado(`${API_BASE_URL}/auth/refresh`, {
      method: 'POST',
      credentials: 'include', // envia o cookie HttpOnly do refresh
    })
    if (!res.ok) return false
    const data = (await res.json()) as { access_token?: string }
    if (data.access_token) setAccessToken(data.access_token)
    return true
  } catch {
    return false
  }
}

function refreshAccessToken(): Promise<boolean> {
  if (!refreshInFlight) {
    refreshInFlight = doRefresh().finally(() => {
      refreshInFlight = null
    })
  }
  return refreshInFlight
}

// Chamado uma vez, ao carregar a aplicação (ver AuthProvider): o access token só existe em
// memória e por isso não sobrevive a um F5/fechar-e-abrir aba - sem isto, toda recarga de
// página derrubaria a sessão mesmo com o cookie de refresh (30 dias) ainda válido, o que
// tornaria esse cookie inútil na prática. Reaproveita a mesma fila de espera do interceptor.
export function bootstrapSession(): Promise<boolean> {
  return refreshAccessToken()
}

// ---------------------------------------------------------------------------
// Cliente HTTP único. Injeta Authorization: Bearer, detecta 401, tenta o refresh
// UMA vez e refaz a requisição original. Se o refresh falhar, derruba a sessão.
// ---------------------------------------------------------------------------
export async function apiFetch<T>(
  path: string,
  init: RequestInit = {},
  alreadyRetried = false,
): Promise<T> {
  const headers = new Headers(init.headers)
  // FormData (upload de arquivo, v2.5.1) precisa que o navegador defina o Content-Type
  // sozinho (multipart/form-data + boundary) - forçar application/json aqui quebraria o upload.
  if (init.body && !(init.body instanceof FormData))
    headers.set('Content-Type', 'application/json')

  const token = getAccessToken()
  if (token) headers.set('Authorization', `Bearer ${token}`)

  const res = await fetchInstrumentado(`${API_BASE_URL}${path}`, {
    ...init,
    headers,
    credentials: 'include',
  })

  if (res.status === 401) {
    if (!alreadyRetried) {
      const renewed = await refreshAccessToken()
      if (renewed) {
        return apiFetch<T>(path, init, true)
      }
    }
    clearSession()
    throw new ApiError(401, 'Sessão expirada. Faça login novamente.')
  }

  if (!res.ok) throw await parseError(res)
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

// v9.2c - uma PÁGINA de uma lista que o servidor pagina (app/paginacao.py): os itens e o total, que vem no cabeçalho X-Total-Count. Mesmo caminho do
// apiFetch (token, renovação da sessão, erro em português); só lê também o cabeçalho.
export type Pagina<T> = { itens: T[]; total: number }

export async function apiFetchPagina<T>(
  path: string,
  alreadyRetried = false,
): Promise<Pagina<T>> {
  const headers = new Headers()
  const token = getAccessToken()
  if (token) headers.set('Authorization', `Bearer ${token}`)
  const res = await fetchInstrumentado(`${API_BASE_URL}${path}`, {
    headers,
    credentials: 'include',
  })
  if (res.status === 401) {
    if (!alreadyRetried && (await refreshAccessToken())) {
      return apiFetchPagina<T>(path, true)
    }
    clearSession()
    throw new ApiError(401, 'Sessão expirada. Faça login novamente.')
  }
  if (!res.ok) throw await parseError(res)
  const itens = (await res.json()) as T[]
  const total = Number(res.headers.get('X-Total-Count'))
  return {
    itens,
    total: Number.isFinite(total) && total >= 0 ? total : itens.length,
  }
}

/** `?a=1&pagina=2&por_pagina=25`: os filtros que vierem, mais a página. */
function comPagina(
  params: URLSearchParams,
  pagina: number,
  porPagina: number,
): string {
  params.set('pagina', String(pagina))
  params.set('por_pagina', String(porPagina))
  return `?${params.toString()}`
}

// Download AUTENTICADO de arquivo (v5.4a): o original de um documento (pode ter RG/CPF) não tem link público,
// só sai com o token do usuário - então não dá para um <a href>; busca com o cabeçalho e devolve o conteúdo.
export async function apiFetchBlob(
  path: string,
  alreadyRetried = false,
): Promise<{ blob: Blob; nomeSugerido: string | null }> {
  const headers = new Headers()
  const token = getAccessToken()
  if (token) headers.set('Authorization', `Bearer ${token}`)
  const res = await fetchInstrumentado(`${API_BASE_URL}${path}`, {
    headers,
    credentials: 'include',
  })
  if (res.status === 401) {
    if (!alreadyRetried && (await refreshAccessToken())) {
      return apiFetchBlob(path, true)
    }
    clearSession()
    throw new ApiError(401, 'Sessão expirada. Faça login novamente.')
  }
  if (!res.ok) throw await parseError(res)
  const disposicao = res.headers.get('content-disposition') ?? ''
  const nome = /filename="([^"]+)"/.exec(disposicao)?.[1] ?? null
  return { blob: await res.blob(), nomeSugerido: nome }
}

// ---------------------------------------------------------------------------
// Endpoints de autenticação — NÃO passam pelo interceptor (401 aqui é credencial
// errada ou refresh ausente, não sessão expirada que deva tentar renovar).
// ---------------------------------------------------------------------------
export type LoginPayload = { cpf: string; senha: string }
export type LoginMfaPayload = {
  cpf: string
  login_temp_token: string
  codigo_totp?: string
  codigo_recuperacao?: string
}

export type TokenPayload = {
  access_token: string
  refresh_token?: string | null
  token_type: string
  expires_in_minutos: number
  requer_mfa: boolean
  login_temp_token?: string | null
}

async function rawFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  if (init.body) headers.set('Content-Type', 'application/json')
  const res = await fetchInstrumentado(`${API_BASE_URL}${path}`, {
    ...init,
    headers,
    credentials: 'include',
  })
  if (!res.ok) throw await parseError(res)
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

export function login(payload: LoginPayload): Promise<TokenPayload> {
  return rawFetch<TokenPayload>('/auth/login', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function loginMfa(payload: LoginMfaPayload): Promise<TokenPayload> {
  return rawFetch<TokenPayload>('/auth/login/mfa', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function logout(): Promise<void> {
  try {
    // O cookie HttpOnly é enviado automaticamente (credentials: include) e a API o revoga.
    await rawFetch('/auth/logout', { method: 'POST', body: '{}' })
  } finally {
    setAccessToken(null)
  }
}

export type Impersonando = {
  id_nivel: number
  nome_nivel: string
  nivel_real: string
}

export type Me = {
  id_usuario: number
  id_associado?: number | null
  nome_completo?: string | null
  email?: string | null
  nivel?: string | null
  mfa_ativado: boolean
  mfa_obrigatorio: boolean
  mfa_pendente: boolean
  // achado da v6.2d: enquanto a senha dada em "Conceder acesso" não for trocada, o painel só abre a tela de troca
  senha_provisoria?: boolean
  permissoes: string[]
  impersonando?: Impersonando | null
}

export async function me(): Promise<Me> {
  const dados = await apiFetch<Me>('/auth/me')
  return validarResposta(meResponseSchema, dados, 'GET /auth/me')
}

export type MfaAtivarResult = { otpauth_uri: string }

export function mfaAtivar(): Promise<MfaAtivarResult> {
  return apiFetch<MfaAtivarResult>('/auth/mfa/ativar', { method: 'POST' })
}

export type MfaConfirmarResult = {
  mensagem: string
  codigos_recuperacao: string[]
}

export function mfaConfirmar(codigoTotp: string): Promise<MfaConfirmarResult> {
  return apiFetch<MfaConfirmarResult>('/auth/mfa/confirmar', {
    method: 'POST',
    body: JSON.stringify({ codigo_totp: codigoTotp }),
  })
}

// ---------------------------------------------------------------------------
// Passkey / WebAuthn (v0.4 - adendo pós-fechamento da FASE 0). `opcoes` é repassado direto
// para @simplewebauthn/browser (startRegistration/startAuthentication) — o formato de verdade
// é o do próprio WebAuthn, não vale duplicar campo a campo aqui.
// ---------------------------------------------------------------------------
export type WebAuthnOpcoes = {
  opcoes: Record<string, unknown>
  desafio_token: string
}

export type WebAuthnCredencial = {
  id_credencial: number
  apelido?: string | null
  criado_em?: string | null
  ultimo_uso_em?: string | null
}

export function webauthnRegistrarIniciar(): Promise<WebAuthnOpcoes> {
  return apiFetch<WebAuthnOpcoes>('/auth/webauthn/registrar/iniciar', {
    method: 'POST',
  })
}

export function webauthnRegistrarConcluir(dados: {
  credencial: Record<string, unknown>
  desafio_token: string
  apelido?: string
}): Promise<WebAuthnCredencial> {
  return apiFetch('/auth/webauthn/registrar/concluir', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function webauthnListarCredenciais(): Promise<WebAuthnCredencial[]> {
  return apiFetch<WebAuthnCredencial[]>('/auth/webauthn/credenciais')
}

export function webauthnRemoverCredencial(
  idCredencial: number,
): Promise<{ mensagem: string }> {
  return apiFetch(`/auth/webauthn/credenciais/${idCredencial}`, {
    method: 'DELETE',
  })
}

export function webauthnLoginIniciar(): Promise<WebAuthnOpcoes> {
  return rawFetch<WebAuthnOpcoes>('/auth/webauthn/login/iniciar', {
    method: 'POST',
  })
}

export function webauthnLoginConcluir(dados: {
  credencial: Record<string, unknown>
  desafio_token: string
}): Promise<TokenPayload> {
  return rawFetch<TokenPayload>('/auth/webauthn/login/concluir', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

// ---------------------------------------------------------------------------
// Meu Perfil (v0.2.5)
// ---------------------------------------------------------------------------
export type Endereco = {
  cep?: string | null
  logradouro?: string | null
  numero?: string | null
  bairro?: string | null
  cidade?: string | null
  estado?: string | null
}

export type Perfil = {
  id_associado?: number | null
  nome_completo?: string | null
  cpf?: string | null
  email_contato?: string | null
  telefone_whatsapp?: string | null
  categoria?: string | null
  status_arrolamento?: string | null
  data_admissao?: string | null
  endereco?: Endereco | null
}

export type PerfilUpdate = {
  email_contato: string
  telefone_whatsapp: string
  cep?: string
  logradouro?: string
  numero?: string
  bairro?: string
  cidade?: string
  estado?: string
}

export type Sessao = {
  id_token: number
  criado_em?: string | null
  ultimo_uso_em?: string | null
  ip_origem?: string | null
  user_agent?: string | null
  is_atual: boolean
}

export type Documento = {
  id_documento: number
  tipo_documento?: string | null
  data_upload?: string | null
}

export async function obterPerfil(): Promise<Perfil> {
  const dados = await apiFetch<Perfil>('/auth/perfil')
  return validarResposta(perfilResponseSchema, dados, 'GET /auth/perfil')
}

export function atualizarPerfil(
  dados: PerfilUpdate,
): Promise<{ mensagem: string }> {
  return apiFetch('/auth/perfil', {
    method: 'PUT',
    body: JSON.stringify(dados),
  })
}

// Esqueci a minha senha (público): o pedido do código por e-mail e a troca com ele. `codigo_de_teste` só vem da homologação (sem servidor de e-mail).
export function pedirCodigoDeNovaSenha(
  cpf: string,
): Promise<{ mensagem: string; codigo_de_teste?: string }> {
  return rawFetch('/auth/senha/esqueci', {
    method: 'POST',
    body: JSON.stringify({ cpf }),
  })
}

export function trocarSenhaComCodigo(dados: {
  cpf: string
  codigo: string
  senha_nova: string
}): Promise<{ mensagem: string }> {
  return rawFetch('/auth/senha/trocar-com-codigo', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

// v9.6s (I1 da revisão de portão): a troca encerra todo token de antes dela, inclusive o desta aba. O servidor devolve o token novo da sessão
// de quem trocou: guardado aqui, a pessoa segue no painel sem cair fora (as outras abas renovam pelo cookie, que a troca não derruba).
export async function alterarSenha(dados: {
  senha_atual: string
  senha_nova: string
}): Promise<{ mensagem: string }> {
  const resposta = await apiFetch<{ mensagem: string; access_token?: string }>(
    '/auth/senha/alterar',
    { method: 'POST', body: JSON.stringify(dados) },
  )
  if (resposta.access_token) setAccessToken(resposta.access_token)
  return { mensagem: resposta.mensagem }
}

export function listarSessoes(): Promise<Sessao[]> {
  return apiFetch<Sessao[]>('/auth/sessoes')
}

export function revogarSessao(idToken: number): Promise<{ mensagem: string }> {
  return apiFetch(`/auth/sessoes/${idToken}`, { method: 'DELETE' })
}

export function desativarMfa(dados: {
  senha: string
  codigo_totp: string
}): Promise<{ mensagem: string }> {
  return apiFetch('/auth/mfa/desativar', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function regenerarRecuperacao(dados: {
  senha: string
}): Promise<MfaConfirmarResult> {
  return apiFetch('/auth/mfa/recuperacao/regenerar', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function listarDocumentos(): Promise<Documento[]> {
  return apiFetch<Documento[]>('/auth/me/documentos')
}

// ---------------------------------------------------------------------------
// Ficha 360º (v1.5) — dados, situação financeira resumida, cargos e linha do tempo unificada.
// ---------------------------------------------------------------------------
export type EventoLinhaDoTempo = {
  id_evento: number
  modulo_origem: string
  tipo: string
  titulo: string
  descricao?: string | null
  data_evento: string
}

export type CargoFicha360 = {
  id_historico: number
  titulo_cargo: string
  data_posse?: string | null
  data_saida?: string | null
  atual: boolean
}

export type Ficha360 = {
  dados: {
    id_associado: number
    nome_completo?: string | null
    numero_matricula?: number | null
    categoria?: string | null
    status_arrolamento?: string | null
    data_admissao?: string | null
    recadastramento_pendente?: boolean
    contato_suspeito?: boolean
  }
  situacao_financeira: {
    saldo_devedor_total: number
    quantidade_titulos_pendentes: number
  }
  cargos: CargoFicha360[]
  documentos: Documento[]
  linha_do_tempo: EventoLinhaDoTempo[]
}

export function obterMinhaFicha360(): Promise<Ficha360> {
  return apiFetch<Ficha360>('/auth/me/ficha-360')
}

// v2.5.1b - mesma ficha, endpoint administrativo (secretaria vendo a ficha de qualquer
// associado, não a própria) - endpoint já existia e já era testado, só nunca tinha tela.
export function obterFicha360Associado(idAssociado: number): Promise<Ficha360> {
  return apiFetch<Ficha360>(`/api/associados/${idAssociado}/ficha-360`)
}

// ---------------------------------------------------------------------------
// Níveis de acesso e permissões — matriz de administração (v0.2.9)
// ---------------------------------------------------------------------------
export type NivelAcesso = {
  id_nivel: number
  nome_nivel: string
  descricao?: string | null
  is_conselho_fiscal: boolean
  exige_mfa: boolean
  permissoes: number[]
}

export type PermissaoSistema = {
  id_permissao: number
  modulo: string
  codigo_permissao: string
  /** v9.3g: o nome curto em português ("Exportar dados pessoais de associados"); a tela mostra este, nunca o código */
  nome?: string | null
  descricao?: string | null
}

export function listarNiveisAcesso(): Promise<NivelAcesso[]> {
  return apiFetch<NivelAcesso[]>('/api/niveis-acesso/')
}

export function listarPermissoes(): Promise<PermissaoSistema[]> {
  return apiFetch<PermissaoSistema[]>('/api/permissoes/')
}

export function criarNivelAcesso(dados: {
  nome_nivel: string
  descricao?: string
  is_conselho_fiscal?: boolean
  exige_mfa?: boolean
}): Promise<{ id_nivel: number; nome_nivel: string }> {
  return apiFetch('/api/niveis-acesso/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function criarPermissao(dados: {
  modulo: string
  codigo_permissao: string
  descricao?: string
}): Promise<{ id_permissao: number; codigo_permissao: string }> {
  return apiFetch('/api/permissoes/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function atribuirPermissao(
  idNivel: number,
  idPermissao: number,
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/niveis-acesso/${idNivel}/permissoes/${idPermissao}`, {
    method: 'POST',
  })
}

export function removerPermissao(
  idNivel: number,
  idPermissao: number,
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/niveis-acesso/${idNivel}/permissoes/${idPermissao}`, {
    method: 'DELETE',
  })
}

// ---------------------------------------------------------------------------
// Visualizador de auditoria (v0.2.9) — somente leitura, sem exclusão pela interface.
// ---------------------------------------------------------------------------
export type EntradaAuditoria = {
  id_log: number
  id_usuario?: number | null
  nome_usuario?: string | null
  tabela_afetada: string
  /** v9.3f: o nome em português do assunto ("Plano de contas"); o código fica em `tabela_afetada` */
  rotulo_tabela?: string | null
  id_registro_afetado?: number | null
  acao: string
  /** v9.3f: o nome em português da ação ("Pagamento de título registrado"); o código fica em `acao` */
  rotulo_acao?: string | null
  dados_antes?: string | null
  dados_depois?: string | null
  ip_origem?: string | null
  timestamp: string
}

export type FiltroAuditoria = {
  id_usuario?: number
  tabela_afetada?: string
  acao?: string
  desde?: string
  ate?: string
  pagina?: number
  por_pagina?: number
}

export type PaginaAuditoria = {
  total: number
  pagina: number
  por_pagina: number
  entradas: EntradaAuditoria[]
}

export function listarAuditoria(
  filtro: FiltroAuditoria = {},
): Promise<PaginaAuditoria> {
  const params = new URLSearchParams()
  for (const [chave, valor] of Object.entries(filtro)) {
    if (valor !== undefined && valor !== '') params.set(chave, String(valor))
  }
  const query = params.toString()
  return apiFetch<PaginaAuditoria>(`/api/auditoria/${query ? `?${query}` : ''}`)
}

/** v9.3f: opção de filtro da Auditoria — o valor é o código guardado; o rótulo é o nome em português. */
export type OpcaoDaAuditoria = { valor: string; rotulo: string }

/** v9.3g: o nome em português de cada permissão, pelo código (qualquer pessoa logada lê). */
export function listarNomesDasPermissoes(): Promise<Record<string, string>> {
  return apiFetch<Record<string, string>>('/api/permissoes/nomes')
}

export function listarAcoesAuditoria(): Promise<OpcaoDaAuditoria[]> {
  return apiFetch<OpcaoDaAuditoria[]>('/api/auditoria/acoes')
}

export function listarTabelasAuditoria(): Promise<OpcaoDaAuditoria[]> {
  return apiFetch<OpcaoDaAuditoria[]>('/api/auditoria/tabelas')
}

// ---------------------------------------------------------------------------
// "Ver o sistema como" — impersonação de papel, somente leitura (v0.2.9)
// ---------------------------------------------------------------------------
export type ImpersonarResult = {
  access_token: string
  token_type: string
  expires_in_minutos: number
}

export function iniciarImpersonacao(
  idNivel: number,
): Promise<ImpersonarResult> {
  return apiFetch<ImpersonarResult>(`/auth/impersonar/${idNivel}`, {
    method: 'POST',
  })
}

export function pararImpersonacao(): Promise<ImpersonarResult> {
  return apiFetch<ImpersonarResult>('/auth/impersonar/parar', {
    method: 'POST',
  })
}

// ---------------------------------------------------------------------------
// Opções de catálogo para preencher seleção (v0.3.1/v0.3.3) — leitura liberada a qualquer
// usuário autenticado. Gerenciar (criar/editar/excluir opção) exige, desde a v2.5.8, a
// permissão do MÓDULO dono do catálogo (`Catalogo.permissao_gerenciamento`) - nunca mais só
// `gerenciar_acesso` - ver módulo Configurações (pages/Configuracoes.tsx).
// ---------------------------------------------------------------------------
export type OpcaoDeCatalogo = {
  id_opcao: number
  id_pai: number | null
  codigo: string
  rotulo: string
  ordem: number
  ativo: boolean
  cor: string | null
  icone: string | null
}

export function listarOpcoesCatalogo(
  chave: string,
  incluirInativos = false,
): Promise<OpcaoDeCatalogo[]> {
  return apiFetch(
    `/api/catalogos/${chave}/opcoes${incluirInativos ? '?incluir_inativos=true' : ''}`,
  )
}

export type Catalogo = {
  id_catalogo: number
  chave: string
  nome_exibido: string
  descricao: string | null
  editavel_pelo_usuario: boolean
  permissao_gerenciamento: string | null
}

export function listarCatalogos(): Promise<Catalogo[]> {
  return apiFetch('/api/catalogos/')
}

export function criarOpcaoCatalogo(
  chave: string,
  dados: { codigo: string; rotulo: string; ordem?: number },
): Promise<{ id_opcao: number; codigo: string }> {
  return apiFetch(`/api/catalogos/${chave}/opcoes`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function atualizarOpcaoCatalogo(
  idOpcao: number,
  dados: { rotulo?: string; ordem?: number; ativo?: boolean },
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/opcoes-catalogo/${idOpcao}`, {
    method: 'PUT',
    body: JSON.stringify(dados),
  })
}

export function excluirOpcaoCatalogo(
  idOpcao: number,
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/opcoes-catalogo/${idOpcao}`, { method: 'DELETE' })
}

// Rota legada de compatibilidade (`/api/opcoes/{tipo}`, mantida desde v0.1/v0.2 - ver
// app/routers/core.py) - alguns campos antigos (`Associado.categoria`, `Associado.estado_civil`)
// gravam o RÓTULO como valor (ex.: "Efetivo"), não o código do catálogo novo (ex.: "EFETIVO").
// Use esta função pra esses campos especificamente, nunca `listarOpcoesCatalogo` no lugar dela.
export function listarOpcoesLegado(
  tipo: string,
): Promise<{ id_opcao: number; valor: string; ativo: boolean }[]> {
  return apiFetch(`/api/opcoes/${tipo}`)
}

// ---------------------------------------------------------------------------
// Campos personalizados sem deploy (v0.3.3) — a diretoria acrescenta um campo extra num
// módulo sem precisar de programador; renderizado automaticamente pelo FormShell.
// ---------------------------------------------------------------------------
export type EntidadeCampoPersonalizado =
  'associado' | 'projeto_evento' | 'beneficiario'
export type TipoCampoPersonalizado =
  'texto' | 'numero' | 'data' | 'booleano' | 'selecao' | 'arquivo'

export type DefinicaoCampoPersonalizado = {
  id_definicao: number
  entidade: EntidadeCampoPersonalizado
  rotulo: string
  tipo: TipoCampoPersonalizado
  id_catalogo: number | null
  catalogo_chave: string | null
  obrigatorio: boolean
  ordem: number
}

export function listarDefinicoesCampo(
  entidade: EntidadeCampoPersonalizado,
): Promise<DefinicaoCampoPersonalizado[]> {
  return apiFetch(`/api/campos-personalizados/${entidade}`)
}

export function obterValoresCampo(
  entidade: EntidadeCampoPersonalizado,
  idRegistro: number,
): Promise<Record<number, string | null>> {
  return apiFetch(
    `/api/campos-personalizados/${entidade}/${idRegistro}/valores`,
  )
}

export function definirValoresCampo(
  entidade: EntidadeCampoPersonalizado,
  idRegistro: number,
  valores: { id_definicao: number; valor: string | null }[],
): Promise<{ mensagem: string }> {
  return apiFetch(
    `/api/campos-personalizados/${entidade}/${idRegistro}/valores`,
    {
      method: 'PUT',
      body: JSON.stringify({ valores }),
    },
  )
}

export function criarDefinicaoCampo(dados: {
  entidade: EntidadeCampoPersonalizado
  rotulo: string
  tipo: TipoCampoPersonalizado
  id_catalogo?: number
  obrigatorio?: boolean
  ordem?: number
  niveis_visiveis?: number[]
}): Promise<{ id_definicao: number }> {
  return apiFetch('/api/campos-personalizados/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function atualizarDefinicaoCampo(
  idDefinicao: number,
  dados: {
    rotulo?: string
    obrigatorio?: boolean
    ordem?: number
    ativo?: boolean
    niveis_visiveis?: number[]
  },
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/campos-personalizados/${idDefinicao}`, {
    method: 'PUT',
    body: JSON.stringify(dados),
  })
}

export function excluirDefinicaoCampo(
  idDefinicao: number,
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/campos-personalizados/${idDefinicao}`, {
    method: 'DELETE',
  })
}

// ---------------------------------------------------------------------------
// Importação/exportação em massa de associados (v1.3) — o arquivo é parseado no navegador
// (nunca sobe bruto pro servidor); estas funções só trocam JSON já estruturado.
// ---------------------------------------------------------------------------
export type LinhaImportacao = {
  nome_completo: string
  cpf: string
  email_contato?: string
  telefone_whatsapp?: string
  data_nascimento?: string
  categoria?: string
  resolucao: 'nova' | 'ignorar'
}

export type VeredictoDuplicidade = {
  indice: number
  tipo: 'cpf_exato' | 'nome_e_nascimento' | null
  id_associado: number | null
  nome_encontrado: string | null
}

export function verificarDuplicidade(
  linhas: { nome_completo: string; cpf: string; data_nascimento?: string }[],
): Promise<{ resultados: VeredictoDuplicidade[] }> {
  return apiFetch('/api/associados/verificar-duplicidade', {
    method: 'POST',
    body: JSON.stringify({ linhas }),
  })
}

export type ResultadoImportacao = {
  id_lote: number
  criados: number
  ignorados: number
  erros: { indice: number; motivo: string }[]
}

export function importarLote(
  linhas: LinhaImportacao[],
): Promise<ResultadoImportacao> {
  return apiFetch('/api/associados/importar-lote', {
    method: 'POST',
    body: JSON.stringify({ linhas }),
  })
}

export function desfazerLote(idLote: number): Promise<{ mensagem: string }> {
  return apiFetch(`/api/associados/importar-lote/${idLote}/desfazer`, {
    method: 'POST',
  })
}

// ---------------------------------------------------------------------------
// Associados — listagem, cadastro e concessão de acesso (v3.0.2, achado 2026-09-15: a aba
// "Associados" do painel só tinha guarda de permissão, nenhum conteúdo real).
// ---------------------------------------------------------------------------
export type AssociadoListagem = {
  id_associado: number
  nome_completo: string
  // v7.3a: sempre escondido (`***.***.***-NN`); o completo por "Mostrar o CPF" na ficha
  cpf_mascarado: string | null
  categoria: string | null
  status_arrolamento: string | null
  email_contato: string | null
  telefone_whatsapp: string | null
  numero_matricula: string | number | null
  tem_acesso: boolean
}

export function listarAssociados(): Promise<AssociadoListagem[]> {
  return apiFetch('/api/associados/')
}

// A lista de associados da tela, paginada e filtrada no servidor (v5.4h): busca por nome, CPF, e-mail, telefone ou matrícula; situação e categoria exatas;
// `pagina` (a partir de 1) liga a paginação. `listarAssociados()` (sem filtros) segue devolvendo todos, para as telas que precisam do quadro inteiro.
export type FiltrosDeAssociados = {
  busca?: string
  situacao?: string
  categoria?: string
  pagina?: number
  por_pagina?: number
}

function consultaDeAssociados(filtros?: FiltrosDeAssociados): string {
  const params = new URLSearchParams()
  for (const [chave, valor] of Object.entries(filtros ?? {})) {
    if (valor !== undefined && valor !== '' && valor !== null)
      params.set(chave, String(valor))
  }
  const query = params.toString()
  return query ? `?${query}` : ''
}

export function listarAssociadosDaPagina(
  filtros: FiltrosDeAssociados,
): Promise<AssociadoListagem[]> {
  return apiFetch(`/api/associados/${consultaDeAssociados(filtros)}`)
}

// v9.5h: o painel de gráficos do módulo Associados - só contagens (nenhum nome, CPF ou contato), com os filtros de período, situação, categoria e bairro
export type FiltrosDosGraficos = {
  meses?: number
  situacao?: string
  categoria?: string
  bairro?: string
}
export type ContagemNomeada = { nome: string; total: number }
export type ContagemPorFaixa = { faixa: string; total: number }
export type PainelDeGraficosDeAssociados = {
  periodo: { meses: number; de: string; ate: string }
  filtros_disponiveis: {
    situacoes: string[]
    categorias: string[]
    bairros: string[]
  }
  numeros: {
    cadastrados: number
    no_quadro: number
    desligados: number
    ativos: number
    em_dia: number
    percentual_em_dia: number | null
    entraram: number
    sairam: number
    idade_media: number | null
    idade_minima: number | null
    idade_maxima: number | null
    com_acesso: number
    percentual_com_acesso: number | null
  }
  por_mes: { mes: string; entraram: number; sairam: number }[]
  quadro_por_mes: { mes: string; total: number }[]
  por_situacao: ContagemNomeada[]
  por_categoria: ContagemNomeada[]
  faixas_de_idade: ContagemPorFaixa[]
  por_bairro: ContagemNomeada[]
  tempo_de_associacao: ContagemPorFaixa[]
  filiacao: {
    pedidos: number
    com_os_3_socios: number
    aprovados: number
    recusados: number
    em_andamento: number
  }
}

export function obterPainelDeGraficosDeAssociados(
  filtros: FiltrosDosGraficos,
): Promise<PainelDeGraficosDeAssociados> {
  const params = new URLSearchParams()
  if (filtros.meses) params.set('meses', String(filtros.meses))
  if (filtros.situacao) params.set('situacao', filtros.situacao)
  if (filtros.categoria) params.set('categoria', filtros.categoria)
  if (filtros.bairro) params.set('bairro', filtros.bairro)
  const query = params.toString()
  return apiFetch(
    `/api/associados/painel-de-graficos${query ? `?${query}` : ''}`,
  )
}

// v9.5i: a credencial do associado (carteirinha): o QR vale sempre e quem o lê vê a situação de AGORA (decisão do Presidente, 14/11/2026)
export type MinhaCredencial = {
  codigo: string
  pagina: string
  emitida_em: string | null
  nome_completo: string | null
  matricula: number | null
  categoria: string | null
  situacao: string | null
  associado_desde: string | null
  foto: string | null
  // v9.5k: o desenho em uso (a impressão e a cor do cabeçalho)
  desenho?: Desenho
}
export function obterMinhaCredencial(): Promise<MinhaCredencial> {
  return apiFetch('/api/minha-credencial')
}
export type EstadoDaCredencial = 'em_dia' | 'pendencia' | 'nao_vale'
export type ConferenciaDeCredencial = {
  estado: EstadoDaCredencial
  titulo: string
  detalhe: string
  conferido_em: string
  nome_completo?: string
  matricula?: number | null
  categoria?: string | null
  situacao?: string
  foto?: string | null
}
// a credencial de um associado, vista pela secretaria (na ficha): nasce na primeira vez; "emitir outra" para quem perdeu o cartão
export type CredencialDoAssociado = {
  codigo: string
  pagina: string
  emitida_em: string | null
}
export function obterCredencialDoAssociado(
  idAssociado: number,
): Promise<CredencialDoAssociado> {
  return apiFetch(`/api/associados/${idAssociado}/carteirinha`)
}
export function emitirOutraCredencial(
  idAssociado: number,
): Promise<CredencialDoAssociado & { mensagem: string }> {
  return apiFetch(`/api/associados/${idAssociado}/credencial/emitir-outra`, {
    method: 'POST',
  })
}
// v9.5j: as credenciais emitidas (permissão de associados): a lista com filtros, as contagens, a folha de impressão (2ª aba) e o registro dela
export type FiltroDeCredenciais =
  'todas' | 'falta_imprimir' | 'impressas' | 'emitidas_de_novo'
export type LinhaDeCredencial = {
  id_associado: number
  nome_completo: string | null
  matricula: number | null
  situacao: string | null
  credencial: { emitida_em: string | null; impressa_em: string | null } | null
  emitida_de_novo: boolean
  faltando: string[]
}
export function listarCredenciais(
  filtro: FiltroDeCredenciais,
  busca: string,
  pagina: number,
  porPagina: number,
): Promise<Pagina<LinhaDeCredencial>> {
  const params = new URLSearchParams({ filtro })
  if (busca.trim()) params.set('busca', busca.trim())
  return apiFetchPagina(
    `/api/credenciais${comPagina(params, pagina, porPagina)}`,
  )
}
export function resumirCredenciais(): Promise<
  Record<FiltroDeCredenciais, number>
> {
  return apiFetch('/api/credenciais/resumo')
}
export type CartaoParaImprimir = {
  id_associado: number
  nome_completo: string | null
  matricula: number | null
  categoria: string | null
  associado_desde: string | null
  foto: string | null
  pagina: string
  impressa_em: string | null
  faltando: string[]
}
export function obterFolhaDeImpressao(
  ids: number[],
): Promise<CartaoParaImprimir[]> {
  return apiFetch(
    `/api/credenciais/para-imprimir?ids=${encodeURIComponent(ids.join(','))}`,
  )
}
export function registrarImpressao(
  ids: number[],
  justificativas: Record<number, string>,
): Promise<{ mensagem: string; impressas: number }> {
  return apiFetch('/api/credenciais/registrar-impressao', {
    method: 'POST',
    body: JSON.stringify({ ids, justificativas }),
  })
}

// v9.5k: o criador de credencial (permissão de associados): o modelo em uso, os guardados e os prontos; guardar, alterar, usar para todos e apagar
export type ModeloEmUso = {
  id_modelo: number | null
  nome: string
  desenho: Desenho
  pronto: string | null
}
export type ModeloDeCredencial = {
  id_modelo: number
  nome: string
  desenho: Desenho
  em_uso: boolean
  usado_desde: string | null
  atualizado_em: string | null
}
export type ModeloPronto = { chave: string; nome: string; desenho: Desenho }
export type ModelosDeCredencial = {
  em_uso: ModeloEmUso
  guardados: ModeloDeCredencial[]
  prontos: ModeloPronto[]
  maximo_guardados: number
}
export function listarModelosDeCredencial(): Promise<ModelosDeCredencial> {
  return apiFetch('/api/credenciais/modelos')
}
export function obterModeloEmUso(): Promise<ModeloEmUso> {
  return apiFetch('/api/credenciais/modelo-em-uso')
}
export function obterModeloDeCredencial(
  idModelo: number,
): Promise<ModeloDeCredencial> {
  return apiFetch(`/api/credenciais/modelos/${idModelo}`)
}
export function guardarModeloDeCredencial(
  nome: string,
  desenho: Desenho,
): Promise<ModeloDeCredencial> {
  return apiFetch('/api/credenciais/modelos', {
    method: 'POST',
    body: JSON.stringify({ nome, desenho }),
  })
}
export function alterarModeloDeCredencial(
  idModelo: number,
  nome: string,
  desenho: Desenho,
): Promise<ModeloDeCredencial> {
  return apiFetch(`/api/credenciais/modelos/${idModelo}`, {
    method: 'PUT',
    body: JSON.stringify({ nome, desenho }),
  })
}
export function usarModeloDeCredencial(
  idModelo: number,
): Promise<{ mensagem: string; em_uso: ModeloEmUso }> {
  return apiFetch(`/api/credenciais/modelos/${idModelo}/usar`, {
    method: 'POST',
  })
}
export function apagarModeloDeCredencial(
  idModelo: number,
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/credenciais/modelos/${idModelo}`, {
    method: 'DELETE',
  })
}

// pública: quem lê o QR não precisa entrar no painel
export function conferirCredencial(
  codigo: string,
): Promise<ConferenciaDeCredencial> {
  return apiFetch(`/api/publico/credencial/${encodeURIComponent(codigo)}`)
}

export type ResumoDeAssociados = {
  total: number
  por_situacao: Record<string, number>
  por_categoria: Record<string, number>
}

export function resumirAssociados(
  filtros?: Omit<FiltrosDeAssociados, 'pagina' | 'por_pagina'>,
): Promise<ResumoDeAssociados> {
  return apiFetch(`/api/associados/resumo${consultaDeAssociados(filtros)}`)
}

// Só quem escolhe o associado (título, isenção, delegação, reembolso...): id, nome e os dois últimos dígitos do CPF. Quem cuida do financeiro não
// precisa da ficha completa (CPF, e-mail, telefone) e por isso não a recebe.
export type AssociadoParaSelecao = {
  id_associado: number
  nome_completo: string
  cpf_mascarado: string | null
}

export function listarAssociadosParaSelecao(): Promise<AssociadoParaSelecao[]> {
  return apiFetch('/api/associados/busca-simples')
}

export type AssociadoMasterCriarInput = {
  nome_completo: string
  cpf: string
  email_contato: string
  telefone_whatsapp: string
  categoria: string
  cep: string
  logradouro: string
  numero: string
  bairro: string
  cidade: string
  estado: string
  data_nascimento?: string
  estado_civil?: string
  profissao?: string
  naturalidade?: string
  // Só tem efeito para quem tem a permissão do Presidente (forcar_cadastro_duplicado): passa por cima da desconfiança de cadastro parecido.
  forcar?: boolean
}

export function criarAssociadoMaster(
  dados: AssociadoMasterCriarInput,
): Promise<{ mensagem: string; id_associado: number }> {
  return apiFetch('/associados-master/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export type ConcederAcessoInput = {
  email: string
  senha_provisoria: string
  id_nivel?: number
}

export function concederAcesso(
  idAssociado: number,
  dados: ConcederAcessoInput,
): Promise<{ mensagem: string; id_usuario: number }> {
  return apiFetch(`/api/associados/${idAssociado}/conceder-acesso`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

// ---------------------------------------------------------------------------
// Detalhe/edição de associado, cargos e família (v2.5.1, FASE 2.5 - Painel)
// ---------------------------------------------------------------------------
export type AssociadoDetalhe = {
  id_associado: number
  id_pessoa: number
  id_usuario: number | null
  nome_completo: string
  cpf_mascarado: string | null
  email_contato: string
  telefone_whatsapp: string
  categoria: string
  status_arrolamento: string | null
  foto: string | null
  numero_matricula: number | null
  data_nascimento: string | null
  estado_civil: string | null
  profissao: string | null
  naturalidade: string | null
  endereco: {
    cep: string
    logradouro: string
    numero: string
    bairro: string
    cidade: string
    estado: string
  }
}

export function obterAssociado(idAssociado: number): Promise<AssociadoDetalhe> {
  return apiFetch(`/api/associados/${idAssociado}`)
}

export type AssociadoAdminUpdateInput = {
  nome_completo: string
  email_contato: string
  telefone_whatsapp: string
  categoria: string
  cep: string
  logradouro: string
  numero: string
  bairro: string
  cidade: string
  estado: string
  data_nascimento?: string
  estado_civil?: string
  profissao?: string
  naturalidade?: string
}

export function editarAssociado(
  idAssociado: number,
  dados: AssociadoAdminUpdateInput,
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/associados/${idAssociado}`, {
    method: 'PUT',
    body: JSON.stringify(dados),
  })
}

export function enviarFotoAssociado(
  idAssociado: number,
  arquivo: File,
): Promise<{ mensagem: string; foto: string }> {
  const formData = new FormData()
  formData.append('foto', arquivo)
  return apiFetch(`/api/associados/${idAssociado}/foto`, {
    method: 'POST',
    body: formData,
  })
}

export type CargoHistorico = {
  id_historico: number
  titulo_cargo: string
  data_posse: string | null
  data_saida: string | null
}

export function listarCargos(idAssociado: number): Promise<CargoHistorico[]> {
  return apiFetch(`/api/associados/${idAssociado}/cargos`)
}

export function criarCargo(
  idAssociado: number,
  dados: { titulo_cargo: string; data_posse: string },
): Promise<{ mensagem: string; id_historico: number }> {
  return apiFetch(`/api/associados/${idAssociado}/cargos`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function encerrarCargo(
  idHistorico: number,
  dataSaida: string,
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/cargos/${idHistorico}/encerrar`, {
    method: 'PUT',
    body: JSON.stringify({ data_saida: dataSaida }),
  })
}

export function removerCargo(
  idHistorico: number,
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/cargos/${idHistorico}`, { method: 'DELETE' })
}

export type DependenteFamiliar = {
  id_dependente: number
  grau_parentesco: string
  id_pessoa_vinculada: number
  nome_completo: string | null
  data_nascimento: string | null
  e_associado: boolean
}

export function listarDependentesDaPessoa(
  idPessoaTitular: number,
): Promise<DependenteFamiliar[]> {
  return apiFetch(`/api/pessoas/${idPessoaTitular}/dependentes`)
}

export function adicionarDependente(
  idPessoaTitular: number,
  dados: {
    grau_parentesco: string
    id_pessoa_vinculada?: number
    nome_completo?: string
    data_nascimento?: string
  },
): Promise<{ mensagem: string; id_dependente: number }> {
  return apiFetch(`/api/pessoas/${idPessoaTitular}/dependentes`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function editarDependente(
  idDependente: number,
  grauParentesco: string,
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/dependentes/${idDependente}`, {
    method: 'PUT',
    body: JSON.stringify({ grau_parentesco: grauParentesco }),
  })
}

export function removerDependente(
  idDependente: number,
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/dependentes/${idDependente}`, { method: 'DELETE' })
}

// ---------------------------------------------------------------------------
// Governança — Assembleias, petição de convocação e condução de sessão
// (v2.5.2, FASE 2.5 - Painel). Backend já existia por completo desde a FASE 2
// (v2.2/v2.3); esta versão só liga o painel único nele.
// ---------------------------------------------------------------------------
export type HorariosConvocacao = {
  primeira_convocacao: string
  segunda_convocacao: string
  terceira_convocacao: string
}

export type Assembleia = HorariosConvocacao & {
  id_assembleia: number
  tipo: string
  pauta: string
  status: string
  origem_convocacao: string
  local_fisico: string | null
  link_remoto: string | null
  convocada_em: string | null
}

export type AssembleiaCriarInput = {
  tipo: string
  pauta: string
  data_hora_convocacao: string
  local_fisico?: string
  link_remoto?: string
}

export function listarAssembleias(status?: string): Promise<Assembleia[]> {
  return apiFetch(
    `/api/assembleias/${status ? `?status=${encodeURIComponent(status)}` : ''}`,
  )
}

export function obterAssembleia(idAssembleia: number): Promise<Assembleia> {
  return apiFetch(`/api/assembleias/${idAssembleia}`)
}

export function criarAssembleia(
  dados: AssembleiaCriarInput,
): Promise<Assembleia> {
  return apiFetch('/api/assembleias/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function convocarAssembleia(idAssembleia: number): Promise<Assembleia> {
  return apiFetch(`/api/assembleias/${idAssembleia}/convocar`, {
    method: 'POST',
  })
}

export function cancelarAssembleia(
  idAssembleia: number,
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/assembleias/${idAssembleia}/cancelar`, {
    method: 'POST',
  })
}

export function abrirSessaoAssembleia(
  idAssembleia: number,
): Promise<Assembleia> {
  return apiFetch(`/api/assembleias/${idAssembleia}/abrir-sessao`, {
    method: 'POST',
  })
}

export function encerrarSessaoAssembleia(
  idAssembleia: number,
): Promise<Assembleia> {
  return apiFetch(`/api/assembleias/${idAssembleia}/encerrar-sessao`, {
    method: 'POST',
  })
}

export function obterEditalAssembleia(
  idAssembleia: number,
): Promise<{ edital_texto: string }> {
  return apiFetch(`/api/assembleias/${idAssembleia}/edital`)
}

export type Habilitado = {
  id_associado: number
  habilitado: boolean
  motivo_inabilitacao: string | null
  status_arrolamento_no_momento: string | null
}

export function listarHabilitados(
  idAssembleia: number,
  apenasHabilitados = false,
): Promise<Habilitado[]> {
  return apiFetch(
    `/api/assembleias/${idAssembleia}/habilitados${apenasHabilitados ? '?apenas_habilitados=true' : ''}`,
  )
}

export type PeticaoConvocacao = {
  id_peticao: number
  pauta_proposta: string
  status: string
  data_quorum_atingido: string | null
  adesoes: number
  base_associados_ativos: number
  fracao_atual: number
  pode_converter_sem_presidente: boolean
}

export function listarPeticoes(): Promise<PeticaoConvocacao[]> {
  return apiFetch('/api/peticoes-convocacao/')
}

export function obterPeticao(idPeticao: number): Promise<PeticaoConvocacao> {
  return apiFetch(`/api/peticoes-convocacao/${idPeticao}`)
}

export function proporPeticao(
  pautaProposta: string,
): Promise<PeticaoConvocacao> {
  return apiFetch('/api/peticoes-convocacao/', {
    method: 'POST',
    body: JSON.stringify({ pauta_proposta: pautaProposta }),
  })
}

export function aderirPeticao(idPeticao: number): Promise<PeticaoConvocacao> {
  return apiFetch(`/api/peticoes-convocacao/${idPeticao}/aderir`, {
    method: 'POST',
  })
}

export function converterPeticaoEmAssembleia(
  idPeticao: number,
  dados: AssembleiaCriarInput,
): Promise<Assembleia> {
  return apiFetch(
    `/api/peticoes-convocacao/${idPeticao}/converter-em-assembleia`,
    {
      method: 'POST',
      body: JSON.stringify(dados),
    },
  )
}

// ---------------------------------------------------------------------------
// Condução da sessão (v2.3) — credenciamento, quórum em tempo real, itens de
// pauta e ocorrências. Só vale com a assembleia "Em andamento".
// ---------------------------------------------------------------------------
export type Credenciamento = {
  id_credenciamento: number
  id_associado: number
  nome_completo?: string
  modalidade: string
  hora_entrada: string
  hora_saida: string | null
}

export function credenciar(
  idAssembleia: number,
  dados: { id_associado: number; modalidade: string },
): Promise<Credenciamento> {
  return apiFetch(`/api/assembleias/${idAssembleia}/credenciamentos`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function registrarSaidaCredenciamento(
  idAssembleia: number,
  idCredenciamento: number,
): Promise<{ mensagem: string }> {
  return apiFetch(
    `/api/assembleias/${idAssembleia}/credenciamentos/${idCredenciamento}/saida`,
    { method: 'POST' },
  )
}

export function listarCredenciamentos(
  idAssembleia: number,
): Promise<Credenciamento[]> {
  return apiFetch(`/api/assembleias/${idAssembleia}/credenciamentos`)
}

export type QuorumInstalacao = {
  convocacao_aplicavel: string
  quorum_regra: string
  total_habilitados: number
  credenciados_habilitados: number
  minimo_exigido: number
  quorum_atingido: boolean
}

export function obterQuorum(idAssembleia: number): Promise<QuorumInstalacao> {
  return apiFetch(`/api/assembleias/${idAssembleia}/quorum`)
}

export type ItemPauta = {
  id_item: number
  titulo: string
  descricao: string | null
  tempo_fala_minutos: number | null
  ordem: number
  status: string
  aberto_em: string | null
  encerrado_em: string | null
}

export function listarItensPauta(idAssembleia: number): Promise<ItemPauta[]> {
  return apiFetch(`/api/assembleias/${idAssembleia}/itens-pauta`)
}

export function criarItemPauta(
  idAssembleia: number,
  dados: { titulo: string; descricao?: string; tempo_fala_minutos?: number },
): Promise<ItemPauta> {
  return apiFetch(`/api/assembleias/${idAssembleia}/itens-pauta`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function abrirDiscussaoItem(
  idAssembleia: number,
  idItem: number,
): Promise<ItemPauta> {
  return apiFetch(
    `/api/assembleias/${idAssembleia}/itens-pauta/${idItem}/abrir-discussao`,
    { method: 'POST' },
  )
}

export function abrirVotacaoItem(
  idAssembleia: number,
  idItem: number,
): Promise<ItemPauta> {
  return apiFetch(
    `/api/assembleias/${idAssembleia}/itens-pauta/${idItem}/abrir-votacao`,
    { method: 'POST' },
  )
}

export function encerrarItemPauta(
  idAssembleia: number,
  idItem: number,
): Promise<ItemPauta> {
  return apiFetch(
    `/api/assembleias/${idAssembleia}/itens-pauta/${idItem}/encerrar`,
    { method: 'POST' },
  )
}

export type OcorrenciaSessao = {
  id_ocorrencia: number
  id_item_pauta: number | null
  descricao: string
  criado_em: string
}

export function listarOcorrencias(
  idAssembleia: number,
): Promise<OcorrenciaSessao[]> {
  return apiFetch(`/api/assembleias/${idAssembleia}/ocorrencias`)
}

export function registrarOcorrencia(
  idAssembleia: number,
  dados: { descricao: string; id_item_pauta?: number },
): Promise<{ mensagem: string; id_ocorrencia: number }> {
  return apiFetch(`/api/assembleias/${idAssembleia}/ocorrencias`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

// ---------------------------------------------------------------------------
// Motor de votação (v2.4, ligado ao painel em v2.5.3) — abrir votação por item de
// pauta, votar, apurar/encerrar (hash de integridade), impugnar e resolver empate.
// Voto secreto é desacoplado de verdade no backend (ver app/models/votacao.py) - o
// painel nunca pede nem mostra "quem votou o quê" numa votação secreta.
// ---------------------------------------------------------------------------
export type Votacao = {
  id_votacao: number
  id_item_pauta: number
  titulo: string
  tipo: string
  escrutinio: string
  fracao_qualificada: string | null
  opcoes_validas: string[]
  status: string
  quorum_instalacao_minimo: number | null
  resultado_contagem: Record<string, number> | null
  resultado_hash: string | null
  vencedor: string | null
  aprovado: boolean | null
  empate: boolean
}

export type VotacaoAbrirInput = {
  titulo: string
  tipo: string
  escrutinio: string
  opcoes: string[]
  fracao_qualificada?: string
  considerar_abstencao_na_base?: boolean
}

export function criarVotacao(
  idItem: number,
  dados: VotacaoAbrirInput,
): Promise<Votacao> {
  return apiFetch(`/api/itens-pauta/${idItem}/votacoes`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function listarVotacoesDoItem(idItem: number): Promise<Votacao[]> {
  return apiFetch(`/api/itens-pauta/${idItem}/votacoes`)
}

export function obterVotacao(idVotacao: number): Promise<Votacao> {
  return apiFetch(`/api/votacoes/${idVotacao}`)
}

export function votar(
  idVotacao: number,
  opcao: string,
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/votacoes/${idVotacao}/votar`, {
    method: 'POST',
    body: JSON.stringify({ opcao }),
  })
}

export function encerrarVotacao(idVotacao: number): Promise<Votacao> {
  return apiFetch(`/api/votacoes/${idVotacao}/encerrar`, { method: 'POST' })
}

export function resolverEmpateVotacao(
  idVotacao: number,
  dados: { vencedor: string; justificativa: string },
): Promise<Votacao> {
  return apiFetch(`/api/votacoes/${idVotacao}/resolver-empate`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export type ImpugnacaoVotacao = {
  id_impugnacao: number
  id_associado_impugnante: number
  motivo: string
  prazo_recurso_ate: string | null
  resolvida: boolean
  resolucao: string | null
  criado_em: string
}

export function impugnarVotacao(
  idVotacao: number,
  motivo: string,
): Promise<{
  mensagem: string
  id_impugnacao: number
  prazo_recurso_ate: string | null
}> {
  return apiFetch(`/api/votacoes/${idVotacao}/impugnacoes`, {
    method: 'POST',
    body: JSON.stringify({ motivo }),
  })
}

export function listarImpugnacoes(
  idVotacao: number,
): Promise<ImpugnacaoVotacao[]> {
  return apiFetch(`/api/votacoes/${idVotacao}/impugnacoes`)
}

export function resolverImpugnacao(
  idImpugnacao: number,
  resolucao: string,
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/votacoes/impugnacoes/${idImpugnacao}/resolver`, {
    method: 'POST',
    body: JSON.stringify({ resolucao }),
  })
}

// ---------------------------------------------------------------------------
// Chamada (v2.5.3b, achado do usuário 2026-09-15) — autochamada por código da sessão,
// justificativa de falta e "Minhas Assembleias" (visão do próprio associado, fora do
// módulo Governança). Presença/falta nunca é um campo próprio: é sempre calculada a partir
// do credenciamento (v2.3) + justificativa aceita, ver app/services/chamada.py.
// ---------------------------------------------------------------------------
export function baterPresenca(
  idAssembleia: number,
  dados: { codigo: string; modalidade: string },
): Promise<{ mensagem: string; id_credenciamento: number }> {
  return apiFetch(`/api/assembleias/${idAssembleia}/bater-presenca`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function obterCodigoChamada(
  idAssembleia: number,
): Promise<{ codigo_chamada: string }> {
  return apiFetch(`/api/assembleias/${idAssembleia}/codigo-chamada`)
}

export function credenciarManual(
  idAssembleia: number,
  dados: { id_associado: number; modalidade: string },
): Promise<{ mensagem: string; id_credenciamento: number }> {
  return apiFetch(`/api/assembleias/${idAssembleia}/credenciamentos/manual`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export type JustificativaFalta = {
  id_justificativa: number
  id_assembleia: number
  id_associado: number
  motivo: string
  status: string
  motivo_decisao: string | null
  decidido_em: string | null
  criado_em: string
}

export function criarJustificativa(
  idAssembleia: number,
  dados: { motivo: string; id_associado?: number },
): Promise<JustificativaFalta> {
  return apiFetch(`/api/assembleias/${idAssembleia}/justificativas`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function listarJustificativas(
  idAssembleia: number,
): Promise<JustificativaFalta[]> {
  return apiFetch(`/api/assembleias/${idAssembleia}/justificativas`)
}

export function decidirJustificativa(
  idJustificativa: number,
  dados: { aceitar: boolean; motivo_decisao?: string },
): Promise<JustificativaFalta> {
  return apiFetch(`/api/justificativas/${idJustificativa}/decidir`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export type MinhaAssembleia = {
  id_assembleia: number
  tipo: string
  pauta: string
  status: string
  data_hora_convocacao: string
  status_presenca: string | null
  justificativa: JustificativaFalta | null
}

export function listarMinhasAssembleias(): Promise<MinhaAssembleia[]> {
  return apiFetch('/api/minhas-assembleias')
}

// ---------------------------------------------------------------------------
// Ata, deliberações e certidões (v2.5, ligado ao painel em v2.5.4) — a ata NUNCA é digitada
// livre: é gerada do que a sessão já registrou (presença, pauta, votação, ocorrências); o único
// texto livre é `relato_secretaria`, e só enquanto a ata está em rascunho. Depois de assinada,
// trava pra sempre - correção é uma ata de retificação nova, nunca uma edição.
// ---------------------------------------------------------------------------
export type Ata = {
  id_ata: number
  id_assembleia: number
  numero_sequencial: number | null
  corpo_texto: string
  relato_secretaria: string | null
  status: string
  assinada_em: string | null
  id_ata_retificada: number | null
  motivo_retificacao: string | null
  // v2.5.4b (achado do usuário 2026-09-16) - o registro interno do sistema (corpo_texto,
  // "assinar") NÃO tem valor cartorial - estes três campos guardam o documento real, assinado
  // fora do sistema e (se houver) protocolado em cartório.
  // v5.4a - o documento assinado (tem RG/CPF) é um ORIGINAL PRIVADO da biblioteca de Documentos: este campo é o
  // caminho do download AUTENTICADO (`/api/documentos/<id>/original`), nunca um link público.
  arquivo_documento_assinado: string | null
  id_documento_assinado: number | null
  numero_protocolo_cartorio: string | null
  data_protocolo_cartorio: string | null
}

export type AtaListagem = Ata & {
  assembleia_tipo: string | null
  assembleia_pauta: string | null
}

export function listarAtas(): Promise<AtaListagem[]> {
  return apiFetch('/api/atas/')
}

export function gerarAta(idAssembleia: number): Promise<Ata> {
  return apiFetch(`/api/assembleias/${idAssembleia}/ata`, { method: 'POST' })
}

export function obterAta(idAta: number): Promise<Ata> {
  return apiFetch(`/api/atas/${idAta}`)
}

// Refaz o corpo de uma ata em RASCUNHO com os dados atuais da sessão (presença corrigida depois, por exemplo).
export function regerarCorpoDaAta(idAta: number): Promise<Ata> {
  return apiFetch(`/api/atas/${idAta}/regerar-corpo`, { method: 'POST' })
}

export function obterAtaDaAssembleia(idAssembleia: number): Promise<Ata> {
  return apiFetch(`/api/assembleias/${idAssembleia}/ata`)
}

export function anexarDocumentoAssinado(
  idAta: number,
  arquivo: File,
  dados: {
    numero_protocolo_cartorio?: string
    data_protocolo_cartorio?: string
  },
): Promise<Ata> {
  const formData = new FormData()
  formData.append('documento', arquivo)
  if (dados.numero_protocolo_cartorio)
    formData.append(
      'numero_protocolo_cartorio',
      dados.numero_protocolo_cartorio,
    )
  if (dados.data_protocolo_cartorio)
    formData.append('data_protocolo_cartorio', dados.data_protocolo_cartorio)
  return apiFetch(`/api/atas/${idAta}/documento-assinado`, {
    method: 'POST',
    body: formData,
  })
}

export function atualizarRelatoSecretaria(
  idAta: number,
  relatoSecretaria: string,
): Promise<Ata> {
  return apiFetch(`/api/atas/${idAta}/relato-secretaria`, {
    method: 'PUT',
    body: JSON.stringify({ relato_secretaria: relatoSecretaria }),
  })
}

// v6.3a: abre (ou devolve o que já está em preparo) o documento do texto da ata para o site
export function prepararAtaParaOSite(
  idAta: number,
): Promise<{ id_documento: number; situacao: string; versao: number }> {
  return apiFetch(`/api/atas/${idAta}/publicar-no-site`, { method: 'POST' })
}

export function assinarAta(idAta: number): Promise<Ata> {
  return apiFetch(`/api/atas/${idAta}/assinar`, { method: 'POST' })
}

export function retificarAta(idAta: number, motivo: string): Promise<Ata> {
  return apiFetch(`/api/atas/${idAta}/retificar`, {
    method: 'POST',
    body: JSON.stringify({ motivo }),
  })
}

export type Deliberacao = {
  id_deliberacao: number
  id_ata: number
  tipo: string
  texto: string
  ano_exercicio: number | null
  status_execucao: string
  id_associado_responsavel: number | null
  prazo_execucao: string | null
  concluida_em: string | null
  observacao_conclusao: string | null
}

export type DeliberacaoCriarInput = {
  tipo: string
  texto: string
  id_item_pauta?: number
  id_votacao?: number
  id_associado_responsavel?: number
  prazo_execucao?: string
  ano_exercicio?: number
}

export function criarDeliberacao(
  idAta: number,
  dados: DeliberacaoCriarInput,
): Promise<Deliberacao> {
  return apiFetch(`/api/atas/${idAta}/deliberacoes`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function listarDeliberacoesDaAta(idAta: number): Promise<Deliberacao[]> {
  return apiFetch(`/api/atas/${idAta}/deliberacoes`)
}

// v3.5 - lista cross-assembleia, usada pra vincular orçamento/reserva de contingência à
// deliberação que aprovou (nunca "de gaveta", sempre concluída de verdade em assembleia).
// Painel da diretoria: tudo que a assembleia deliberou e ainda não foi executado, de todas as assembleias.
export function listarDeliberacoesPendentes(): Promise<Deliberacao[]> {
  return apiFetch('/api/deliberacoes/pendentes')
}

export function listarDeliberacoesConcluidas(): Promise<Deliberacao[]> {
  return apiFetch('/api/deliberacoes/concluidas')
}

export type MandatoCriarInput = {
  id_associado: number
  orgao_codigo: string
  cargo_codigo: string
  data_inicio: string
  data_fim_previsto?: string
  ato_origem?: string
}

export function concluirDeliberacao(
  idDeliberacao: number,
  dados: { observacao?: string; mandatos_criar?: MandatoCriarInput[] },
): Promise<Deliberacao & { mandatos_criados: number[]; pendencia?: string }> {
  return apiFetch(`/api/deliberacoes/${idDeliberacao}/concluir`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function revogarDeliberacao(
  idDeliberacao: number,
  motivo: string,
): Promise<Deliberacao> {
  return apiFetch(`/api/deliberacoes/${idDeliberacao}/revogar`, {
    method: 'POST',
    body: JSON.stringify({ motivo }),
  })
}

export type CertidaoDeliberacao = {
  id_certidao: number
  numero_sequencial: number
  emitida_em?: string
  texto_gerado?: string
}

export function emitirCertidao(
  idDeliberacao: number,
): Promise<CertidaoDeliberacao> {
  return apiFetch(`/api/deliberacoes/${idDeliberacao}/certidao`, {
    method: 'POST',
  })
}

export function listarCertidoes(
  idDeliberacao: number,
): Promise<CertidaoDeliberacao[]> {
  return apiFetch(`/api/deliberacoes/${idDeliberacao}/certidoes`)
}

// ---------------------------------------------------------------------------
// Mandatos, órgãos e conflito de interesse (v2.1 backend, v2.5.5 painel)
// ---------------------------------------------------------------------------
export type Mandato = {
  id_mandato: number
  id_associado: number
  orgao_codigo: string
  cargo_codigo: string
  data_inicio: string
  data_fim_previsto: string
  data_fim_efetivo: string | null
  motivo_encerramento: string | null
  ato_origem: string | null
  vigente: boolean
}

export function listarMandatos(filtros?: {
  idAssociado?: number
  orgaoCodigo?: string
  apenasVigentes?: boolean
}): Promise<Mandato[]> {
  const params = new URLSearchParams()
  if (filtros?.idAssociado)
    params.set('id_associado', String(filtros.idAssociado))
  if (filtros?.orgaoCodigo) params.set('orgao_codigo', filtros.orgaoCodigo)
  if (filtros?.apenasVigentes) params.set('apenas_vigentes', 'true')
  const query = params.toString()
  return apiFetch(`/api/mandatos/${query ? `?${query}` : ''}`)
}

export function criarMandato(dados: MandatoCriarInput): Promise<Mandato> {
  return apiFetch('/api/mandatos/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export type MandatoVencendo = Mandato & { dias_restantes: number }

export function listarMandatosVencendo(
  dias: number,
): Promise<MandatoVencendo[]> {
  return apiFetch(`/api/mandatos/vencendo?dias=${dias}`)
}

export function encerrarMandato(
  idMandato: number,
  dados: {
    motivo: string
    referencia_ato?: string
    // v9.6t - obrigatório no mandato do Presidente, e só nele
    quem_assume?: {
      forma: 'INTERINO' | 'ELEITO'
      id_associado: number
      data_fim_previsto?: string
    }
  },
): Promise<
  Mandato & {
    vaga_aberta: boolean
    pendencia?: string
    foto_apagada?: boolean
    quem_assumiu?: Mandato
  }
> {
  return apiFetch(`/api/mandatos/${idMandato}/encerrar`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export type DeclaracaoConflitoInteresse = {
  id_declaracao: number
  id_associado: number
  descricao: string
  ativa: boolean
  criado_em: string
}

export function listarConflitosInteresse(filtros?: {
  idAssociado?: number
  apenasAtivas?: boolean
}): Promise<DeclaracaoConflitoInteresse[]> {
  const params = new URLSearchParams()
  if (filtros?.idAssociado)
    params.set('id_associado', String(filtros.idAssociado))
  params.set(
    'apenas_ativas',
    filtros?.apenasAtivas === false ? 'false' : 'true',
  )
  return apiFetch(`/api/mandatos/conflitos-interesse?${params.toString()}`)
}

export function declararConflitoInteresse(dados: {
  id_associado: number
  descricao: string
}): Promise<{ mensagem: string; id_declaracao: number }> {
  return apiFetch('/api/mandatos/conflitos-interesse', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function encerrarConflitoInteresse(
  idDeclaracao: number,
): Promise<{ mensagem: string }> {
  return apiFetch(
    `/api/mandatos/conflitos-interesse/${idDeclaracao}/encerrar`,
    {
      method: 'PUT',
    },
  )
}

// ---------------------------------------------------------------------------
// Conselho Fiscal (v2.6 backend, v2.5.5 painel) - leitura financeira irrestrita
// (auditada a cada consulta), parecer sobre prestação de contas, fila de
// questionamentos sobre lançamento. Vive no módulo Financeiro (permissão
// `financeiro`, a mesma que o backend exige pra leitura) - nunca dentro de
// Governança, porque quem só tem `financeiro`/`auditoria` (Conselho Fiscal,
// v0.1.5) não teria como abrir um módulo que exige `governanca`.
// ---------------------------------------------------------------------------
export type TituloFinanceiroCF = {
  id_titulo: number
  tipo_titulo: string
  id_associado: number | null
  id_fornecedor: number | null
  descricao: string
  // `Numeric`/`Decimal` no backend, mas o FastAPI serializa Decimal como número JSON em reais
  // (jsonable_encoder), nunca centavos e nunca string - confirmado empiricamente antes de
  // escrever este tipo, pra não repetir o mesmo tipo de suposição errada que gerou o achado 1
  // do Ponto de Revisão FASE 2.5 (1/3).
  valor_original: number
  saldo_devedor: number
  data_emissao: string | null
  data_vencimento: string
  status: string
}

// v5.7g: as duas leituras do Conselho Fiscal são paginadas (25 por vez) e aceitam busca pelo texto; o total vem do servidor.
export type PaginaDoConselhoFiscal<T> = {
  total: number
  pagina: number
  por_pagina: number
  itens: T[]
}

export type FiltrosDaLeituraDoConselho = {
  status?: string
  busca?: string
  pagina?: number
  // v9.3z: quantos por página (o servidor aceita até 200; sem isto, ele manda 25)
  por_pagina?: number
}

function consultaDaLeituraDoConselho(f: FiltrosDaLeituraDoConselho): string {
  const params = new URLSearchParams()
  if (f.status) params.set('status', f.status)
  if (f.busca) params.set('busca', f.busca)
  if (f.pagina && f.pagina > 1) params.set('pagina', String(f.pagina))
  if (f.por_pagina) params.set('por_pagina', String(f.por_pagina))
  const texto = params.toString()
  return texto ? `?${texto}` : ''
}

export function listarTitulosConselhoFiscal(
  filtros: FiltrosDaLeituraDoConselho = {},
): Promise<PaginaDoConselhoFiscal<TituloFinanceiroCF>> {
  return apiFetch(
    `/api/conselho-fiscal/financeiro/titulos${consultaDaLeituraDoConselho(filtros)}`,
  )
}

export type PartidaContabilCF = {
  id_conta: number
  tipo_partida: string
  valor: number
}

export type LancamentoContabilCF = {
  id_lancamento: number
  numero_sequencial: number
  id_titulo: number | null
  historico: string
  data_lancamento: string
  forma_pagamento: string | null
  estornado: boolean
  partidas: PartidaContabilCF[]
}

export function listarCaixaConselhoFiscal(
  filtros: Pick<
    FiltrosDaLeituraDoConselho,
    'busca' | 'pagina' | 'por_pagina'
  > = {},
): Promise<PaginaDoConselhoFiscal<LancamentoContabilCF>> {
  return apiFetch(
    `/api/conselho-fiscal/financeiro/caixa${consultaDaLeituraDoConselho(filtros)}`,
  )
}

export type ParecerPrestacaoContas = {
  id_parecer: number
  ano_exercicio: number
  tipo: string
  texto: string
  id_associado_conselheiro: number
  criado_em: string
}

export function listarPareceres(
  anoExercicio?: number,
): Promise<ParecerPrestacaoContas[]> {
  return apiFetch(
    `/api/conselho-fiscal/pareceres${anoExercicio ? `?ano_exercicio=${anoExercicio}` : ''}`,
  )
}

export function emitirParecer(dados: {
  ano_exercicio: number
  tipo: string
  texto: string
}): Promise<{ id_parecer: number; ano_exercicio: number; tipo: string }> {
  return apiFetch('/api/conselho-fiscal/pareceres', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export type QuestionamentoLancamento = {
  id_questionamento: number
  pergunta: string
  status: string
  id_associado_questionador: number
  criado_em: string
}

export function criarQuestionamento(
  idTitulo: number,
  dados: { pergunta: string },
): Promise<{ id_questionamento: number; status: string }> {
  return apiFetch(`/api/financeiro/titulos/${idTitulo}/questionamentos`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function listarQuestionamentos(
  idTitulo: number,
): Promise<QuestionamentoLancamento[]> {
  return apiFetch(`/api/financeiro/titulos/${idTitulo}/questionamentos`)
}

export type RespostaQuestionamento = {
  id_resposta: number
  texto: string
  criado_em: string
}

export function responderQuestionamento(
  idQuestionamento: number,
  dados: { texto: string },
): Promise<{ id_resposta: number; status_questionamento: string }> {
  return apiFetch(`/api/questionamentos/${idQuestionamento}/respostas`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function listarRespostas(
  idQuestionamento: number,
): Promise<RespostaQuestionamento[]> {
  return apiFetch(`/api/questionamentos/${idQuestionamento}/respostas`)
}

// ---------------------------------------------------------------------------
// Processo disciplinar (v2.7 backend, v2.5.6 painel) - Art. 16/17. Confidencial: o backend
// devolve 404 (nunca 403) pra quem não é `governanca` nem o próprio acusado, então a tela de
// detalhe vive numa rota GLOBAL (/processos-disciplinares/:id), fora do módulo Governança - se
// morasse dentro de /governanca (permissão `governanca`), o próprio acusado nunca conseguiria
// abrir a própria defesa. A listagem (`GET .../processos-disciplinares/`) já se auto-filtra no
// backend (governanca vê tudo, associado comum só o que é seu) - reaproveitada nas duas rotas
// (`/governanca/disciplina` e `/meus-processos-disciplinares`).
// ---------------------------------------------------------------------------
export type ProcessoDisciplinar = {
  id_processo: number
  id_associado: number
  motivo_codigo: string
  descricao: string
  status: string
  data_abertura: string
  prazo_defesa_ate: string
  defesa_apresentada_em: string | null
  pena_aplicada: string | null
  escalada_automatica: boolean
  suspensao_dias: number | null
  data_fim_suspensao: string | null
  decidido_em: string | null
  homologado_em: string | null
}

export function listarProcessosDisciplinares(): Promise<ProcessoDisciplinar[]> {
  return apiFetch('/api/processos-disciplinares/')
}

export function obterProcessoDisciplinar(
  idProcesso: number,
): Promise<ProcessoDisciplinar> {
  return apiFetch(`/api/processos-disciplinares/${idProcesso}`)
}

export function abrirProcessoDisciplinar(dados: {
  id_associado: number
  motivo_codigo: string
  descricao: string
}): Promise<ProcessoDisciplinar> {
  return apiFetch('/api/processos-disciplinares/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function apresentarDefesa(
  idProcesso: number,
  texto: string,
): Promise<ProcessoDisciplinar> {
  return apiFetch(`/api/processos-disciplinares/${idProcesso}/defesa`, {
    method: 'POST',
    body: JSON.stringify({ texto }),
  })
}

export type ResultadoColegiado = {
  diretores_aptos: number
  quorum_minimo: number
  manifestacoes: number
  quorum_atingido: boolean
  resultado: string | null
  contagem: Record<string, number>
}

export function registrarManifestacao(
  idProcesso: number,
  dados: { pena_proposta?: string; justificativa?: string },
): Promise<ResultadoColegiado> {
  return apiFetch(`/api/processos-disciplinares/${idProcesso}/manifestacoes`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function verManifestacoes(
  idProcesso: number,
): Promise<ResultadoColegiado> {
  return apiFetch(`/api/processos-disciplinares/${idProcesso}/manifestacoes`)
}

export function decidirProcessoDisciplinar(
  idProcesso: number,
  dados: { texto_decisao: string; suspensao_dias?: number },
): Promise<ProcessoDisciplinar> {
  return apiFetch(`/api/processos-disciplinares/${idProcesso}/decidir`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function homologarEliminacao(
  idProcesso: number,
  dados: { aprovado: boolean; justificativa: string },
): Promise<ProcessoDisciplinar> {
  return apiFetch(`/api/processos-disciplinares/${idProcesso}/homologar`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

// ---------------------------------------------------------------------------
// Processo de dissolução (v2.8 backend, v2.5.6 painel) - Art. 31. "Espera-se nunca usar", mas
// precisa existir - tela rara, sempre dentro de Governança (permissão `governanca`, sem
// conceito de "acusado" que precise ver de fora, diferente da disciplina).
// ---------------------------------------------------------------------------
export type ProcessoDissolucao = {
  id_processo_dissolucao: number
  motivo: string
  status: string
  id_deliberacao: number | null
  deliberada_em: string | null
  liquidacao_concluida_em: string | null
  entidade_destinataria_nome: string | null
  entidade_destinataria_cnpj: string | null
  patrimonio_destinado_em: string | null
  baixa_cadastral_em: string | null
  motivo_cancelamento: string | null
}

export function listarProcessosDissolucao(): Promise<ProcessoDissolucao[]> {
  return apiFetch('/api/processos-dissolucao/')
}

export function obterProcessoDissolucao(
  idProcessoDissolucao: number,
): Promise<ProcessoDissolucao> {
  return apiFetch(`/api/processos-dissolucao/${idProcessoDissolucao}`)
}

export function abrirProcessoDissolucao(
  motivo: string,
): Promise<ProcessoDissolucao> {
  return apiFetch('/api/processos-dissolucao/', {
    method: 'POST',
    body: JSON.stringify({ motivo }),
  })
}

export function deliberarDissolucao(
  idProcessoDissolucao: number,
  idDeliberacao: number,
): Promise<ProcessoDissolucao> {
  return apiFetch(
    `/api/processos-dissolucao/${idProcessoDissolucao}/deliberar`,
    {
      method: 'POST',
      body: JSON.stringify({ id_deliberacao: idDeliberacao }),
    },
  )
}

export function concluirLiquidacaoDissolucao(
  idProcessoDissolucao: number,
  observacao: string,
): Promise<ProcessoDissolucao> {
  return apiFetch(
    `/api/processos-dissolucao/${idProcessoDissolucao}/concluir-liquidacao`,
    { method: 'POST', body: JSON.stringify({ observacao }) },
  )
}

export function destinarPatrimonioDissolucao(
  idProcessoDissolucao: number,
  dados: {
    entidade_nome: string
    entidade_cnpj?: string
    justificativa: string
    confirma_sede_parauapebas: boolean
    confirma_anos_minimos: boolean
    confirma_credenciada: boolean
  },
): Promise<ProcessoDissolucao> {
  return apiFetch(
    `/api/processos-dissolucao/${idProcessoDissolucao}/destinar-patrimonio`,
    { method: 'POST', body: JSON.stringify(dados) },
  )
}

export function baixaCadastralDissolucao(
  idProcessoDissolucao: number,
  observacao: string,
): Promise<ProcessoDissolucao> {
  return apiFetch(
    `/api/processos-dissolucao/${idProcessoDissolucao}/baixa-cadastral`,
    { method: 'POST', body: JSON.stringify({ observacao }) },
  )
}

export function cancelarProcessoDissolucao(
  idProcessoDissolucao: number,
  motivo: string,
): Promise<ProcessoDissolucao> {
  return apiFetch(
    `/api/processos-dissolucao/${idProcessoDissolucao}/cancelar`,
    {
      method: 'POST',
      body: JSON.stringify({ motivo }),
    },
  )
}

// ---------------------------------------------------------------------------
// Calendário institucional (v2.9 backend, v2.5.7 painel) - agrega, na leitura, o que já é dado
// real em outro módulo (AGO/eleição estatutária, assembleia convocada, mandato vencendo, prazo
// de deliberação, projeto/evento) mais evento avulso cadastrado aqui. Leitura liberada a
// QUALQUER usuário autenticado no backend (`GET /api/calendario/` usa só `get_current_user`,
// nunca `exigir_permissao`) - por isso a tela vive numa rota GLOBAL (`/calendario`), fora do
// módulo Governança, terceira vez que esse padrão de "não travar atrás da permissão errada"
// aparece nesta fase (depois de Conselho Fiscal e Disciplina). Só "agendar evento" exige
// `governanca` - a tela mostra o formulário condicionado a isso, o backend recusa de qualquer
// forma se alguém tentar sem ter.
// ---------------------------------------------------------------------------
export type ItemCalendario = {
  id_evento?: number
  tipo: string
  titulo: string
  data: string
  dias_restantes: number
  artigo_origem: string | null
  categoria?: string
  janela_fim?: string
}

export function obterCalendario(
  diasAntecedencia = 90,
): Promise<ItemCalendario[]> {
  return apiFetch(`/api/calendario/?dias_antecedencia=${diasAntecedencia}`)
}

export type EventoCalendario = {
  id_evento: number
  titulo: string
  descricao: string | null
  categoria: string
  data_inicio: string
  data_fim: string | null
}

export function listarEventosCalendario(): Promise<EventoCalendario[]> {
  return apiFetch('/api/eventos-calendario/')
}

export function removerEventoCalendario(
  idEvento: number,
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/eventos-calendario/${idEvento}`, { method: 'DELETE' })
}

export function criarEventoCalendario(dados: {
  titulo: string
  descricao?: string
  categoria: string
  data_inicio: string
  data_fim?: string
}): Promise<{ id_evento: number; titulo: string; data_inicio: string }> {
  return apiFetch('/api/eventos-calendario/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

// ---------------------------------------------------------------------------
// Financeiro: Plano de Contas, Fornecedores e Exercícios (backend v3.0, painel v2.5.8) - as
// três telas de cadastro que faltavam pro módulo Financeiro (o resto já era só leitura, via
// Conselho Fiscal). Todos os endpoints exigem a mesma permissão `financeiro`, já usada em
// `/financeiro` no App.tsx - nenhum caso de permissão mais estrita que o esperado desta vez.
//
// `PlanoDeContas.tipo` guarda o RÓTULO do catálogo `tipo_conta_contabil` ("Ativo", "Passivo",
// "Patrimônio Líquido", "Receita", "Despesa"), nunca o `codigo` técnico - confirmado em
// `app/services/contabilidade.py::NATUREZA_POR_TIPO` e nos testes de backend, que só usam
// `tipo="Despesa"` etc. Por isso o <select> do formulário usa `o.rotulo` como `value`.
// ---------------------------------------------------------------------------
export type PlanoDeContas = {
  id_conta: number
  codigo_contabil: string
  descricao_conta: string
  tipo: string
  codigo_contabil_pai: string | null
  sintetica: boolean
}

export function listarPlanoContas(): Promise<PlanoDeContas[]> {
  return apiFetch('/api/plano-contas/')
}

export function criarContaContabil(dados: {
  codigo_contabil: string
  descricao_conta: string
  tipo: string
  codigo_contabil_pai?: string | null
}): Promise<{ mensagem: string; id_conta: number }> {
  return apiFetch('/plano-contas/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function atualizarContaContabil(
  idConta: number,
  dados: {
    codigo_contabil: string
    descricao_conta: string
    tipo: string
    codigo_contabil_pai?: string | null
  },
): Promise<{ mensagem: string; id_conta: number }> {
  return apiFetch(`/api/plano-contas/${idConta}`, {
    method: 'PUT',
    body: JSON.stringify(dados),
  })
}

export function excluirContaContabil(
  idConta: number,
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/plano-contas/${idConta}`, { method: 'DELETE' })
}

// ---------------------------------------------------------------------------
// Financeiro: Centros de Custo e Contas Financeiras (backend v3.1, painel v3.1) - "quanto custou
// o projeto X" e saldo por caixa/banco calculado sempre pela soma das partidas (nunca campo
// editável) - ver app/services/contabilidade.py::saldo_conta.
// ---------------------------------------------------------------------------
export type CentroDeCusto = {
  id_centro_custo: number
  codigo: string
  nome: string
  id_projeto: number | null
  // v4.9 - espelha id_projeto: vínculo opcional com um evento (financeiro de projeto/evento).
  id_evento: number | null
  ativo: boolean
  saldo_restrito: boolean
  // v9.3w: o nome do projeto e o título do evento (opcionais: a API anterior não os manda)
  nome_projeto?: string | null
  titulo_evento?: string | null
}

export function listarCentrosCusto(): Promise<CentroDeCusto[]> {
  return apiFetch('/api/centros-custo/')
}

export function criarCentroCusto(dados: {
  codigo: string
  nome: string
  id_projeto?: number
  id_evento?: number
}): Promise<{ mensagem: string; id_centro_custo: number }> {
  return apiFetch('/api/centros-custo/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function alternarCentroCusto(
  idCentroCusto: number,
  ativo: boolean,
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/centros-custo/${idCentroCusto}/ativo?ativo=${ativo}`, {
    method: 'PUT',
  })
}

// v3.4 - destinação restrita (doação com finalidade específica, ver Doações): centro de custo
// "restrito" bloqueia aprovação de compra (v3.3) se o saldo não cobrir, exigindo remanejamento
// formal antes de gastar em outra finalidade.
export function alternarSaldoRestrito(
  idCentroCusto: number,
  saldoRestrito: boolean,
): Promise<{ mensagem: string }> {
  return apiFetch(
    `/api/centros-custo/${idCentroCusto}/saldo-restrito?saldo_restrito=${saldoRestrito}`,
    { method: 'PUT' },
  )
}

export function obterSaldoRestrito(
  idCentroCusto: number,
): Promise<{ saldo_disponivel: number }> {
  return apiFetch(`/api/centros-custo/${idCentroCusto}/saldo-restrito`)
}

export type RemanejamentoDestinacao = {
  id_remanejamento: number
  id_centro_custo_origem: number
  id_centro_custo_destino: number
  valor: number
  motivo: string
  data_remanejamento: string | null
}

export function listarRemanejamentosDestinacao(): Promise<
  RemanejamentoDestinacao[]
> {
  return apiFetch('/api/remanejamentos-destinacao/')
}

export function registrarRemanejamentoDestinacao(dados: {
  id_centro_custo_origem: number
  id_centro_custo_destino: number
  valor: number
  motivo: string
}): Promise<{ mensagem: string; id_remanejamento: number }> {
  return apiFetch('/api/remanejamentos-destinacao/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

// v3.4 - doações, captação e recibos. Doação monetária vira título/lançamento de verdade e um
// recibo numerado, emitido automaticamente no registro.
export type CampanhaArrecadacao = {
  id_campanha: number
  titulo: string
  descricao: string | null
  meta_valor: number
  prazo: string | null
  id_centro_custo: number | null
  ativa: boolean
  valor_arrecadado: number
}

export function listarCampanhasArrecadacao(): Promise<CampanhaArrecadacao[]> {
  return apiFetch('/api/campanhas-arrecadacao/')
}

export function criarCampanhaArrecadacao(dados: {
  titulo: string
  descricao?: string
  meta_valor: number
  prazo?: string
  id_centro_custo?: number
}): Promise<{ mensagem: string; id_campanha: number }> {
  return apiFetch('/api/campanhas-arrecadacao/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function alternarCampanhaArrecadacao(
  idCampanha: number,
  ativa: boolean,
): Promise<{ mensagem: string }> {
  return apiFetch(
    `/api/campanhas-arrecadacao/${idCampanha}/ativa?ativa=${ativa}`,
    {
      method: 'PUT',
    },
  )
}

export type Doacao = {
  id_doacao: number
  anonima: boolean
  nome_doador: string | null
  documento_doador: string | null
  id_associado: number | null
  tipo_doacao: string
  recorrente: boolean
  valor: number
  descricao_bem: string | null
  id_campanha: number | null
  id_centro_custo_destinacao: number | null
  numero_recibo: number | null
  id_titulo: number | null
  data_doacao: string | null
}

export function listarDoacoes(idCampanha?: number): Promise<Doacao[]> {
  const query = idCampanha ? `?id_campanha=${idCampanha}` : ''
  return apiFetch(`/api/doacoes/${query}`)
}

/** v9.2c: uma página das doações (a mais recente primeiro) e o total. */
export function listarDoacoesPagina(
  pagina: number,
  porPagina: number,
): Promise<Pagina<Doacao>> {
  return apiFetchPagina(
    `/api/doacoes/${comPagina(new URLSearchParams(), pagina, porPagina)}`,
  )
}

export function registrarDoacao(dados: {
  anonima: boolean
  nome_doador?: string
  documento_doador?: string
  id_associado?: number
  tipo_doacao: string
  recorrente: boolean
  valor: number
  descricao_bem?: string
  id_campanha?: number
  id_centro_custo_destinacao?: number
  id_conta_contabil: number
  id_conta_contabil_caixa?: number
}): Promise<{
  mensagem: string
  id_doacao: number
  numero_recibo: number | null
}> {
  return apiFetch('/api/doacoes/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function obterReciboDoacao(
  idDoacao: number,
): Promise<{ texto: string }> {
  return apiFetch(`/api/doacoes/${idDoacao}/recibo`)
}

// v5.6a - doações pelo site com Pix estático: o Pix cai direto na conta da associação e NADA avisa o sistema. Quem se identifica no site deixa uma
// "intenção" (nome, e-mail, CPF opcional, valor opcional) e ganha um protocolo; a tesouraria acha o Pix no extrato do banco e CONFIRMA aqui: só a
// confirmação cria a doação (título pago, lançamento, recibo numerado) e manda o recibo por e-mail. A intenção sozinha nunca é dinheiro.
// Datas vêm em UTC sem fuso (o mesmo que o resto do painel). Exigem a permissão `financeiro`, a da tela de Doações.
export type SituacaoDaIntencaoDeDoacao =
  'PENDENTE' | 'EXPIRADA' | 'NAO_LOCALIZADA' | 'CONFIRMADA'

export type IntencaoDeDoacao = {
  id_intencao: number
  protocolo: string
  // a versão do aviso de privacidade aceita no pedido (Ponto de Revisão FASE 7: para reabrir o texto daquela época)
  consentimento_lgpd_versao?: string | null
  nome_doador: string
  email_doador: string
  documento_doador: string | null
  valor_informado: number | null
  id_campanha: number | null
  campanha_titulo: string | null
  // a destinação (centro de custo) da campanha, se ela tiver uma
  id_centro_custo_sugerido: number | null
  status: SituacaoDaIntencaoDeDoacao
  status_rotulo: string
  criado_em: string
  expira_em: string
  resolvido_em: string | null
  id_doacao: number | null
  numero_recibo: number | null
  valor_recebido: number | null
  observacao: string | null
  recibo_enviado_por_email: boolean | null
  pode_confirmar: boolean
}

export type ResumoDasIntencoesDeDoacao = {
  pendentes: number
  expiradas: number
  nao_localizadas: number
  confirmadas: number
  // pendentes + expiradas: o que ainda espera uma decisão da tesouraria
  a_conferir: number
}

// `situacao`: uma das situações, `a_conferir` (aguardando + prazo vencido) ou vazio (todas). `busca`: protocolo, nome, e-mail ou CPF (só dígitos).
export type FiltroDeIntencoesDeDoacao = {
  situacao?: string
  busca?: string
  pagina?: number
  por_pagina?: number
}

export type PaginaDeIntencoesDeDoacao = {
  total: number
  pagina: number
  por_pagina: number
  itens: IntencaoDeDoacao[]
}

export function listarIntencoesDeDoacao(
  filtro: FiltroDeIntencoesDeDoacao = {},
): Promise<PaginaDeIntencoesDeDoacao> {
  const params = new URLSearchParams()
  for (const [chave, valor] of Object.entries(filtro)) {
    if (valor !== undefined && valor !== '') params.set(chave, String(valor))
  }
  const query = params.toString()
  return apiFetch(`/api/intencoes-doacao/${query ? `?${query}` : ''}`)
}

export function resumoDasIntencoesDeDoacao(): Promise<ResumoDasIntencoesDeDoacao> {
  return apiFetch('/api/intencoes-doacao/resumo')
}

// O valor é o RECEBIDO (o que entrou no extrato), que pode diferir do informado. As contas: a de Receita e a de Ativo (caixa/banco) onde o Pix caiu.
// Sem destinação, o servidor usa a do centro de custo da campanha.
export type ConfirmacaoDeIntencaoDeDoacao = {
  valor_recebido: number
  id_conta_contabil: number
  id_conta_contabil_caixa: number
  id_centro_custo_destinacao?: number
}

export type IntencaoDeDoacaoConfirmada = IntencaoDeDoacao & {
  mensagem: string
  id_doacao: number
  numero_recibo: number
  recibo_enviado_por_email: boolean
}

export function confirmarIntencaoDeDoacao(
  idIntencao: number,
  corpo: ConfirmacaoDeIntencaoDeDoacao,
): Promise<IntencaoDeDoacaoConfirmada> {
  return apiFetch(`/api/intencoes-doacao/${idIntencao}/confirmar`, {
    method: 'POST',
    body: JSON.stringify(corpo),
  })
}

// "Pix não localizado" não apaga nada: se o dinheiro chegar depois, ainda dá para confirmar.
export function marcarIntencaoNaoLocalizada(
  idIntencao: number,
  observacao?: string,
): Promise<IntencaoDeDoacao> {
  return apiFetch(`/api/intencoes-doacao/${idIntencao}/nao-localizada`, {
    method: 'POST',
    body: JSON.stringify(observacao ? { observacao } : {}),
  })
}

// A página de doação do site só abre quando a Chave Pix está preenchida E marcada "vai para o site" em Instituição; `pix_disponivel` é exatamente essa
// conta, feita pelo servidor (a mesma que a página pública usa), e a rota é pública: a tesouraria não precisa da permissão de Instituição para ver.
export type SituacaoDaDoacaoNoSite = { pix_disponivel: boolean }

export function obterSituacaoDaDoacaoNoSite(): Promise<SituacaoDaDoacaoNoSite> {
  return apiFetch('/api/publico/doacao')
}

export type ContaFinanceira = {
  id_conta_financeira: number
  id_conta: number
  codigo_contabil: string | null
  descricao_conta: string | null
  tipo_conta_financeira: string
  banco: string | null
  agencia: string | null
  numero_conta: string | null
  ativo: boolean
  saldo: number
}

export function listarContasFinanceiras(): Promise<ContaFinanceira[]> {
  return apiFetch('/api/contas-financeiras/')
}

export function criarContaFinanceira(dados: {
  id_conta: number
  tipo_conta_financeira: string
  banco?: string
  agencia?: string
  numero_conta?: string
}): Promise<{ mensagem: string; id_conta_financeira: number }> {
  return apiFetch('/api/contas-financeiras/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

// v3.1 - comprovante (anexo obrigatório configurável por tipo de conta - ver
// app/services/contabilidade.py::exige_comprovante). Upload em duas etapas (envia o arquivo,
// recebe o caminho, referencia o caminho na baixa/transferência) - mesmo padrão de
// `enviarFotoAssociado`, mas devolvendo o caminho em vez de já gravar em um registro.
export function enviarComprovante(
  arquivo: File,
): Promise<{ comprovante: string }> {
  const formData = new FormData()
  formData.append('arquivo', arquivo)
  return apiFetch('/api/comprovantes/', { method: 'POST', body: formData })
}

export function criarTransferencia(dados: {
  id_conta_financeira_origem: number
  id_conta_financeira_destino: number
  valor: number
  historico: string
  id_centro_custo?: number
  data_competencia?: string
  comprovante?: string
}): Promise<{
  mensagem: string
  id_lancamento: number
  numero_sequencial: number
}> {
  return apiFetch('/api/transferencias/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export type Fornecedor = {
  id_fornecedor: number
  razao_social: string
  cnpj: string
  categoria_servico: string
  telefone: string
  situacao_cadastral: string | null
  data_ultima_validacao_cadastral: string | null
}

export function listarFornecedores(): Promise<Fornecedor[]> {
  return apiFetch('/api/fornecedores/')
}

export function criarFornecedor(dados: {
  razao_social: string
  cnpj: string
  categoria_servico: string
  telefone: string
}): Promise<{ mensagem: string; id_fornecedor: number }> {
  return apiFetch('/fornecedores/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function atualizarFornecedor(
  idFornecedor: number,
  dados: {
    razao_social: string
    cnpj: string
    categoria_servico: string
    telefone: string
  },
): Promise<{ mensagem: string; id_fornecedor: number }> {
  return apiFetch(`/api/fornecedores/${idFornecedor}`, {
    method: 'PUT',
    body: JSON.stringify(dados),
  })
}

// v3.3 - validação automática de situação cadastral (API pública "Minha Receita") e dados
// bancários versionados com segundo aprovador obrigatório - a alteração de dados bancários de
// fornecedor é o golpe mais comum contra organizações, a defesa é processual.
export function validarSituacaoCadastral(idFornecedor: number): Promise<{
  situacao_cadastral: string
  data_ultima_validacao_cadastral: string | null
}> {
  return apiFetch(
    `/api/fornecedores/${idFornecedor}/validar-situacao-cadastral`,
    {
      method: 'POST',
    },
  )
}

export type DadosBancariosFornecedor = {
  id_dados_bancarios: number
  banco: string
  agencia: string
  conta: string
  tipo_conta: string
  titular: string
  status: string
  id_usuario_solicitante: number | null
  id_usuario_aprovador: number | null
  motivo_rejeicao: string | null
  data_solicitacao: string | null
  data_aprovacao: string | null
}

export function listarDadosBancariosFornecedor(
  idFornecedor: number,
): Promise<DadosBancariosFornecedor[]> {
  return apiFetch(`/api/fornecedores/${idFornecedor}/dados-bancarios`)
}

export function solicitarDadosBancariosFornecedor(dados: {
  id_fornecedor: number
  banco: string
  agencia: string
  conta: string
  tipo_conta: string
  titular: string
}): Promise<{ mensagem: string; id_dados_bancarios: number }> {
  return apiFetch('/api/fornecedores/dados-bancarios', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function aprovarDadosBancariosFornecedor(
  idDadosBancarios: number,
): Promise<{ mensagem: string }> {
  return apiFetch(
    `/api/fornecedores/dados-bancarios/${idDadosBancarios}/aprovar`,
    {
      method: 'POST',
    },
  )
}

export function rejeitarDadosBancariosFornecedor(
  idDadosBancarios: number,
  motivo: string,
): Promise<{ mensagem: string }> {
  return apiFetch(
    `/api/fornecedores/dados-bancarios/${idDadosBancarios}/rejeitar`,
    {
      method: 'POST',
      body: JSON.stringify({ motivo }),
    },
  )
}

// v3.3 - alçadas de aprovação (faixa de valor -> cargo(s) autorizados + dupla assinatura) e
// delegação temporária rastreável.
export type AlcadaAprovacao = {
  id_alcada: number
  valor_minimo: number
  valor_maximo: number | null
  cargos_autorizados: string[]
  exige_dupla_assinatura: boolean
  ativo: boolean
  // se ESTA pessoa pedir uma compra desta faixa, não sobra quem conclua a aprovação (só para avisar; a regra é do servidor)
  falta_quem_assine_se_eu_pedir?: boolean
}

export function listarAlcadasAprovacao(): Promise<AlcadaAprovacao[]> {
  return apiFetch('/api/alcadas-aprovacao/')
}

export function criarAlcadaAprovacao(dados: {
  valor_minimo: number
  valor_maximo?: number | null
  cargos_autorizados: string[]
  exige_dupla_assinatura: boolean
}): Promise<{ mensagem: string; id_alcada: number }> {
  return apiFetch('/api/alcadas-aprovacao/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

// v9.6f - "Editar" na régua: as mesmas regras do cadastro; o antes e o depois ficam na Auditoria.
export function editarAlcadaAprovacao(
  idAlcada: number,
  dados: Parameters<typeof criarAlcadaAprovacao>[0],
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/alcadas-aprovacao/${idAlcada}`, {
    method: 'PUT',
    body: JSON.stringify(dados),
  })
}

export function alternarAlcadaAprovacao(
  idAlcada: number,
  ativo: boolean,
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/alcadas-aprovacao/${idAlcada}/ativo?ativo=${ativo}`, {
    method: 'PUT',
  })
}

export type DelegacaoAprovacao = {
  id_delegacao: number
  id_associado_delegante: number
  nome_delegante?: string | null
  // o cargo que a pessoa tinha quando a delegação começou (nulo sem mandato no dia)
  cargo_delegante?: string | null
  id_associado_delegado: number
  nome_delegado?: string | null
  cargo_delegado?: string | null
  data_inicio: string
  data_fim: string
  motivo: string
}

export function listarDelegacoesAprovacao(): Promise<DelegacaoAprovacao[]> {
  return apiFetch('/api/delegacoes-aprovacao/')
}

export function criarDelegacaoAprovacao(dados: {
  id_associado_delegante: number
  id_associado_delegado: number
  data_fim: string
  motivo: string
}): Promise<{ mensagem: string; id_delegacao: number }> {
  return apiFetch('/api/delegacoes-aprovacao/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

// v3.3 - fluxo de compras: solicitação → cotação (acima de valor configurado) → aprovação por
// alçada → pagamento (título "A Pagar" de sempre) → conciliação.
export type SolicitacaoCompra = {
  id_solicitacao: number
  descricao: string
  justificativa: string | null
  id_fornecedor: number | null
  valor_estimado: number
  id_conta_contabil: number
  id_centro_custo: number | null
  status: string
  id_usuario_solicitante: number | null
  motivo_reprovacao: string | null
  id_titulo_gerado: number | null
  data_solicitacao: string | null
  // v9.6f - o que o cartão do quadro mostra, calculado no servidor (`app/services/compras.py::quadro_de_compras`)
  nome_solicitante: string | null
  // o cargo do dia em que a pessoa pediu ou assinou (nulo sem mandato no dia)
  cargo_solicitante?: string | null
  fornecedor: string | null
  // "paga" vem do título gerado: estornada a baixa, o pedido volta a "aprovada" sozinho
  etapa: 'esperando' | 'aprovada' | 'paga' | 'reprovada'
  aprovacoes: {
    nome: string | null
    cargo?: string | null
    data: string | null
    por_delegacao: boolean
  }[]
  // quantas assinaturas a alçada pede (1 ou 2); nulo sem alçada para o valor e nas reprovadas
  exigidas: number | null
  alcada: {
    valor_minimo: number
    valor_maximo: number | null
    exige_dupla_assinatura: boolean
    cargos: string[]
  } | null
  // se ESTA pessoa pode assinar agora (cargo, delegação, quem pediu não aprova, conflito de interesse); aprovar revalida tudo
  posso_aprovar: boolean
  // quem pediu é uma das pessoas que assinam a faixa e, sem ela, não há quem conclua a aprovação
  falta_quem_assine?: boolean
  faltam_cotacoes: number
  cotacoes: { id_cotacao: number; fornecedor: string | null; valor: number }[]
  titulo: {
    id_titulo: number
    situacao: string
    vencimento: string | null
    pago_em: string | null
  } | null
}

export type FiltrosDeCompras = {
  status?: string
  id_usuario_solicitante?: number
  valor_min?: number
  valor_max?: number
  so_minha_assinatura?: boolean
  busca?: string
}

export type QuadroDeCompras = {
  mes: string
  itens: SolicitacaoCompra[]
  // os de meses anteriores que ainda esperam assinatura (a faixa amarela), com os mesmos filtros
  de_outros_meses: SolicitacaoCompra[]
  solicitantes: { id_usuario: number; nome: string }[]
  meses: { mes: string; total: number }[]
}

function consultaDeCompras(filtros: FiltrosDeCompras & { mes?: string }) {
  const query = new URLSearchParams()
  for (const [chave, valor] of Object.entries(filtros))
    if (valor !== undefined && valor !== '' && valor !== false)
      query.set(chave, String(valor))
  const texto = query.toString()
  return `/api/solicitacoes-compra/${texto ? `?${texto}` : ''}`
}

// Sem o mês, a lista de todos; com o mês, o quadro (`obterQuadroDeCompras`).
export function listarSolicitacoesCompra(
  filtros: FiltrosDeCompras = {},
): Promise<SolicitacaoCompra[]> {
  return apiFetch(consultaDeCompras(filtros))
}

export function obterQuadroDeCompras(
  mes: string,
  filtros: FiltrosDeCompras = {},
): Promise<QuadroDeCompras> {
  return apiFetch(consultaDeCompras({ ...filtros, mes }))
}

export function criarSolicitacaoCompra(dados: {
  descricao: string
  justificativa?: string
  id_fornecedor?: number
  valor_estimado: number
  id_conta_contabil: number
  id_centro_custo?: number
}): Promise<{ mensagem: string; id_solicitacao: number }> {
  return apiFetch('/api/solicitacoes-compra/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function registrarCotacaoCompra(
  idSolicitacao: number,
  dados: { id_fornecedor: number; valor: number; anexo?: string },
): Promise<{ mensagem: string; id_cotacao: number }> {
  return apiFetch(`/api/solicitacoes-compra/${idSolicitacao}/cotacoes`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function aprovarSolicitacaoCompra(idSolicitacao: number): Promise<{
  mensagem: string
  status?: string
  aprovacoes?: number
  aprovacoes_exigidas?: number
  id_titulo_gerado?: number
}> {
  return apiFetch(`/api/solicitacoes-compra/${idSolicitacao}/aprovar`, {
    method: 'POST',
  })
}

export function reprovarSolicitacaoCompra(
  idSolicitacao: number,
  motivo: string,
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/solicitacoes-compra/${idSolicitacao}/reprovar`, {
    method: 'POST',
    body: JSON.stringify({ motivo }),
  })
}

// v3.3 - reembolso de despesa de voluntário/dirigente: comprovante obrigatório, aprovação
// (segregação de funções), pagamento (título "A Pagar" de sempre).
export type ReembolsoDespesa = {
  id_reembolso: number
  id_associado: number
  descricao: string
  valor: number
  comprovante: string
  status: string
  id_usuario_solicitante: number | null
  id_usuario_aprovador: number | null
  motivo_reprovacao: string | null
  id_titulo_gerado: number | null
  data_solicitacao: string | null
}

export function listarReembolsosDespesa(
  idAssociado?: number,
): Promise<ReembolsoDespesa[]> {
  const query = idAssociado ? `?id_associado=${idAssociado}` : ''
  return apiFetch(`/api/reembolsos-despesa/${query}`)
}

export function solicitarReembolsoDespesa(dados: {
  id_associado: number
  descricao: string
  valor: number
  comprovante: string
  id_conta_contabil: number
}): Promise<{ mensagem: string; id_reembolso: number }> {
  return apiFetch('/api/reembolsos-despesa/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function aprovarReembolsoDespesa(
  idReembolso: number,
): Promise<{ mensagem: string; id_titulo_gerado: number }> {
  return apiFetch(`/api/reembolsos-despesa/${idReembolso}/aprovar`, {
    method: 'POST',
  })
}

export function reprovarReembolsoDespesa(
  idReembolso: number,
  motivo: string,
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/reembolsos-despesa/${idReembolso}/reprovar`, {
    method: 'POST',
    body: JSON.stringify({ motivo }),
  })
}

// v3.3 - contas a pagar recorrentes (aluguel, energia, contador), geração mensal idempotente
// espelhando "Gerar Cobranças" pro lado "A Pagar".
export type ContaAPagarRecorrente = {
  id_conta_recorrente: number
  descricao: string
  valor: number
  id_conta_contabil: number
  id_fornecedor: number | null
  dia_vencimento: number
  ativo: boolean
}

export function listarContasAPagarRecorrentes(): Promise<
  ContaAPagarRecorrente[]
> {
  return apiFetch('/api/contas-a-pagar-recorrentes/')
}

export function criarContaAPagarRecorrente(dados: {
  descricao: string
  valor: number
  id_conta_contabil: number
  id_fornecedor?: number
  dia_vencimento: number
}): Promise<{ mensagem: string; id_conta_recorrente: number }> {
  return apiFetch('/api/contas-a-pagar-recorrentes/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function alternarContaAPagarRecorrente(
  idContaRecorrente: number,
  ativo: boolean,
): Promise<{ mensagem: string }> {
  return apiFetch(
    `/api/contas-a-pagar-recorrentes/${idContaRecorrente}/ativo?ativo=${ativo}`,
    {
      method: 'PUT',
    },
  )
}

export type PrevisaoContasAPagar = {
  competencia: string
  confirmado: boolean
  total_gerados: number
  total_ja_existentes: number
  valor_total: number
  detalhes: { id_conta_recorrente: number; descricao: string; valor: number }[]
}

export function gerarContasAPagarRecorrentes(
  competencia: string,
  confirmar: boolean,
): Promise<PrevisaoContasAPagar> {
  return apiFetch('/api/contas-a-pagar-recorrentes/gerar/', {
    method: 'POST',
    body: JSON.stringify({ competencia, confirmar }),
  })
}

export type Exercicio = {
  id_exercicio: number
  ano: number
  status: string
  data_abertura: string
  data_fechamento: string | null
}

export function listarExercicios(): Promise<Exercicio[]> {
  return apiFetch('/api/exercicios/')
}

export function abrirExercicio(dados: {
  ano: number
}): Promise<{ mensagem: string; id_exercicio: number }> {
  return apiFetch('/api/exercicios/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function fecharExercicio(
  idExercicio: number,
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/exercicios/${idExercicio}/fechar`, {
    method: 'POST',
  })
}

// ---------------------------------------------------------------------------
// Financeiro: Títulos e baixa (backend v2.6/v3.0, painel v2.5.9) - lançar título (a
// pagar/a receber) e dar baixa nele. Tipos dedicados (não reaproveita `TituloFinanceiroCF`
// acima): o endpoint de GESTÃO (`GET /api/titulos/`) já devolve `conta_contabil`/`beneficiario`
// resolvidos como texto, formato diferente do endpoint de LEITURA do Conselho Fiscal (que
// devolve `id_associado`/`id_fornecedor` crus). Estorno de lançamento fica pra v2.5.10 (Razão
// Contábil), fora do escopo desta versão.
// ---------------------------------------------------------------------------
export type TituloFinanceiro = {
  id_titulo: number
  tipo_titulo: string
  id_associado: number | null
  descricao: string
  conta_contabil: string
  beneficiario: string
  valor_original: number
  saldo_devedor: number
  data_vencimento: string
  status: string
  // v5.4h - só a saída registrada traz a nota fiscal (caminho do arquivo)
  nota_fiscal?: string | null
  // v3.2.3 - título-bloco (pagamento antecipado): `competencia_fim` só existe nele, nunca num
  // título normal (um mês só).
  competencia: string | null
  competencia_fim: string | null
}

// Os filtros da tela de Títulos (as entradas e as saídas): situação, tipo, MÊS de vencimento (AAAA-MM), intervalo de datas, categoria (a conta
// contábil) e texto; `pagina` (a partir de 1) liga a paginação. Sem `pagina`, devolve tudo que passa nos filtros (outras telas dependem disso).
export type FiltrosDeTitulos = {
  status?: string
  tipo_titulo?: string
  mes?: string
  data_de?: string
  data_ate?: string
  busca?: string
  id_conta_contabil?: number
  pagina?: number
  por_pagina?: number
}

function consultaDeTitulos(filtros?: FiltrosDeTitulos): string {
  const params = new URLSearchParams()
  for (const [chave, valor] of Object.entries(filtros ?? {})) {
    if (valor !== undefined && valor !== '' && valor !== null)
      params.set(chave, String(valor))
  }
  const query = params.toString()
  return query ? `?${query}` : ''
}

export function listarTitulos(
  filtros?: FiltrosDeTitulos,
): Promise<TituloFinanceiro[]> {
  return apiFetch(`/api/titulos/${consultaDeTitulos(filtros)}`)
}

export type ResumoDeTitulos = {
  total: number
  soma_original: number
  soma_saldo: number
}

export function resumirTitulos(
  filtros?: Omit<FiltrosDeTitulos, 'pagina' | 'por_pagina'>,
): Promise<ResumoDeTitulos> {
  return apiFetch(`/api/titulos/resumo${consultaDeTitulos(filtros)}`)
}

export function criarTitulo(dados: {
  tipo_titulo: string
  id_conta_contabil: number
  id_associado?: number
  id_fornecedor?: number
  descricao: string
  valor_original: number
  data_vencimento: string
}): Promise<{ mensagem: string; id_titulo: number }> {
  return apiFetch('/titulos/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function baixarTitulo(dados: {
  id_titulo: number
  valor_pago: number
  forma_pagamento: string
  id_conta_contabil_contrapartida: number
  id_centro_custo?: number
  data_competencia?: string
  comprovante?: string
}): Promise<{
  mensagem: string
  saldo_restante: number
  id_lancamento: number
  numero_sequencial: number
}> {
  return apiFetch('/baixar-titulo/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

// ---------------------------------------------------------------------------
// Financeiro: Razão Contábil - extrato e estorno (backend v3.0, painel v2.5.10) - último bloco
// do módulo Financeiro. Tipos dedicados (mesmo motivo de Títulos): o endpoint de GESTÃO
// (`GET /api/livro-caixa/`) devolve mais campos que o `LancamentoContabilCF` do Conselho Fiscal
// (`id_exercicio`, `motivo_estorno`, `id_lancamento_estorno` - o CF não precisa disso pra só
// ler). Lançamento é IMUTÁVEL (`app/routers/financeiro.py`, comentário do próprio backend) -
// corrigir é sempre estornar (motivo obrigatório) + lançar de novo, nunca editar/apagar.
// ---------------------------------------------------------------------------
export type PartidaContabil = {
  id_conta: number
  conta_contabil: string
  tipo_partida: string
  valor: number
  id_centro_custo: number | null
}

export type LancamentoContabil = {
  id_lancamento: number
  numero_sequencial: number
  id_exercicio: number
  id_titulo: number | null
  data: string | null
  data_competencia: string | null
  historico: string
  tipo_origem: string
  forma_pagamento: string | null
  comprovante: string | null
  estornado: boolean
  motivo_estorno: string | null
  id_lancamento_estorno: number | null
  partidas: PartidaContabil[]
}

export function listarLivroCaixa(): Promise<{
  lancamentos: LancamentoContabil[]
  saldo_contas_ativo: number
}> {
  return apiFetch('/api/livro-caixa/')
}

// O extrato da tela do Razão, paginado e com busca (pelo histórico ou pelo número do lançamento) no servidor; o saldo é sempre o de todos os lançamentos.
export function listarLivroCaixaDaPagina(filtros: {
  busca?: string
  pagina: number
  por_pagina: number
}): Promise<{
  lancamentos: LancamentoContabil[]
  saldo_contas_ativo: number
  total: number
  pagina: number
  por_pagina: number
}> {
  const params = new URLSearchParams()
  if (filtros.busca) params.set('busca', filtros.busca)
  params.set('pagina', String(filtros.pagina))
  params.set('por_pagina', String(filtros.por_pagina))
  return apiFetch(`/api/livro-caixa/?${params.toString()}`)
}

export function estornarLancamento(
  idLancamento: number,
  motivo: string,
): Promise<{
  mensagem: string
  id_lancamento_estorno: number
  numero_sequencial: number
}> {
  return apiFetch(`/api/lancamentos/${idLancamento}/estornar`, {
    method: 'POST',
    body: JSON.stringify({ motivo }),
  })
}

// ---------------------------------------------------------------------------
// Financeiro: Mensalidades e cobrança recorrente (backend v3.2, painel v3.2) - Plano de
// Contribuição (com valor vigente versionado), isenção/desconto, geração de cobrança em lote
// (idempotente por competência), Pix estático (copia e cola) e crédito de associado (pagamento
// a maior). "Cobrança" é sempre um `TituloFinanceiro` "A Receber" por baixo - a tela de Títulos
// (v2.5.9) continua sendo onde se dá baixa nelas.
// ---------------------------------------------------------------------------
export type PlanoDeContribuicao = {
  id_plano: number
  categoria: string
  descricao: string
  periodicidade: string
  dia_vencimento: number
  cobranca_por_nucleo_familiar: boolean
  id_conta_contabil: number
  ativo: boolean
  valor_vigente: number | null
  // v9.6a - plano que não é mensal: a conta de Passivo onde o período entra antes de virar receita mês a mês; e, em palavras, quando cobra
  id_conta_contabil_receita_diferida: number | null
  quando_cobra: string | null
}

export function listarPlanosContribuicao(): Promise<PlanoDeContribuicao[]> {
  return apiFetch('/api/planos-contribuicao/')
}

export function criarPlanoContribuicao(dados: {
  categoria: string
  descricao: string
  periodicidade: string
  dia_vencimento: number
  cobranca_por_nucleo_familiar: boolean
  id_conta_contabil: number
  valor_inicial: number
  id_conta_contabil_receita_diferida?: number
}): Promise<{ mensagem: string; id_plano: number }> {
  return apiFetch('/api/planos-contribuicao/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

// v9.6a - desativar um plano (trocar por outro) sem apagar nada; reativar respeita um plano ativo por categoria e forma de pagamento
export function alternarPlanoContribuicao(
  idPlano: number,
  ativo: boolean,
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/planos-contribuicao/${idPlano}/ativo?ativo=${ativo}`, {
    method: 'PUT',
  })
}

// v9.6a - a forma de pagamento da contribuição que o associado escolheu (mensal ou semestral) e as que a categoria dele oferece
export type OpcaoDeContribuicao = {
  periodicidade: string
  id_plano: number
  descricao: string
  valor: number | null
  meses: number
  quando_cobra: string
  dia_vencimento: number
}

export type ContribuicaoDoAssociado = {
  id_associado: number
  categoria: string | null
  periodicidade: string
  tem_plano: boolean
  opcoes: OpcaoDeContribuicao[]
}

export function obterContribuicaoDoAssociado(
  idAssociado: number,
): Promise<ContribuicaoDoAssociado> {
  return apiFetch(`/api/associados/${idAssociado}/contribuicao`)
}

export function mudarContribuicaoDoAssociado(
  idAssociado: number,
  periodicidade: string,
): Promise<{ mensagem: string; periodicidade: string }> {
  return apiFetch(`/api/associados/${idAssociado}/contribuicao`, {
    method: 'PUT',
    body: JSON.stringify({ periodicidade }),
  })
}

export function reajustarPlanoContribuicao(
  idPlano: number,
  dados: { valor: number; data_vigencia_inicio: string; motivo: string },
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/planos-contribuicao/${idPlano}/reajustar`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export type IsencaoContribuicao = {
  id_isencao: number
  id_associado: number
  id_plano: number | null
  motivo: string
  percentual_desconto: number
  data_inicio: string | null
  data_fim: string | null
}

export function listarIsencoesContribuicao(
  idAssociado?: number,
): Promise<IsencaoContribuicao[]> {
  const query = idAssociado ? `?id_associado=${idAssociado}` : ''
  return apiFetch(`/api/isencoes-contribuicao/${query}`)
}

export function criarIsencaoContribuicao(dados: {
  id_associado: number
  id_plano?: number
  motivo: string
  percentual_desconto: number
  data_fim?: string
}): Promise<{ mensagem: string; id_isencao: number }> {
  return apiFetch('/api/isencoes-contribuicao/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export type PrevisaoCobranca = {
  competencia: string
  confirmado: boolean
  total_gerados: number
  total_ja_existentes: number
  total_dependentes_pulados: number
  total_isentos_totais: number
  // v3.2.3 - associado já coberto por um título-bloco (pagamento antecipado) nesta competência -
  // geração mensal normal pula, pra nunca cobrar o mesmo mês duas vezes.
  total_cobertos_por_bloco: number
  valor_total: number
  detalhes: {
    id_associado: number
    nome: string
    id_plano: number
    descricao_plano: string
    valor: number
    // v9.6a - a forma de pagamento, o período cobrado ("03/2027" ou "01/2027 a 06/2027"), quantos meses ele cobre e quantos o período tem
    periodicidade: string
    periodo: string
    meses: number
    meses_do_periodo: number
  }[]
  // v9.6a - o que não pôde ser cobrado (sem nome: quem são vai em `associados_sem_plano`)
  avisos: string[]
  associados_sem_plano: {
    id_associado: number
    nome: string
    categoria: string
    periodicidade: string
  }[]
  // v3.2.3 - reconhecimento de receita diferida desta competência (fatia mensal de título-bloco
  // já pago) - só populado quando `confirmar=true`.
  reconhecimentos_receita_diferida: {
    id_titulo: number
    competencia: string
    valor: number
    id_lancamento: number
  }[]
}

export function gerarCobrancas(
  competencia: string,
  confirmar: boolean,
): Promise<PrevisaoCobranca> {
  return apiFetch('/api/contribuicoes/gerar-cobrancas/', {
    method: 'POST',
    body: JSON.stringify({ competencia, confirmar }),
  })
}

// v3.2.3 - campanha de desconto por pagamento antecipado em bloco (semestral/anual,
// configurável), versionada como reajuste de mensalidade: nunca edita a anterior, sempre cria
// uma vigência nova. Título-bloco gerado a partir dela guarda a referência congelada, então
// mudar a campanha aqui nunca afeta quem já pagou.
export type CampanhaDescontoAntecipado = {
  id_campanha: number
  percentual_desconto: number
  quantidade_meses: number
  meses_gatilho: number[]
  id_conta_contabil_receita_diferida: number
  motivo: string | null
  ativo: boolean
  data_vigencia_inicio: string | null
  data_vigencia_fim: string | null
}

export function listarCampanhasDescontoAntecipado(): Promise<
  CampanhaDescontoAntecipado[]
> {
  return apiFetch('/api/campanhas-desconto-antecipado/')
}

export function criarCampanhaDescontoAntecipado(dados: {
  percentual_desconto: number
  quantidade_meses: number
  meses_gatilho: number[]
  id_conta_contabil_receita_diferida: number
  motivo?: string
}): Promise<{ mensagem: string; id_campanha: number }> {
  return apiFetch('/api/campanhas-desconto-antecipado/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function alternarCampanhaDescontoAntecipado(
  idCampanha: number,
  ativo: boolean,
): Promise<{ mensagem: string }> {
  return apiFetch(
    `/api/campanhas-desconto-antecipado/${idCampanha}/ativo?ativo=${ativo}`,
    { method: 'PUT' },
  )
}

export function gerarCobrancaBloco(dados: {
  id_associado: number
  id_plano_contribuicao: number
  competencia_inicio: string
}): Promise<{
  mensagem: string
  id_titulo: number
  competencia: string
  competencia_fim: string
  valor_original: number
}> {
  return apiFetch('/api/titulos/gerar-cobranca-bloco', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

// v3.2.2 - negociação/parcelamento de débito em atraso: título original nunca é editado/apagado
// (ganha status "Renegociado"), parcelas novas nascem como título "A Receber" normal. Termo de
// confissão de dívida em texto - assinatura eletrônica fica pra FASE 20 (ainda não existe).
export type NegociacaoDivida = {
  id_negociacao: number
  id_associado: number
  valor_total: number
  quantidade_parcelas: number
  termo: string
  data_negociacao: string | null
}

export function listarNegociacoesDivida(
  idAssociado?: number,
): Promise<NegociacaoDivida[]> {
  const query = idAssociado ? `?id_associado=${idAssociado}` : ''
  return apiFetch(`/api/negociacoes-divida/${query}`)
}

export function negociarDivida(dados: {
  id_associado: number
  ids_titulos_originais: number[]
  quantidade_parcelas: number
  termo: string
}): Promise<{
  mensagem: string
  id_negociacao: number
  valor_total: number
  quantidade_parcelas: number
}> {
  return apiFetch('/api/negociacoes-divida/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function obterPixTitulo(
  idTitulo: number,
): Promise<{ payload: string; valor: number }> {
  return apiFetch(`/api/titulos/${idTitulo}/pix`)
}

export type CreditoAssociado = {
  id_credito: number
  valor: number
  valor_original: number
  origem: string
  id_titulo_origem: number | null
  data_criacao: string | null
}

export function listarCreditosAssociado(
  idAssociado: number,
): Promise<CreditoAssociado[]> {
  return apiFetch(`/api/creditos-associado/${idAssociado}`)
}

export function aplicarCredito(dados: {
  id_credito: number
  id_titulo: number
  id_conta_contabil_adiantamento: number
}): Promise<{
  mensagem: string
  valor_aplicado: number
  saldo_credito_restante: number
  saldo_devedor_titulo: number
}> {
  return apiFetch('/api/creditos-associado/aplicar', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export type SugestaoConciliacao = {
  identificador: string
  data: string
  valor: number
  descricao: string
  sugestoes: {
    id_titulo: number
    descricao: string
    tipo_titulo: string
    saldo_devedor: number
  }[]
}

export function importarExtratoConciliacao(
  arquivo: File,
): Promise<{ transacoes: SugestaoConciliacao[] }> {
  const formData = new FormData()
  formData.append('arquivo', arquivo)
  return apiFetch('/api/conciliacao/importar', {
    method: 'POST',
    body: formData,
  })
}

// ---------------------------------------------------------------------------
// v3.5 (FASE 3) - orçamento anual (realizado x previsto calculado contra o razão contábil, nunca
// guardado em coluna própria), fluxo de caixa projetado e reserva de contingência.
// ---------------------------------------------------------------------------
export type Orcamento = {
  id_orcamento: number
  ano: number
  id_conta_contabil: number
  id_centro_custo: number | null
  valor_previsto: number
  id_deliberacao: number
  realizado: number
  percentual_realizado: number | null
  natureza?: 'Devedora' | 'Credora'
  estourado: boolean
}

export function listarOrcamentos(ano?: number): Promise<Orcamento[]> {
  const query = ano ? `?ano=${ano}` : ''
  return apiFetch(`/api/orcamentos/${query}`)
}

export function criarOrcamento(dados: {
  ano: number
  id_conta_contabil: number
  id_centro_custo?: number
  valor_previsto: number
  id_deliberacao: number
}): Promise<{ mensagem: string; id_orcamento: number }> {
  return apiFetch('/api/orcamentos/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export type MesFluxoCaixa = {
  competencia: string
  saldo_inicial: number
  entradas_previstas: number
  saidas_previstas: number
  recorrentes_projetadas: number
  saldo_final: number
}

export function obterFluxoDeCaixa(dados?: {
  competenciaInicial?: string
  horizonteMeses?: number
}): Promise<{ horizonte_meses: number; meses: MesFluxoCaixa[] }> {
  const parametros = new URLSearchParams()
  if (dados?.competenciaInicial)
    parametros.set('competencia_inicial', dados.competenciaInicial)
  if (dados?.horizonteMeses)
    parametros.set('horizonte_meses', String(dados.horizonteMeses))
  const query = parametros.toString() ? `?${parametros.toString()}` : ''
  return apiFetch(`/api/fluxo-de-caixa/${query}`)
}

export type ReservaContingencia = {
  id_reserva: number
  id_conta_financeira: number
  regra_uso: string
  valor_minimo: number | null
  id_deliberacao: number | null
  saldo_atual: number
}

export function listarReservasContingencia(): Promise<ReservaContingencia[]> {
  return apiFetch('/api/reservas-contingencia/')
}

export function criarReservaContingencia(dados: {
  id_conta_financeira: number
  regra_uso: string
  valor_minimo?: number
  id_deliberacao?: number
}): Promise<{ mensagem: string; id_reserva: number }> {
  return apiFetch('/api/reservas-contingencia/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

// ---------------------------------------------------------------------------
// v3.6 (FASE 3) - demonstrativos financeiros e prestação de contas do exercício, versionada, com
// o parecer do Conselho Fiscal (v2.6) já emitido anexado. Todo relatório é calculado na hora
// contra o razão contábil - sem tabela própria (exceto a prestação de contas, que é um snapshot
// versionado de propósito).
// ---------------------------------------------------------------------------
export type LinhaBalancete = {
  id_conta: number
  codigo_contabil: string
  descricao_conta: string
  tipo: string
  saldo_anterior: number
  debitos_periodo: number
  creditos_periodo: number
  saldo_atual: number
}

export function obterBalancete(periodo: {
  dataInicio: string
  dataFim: string
}): Promise<LinhaBalancete[]> {
  return apiFetch(
    `/api/relatorios/balancete?data_inicio=${periodo.dataInicio}&data_fim=${periodo.dataFim}`,
  )
}

export type LinhaReceitaDespesa = {
  id_conta: number
  codigo_contabil: string
  descricao_conta: string
  tipo: string
  valor_periodo: number
}

export function obterReceitasDespesas(periodo: {
  dataInicio: string
  dataFim: string
}): Promise<LinhaReceitaDespesa[]> {
  return apiFetch(
    `/api/relatorios/receitas-despesas?data_inicio=${periodo.dataInicio}&data_fim=${periodo.dataFim}`,
  )
}

export type LinhaReceitaDespesaCentroCusto = {
  id_centro_custo: number | null
  nome_centro_custo: string
  receitas: number
  despesas: number
  resultado: number
}

export function obterReceitasDespesasPorCentroCusto(periodo: {
  dataInicio: string
  dataFim: string
}): Promise<LinhaReceitaDespesaCentroCusto[]> {
  return apiFetch(
    `/api/relatorios/receitas-despesas-por-centro-custo?data_inicio=${periodo.dataInicio}&data_fim=${periodo.dataFim}`,
  )
}

export type LinhaInadimplencia = {
  id_associado: number
  nome_completo: string
  quantidade_titulos_vencidos: number
  total_devido: number
  dias_atraso_maximo: number
}

export function obterRelatorioInadimplencia(): Promise<LinhaInadimplencia[]> {
  return apiFetch('/api/relatorios/inadimplencia')
}

export type MovimentoExtrato = {
  data: string
  tipo_partida: string
  valor: number
  saldo_apos: number
}

export function obterExtratoContaFinanceira(
  idContaFinanceira: number,
): Promise<{
  id_conta_financeira: number
  saldo_atual: number
  movimentos: MovimentoExtrato[]
}> {
  return apiFetch(
    `/api/relatorios/extrato-conta-financeira/${idContaFinanceira}`,
  )
}

export type LinhaRelatorioProjeto = {
  id_projeto: number
  nome_projeto: string
  id_centro_custo: number
  receitas: number
  despesas: number
  resultado: number
}

export function obterRelatorioPorProjeto(periodo: {
  dataInicio: string
  dataFim: string
}): Promise<LinhaRelatorioProjeto[]> {
  return apiFetch(
    `/api/relatorios/por-projeto?data_inicio=${periodo.dataInicio}&data_fim=${periodo.dataFim}`,
  )
}

export type PrestacaoDeContas = {
  id_prestacao: number
  ano_exercicio: number
  versao: number
  conteudo: string
  id_parecer: number | null
  gerada_em: string | null
}

export function listarPrestacoesDeContas(
  anoExercicio?: number,
): Promise<PrestacaoDeContas[]> {
  const query = anoExercicio ? `?ano_exercicio=${anoExercicio}` : ''
  return apiFetch(`/api/prestacoes-de-contas/${query}`)
}

export function gerarPrestacaoDeContas(
  anoExercicio: number,
): Promise<PrestacaoDeContas> {
  return apiFetch('/api/prestacoes-de-contas/', {
    method: 'POST',
    body: JSON.stringify({ ano_exercicio: anoExercicio }),
  })
}

// ---------------------------------------------------------------------------
// v3.7 (FASE 3) - controles antifraude além do mínimo: relatório de exceção mensal de padrões
// suspeitos (Conselho Fiscal) e fechamento mensal com conciliação obrigatória (divergência
// aberta bloqueia o fechamento). A trava de DELETE no próprio banco (lançamento/log imutáveis
// mesmo pra quem tivesse acesso direto ao banco) não tem UI - é garantia de infraestrutura.
// ---------------------------------------------------------------------------
export type PadraoSuspeito = {
  tipo: string
  descricao: string
  [chave: string]: unknown
}

export function obterPadroesSuspeitos(
  competencia: string,
): Promise<PadraoSuspeito[]> {
  return apiFetch(
    `/api/antifraude/padroes-suspeitos?competencia=${competencia}`,
  )
}

export type FechamentoMensal = {
  id_fechamento: number
  competencia: string
  id_conta_financeira: number
  saldo_sistema: number
  saldo_extrato_bancario: number
  divergencia: number
  id_usuario_conferencia: number | null
  assinado_em: string | null
}

export function listarFechamentosMensais(
  competencia?: string,
): Promise<FechamentoMensal[]> {
  const query = competencia ? `?competencia=${competencia}` : ''
  return apiFetch(`/api/fechamentos-mensais/${query}`)
}

export function fecharMes(dados: {
  competencia: string
  id_conta_financeira: number
  saldo_extrato_bancario: number
}): Promise<FechamentoMensal> {
  return apiFetch('/api/fechamentos-mensais/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

// ---------------------------------------------------------------------------
// v9.6b - as pendências do Financeiro: os lugares que mudam sozinhos na Visão geral e os números ao lado das telas no menu do módulo. Só de quem
// opera (`financeiro`); quem só audita recebe 403 (e nem chega a pedir: a tela dele é o Conselho Fiscal). Só contagens e somas, sem nome de
// associado. As compras são as que esperam a assinatura de QUEM PEDE (alçada, cargo e delegação); aprovar continua sendo
// `aprovarSolicitacaoCompra`, que o servidor revalida.
// ---------------------------------------------------------------------------
export type CompraParaAprovar = {
  id_solicitacao: number
  descricao: string
  valor: number
  fornecedor: string | null
  data_solicitacao: string | null
  solicitante: string | null
  cargo_solicitante?: string | null
  alcada: {
    valor_minimo: number
    valor_maximo: number | null
    cargos: string
    exigidas: number
  }
  assinaturas: {
    nome: string | null
    cargo?: string | null
    data: string | null
  }[]
  faltam_cotacoes: number
}

// a chave de cada número do menu (a `pendencia` de um item em lib/modulos.ts)
export type ChaveDePendencia =
  'compras' | 'doacoes' | 'reembolsos' | 'conciliacao'

export type PendenciasDoFinanceiro = {
  hoje: string
  compras_para_aprovar: { total: number; itens: CompraParaAprovar[] }
  pix_do_site: { a_conferir: number; vencidos: number }
  mensalidades_em_atraso: { titulos: number; associados: number; soma: number }
  a_pagar_vencidas: {
    total: number
    soma: number
    mais_antiga: {
      id_titulo: number
      descricao: string
      fornecedor: string | null
      valor: number
      vencimento: string
    } | null
  }
  reembolsos_para_decidir: { total: number }
  perguntas_sem_resposta: {
    total: number
    mes_mais_antigo: string | null
    da_auditoria: boolean
  }
  extrato_sem_fechar: { competencia: string; contas: number; nomes: string[] }
  contadores: Record<ChaveDePendencia, number>
}

export function obterPendenciasDoFinanceiro(): Promise<PendenciasDoFinanceiro> {
  return apiFetch('/api/financeiro/pendencias')
}

// ---------------------------------------------------------------------------
// v4.1 (FASE 4) - Projeto como entidade única e configurável: cronograma (status sempre
// derivado, nunca escolhido à mão), equipe com papel, orçamento via centro de custo (reaproveita
// Orcamento, v3.5) e encerramento formal versionado (mesmo padrão de PrestacaoDeContas, v3.6).
// ---------------------------------------------------------------------------
export type Projeto = {
  id_projeto: number
  nome_projeto: string
  descricao: string | null
  tipo_projeto: string | null
  tipo_foco: string
  status: string
  id_associado_responsavel: number | null
  publico_alvo: string | null
  data_inicio: string
  data_fim_prevista: string
  id_centro_custo: number | null
  visibilidade: string
  necessita_alvara_bombeiros: boolean
  status_liberacao: string
  // v5.5 - o projeto principal (ex.: Despertai) aparece em destaque na página inicial do site. Só projeto Público.
  destaque_no_site: boolean
}

export function listarProjetos(): Promise<Projeto[]> {
  return apiFetch('/api/projetos/')
}

export function obterProjeto(idProjeto: number): Promise<Projeto> {
  return apiFetch(`/api/projetos/${idProjeto}`)
}

export function criarProjeto(dados: {
  nome_projeto: string
  tipo_foco: string
  necessita_alvara_bombeiros: boolean
  data_inicio: string
  data_fim_prevista: string
  descricao?: string
  tipo_projeto?: string
  id_associado_responsavel?: number
  publico_alvo?: string
  id_centro_custo?: number
  visibilidade: string
  destaque_no_site?: boolean
}): Promise<{ mensagem: string; id_projeto: number }> {
  return apiFetch('/projetos/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

// v5.5 - editar o cadastro do projeto. Só os campos enviados mudam (o servidor usa `exclude_unset`); texto de projeto
// Público vai ao site e passa pela conferência de dado pessoal (422 com `detail` em português).
export type DadosDaEdicaoDoProjeto = {
  nome_projeto?: string
  descricao?: string | null
  tipo_projeto?: string | null
  publico_alvo?: string | null
  data_inicio?: string
  data_fim_prevista?: string
  visibilidade?: 'Pública' | 'Interna'
  destaque_no_site?: boolean
}

export function editarProjeto(
  idProjeto: number,
  dados: DadosDaEdicaoDoProjeto,
): Promise<Projeto> {
  return apiFetch(`/api/projetos/${idProjeto}`, {
    method: 'PUT',
    body: JSON.stringify(dados),
  })
}

export function alterarStatusProjeto(
  idProjeto: number,
  status: string,
): Promise<{ mensagem: string; status: string }> {
  return apiFetch(`/api/projetos/${idProjeto}/status`, {
    method: 'PUT',
    body: JSON.stringify({ status }),
  })
}

export type ItemCronograma = {
  id_item: number
  tipo: string
  titulo: string
  id_associado_responsavel: number | null
  prazo: string
  concluido_em: string | null
  status: string
}

export function listarCronograma(idProjeto: number): Promise<ItemCronograma[]> {
  return apiFetch(`/api/projetos/${idProjeto}/cronograma`)
}

export function criarItemCronograma(
  idProjeto: number,
  dados: {
    tipo: string
    titulo: string
    prazo: string
    id_associado_responsavel?: number
  },
): Promise<{ mensagem: string; id_item: number }> {
  return apiFetch(`/api/projetos/${idProjeto}/cronograma`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function concluirItemCronograma(
  idItem: number,
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/cronograma/${idItem}/concluir`, { method: 'POST' })
}

export type MembroEquipeProjeto = {
  id_membro: number
  id_associado: number
  papel: string
  data_inicio: string
  data_fim: string | null
}

export function listarEquipeProjeto(
  idProjeto: number,
): Promise<MembroEquipeProjeto[]> {
  return apiFetch(`/api/projetos/${idProjeto}/equipe`)
}

export function adicionarMembroEquipe(
  idProjeto: number,
  dados: { id_associado: number; papel: string },
): Promise<{ mensagem: string; id_membro: number }> {
  return apiFetch(`/api/projetos/${idProjeto}/equipe`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function encerrarParticipacaoEquipe(
  idMembro: number,
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/equipe-projeto/${idMembro}/encerrar`, {
    method: 'POST',
  })
}

export function obterOrcamentoDoProjeto(
  idProjeto: number,
  ano?: number,
): Promise<Orcamento[]> {
  const query = ano ? `?ano=${ano}` : ''
  return apiFetch(`/api/projetos/${idProjeto}/orcamento${query}`)
}

export type RelatorioFinalProjeto = {
  id_relatorio: number
  versao: number
  conteudo: string
  gerado_em: string | null
}

export function gerarRelatorioFinalProjeto(
  idProjeto: number,
): Promise<RelatorioFinalProjeto> {
  return apiFetch(`/api/projetos/${idProjeto}/relatorio-final`, {
    method: 'POST',
  })
}

export function listarRelatoriosFinaisProjeto(
  idProjeto: number,
): Promise<RelatorioFinalProjeto[]> {
  return apiFetch(`/api/projetos/${idProjeto}/relatorio-final`)
}

// ---------------------------------------------------------------------------
// v4.2 (FASE 4) - Beneficiários e atendimento: beneficiário como papel de Pessoa, vínculo N:N a
// projeto com papel, prontuário de atendimento **visível só pra equipe ativa daquele projeto**
// (dado sensível - a API recusa com 403 quem não está na equipe, mesmo tendo permissão geral de
// projetos), e encaminhamento à rede externa. Frequência usa o motor de presença (v4.0) direto.
// ---------------------------------------------------------------------------
export type Beneficiario = {
  id_beneficiario: number
  id_pessoa: number
  // v4.10 - identidade do beneficiário, antes só visível aninhada dentro de um projeto.
  nome_completo: string | null
  data_nascimento: string | null
  // v7.1c: há o termo assinado que abre o atendimento (a marca antiga não abre); `consentimento` é o vigente, mesmo que seja só a marca antiga
  consentimento_lgpd_registrado: boolean
  consentimento: ResumoDoConsentimento | null
  // a anotação da marca antiga (de antes do termo), só para ler
  observacao_consentimento: string | null
  // fez 18 anos depois de o responsável consentir: o atendimento só grava com o termo da própria pessoa
  consentimento_precisa_do_termo_da_pessoa?: boolean
}

// v4.10 - `busca` (substring no nome) e `id_projeto` são novos, opcionais - alimentam a tela
// cruzada de beneficiários (pages/Beneficiarios.tsx). Chamada sem filtro (como já era) continua
// devolvendo todos.
export function listarBeneficiarios(
  filtro: { busca?: string; idProjeto?: number } = {},
): Promise<Beneficiario[]> {
  const params = new URLSearchParams()
  if (filtro.busca) params.set('busca', filtro.busca)
  if (filtro.idProjeto != null)
    params.set('id_projeto', String(filtro.idProjeto))
  const query = params.toString()
  return apiFetch(`/api/beneficiarios/${query ? `?${query}` : ''}`)
}

/** v9.2c: uma página dos beneficiários (o cadastrado por último primeiro), com os mesmos filtros, e o total. */
export function listarBeneficiariosPagina(
  filtro: { busca?: string; idProjeto?: number },
  pagina: number,
  porPagina: number,
): Promise<Pagina<Beneficiario>> {
  const params = new URLSearchParams()
  if (filtro.busca) params.set('busca', filtro.busca)
  if (filtro.idProjeto != null)
    params.set('id_projeto', String(filtro.idProjeto))
  return apiFetchPagina(
    `/api/beneficiarios/${comPagina(params, pagina, porPagina)}`,
  )
}

export function criarBeneficiario(dados: {
  id_pessoa?: number
  nome_completo?: string
  data_nascimento?: string
}): Promise<{ mensagem: string; id_beneficiario: number }> {
  return apiFetch('/api/beneficiarios/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

// Núcleo familiar do beneficiário (os vínculos de parentesco que a pessoa tem como titular ou como dependente).
export type VinculoDoNucleoFamiliar = {
  id_dependente: number
  id_pessoa_titular: number
  id_pessoa_vinculada: number
  grau_parentesco: string | null
  nome_titular: string
  nome_vinculada: string
  beneficiario_e: 'titular' | 'dependente'
}

export function listarNucleoFamiliar(
  idBeneficiario: number,
): Promise<VinculoDoNucleoFamiliar[]> {
  return apiFetch(`/api/beneficiarios/${idBeneficiario}/nucleo-familiar`)
}

// v4.10 - primeiro endpoint de edição de beneficiário (até aqui só existia criar). Todos os
// campos são opcionais - o formulário só envia o que foi alterado.
export function editarBeneficiario(
  idBeneficiario: number,
  dados: {
    nome_completo?: string
    data_nascimento?: string
  },
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/beneficiarios/${idBeneficiario}`, {
    method: 'PUT',
    body: JSON.stringify(dados),
  })
}

// Exportação - permissão PRÓPRIA (`exportar_beneficiarios`), separada de `projetos` (mesmo
// padrão de `exportar_presencas_evento`/`exportar_inscricoes_evento`). Mesmo formato do GET.
export function exportarBeneficiarios(
  filtro: { busca?: string; idProjeto?: number } = {},
): Promise<Beneficiario[]> {
  const params = new URLSearchParams()
  if (filtro.busca) params.set('busca', filtro.busca)
  if (filtro.idProjeto != null)
    params.set('id_projeto', String(filtro.idProjeto))
  const query = params.toString()
  return apiFetch(`/api/beneficiarios/exportar${query ? `?${query}` : ''}`)
}

export type VinculoBeneficiarioProjeto = {
  id_vinculo: number
  id_beneficiario: number
  papel: string
  atendimento_por_familia: boolean
  data_inicio: string
  data_fim: string | null
  // v7.1c: sem o consentimento vigente o prontuário e o encaminhamento não gravam
  consentimento_vigente: boolean
}

export function listarBeneficiariosDoProjeto(
  idProjeto: number,
): Promise<VinculoBeneficiarioProjeto[]> {
  return apiFetch(`/api/projetos/${idProjeto}/beneficiarios`)
}

export function vincularBeneficiarioAoProjeto(dados: {
  id_beneficiario: number
  id_projeto: number
  papel: string
  atendimento_por_familia?: boolean
}): Promise<{ mensagem: string; id_vinculo: number }> {
  return apiFetch('/api/beneficiarios-projeto/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export type RegistroAtendimento = {
  id_registro: number
  data_atendimento: string
  relato: string
  id_usuario_autor: number | null
}

export function listarAtendimentos(
  idVinculo: number,
): Promise<RegistroAtendimento[]> {
  return apiFetch(`/api/beneficiarios-projeto/${idVinculo}/atendimentos`)
}

export function registrarAtendimento(
  idVinculo: number,
  relato: string,
): Promise<{ mensagem: string; id_registro: number }> {
  return apiFetch(`/api/beneficiarios-projeto/${idVinculo}/atendimentos`, {
    method: 'POST',
    body: JSON.stringify({ relato }),
  })
}

export type EncaminhamentoRedeExterna = {
  id_encaminhamento: number
  tipo_rede: string
  descricao: string
  data_encaminhamento: string
}

export function listarEncaminhamentos(
  idVinculo: number,
): Promise<EncaminhamentoRedeExterna[]> {
  return apiFetch(`/api/beneficiarios-projeto/${idVinculo}/encaminhamentos`)
}

export function registrarEncaminhamento(
  idVinculo: number,
  dados: { tipo_rede: string; descricao: string },
): Promise<{ mensagem: string; id_encaminhamento: number }> {
  return apiFetch(`/api/beneficiarios-projeto/${idVinculo}/encaminhamentos`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

// ---------------------------------------------------------------------------
// v4.3 (FASE 4) - Reserva de espaço: fluxo instantâneo ou aprovação manual (configurável por
// espaço), conflito de horário reaproveitando o motor de agenda (v4.0), tarifa automática por
// perfil, recorrência com tratamento individual de exceções, cancelamento com taxa por prazo,
// no-show com bloqueio por reincidência e checklist de devolução com avaria. A garantia real de
// conflito sob concorrência é uma EXCLUDE constraint no Postgres - o painel só repassa o erro.
// ---------------------------------------------------------------------------
export type Espaco = {
  id_espaco: number
  nome: string
  tipo: string
  capacidade: number | null
  recursos_disponiveis: string | null
  regras_uso: string | null
  horario_funcionamento_inicio: string | null
  horario_funcionamento_fim: string | null
  exige_aprovacao: boolean
  valor_reserva: number | null
  isento_para_associado_adimplente: boolean
  id_conta_contabil_receita: number | null
  prazo_cancelamento_horas: number
  taxa_cancelamento_tardio: number | null
  limite_no_show_bloqueio: number | null
  ativo: boolean
}

export function listarEspacos(): Promise<Espaco[]> {
  return apiFetch('/api/espacos/')
}

export function criarEspaco(dados: {
  nome: string
  tipo: string
  capacidade?: number
  recursos_disponiveis?: string
  regras_uso?: string
  exige_aprovacao: boolean
  valor_reserva?: number
  isento_para_associado_adimplente: boolean
  id_conta_contabil_receita?: number
  prazo_cancelamento_horas: number
  taxa_cancelamento_tardio?: number
  limite_no_show_bloqueio?: number
  // v4.9 - política de reembolso por cancelamento deste espaço. Ausente/nulo = usa o padrão
  // global (`PERCENTUAL_REEMBOLSO_CANCELAMENTO_PADRAO`) - nunca devolvido pelo GET (mesmo padrão
  // "só PUT/POST, sem leitura de volta" da elegibilidade v4.8), por isso só existe aqui, na
  // criação (não há endpoint de edição de Espaco).
  percentual_reembolso_cancelamento?: number
}): Promise<{ mensagem: string; id_espaco: number }> {
  return apiFetch('/api/espacos/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export type BloqueioEspaco = {
  id_bloqueio: number
  data_hora_inicio: string
  data_hora_fim: string
  motivo: string
  descricao: string | null
}

export function listarBloqueiosEspaco(
  idEspaco: number,
): Promise<BloqueioEspaco[]> {
  return apiFetch(`/api/espacos/${idEspaco}/bloqueios`)
}

export function criarBloqueioEspaco(
  idEspaco: number,
  dados: {
    data_hora_inicio: string
    data_hora_fim: string
    motivo: string
    descricao?: string
  },
): Promise<{ mensagem: string; id_bloqueio: number }> {
  return apiFetch(`/api/espacos/${idEspaco}/bloqueios`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function obterDisponibilidadeEspaco(
  idEspaco: number,
): Promise<{ data_hora_inicio: string; data_hora_fim: string }[]> {
  return apiFetch(`/api/espacos/${idEspaco}/disponibilidade`)
}

export type ReservaEspaco = {
  id_reserva: number
  id_espaco: number
  id_associado_solicitante: number
  data_hora_inicio: string
  data_hora_fim: string
  finalidade: string
  status: string
  motivo_status: string | null
  id_titulo_cobranca: number | null
  identificador_serie: string | null
}

// v4.10 - `status`, `dataInicio`, `dataFim` são novos filtros opcionais (status = match exato;
// as datas filtram pelo início da própria reserva, intervalo inclusivo, ISO).
export function listarReservasEspaco(
  filtro: {
    idEspaco?: number
    idAssociadoSolicitante?: number
    status?: string
    dataInicio?: string
    dataFim?: string
  } = {},
): Promise<ReservaEspaco[]> {
  const params = new URLSearchParams()
  if (filtro.idEspaco != null) params.set('id_espaco', String(filtro.idEspaco))
  if (filtro.idAssociadoSolicitante != null)
    params.set(
      'id_associado_solicitante',
      String(filtro.idAssociadoSolicitante),
    )
  if (filtro.status) params.set('status', filtro.status)
  if (filtro.dataInicio) params.set('data_inicio', filtro.dataInicio)
  if (filtro.dataFim) params.set('data_fim', filtro.dataFim)
  return apiFetch(`/api/reservas-espaco/?${params.toString()}`)
}

/** v9.2c: uma página das reservas (a mais recente primeiro), com os mesmos filtros, e o total. */
export function listarReservasEspacoPagina(
  filtro: {
    idEspaco?: number
    idAssociadoSolicitante?: number
    status?: string
    dataInicio?: string
    dataFim?: string
  },
  pagina: number,
  porPagina: number,
): Promise<Pagina<ReservaEspaco>> {
  const params = new URLSearchParams()
  if (filtro.idEspaco != null) params.set('id_espaco', String(filtro.idEspaco))
  if (filtro.idAssociadoSolicitante != null)
    params.set(
      'id_associado_solicitante',
      String(filtro.idAssociadoSolicitante),
    )
  if (filtro.status) params.set('status', filtro.status)
  if (filtro.dataInicio) params.set('data_inicio', filtro.dataInicio)
  if (filtro.dataFim) params.set('data_fim', filtro.dataFim)
  return apiFetchPagina(
    `/api/reservas-espaco/${comPagina(params, pagina, porPagina)}`,
  )
}

export function criarReservaEspaco(dados: {
  id_espaco: number
  id_associado_solicitante: number
  data_hora_inicio: string
  data_hora_fim: string
  finalidade: string
}): Promise<ReservaEspaco> {
  return apiFetch('/api/reservas-espaco/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function criarReservaRecorrente(dados: {
  id_espaco: number
  id_associado_solicitante: number
  data_hora_inicio: string
  data_hora_fim: string
  finalidade: string
  quantidade_semanas: number
}): Promise<{
  ocorrencias: {
    ocorrencia: number
    sucesso: boolean
    id_reserva?: number
    erro?: string
    data_hora_inicio: string
  }[]
}> {
  return apiFetch('/api/reservas-espaco/recorrente', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function aprovarReserva(idReserva: number): Promise<ReservaEspaco> {
  return apiFetch(`/api/reservas-espaco/${idReserva}/aprovar`, {
    method: 'POST',
  })
}

export function recusarReserva(
  idReserva: number,
  motivo: string,
): Promise<ReservaEspaco> {
  return apiFetch(`/api/reservas-espaco/${idReserva}/recusar`, {
    method: 'POST',
    body: JSON.stringify({ motivo }),
  })
}

// v4.9 - cancelar uma reserva paga (fora do fluxo de no-show) agora pode gerar reembolso de
// verdade: `reembolso` vem preenchido quando havia cobrança e o cancelamento caiu dentro da
// política de reembolso do espaço/sistema; `null` = cancelada sem gerar reembolso (sem cobrança,
// ou fora da janela). O título gerado é "A Pagar" e precisa de baixa manual na tela de Títulos
// (`/financeiro/titulos`, fluxo `baixarTitulo` já existente) - este endpoint só cria o título,
// nunca paga sozinho.
export function cancelarReserva(
  idReserva: number,
  motivo: string,
): Promise<
  ReservaEspaco & {
    reembolso: { id_titulo: number; valor: number } | null
    // cancelar fora do prazo gera uma taxa (título a receber): quem cancelou precisa ser avisado
    taxa?: { id_titulo: number; valor: number } | null
  }
> {
  return apiFetch(`/api/reservas-espaco/${idReserva}/cancelar`, {
    method: 'POST',
    body: JSON.stringify({ motivo }),
  })
}

export function marcarNaoCompareceu(idReserva: number): Promise<ReservaEspaco> {
  return apiFetch(`/api/reservas-espaco/${idReserva}/nao-compareceu`, {
    method: 'POST',
  })
}

// v4.10 - edição de data/hora/finalidade da PRÓPRIA reserva (não status) - só funciona com a
// reserva em SOLICITADA ou CONFIRMADA (400 com mensagem fora disso) e sob conflito de horário com
// outra reserva do mesmo espaço (400 com mensagem contendo "Conflito" - resultado esperado do
// fluxo, não um bug a esconder).
export function editarReservaEspaco(
  idReserva: number,
  dados: {
    data_hora_inicio?: string
    data_hora_fim?: string
    finalidade?: string
  },
): Promise<ReservaEspaco> {
  return apiFetch(`/api/reservas-espaco/${idReserva}`, {
    method: 'PUT',
    body: JSON.stringify(dados),
  })
}

// Exportação - permissão PRÓPRIA (`exportar_reservas_espaco`), mesmo padrão das demais.
export function exportarReservasEspaco(
  filtro: {
    idEspaco?: number
    status?: string
    dataInicio?: string
    dataFim?: string
  } = {},
): Promise<ReservaEspaco[]> {
  const params = new URLSearchParams()
  if (filtro.idEspaco != null) params.set('id_espaco', String(filtro.idEspaco))
  if (filtro.status) params.set('status', filtro.status)
  if (filtro.dataInicio) params.set('data_inicio', filtro.dataInicio)
  if (filtro.dataFim) params.set('data_fim', filtro.dataFim)
  return apiFetch(`/api/reservas-espaco/exportar?${params.toString()}`)
}

// v4.10 - mapa de calor de ocupação (dia da semana × hora), só CONFIRMADA/CONCLUIDA (reserva que
// de fato aconteceu ou vai acontecer). `dataInicio`/`dataFim` são obrigatórias no backend;
// `idEspaco` omitido agrega todos os espaços. Resposta é ESPARSA (só células com quantidade > 0).
export type OcupacaoHeatmapCelula = {
  dia_semana: number
  dia_semana_nome: string
  hora: number
  quantidade: number
}

export function obterOcupacaoMapaCalorEspacos(filtro: {
  dataInicio: string
  dataFim: string
  idEspaco?: number
}): Promise<OcupacaoHeatmapCelula[]> {
  const params = new URLSearchParams({
    data_inicio: filtro.dataInicio,
    data_fim: filtro.dataFim,
  })
  if (filtro.idEspaco != null) params.set('id_espaco', String(filtro.idEspaco))
  return apiFetch(`/api/espacos/ocupacao-mapa-calor?${params.toString()}`)
}

export type ChecklistDevolucaoEspaco = {
  condicao_retirada: string | null
  data_retirada: string | null
  condicao_devolucao: string | null
  houve_avaria: boolean | null
  descricao_avaria: string | null
  data_devolucao: string | null
}

export function obterChecklistReserva(
  idReserva: number,
): Promise<ChecklistDevolucaoEspaco | null> {
  return apiFetch(`/api/reservas-espaco/${idReserva}/checklist`)
}

export function registrarRetiradaEspaco(
  idReserva: number,
  condicaoRetirada: string,
): Promise<{ mensagem: string; id_checklist: number }> {
  return apiFetch(`/api/reservas-espaco/${idReserva}/retirada`, {
    method: 'POST',
    body: JSON.stringify({ condicao_retirada: condicaoRetirada }),
  })
}

export function registrarDevolucaoEspaco(
  idReserva: number,
  dados: {
    condicao_devolucao: string
    houve_avaria: boolean
    descricao_avaria?: string
  },
): Promise<{ mensagem: string; houve_avaria: boolean }> {
  return apiFetch(`/api/reservas-espaco/${idReserva}/devolucao`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

// ---------------------------------------------------------------------------
// v4.9 - isenção justificada de taxa (inscrição de evento OU reserva de espaço): motor genérico
// só por `contexto_tipo`/`id_contexto`, reaproveitado por Eventos.tsx e por este arquivo. Backend
// exige `id_pessoa` (não `id_associado`) - o formulário resolve isso chamando `obterAssociado`
// pra achar o `id_pessoa` por trás do associado escolhido (ver Eventos.tsx/Espacos.tsx), já que
// `listarAssociados` (usado em todo seletor de associado do painel) não devolve `id_pessoa`.
// ---------------------------------------------------------------------------
export type IsencaoTaxaContexto = {
  id_isencao: number
  id_pessoa: number
  motivo: string
  percentual_isencao: number
  id_usuario_aprovador: number | null
}

export function criarIsencaoTaxaEspaco(
  idEspaco: number,
  dados: { id_pessoa: number; motivo: string; percentual_isencao: number },
): Promise<{ mensagem: string; id_isencao: number }> {
  return apiFetch(`/api/espacos/${idEspaco}/isencoes`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function listarIsencoesTaxaEspaco(
  idEspaco: number,
): Promise<IsencaoTaxaContexto[]> {
  return apiFetch(`/api/espacos/${idEspaco}/isencoes`)
}

// ---------------------------------------------------------------------------
// v4.4 (FASE 4) - Voluntariado vinculado a projeto: escala com turno/habilidades exigindo termo
// de adesão vigente (v1.6) como trava real, autocandidatura + confirmação do coordenador, troca
// de turno entre voluntários e aprovação de horas pelo coordenador (lastro pro certificado v4.8
// e score de engajamento v11.1, quando existirem).
// ---------------------------------------------------------------------------
export type AlocacaoVoluntario = {
  id_alocacao: number
  id_projeto: number
  // v5.5b: o voluntário é a PESSOA (associada ou não); `id_associado` é nulo para quem não é associado
  id_pessoa: number
  id_associado: number | null
  funcao_desempenhada: string
  id_vaga: number | null
  turno_data_hora_inicio: string | null
  turno_data_hora_fim: string | null
  habilidades_exigidas: string | null
  horas_previstas: number
  horas_realizadas: number
  status: string
}

export type VagaEscalaVoluntario = {
  id_vaga: number
  id_projeto: number
  funcao_desempenhada: string
  habilidades_exigidas: string | null
  turno_data_hora_inicio: string
  turno_data_hora_fim: string
  vagas_disponiveis: number
  horas_previstas: number
}

export type VagaEscalaAberta = VagaEscalaVoluntario & { vagas_livres: number }

export type TrocaTurnoVoluntario = {
  id_troca: number
  id_alocacao: number
  id_associado_substituto: number
  status: string
  motivo: string | null
  criado_em: string | null
  resolvido_em: string | null
}

export type RegistroHorasVoluntariado = {
  id_registro: number
  id_termo: number
  data: string
  horas: number
  descricao_atividade: string | null
  id_projeto: number | null
  id_alocacao: number | null
  status: string
}

export function criarVagaEscala(
  idProjeto: number,
  dados: {
    funcao_desempenhada: string
    turno_data_hora_inicio: string
    turno_data_hora_fim: string
    habilidades_exigidas?: string
    vagas_disponiveis: number
    horas_previstas: number
  },
): Promise<{ mensagem: string; id_vaga: number }> {
  return apiFetch(`/api/projetos/${idProjeto}/vagas-escala`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function listarVagasEscala(
  idProjeto: number,
): Promise<VagaEscalaVoluntario[]> {
  return apiFetch(`/api/projetos/${idProjeto}/vagas-escala`)
}

export type CandidaturaPendente = AlocacaoVoluntario & {
  nome_voluntario: string
  eh_associado: boolean
}

export function listarCandidaturasPendentes(
  idProjeto: number,
): Promise<CandidaturaPendente[]> {
  return apiFetch(`/api/projetos/${idProjeto}/candidaturas-pendentes`)
}

// `nome_voluntario` é o nome certo (o voluntário pode não ser associado); `nome_associado` traz o mesmo valor e fica só por compatibilidade.
export type AlocacaoDoProjeto = AlocacaoVoluntario & {
  nome_voluntario: string
  nome_associado: string
  eh_associado: boolean
}

// Quem a equipe pode escalar: todos os associados e, além deles, as pessoas NÃO associadas que já têm termo de voluntário. `tem_termo_vigente` = falso
// avisa quem o servidor vai recusar (a alocação exige o termo de adesão vigente).
export type VoluntarioParaSelecao = {
  id_pessoa: number
  id_associado: number | null
  nome_completo: string
  eh_associado: boolean
  tem_termo_vigente: boolean
}

export function listarVoluntariosParaSelecao(): Promise<
  VoluntarioParaSelecao[]
> {
  return apiFetch('/api/projetos/voluntarios-selecao')
}

// A escala do projeto inteira (confirmadas, pendentes, recusadas e canceladas), por turno.
export function listarAlocacoesDoProjeto(
  idProjeto: number,
): Promise<AlocacaoDoProjeto[]> {
  return apiFetch(`/api/projetos/${idProjeto}/alocacoes`)
}

// Alocação direta pela equipe: já nasce confirmada (exige o termo de voluntariado vigente da pessoa). Escolhe-se a PESSOA (`id_pessoa`), associada ou não.
export function alocarVoluntario(dados: {
  id_projeto: number
  id_pessoa: number
  funcao_desempenhada: string
  turno_data_hora_inicio: string
  turno_data_hora_fim: string
  horas_previstas: number
}): Promise<{ mensagem: string }> {
  return apiFetch('/projetos/alocar/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function confirmarAlocacao(
  idAlocacao: number,
): Promise<{ mensagem: string; status: string }> {
  return apiFetch(`/api/alocacoes/${idAlocacao}/confirmar`, { method: 'POST' })
}

export function recusarAlocacao(
  idAlocacao: number,
): Promise<{ mensagem: string; status: string }> {
  return apiFetch(`/api/alocacoes/${idAlocacao}/recusar`, { method: 'POST' })
}

export function cancelarAlocacao(
  idAlocacao: number,
): Promise<{ mensagem: string; status: string }> {
  return apiFetch(`/api/alocacoes/${idAlocacao}/cancelar`, { method: 'POST' })
}

export function solicitarTrocaTurno(
  idAlocacao: number,
  dados: { id_associado_substituto: number; motivo?: string },
): Promise<{ mensagem: string; id_troca: number }> {
  return apiFetch(`/api/alocacoes/${idAlocacao}/trocas`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function listarTrocasTurno(
  idProjeto: number,
): Promise<TrocaTurnoVoluntario[]> {
  return apiFetch(`/api/projetos/${idProjeto}/trocas-turno`)
}

export function confirmarTrocaTurno(
  idTroca: number,
): Promise<{ mensagem: string; status: string }> {
  return apiFetch(`/api/trocas-turno/${idTroca}/confirmar`, { method: 'POST' })
}

export function recusarTrocaTurno(
  idTroca: number,
): Promise<{ mensagem: string; status: string }> {
  return apiFetch(`/api/trocas-turno/${idTroca}/recusar`, { method: 'POST' })
}

export function listarHorasPendentesDoProjeto(
  idProjeto: number,
): Promise<RegistroHorasVoluntariado[]> {
  return apiFetch(`/api/projetos/${idProjeto}/horas-pendentes`)
}

export function aprovarHorasVoluntariado(
  idRegistro: number,
): Promise<{ mensagem: string; status: string }> {
  return apiFetch(`/api/horas-voluntariado/${idRegistro}/aprovar`, {
    method: 'POST',
  })
}

export function recusarHorasVoluntariado(
  idRegistro: number,
): Promise<{ mensagem: string; status: string }> {
  return apiFetch(`/api/horas-voluntariado/${idRegistro}/recusar`, {
    method: 'POST',
  })
}

// -- Autoatendimento do voluntário (nível "Voluntário Externo" não tem permissão "projetos"/
// "associados" nenhuma - estes endpoints exigem só estar autenticado, ver app/routers/
// projetos.py) --
export function listarVagasAbertas(): Promise<VagaEscalaAberta[]> {
  return apiFetch('/api/voluntariado/vagas-abertas')
}

export function candidatarSeAVaga(
  idVaga: number,
): Promise<{ mensagem: string; id_alocacao: number }> {
  return apiFetch(`/api/voluntariado/vagas/${idVaga}/candidatar`, {
    method: 'POST',
  })
}

export function listarMinhaEscala(): Promise<AlocacaoVoluntario[]> {
  return apiFetch('/api/voluntariado/minha-escala')
}

export function listarMeuHistoricoHoras(): Promise<
  RegistroHorasVoluntariado[]
> {
  return apiFetch('/api/voluntariado/meu-historico-horas')
}

export function registrarMinhasHoras(dados: {
  data: string
  horas: number
  descricao_atividade?: string
  id_projeto?: number
  id_alocacao?: number
}): Promise<{ mensagem: string; id_registro: number; status: string }> {
  return apiFetch('/api/voluntariado/horas', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

// ---------------------------------------------------------------------------
// v4.5 (FASE 4) - Evento como entidade única e pontual: UM registro só, consumido pelo painel
// (gestão) e pelo site institucional (leitura pública, `/api/publico/eventos`). Sessões
// (programação) e edições recorrentes ligadas entre si (`id_edicao_anterior`). Inscrição
// reaproveita o motor genérico da v4.0 (contexto "Evento"/"SessaoEvento").
// ---------------------------------------------------------------------------
// v5.5d - a situação do evento (sempre preenchida; um evento novo nasce Programado).
export type StatusDoEvento = 'Programado' | 'Adiado' | 'Cancelado' | 'Realizado'

export type Evento = {
  id_evento: number
  titulo: string
  descricao: string | null
  categoria: string
  data_hora_inicio: string
  data_hora_fim: string | null
  id_espaco: number | null
  endereco_avulso: string | null
  id_associado_responsavel: number | null
  vagas: number | null
  vagas_ocupadas: number
  vagas_livres: number | null
  gratuito: boolean
  visibilidade: string
  id_edicao_anterior: number | null
  // v5.5 - o projeto a que o evento pertence (ex.: Despertai); nulo = evento sem projeto.
  id_projeto: number | null
  // v5.5d - a situação do evento e o que a acompanha: o motivo (adiado, cancelado ou remarcado), quando mudou e o começo
  // de ANTES da última remarcação (nulo se nunca foi remarcado).
  status: StatusDoEvento
  motivo_status: string | null
  status_alterado_em: string | null
  data_hora_inicio_anterior: string | null
}

export type SessaoEvento = {
  id_sessao: number
  id_evento: number
  titulo: string
  descricao: string | null
  data_hora_inicio: string
  data_hora_fim: string | null
  vagas: number | null
  vagas_ocupadas: number
  vagas_livres: number | null
}

export function criarEvento(dados: {
  titulo: string
  categoria: string
  data_hora_inicio: string
  descricao?: string
  data_hora_fim?: string
  id_espaco?: number
  endereco_avulso?: string
  id_associado_responsavel?: number
  vagas?: number
  gratuito: boolean
  visibilidade: string
  id_projeto?: number
}): Promise<{ mensagem: string; id_evento: number }> {
  return apiFetch('/api/eventos/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

// v5.5 - editar o cadastro do evento. Só os campos enviados mudam (o servidor usa `exclude_unset`); `null` limpa o campo
// (em `id_projeto`, desliga o evento do projeto). Evento Público passa pela conferência de dado pessoal (422 em português).
export type DadosDaEdicaoDoEvento = {
  titulo?: string
  descricao?: string | null
  categoria?: string
  data_hora_inicio?: string
  data_hora_fim?: string | null
  id_espaco?: number | null
  endereco_avulso?: string | null
  vagas?: number | null
  visibilidade?: 'Pública' | 'Interna'
  id_projeto?: number | null
}

export function editarEvento(
  idEvento: number,
  dados: DadosDaEdicaoDoEvento,
): Promise<Evento> {
  return apiFetch(`/api/eventos/${idEvento}`, {
    method: 'PUT',
    body: JSON.stringify(dados),
  })
}

// v5.5d - mudar a situação do evento (adiar, cancelar, remarcar, reativar, marcar como realizado). `motivo` é obrigatório
// para Adiado e Cancelado; a data nova (UTC) só vale junto de `status: 'Programado'` (remarcar). O servidor decide as
// regras e responde em português (400/422 em `detail`).
export type DadosDaMudancaDeStatusDoEvento = {
  status: StatusDoEvento
  motivo?: string
  nova_data_hora_inicio?: string
  nova_data_hora_fim?: string
}

// O aviso por e-mail a quem está inscrito: um por ENDEREÇO (família junta recebe um só), em melhor esforço.
export type AvisosDaMudancaDeStatusDoEvento = {
  inscricoes_a_avisar: number
  avisos_enviados: number
  inscritos_sem_email: number
  enderecos: number
  // v6.2b: endereços em que alguém desligou os avisos de evento (não recebem)
  enderecos_que_desligaram?: number
}

export type ResultadoDaMudancaDeStatusDoEvento = {
  mensagem: string
  evento: Evento
  // nulo ao marcar como realizado (ninguém é avisado)
  avisos: AvisosDaMudancaDeStatusDoEvento | null
  sessoes_deslocadas: number
  // só vem maior que zero ao cancelar: há inscrição paga neste evento
  inscricoes_com_cobranca: number
}

export function alterarStatusDoEvento(
  idEvento: number,
  dados: DadosDaMudancaDeStatusDoEvento,
): Promise<ResultadoDaMudancaDeStatusDoEvento> {
  return apiFetch(`/api/eventos/${idEvento}/status`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

// v5.5 - fotos do evento: só entram com a AUTORIZAÇÃO DE IMAGEM confirmada e uma descrição (mesmas regras das fotos de
// etapa de parceria). O arquivo fica em área privada: a miniatura é buscada com o token (`apiFetchBlob`).
export type FotoDoEvento = {
  id_foto: number
  id_evento: number
  alt: string
  largura: number
  altura: number
  tamanho: number
  autorizacao_imagem: boolean
  id_documento_autorizacao: number | null
  criado_em: string
  consentimento: ResumoDoConsentimento | null
}

export function listarFotosDoEvento(idEvento: number): Promise<FotoDoEvento[]> {
  return apiFetch(`/api/eventos/${idEvento}/fotos`)
}

export function caminhoDaFotoDoEvento(
  idEvento: number,
  idFoto: number,
): string {
  return `/api/eventos/${idEvento}/fotos/${idFoto}/arquivo`
}

export function enviarFotoDoEvento(
  idEvento: number,
  dados: {
    arquivo: File
    alt: string
    autorizacaoImagem: boolean
    idDocumentoAutorizacao?: string
    consentimento: DadosDoConsentimento
  },
): Promise<FotoDoEvento[]> {
  const form = new FormData()
  form.append('arquivo', dados.arquivo)
  form.append('alt', dados.alt)
  form.append('autorizacao_imagem', String(dados.autorizacaoImagem))
  if (dados.idDocumentoAutorizacao)
    form.append('id_documento_autorizacao', dados.idDocumentoAutorizacao)
  anexarConsentimento(form, dados.consentimento)
  return apiFetch(`/api/eventos/${idEvento}/fotos`, {
    method: 'POST',
    body: form,
  })
}

export function apagarFotoDoEvento(
  idEvento: number,
  idFoto: number,
  como?: ComoApagar,
): Promise<FotoDoEvento[]> {
  return apiFetch(`/api/eventos/${idEvento}/fotos/${idFoto}`, {
    method: 'DELETE',
    body: corpoDeApagar(como),
  })
}

// v5.7c - a foto de quem está na Diretoria Executiva ou no Conselho Fiscal, mostrada na página Diretoria do site. Uma foto
// por pessoa (enviar de novo substitui) e só com a AUTORIZAÇÃO de uso de imagem. O arquivo fica em área privada: a
// miniatura é buscada com o token (`apiFetchBlob`). `aparece_no_site` só é verdadeiro com foto E mandato vigente.
export type FotoDaDiretoria = {
  id_foto: number
  alt: string
  largura: number
  altura: number
  tamanho: number
  autorizacao_imagem: boolean
  id_documento_autorizacao: number | null
  criado_em: string
  consentimento: ResumoDoConsentimento | null
}

export type SituacaoDaFotoDaDiretoria = {
  foto: FotoDaDiretoria | null
  aparece_no_site: boolean
}

export function obterFotoDaDiretoria(
  idAssociado: number,
): Promise<SituacaoDaFotoDaDiretoria> {
  return apiFetch(`/api/mandatos/associados/${idAssociado}/foto-publica`)
}

// A foto trocada mantém o mesmo endereço e o servidor deixa o navegador guardar a imagem por 1 minuto: `versao` (a data
// de envio) vai na consulta só para a miniatura nova não vir da cópia antiga.
export function caminhoDaFotoDaDiretoria(
  idAssociado: number,
  versao?: string,
): string {
  const base = `/api/mandatos/associados/${idAssociado}/foto-publica/arquivo`
  return versao ? `${base}?v=${encodeURIComponent(versao)}` : base
}

export function enviarFotoDaDiretoria(
  idAssociado: number,
  dados: {
    arquivo: File
    autorizacaoImagem: boolean
    idDocumentoAutorizacao?: string
    meio: string
    versaoDoTermo: string
    assinadoEm: string
  },
): Promise<SituacaoDaFotoDaDiretoria> {
  const form = new FormData()
  form.append('arquivo', dados.arquivo)
  form.append('autorizacao_imagem', String(dados.autorizacaoImagem))
  if (dados.idDocumentoAutorizacao)
    form.append('id_documento_autorizacao', dados.idDocumentoAutorizacao)
  form.append('meio', dados.meio)
  form.append('versao_do_termo', dados.versaoDoTermo)
  form.append('assinado_em', dados.assinadoEm)
  return apiFetch(`/api/mandatos/associados/${idAssociado}/foto-publica`, {
    method: 'POST',
    body: form,
  })
}

export function apagarFotoDaDiretoria(
  idAssociado: number,
  motivo = '',
): Promise<{ mensagem: string }> {
  // na Diretoria, apagar é sempre porque a pessoa retirou a autorização (o consentimento fica revogado)
  return apiFetch(`/api/mandatos/associados/${idAssociado}/foto-publica`, {
    method: 'DELETE',
    body: corpoDeApagar({ revogado: true, motivo }),
  })
}

export function listarEventos(): Promise<Evento[]> {
  return apiFetch('/api/eventos/')
}

export function obterEvento(idEvento: number): Promise<Evento> {
  return apiFetch(`/api/eventos/${idEvento}`)
}

export function criarSessaoEvento(
  idEvento: number,
  dados: {
    titulo: string
    data_hora_inicio: string
    descricao?: string
    data_hora_fim?: string
    vagas?: number
  },
): Promise<{ mensagem: string; id_sessao: number }> {
  return apiFetch(`/api/eventos/${idEvento}/sessoes`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function listarSessoesEvento(idEvento: number): Promise<SessaoEvento[]> {
  return apiFetch(`/api/eventos/${idEvento}/sessoes`)
}

export function criarNovaEdicaoEvento(
  idEvento: number,
  dados: { data_hora_inicio: string; data_hora_fim?: string; titulo?: string },
): Promise<{ mensagem: string; id_evento: number }> {
  return apiFetch(`/api/eventos/${idEvento}/nova-edicao`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function listarEdicoesEvento(idEvento: number): Promise<Evento[]> {
  return apiFetch(`/api/eventos/${idEvento}/edicoes`)
}

export type InscricaoMotor = {
  id_inscricao: number
  id_pessoa: number
  // v4.10 - nome já resolvido pelo backend (antes só dava pra mostrar "Pessoa #{id_pessoa}").
  nome_pessoa: string | null
  status: string
  id_titulo_cobranca: number | null
  data_inscricao: string
  // a versão do aviso de privacidade aceita na inscrição pelo site (nula na inscrição feita pela equipe)
  consentimento_lgpd_versao?: string | null
}

export function listarInscricoesDoContexto(
  contextoTipo: string,
  idContexto: number,
  // v4.10 - `busca` (substring no nome) e `status` (match exato) são novos, opcionais.
  filtro: { busca?: string; status?: string } = {},
): Promise<InscricaoMotor[]> {
  const params = new URLSearchParams({
    contexto_tipo: contextoTipo,
    id_contexto: String(idContexto),
  })
  if (filtro.busca) params.set('busca', filtro.busca)
  if (filtro.status) params.set('status', filtro.status)
  return apiFetch(`/api/inscricoes/?${params.toString()}`)
}

// Inscrição feita pela secretaria em nome de um associado: passa pelo mesmo controle de vagas da inscrição do próprio associado (acima do
// limite vira lista de espera) e deixa quem inscreveu na Auditoria.
export function inscreverAssociadoNoEvento(
  idEvento: number,
  dados: { id_associado: number },
): Promise<{ mensagem: string; id_inscricao: number; status: string }> {
  return apiFetch(`/api/eventos/${idEvento}/inscrever-associado`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

// v4.10 - transição de status de inscrição (motor genérico): quem valida a transição é o
// backend (Pré-inscrito/Confirmado/Lista de Espera/Cancelado/Presente/Ausente, ver
// app/routers/motores.py), que devolve 400 com mensagem descritiva quando inválida - o painel só
// repassa essa mensagem, nunca pré-valida a transição sozinho.
export function atualizarStatusInscricao(
  idInscricao: number,
  status: string,
): Promise<{ mensagem: string; status: string; aviso?: string | null }> {
  return apiFetch(`/api/inscricoes/${idInscricao}/status`, {
    method: 'PUT',
    body: JSON.stringify({ status }),
  })
}

export type InscricaoExportada = {
  id_inscricao: number
  nome_pessoa: string | null
  status: string
  data_inscricao: string
}

// Exportação do motor de inscrição - permissão PRÓPRIA (`exportar_inscricoes_evento`), separada
// de `projetos` (mesmo padrão já usado por `exportarPresencasEvento` acima).
export function exportarInscricoesDoContexto(
  contextoTipo: string,
  idContexto: number,
): Promise<InscricaoExportada[]> {
  const params = new URLSearchParams({
    contexto_tipo: contextoTipo,
    id_contexto: String(idContexto),
  })
  return apiFetch(`/api/inscricoes/exportar?${params.toString()}`)
}

// -- Autoatendimento (qualquer usuário autenticado vinculado a um associado) --
export function inscreverMeNoEvento(
  idEvento: number,
): Promise<{ mensagem: string; id_inscricao: number; status: string }> {
  return apiFetch(`/api/eventos/${idEvento}/inscricao`, { method: 'POST' })
}

export function inscreverMeNaSessaoEvento(
  idSessao: number,
): Promise<{ mensagem: string; id_inscricao: number; status: string }> {
  return apiFetch(`/api/eventos/sessoes/${idSessao}/inscricao`, {
    method: 'POST',
  })
}

export type MinhaInscricaoEvento = {
  id_inscricao: number
  contexto_tipo: string
  id_contexto: number
  status: string
  data_inscricao: string
}

export function listarMinhasInscricoesEmEventos(): Promise<
  MinhaInscricaoEvento[]
> {
  return apiFetch('/api/eventos/minhas-inscricoes')
}

// ---------------------------------------------------------------------------
// v4.6 (FASE 4) - inscrição pública com deduplicação: perguntas personalizadas do formulário
// (gestão pelo painel); o formulário público em si e o autocancelamento vivem no site
// institucional (Astro/Directus, outro projeto, fora deste repositório) - aqui só o que é
// gestão interna.
// ---------------------------------------------------------------------------
export type PerguntaEvento = {
  id_pergunta: number
  id_evento: number
  enunciado: string
  tipo: string
  opcoes: string | null
  obrigatoria: boolean
  ordem: number
}

export function criarPerguntaEvento(
  idEvento: number,
  dados: {
    enunciado: string
    tipo: string
    opcoes?: string
    obrigatoria: boolean
    ordem: number
  },
): Promise<{ mensagem: string; id_pergunta: number }> {
  return apiFetch(`/api/eventos/${idEvento}/perguntas`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function listarPerguntasEvento(
  idEvento: number,
): Promise<PerguntaEvento[]> {
  return apiFetch(`/api/eventos/${idEvento}/perguntas`)
}

// ---------------------------------------------------------------------------
// v4.7 (FASE 4) - vagas com trava real sob concorrência, cotas por categoria e lista de espera
// com promoção automática. Autoatendimento (self-service) e formulário público em si (grupo,
// autoconfirmação) reaproveitam os endpoints já existentes da v4.5/v4.6 - aqui só o que é gestão
// nova: cotas e o disparo manual de expiração de promoções vencidas.
// ---------------------------------------------------------------------------
export type CotaInscricaoEvento = {
  id_cota: number
  contexto_tipo: string
  id_contexto: number
  categoria: string
  vagas_limite: number
  vagas_ocupadas: number
}

export function criarCotaEvento(
  idEvento: number,
  dados: { categoria: string; vagas_limite: number },
): Promise<{ mensagem: string; id_cota: number }> {
  return apiFetch(`/api/eventos/${idEvento}/cotas`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function listarCotasEvento(
  idEvento: number,
): Promise<CotaInscricaoEvento[]> {
  return apiFetch(`/api/eventos/${idEvento}/cotas`)
}

export function expirarPromocoesVencidas(): Promise<{
  mensagem: string
  detalhes: { id_inscricao: number; id_promovido: number | null }[]
}> {
  return apiFetch('/api/eventos/expirar-promocoes-vencidas', { method: 'POST' })
}

// ---------------------------------------------------------------------------
// FINANCEIRO DE EVENTO (v4.9) - cobrança de inscrição (faixa de preço por categoria/vigência,
// cupom de desconto, isenção justificada), política de reembolso por cancelamento e fechamento
// financeiro (snapshot imutável, manual ou pela tarefa diária agendada). Gate por "projetos"
// (não "financeiro"), mesmo critério já usado pelos campos financeiros de `Espaco` (v4.3) -
// nunca devolvido pelo GET /api/eventos (mesmo padrão "só PUT, sem leitura de volta" da
// elegibilidade v4.8), por isso nenhum destes formulários pré-carrega o valor já configurado.
// ---------------------------------------------------------------------------
export function configurarCobrancaEvento(
  idEvento: number,
  dados: {
    valor_base: number | null
    id_conta_contabil_receita?: number | null
    id_centro_custo?: number | null
  },
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/eventos/${idEvento}/cobranca-config`, {
    method: 'PUT',
    body: JSON.stringify(dados),
  })
}

export function configurarReembolsoEvento(
  idEvento: number,
  dados: {
    prazo_cancelamento_horas: number
    percentual_reembolso_cancelamento: number | null
  },
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/eventos/${idEvento}/reembolso-config`, {
    method: 'PUT',
    body: JSON.stringify(dados),
  })
}

export type FaixaPrecoEvento = {
  id_faixa: number
  categoria: string
  valor: number
  data_vigencia_inicio: string | null
  data_vigencia_fim: string | null
}

export function criarFaixaPrecoEvento(
  idEvento: number,
  dados: {
    categoria: string
    valor: number
    data_vigencia_inicio?: string
    data_vigencia_fim?: string
  },
): Promise<{ mensagem: string; id_faixa: number }> {
  return apiFetch(`/api/eventos/${idEvento}/faixas-preco`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

// Sem endpoint de edição/exclusão de faixa - só criar + listar (ver comentário do backend em
// app/routers/eventos.py); a tela não deve sugerir um botão de editar/excluir que não existe.
export function listarFaixasPrecoEvento(
  idEvento: number,
): Promise<FaixaPrecoEvento[]> {
  return apiFetch(`/api/eventos/${idEvento}/faixas-preco`)
}

export type CupomDesconto = {
  id_cupom: number
  codigo: string
  tipo_desconto: 'percentual' | 'valor_fixo'
  valor_desconto: number
  limite_uso: number | null
  usos_atuais: number
  data_vigencia_inicio: string | null
  data_vigencia_fim: string | null
  ativo: boolean
}

export function criarCupomEvento(
  idEvento: number,
  dados: {
    codigo: string
    tipo_desconto: 'percentual' | 'valor_fixo'
    valor_desconto: number
    limite_uso?: number
    data_vigencia_inicio?: string
    data_vigencia_fim?: string
  },
): Promise<{ mensagem: string; id_cupom: number; codigo: string }> {
  return apiFetch(`/api/eventos/${idEvento}/cupons`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function listarCuponsEvento(idEvento: number): Promise<CupomDesconto[]> {
  return apiFetch(`/api/eventos/${idEvento}/cupons`)
}

export function criarIsencaoTaxaEvento(
  idEvento: number,
  dados: { id_pessoa: number; motivo: string; percentual_isencao: number },
): Promise<{ mensagem: string; id_isencao: number }> {
  return apiFetch(`/api/eventos/${idEvento}/isencoes`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function listarIsencoesTaxaEvento(
  idEvento: number,
): Promise<IsencaoTaxaContexto[]> {
  return apiFetch(`/api/eventos/${idEvento}/isencoes`)
}

export type FechamentoEvento = {
  id_fechamento: number
  gerado_em: string
  total_inscritos: number
  total_presentes: number
  total_arrecadado: number
  total_custos: number
  resultado: number
  // null = gerado automaticamente pela tarefa diária agendada, nunca por uma pessoa.
  id_usuario_geracao: number | null
}

export function gerarFechamentoEvento(idEvento: number): Promise<{
  mensagem: string
  id_fechamento: number
  total_inscritos: number
  total_presentes: number
  total_arrecadado: number
  total_custos: number
  resultado: number
}> {
  return apiFetch(`/api/eventos/${idEvento}/fechamento`, { method: 'POST' })
}

// Histórico completo (mais recente primeiro) - cada linha é um snapshot imutável, nunca editado;
// a tela deve listar todo o histórico, não só o mais recente.
export function listarFechamentosEvento(
  idEvento: number,
): Promise<FechamentoEvento[]> {
  return apiFetch(`/api/eventos/${idEvento}/fechamento`)
}

// ---------------------------------------------------------------------------
// v4.8 (FASE 4) - portaria (check-in/crachá/certificado) do lado ORGANIZADOR, dentro do painel
// autenticado: emitir/listar/revogar o token que dá acesso à tela SEM login `/portaria/:token`
// (ver `lib/api-portaria.ts`, standalone de propósito - NUNCA reaproveitar `apiFetch` daqui pra
// lá), configurar/consultar elegibilidade ao certificado e emitir crachá/certificado em PDF.
// Permissão `gerenciar_checkin_evento` (separada de "projetos") em todos os endpoints abaixo,
// exceto a exportação de presenças, que exige `exportar_presencas_evento` à parte - ver
// `app/routers/eventos.py`.
// ---------------------------------------------------------------------------
export type TokenPortaria = {
  id_token_portaria: number
  descricao: string | null
  criado_em: string
  expira_em: string
  revogado_em: string | null
}

export function criarTokenPortaria(
  idEvento: number,
  dados: { descricao?: string; horas_validade?: number },
): Promise<{
  mensagem: string
  id_token_portaria: number
  token: string
  url_portaria: string
  expira_em: string
}> {
  return apiFetch(`/api/eventos/${idEvento}/tokens-portaria`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function listarTokensPortaria(
  idEvento: number,
): Promise<TokenPortaria[]> {
  return apiFetch(`/api/eventos/${idEvento}/tokens-portaria`)
}

export function revogarTokenPortaria(
  idEvento: number,
  idTokenPortaria: number,
): Promise<{ mensagem: string }> {
  return apiFetch(
    `/api/eventos/${idEvento}/tokens-portaria/${idTokenPortaria}/revogar`,
    { method: 'POST' },
  )
}

export function atualizarElegibilidadeConfig(
  idEvento: number,
  dados: {
    percentual_minimo?: number | null
    carga_horaria_horas?: number | null
  },
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/eventos/${idEvento}/elegibilidade-config`, {
    method: 'PUT',
    body: JSON.stringify(dados),
  })
}

export type NivelElegibilidade = 'carga_horaria' | 'sessoes' | 'indisponivel'

export type ElegibilidadePessoa = {
  id_pessoa: number
  nome_completo: string | null
  nivel: NivelElegibilidade
  percentual: number | null
  limite_aplicado: number
  elegivel: boolean
}

export function listarElegibilidadeEvento(
  idEvento: number,
): Promise<ElegibilidadePessoa[]> {
  return apiFetch(`/api/eventos/${idEvento}/elegibilidade`)
}

export function emitirCrachaEvento(
  idEvento: number,
  idPessoa: number,
): Promise<{
  mensagem: string
  id_documento: number
  caminho_arquivo: string
}> {
  return apiFetch(`/api/eventos/${idEvento}/crachas/${idPessoa}`, {
    method: 'POST',
  })
}

export function emitirCertificadoEvento(
  idEvento: number,
  idPessoa: number,
): Promise<{
  mensagem: string
  id_documento: number
  caminho_arquivo: string
  codigo_verificacao: string
}> {
  return apiFetch(`/api/eventos/${idEvento}/certificados/${idPessoa}`, {
    method: 'POST',
  })
}

export function exportarPresencasEvento(
  idEvento: number,
  colunas: string[],
): Promise<{ colunas: string[]; linhas: Record<string, unknown>[] }> {
  return apiFetch(
    `/api/eventos/${idEvento}/presencas/exportar?colunas=${colunas.join(',')}`,
  )
}

// ---------------------------------------------------------------------------
// Motor de documento gerado (v4.0, app/routers/motores.py) - até a v4.8 nenhuma tela do painel
// cadastrava um `TemplateDocumento` (só o backend tinha o motor); os botões "emitir crachá"/
// "emitir certificado" acima dependem de já existir um template ativo com o código
// `CRACHA_EVENTO`/`CERTIFICADO_EVENTO` (ver `SecaoTemplatesDocumento` em `pages/Eventos.tsx`),
// senão devolvem 404 "Template não encontrado ou inativo.".
// ---------------------------------------------------------------------------
export type TemplateDocumento = {
  id_template: number
  codigo: string
  nome: string
  ativo: boolean
}

export function listarTemplatesDocumento(): Promise<TemplateDocumento[]> {
  return apiFetch('/api/templates-documento/')
}

export function criarTemplateDocumento(dados: {
  codigo: string
  nome: string
  corpo_texto: string
}): Promise<{ mensagem: string; id_template: number }> {
  return apiFetch('/api/templates-documento/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

// ---------------------------------------------------------------------------
// v4.10 (FASE 4, último) - painel gerencial e avaliação.
//
// Motor de indicadores (KPI, existe desde a v4.0 - `app/routers/indicadores.py` - mas nunca teve
// tela). `unidade`/`periodicidade` são códigos de catálogo (`unidade_medida_indicador`/
// `periodicidade_indicador`, ver `listarOpcoesCatalogo` acima) - nunca hardcoded aqui.
// ---------------------------------------------------------------------------
export type Indicador = {
  id_indicador: number
  nome: string
  unidade: string
  meta: number | null
  periodicidade: string
  contexto_tipo: string | null
  id_contexto: number | null
}

export function criarIndicador(dados: {
  nome: string
  unidade: string
  meta?: number
  periodicidade: string
  contexto_tipo?: string
  id_contexto?: number
}): Promise<{ mensagem: string; id_indicador: number }> {
  return apiFetch('/api/indicadores/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function listarIndicadores(
  contextoTipo: string,
  idContexto: number,
): Promise<Indicador[]> {
  const params = new URLSearchParams({
    contexto_tipo: contextoTipo,
    id_contexto: String(idContexto),
  })
  return apiFetch(`/api/indicadores/?${params.toString()}`)
}

export type MedicaoIndicador = {
  id_medicao: number
  valor: number
  periodo: string
  fonte: string | null
  medido_em: string
}

// `periodo` é texto livre escolhido por quem mede (ex.: "2026-01", "Q1 2026") - o backend REJEITA
// uma segunda medição pro mesmo par (indicador, periodo) com 400; o painel repassa a mensagem,
// nunca sobrescreve/retenta sozinho.
export function registrarMedicaoIndicador(
  idIndicador: number,
  dados: { valor: number; periodo: string; fonte?: string },
): Promise<{ mensagem: string; id_medicao: number }> {
  return apiFetch(`/api/indicadores/${idIndicador}/medicoes`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

// Ordenado por período ascendente (já vem assim do backend).
export function listarMedicoesIndicador(
  idIndicador: number,
): Promise<MedicaoIndicador[]> {
  return apiFetch(`/api/indicadores/${idIndicador}/medicoes`)
}

// ---------------------------------------------------------------------------
// v4.10 - comparação entre edições recorrentes de evento: mesma semântica "cadeia inteira,
// independente de qual edição chamou" de `listarEdicoesEvento` (v4.5), com os totais de cada
// edição lado a lado.
// ---------------------------------------------------------------------------
export type ComparacaoEdicaoEvento = {
  id_evento: number
  titulo: string
  data_hora_inicio: string
  total_inscritos: number
  total_presentes: number
  total_arrecadado: number | null
  resultado_financeiro: number | null
  nota_media_satisfacao: number | null
}

export function obterComparacaoEdicoesEvento(
  idEvento: number,
): Promise<ComparacaoEdicaoEvento[]> {
  return apiFetch(`/api/eventos/${idEvento}/comparacao-edicoes`)
}

// ---------------------------------------------------------------------------
// v4.10 - pesquisa de satisfação pós-evento: só gestão/visualização aqui. A página pública de
// resposta (link enviado ao ex-participante, sem login) é escopo do site institucional
// (Astro/Directus, outro repositório) - não existe `/pesquisa-satisfacao/:token` neste painel.
// Resultado é SEMPRE agregado e anônimo - não há dado por respondente em nenhum endpoint.
// ---------------------------------------------------------------------------
export function convidarPesquisaSatisfacao(idEvento: number): Promise<{
  mensagem: string
  quantidade_convites_novos: number
}> {
  return apiFetch(`/api/eventos/${idEvento}/pesquisa-satisfacao/convidar`, {
    method: 'POST',
  })
}

export type ResultadoPesquisaSatisfacao = {
  total_convidados: number
  total_respondidos: number
  nota_media: number | null
  comentarios: string[]
}

export function obterResultadoPesquisaSatisfacao(
  idEvento: number,
): Promise<ResultadoPesquisaSatisfacao> {
  return apiFetch(`/api/eventos/${idEvento}/pesquisa-satisfacao/resultado`)
}

// ---------------------------------------------------------------------------
// Situação do associado: licença, desligamento, readmissão e histórico (servidor na v1.4; tela só na v5.4c —
// achado ao vivo na homologação: as rotas existiam e nenhuma tela as chamava)
// ---------------------------------------------------------------------------
export type MudancaDeSituacao = {
  id_mudanca: number
  tipo: 'licenca' | 'desligamento' | 'readmissao' | string
  motivo: string | null
  data_efetiva: string
  data_fim_prevista: string | null
  documento_referencia: string | null
}

export function listarHistoricoDeSituacao(
  idAssociado: number,
): Promise<MudancaDeSituacao[]> {
  return apiFetch(`/api/associados/${idAssociado}/historico-situacao`)
}

export function registrarLicenca(
  idAssociado: number,
  dados: {
    motivo: string
    data_inicio: string
    data_fim_prevista: string
    documento_referencia?: string
  },
): Promise<{ mensagem: string; status_arrolamento: string }> {
  return apiFetch(`/api/associados/${idAssociado}/licenca`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function desligarAssociado(
  idAssociado: number,
  dados: {
    motivo: string
    data_efetiva: string
    documento_referencia?: string
  },
): Promise<{ mensagem: string; titulos_cancelados: number }> {
  return apiFetch(`/api/associados/${idAssociado}/desligar`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function readmitirAssociado(
  idAssociado: number,
  dados: { cpf?: string; email_contato?: string; telefone_whatsapp?: string },
): Promise<{ mensagem: string; status_arrolamento: string }> {
  return apiFetch(`/api/associados/${idAssociado}/readmitir`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function anonimizarAssociado(
  idAssociado: number,
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/associados/${idAssociado}/anonimizar`, {
    method: 'POST',
  })
}

// ---------------------------------------------------------------------------
// Propostas de filiação (servidor na v1.2; caixa de entrada só na v5.4c — achado ao vivo: as rotas existiam e nenhuma tela as chamava)
// ---------------------------------------------------------------------------
export type StatusDeProposta =
  'Pendente' | 'Em Conferência' | 'Aprovada' | 'Recusada'

export type PropostaDeFiliacao = {
  id_proposta: number
  nome_completo: string
  cpf_mascarado: string | null
  email_contato: string | null
  telefone_whatsapp: string | null
  status: StatusDeProposta
  motivo_recusa: string | null
  id_associado_efetivado: number | null
  criado_em: string
  // v5.4h - o que a pessoa declarou no formulário do site (nulo nos pedidos antigos): idade, declaração dos pais (16 a 17 anos) e aceite do aviso
  idade?: number | null
  autorizacao_responsavel_declarada?: boolean | null
  consentimento_lgpd_em?: string | null
  consentimento_lgpd_versao?: string | null
  // v5.4h - quem propôs ou recusou (com o motivo); o Estatuto pede 3 sócios propondo para a Diretoria aprovar
  proponentes?: DecisaoDoSocio[]
  total_propoem?: number
  exigidos?: number
}

export type DecisaoDoSocio = {
  id_associado: number
  socio: string
  decisao: 'Propõe' | 'Recusa'
  observacao: string | null
  em: string | null
}

export function listarPropostasDeFiliacao(
  status?: string,
): Promise<PropostaDeFiliacao[]> {
  const consulta = status ? `?status=${encodeURIComponent(status)}` : ''
  return apiFetch(`/api/filiacao/propostas${consulta}`)
}

export function conferirPropostaDeFiliacao(
  idProposta: number,
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/filiacao/propostas/${idProposta}/conferir`, {
    method: 'POST',
  })
}

export function recusarPropostaDeFiliacao(
  idProposta: number,
  motivo: string,
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/filiacao/propostas/${idProposta}/recusar`, {
    method: 'POST',
    body: JSON.stringify({ motivo }),
  })
}

export function aprovarPropostaDeFiliacao(
  idProposta: number,
  dados: { categoria: string; forcar?: boolean },
): Promise<{
  mensagem: string
  id_associado: number
  numero_matricula: number
  status_arrolamento: string
}> {
  return apiFetch(`/api/filiacao/propostas/${idProposta}/aprovar`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

// ---------------------------------------------------------------------------
// Qualidade da base (servidor na v1.8; tela só na v5.4c — achado ao vivo: nenhuma tela chamava a fila de revisão, a mesclagem nem a
// anonimização em lote)
// ---------------------------------------------------------------------------
export type SinalDeRevisao = {
  id_fila: number
  tipo_sinal:
    | 'duplicidade_nome_nascimento'
    | 'duplicidade_parecida'
    | 'contato_telefone_invalido'
    | 'contato_email_suspeito'
    | string
  detalhe: string | null
  status: string
  criado_em: string
  id_pessoa_a: number
  nome_pessoa_a: string | null
  id_pessoa_b: number | null
  nome_pessoa_b: string | null
  e_associado_a: boolean
  matricula_a: number | null
  e_associado_b: boolean
  matricula_b: number | null
}

// v9.5f: a situação do item na fila (pendente, ignorado ou mesclado); sem ela, os pendentes
export function listarFilaDeRevisao(
  status?: 'pendente' | 'ignorado' | 'mesclado',
): Promise<SinalDeRevisao[]> {
  return apiFetch(
    `/api/pessoas/fila-revisao${status ? `?status=${status}` : ''}`,
  )
}

// v9.5f (Qualidade da base passo a passo): os dois cadastros de um possível duplicado, lado a lado, com o CPF escondido
export type LadoDaComparacao = {
  id_pessoa: number
  nome_completo: string | null
  cpf_mascarado: string | null
  data_nascimento: string | null
  email_contato: string | null
  telefone_whatsapp: string | null
  estado_civil: string | null
  profissao: string | null
  naturalidade: string | null
  tem_foto: boolean
  familiares: number
  associado: {
    id_associado: number
    numero_matricula: number | null
    data_admissao: string | null
    categoria: string | null
    status_arrolamento: string | null
    endereco: string | null
    titulos_pagos: number
    titulos_em_aberto: number
  } | null
}

// v9.5f (conferência): o servidor classifica cada campo pela MESMA regra da junção - a tela só mostra
export type CampoDaJuncao = {
  chave: string
  fica: string | null
  sai: string | null
  modo: 'igual' | 'so_um' | 'vem_do_juntado' | 'escolher'
}

export type ComparacaoDeDuplicado = {
  id_fila: number
  tipo_sinal: string
  detalhe: string | null
  fica: number
  os_dois_sao_associados: boolean
  a: LadoDaComparacao
  b: LadoDaComparacao
  campos: CampoDaJuncao[]
  cpf_diferente: boolean
  situacao: { fica: string | null; sai: string | null; depois: string } | null
  acesso: { fica: string; sai: string; depois: string } | null
  // a junção confere: se algum valor mudou depois da comparação, pede para comparar de novo
  assinatura: string
}

export function compararItemDaFila(
  idFila: number,
): Promise<ComparacaoDeDuplicado> {
  return apiFetch(`/api/pessoas/fila-revisao/${idFila}/comparar`)
}

export function escanearDuplicidade(): Promise<{
  mensagem: string
  novos: number
}> {
  return apiFetch('/api/pessoas/duplicidade/escanear', { method: 'POST' })
}

export function higienizarContatos(): Promise<{
  mensagem: string
  novos: number
}> {
  return apiFetch('/api/pessoas/higienizar-contatos', { method: 'POST' })
}

export function ignorarItemDaFila(
  idFila: number,
): Promise<{ mensagem: string }> {
  return apiFetch(`/api/pessoas/fila-revisao/${idFila}/ignorar`, {
    method: 'POST',
  })
}

export function mesclarPessoas(
  idPessoaMantida: number,
  dados: {
    id_pessoa_absorvida: number
    nome_confirmacao: string
    // v9.5f: para cada dado que difere, qual fica ("mantida" = o cadastro que fica; "absorvida" = o juntado)
    escolhas?: Record<string, 'mantida' | 'absorvida'>
    // v9.5f: dois cadastros de associado só se juntam a partir do item pendente da fila que aponta o par
    id_fila?: number
    // a assinatura que a comparação devolveu
    assinatura?: string
  },
): Promise<{
  mensagem: string
  matricula_mantida?: number | null
  matricula_liberada?: number | null
}> {
  return apiFetch(`/api/pessoas/${idPessoaMantida}/mesclar`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function anonimizarVencidos(): Promise<{
  mensagem: string
  total: number
}> {
  return apiFetch('/api/associados/anonimizar-vencidos', { method: 'POST' })
}

// ---------------------------------------------------------------------------
// Vínculos da pessoa: voluntário (termo de adesão), funcionário, e-mail suspeito, acesso (servidor na v1.6/v1.8; tela só na v5.4c)
// ---------------------------------------------------------------------------
export type TermoDeVoluntario =
  | { vigente: false }
  | {
      vigente: true
      id_termo: number
      atividade: string
      carga_horaria_semanal: number
      data_fim_vigencia: string
      versao: number
    }

export function obterTermoVigente(
  idPessoa: number,
): Promise<TermoDeVoluntario> {
  return apiFetch(`/api/pessoas/${idPessoa}/termo-voluntariado/vigente`)
}

export function registrarTermoDeVoluntario(
  idPessoa: number,
  dados: {
    atividade: string
    carga_horaria_semanal: number
    local?: string
    data_inicio: string
    data_fim_vigencia: string
    documento_referencia?: string
    autorizacao_responsavel_referencia?: string
  },
): Promise<{ mensagem: string; id_termo: number; versao: number }> {
  return apiFetch(`/api/pessoas/${idPessoa}/termo-voluntariado`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export type FuncionarioCadastrado = {
  id_funcionario: number
  id_pessoa: number
  cargo: string
  id_conta_centro_custo: number | null
  data_admissao: string
  ativo: boolean
}

export function listarFuncionarios(): Promise<FuncionarioCadastrado[]> {
  return apiFetch('/api/funcionarios/')
}

export function cadastrarFuncionario(
  idPessoa: number,
  dados: { cargo: string; data_admissao: string },
): Promise<{ mensagem: string; id_funcionario: number }> {
  return apiFetch(`/api/pessoas/${idPessoa}/funcionario`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function marcarContatoSuspeito(
  idPessoa: number,
  motivo: string,
): Promise<{ mensagem: string; id_fila: number }> {
  return apiFetch(`/api/pessoas/${idPessoa}/marcar-contato-suspeito`, {
    method: 'POST',
    body: JSON.stringify({ motivo }),
  })
}

export function redefinirSegundoPasso(
  idUsuario: number,
): Promise<{ mensagem: string }> {
  return apiFetch('/auth/mfa/reset', {
    method: 'POST',
    body: JSON.stringify({ id_usuario: idUsuario }),
  })
}

export type CompletudeDoCadastro = {
  percentual: number
  campos_faltando: string[]
}

export function obterCompletude(
  idAssociado: number,
): Promise<CompletudeDoCadastro> {
  return apiFetch(`/api/associados/${idAssociado}/completude`)
}

export type CategoriaCalculada = {
  status_arrolamento_materializado: string | null
  categoria_calculada_agora: string
  desatualizado: boolean
}

export function obterCategoriaCalculada(
  idAssociado: number,
): Promise<CategoriaCalculada> {
  return apiFetch(`/api/associados/${idAssociado}/categoria-calculada`)
}

export function confirmarMeusDados(): Promise<{
  mensagem: string
  data_ultima_confirmacao: string
}> {
  return apiFetch('/auth/perfil/confirmar-dados', { method: 'POST' })
}

// ---------------------------------------------------------------------------
// Exportar associados (servidor na v1.3; tela só na v5.4c — achado ao vivo: a exportação não tinha tela). Permissão PRÓPRIA
// (`exportar_dados_pessoais`) e sempre auditada (quem, quantas linhas, quais colunas — nunca o conteúdo).
// ---------------------------------------------------------------------------
export const COLUNAS_EXPORTAVEIS_DE_ASSOCIADOS = [
  { chave: 'numero_matricula', rotulo: 'Matrícula' },
  { chave: 'nome_completo', rotulo: 'Nome completo' },
  { chave: 'cpf', rotulo: 'CPF' },
  { chave: 'email_contato', rotulo: 'E-mail' },
  { chave: 'telefone_whatsapp', rotulo: 'Telefone' },
  { chave: 'data_nascimento', rotulo: 'Data de nascimento' },
  { chave: 'categoria', rotulo: 'Categoria' },
  { chave: 'status_arrolamento', rotulo: 'Situação' },
  { chave: 'data_admissao', rotulo: 'Data de admissão' },
] as const

export type ExportacaoDeAssociados = {
  colunas: string[]
  linhas: Record<string, string | number | null>[]
}

export function exportarAssociados(
  colunas: string[],
): Promise<ExportacaoDeAssociados> {
  return apiFetch(
    `/api/associados/exportar?colunas=${encodeURIComponent(colunas.join(','))}`,
  )
}

// ---------------------------------------------------------------------------
// Regras do Estatuto (backend v2.0): os números do estatuto (quórum, prazos, mandato) vivem no banco, com vigência. Reformar fecha a vigência
// atual e abre outra: nada se apaga.
export type RegraEstatutaria = {
  id_regra: number
  parametro: string
  valor: string
  tipo: string
  categoria: string
  descricao: string | null
  artigo_origem: string | null
  id_documento_estatuto: number | null
  vigencia_inicio: string
  vigencia_fim: string | null
}

export function listarRegrasEstatutarias(): Promise<RegraEstatutaria[]> {
  return apiFetch('/api/estatuto/regras')
}

export function historicoDaRegraEstatutaria(
  parametro: string,
): Promise<RegraEstatutaria[]> {
  return apiFetch(
    `/api/estatuto/regras/${encodeURIComponent(parametro)}/historico`,
  )
}

export function reformarRegraEstatutaria(
  parametro: string,
  dados: { valor: string; artigo_origem?: string; descricao?: string },
): Promise<RegraEstatutaria> {
  return apiFetch(`/api/estatuto/regras/${encodeURIComponent(parametro)}`, {
    method: 'PUT',
    body: JSON.stringify(dados),
  })
}

// ---------------------------------------------------------------------------
// Documentos emitidos (backend v4.0, motor de documento gerado): crachás e certificados, numerados em sequência.
export type DocumentoEmitido = {
  id_documento: number
  id_template: number
  nome_template: string | null
  numero_sequencial: number
  contexto_tipo: string | null
  id_contexto: number | null
  titulo_contexto: string | null
  id_pessoa: number | null
  nome_pessoa: string | null
  caminho_arquivo: string
  emitida_em: string
}

export function listarDocumentosEmitidos(filtros?: {
  contexto_tipo?: string
  id_contexto?: number
  id_pessoa?: number
}): Promise<DocumentoEmitido[]> {
  const params = new URLSearchParams()
  if (filtros?.contexto_tipo) params.set('contexto_tipo', filtros.contexto_tipo)
  if (filtros?.id_contexto)
    params.set('id_contexto', String(filtros.id_contexto))
  if (filtros?.id_pessoa) params.set('id_pessoa', String(filtros.id_pessoa))
  const query = params.toString()
  return apiFetch(`/api/documentos-emitidos/${query ? `?${query}` : ''}`)
}

/** v9.2c: uma página dos documentos emitidos (o número mais alto primeiro), com os mesmos filtros, e o total. */
export function listarDocumentosEmitidosPagina(
  filtros: { contexto_tipo?: string; id_contexto?: number; id_pessoa?: number },
  pagina: number,
  porPagina: number,
): Promise<Pagina<DocumentoEmitido>> {
  const params = new URLSearchParams()
  if (filtros.contexto_tipo) params.set('contexto_tipo', filtros.contexto_tipo)
  if (filtros.id_contexto)
    params.set('id_contexto', String(filtros.id_contexto))
  if (filtros.id_pessoa) params.set('id_pessoa', String(filtros.id_pessoa))
  return apiFetchPagina(
    `/api/documentos-emitidos/${comPagina(params, pagina, porPagina)}`,
  )
}

// ---------------------------------------------------------------------------
// Instituição (v5.4h): os dados da própria associação, cada campo marcado "vai para o site" ou "só interno".
export type CampoDaInstituicao = {
  chave: string
  grupo: string
  rotulo: string
  ajuda: string
  tipo: string
  valor: string
  pode_ser_publico: boolean
  publico: boolean
  atualizado_em: string | null
}

export function listarCamposDaInstituicao(): Promise<CampoDaInstituicao[]> {
  return apiFetch('/api/instituicao/')
}

export function editarCampoDaInstituicao(
  chave: string,
  corpo: { valor?: string; publico?: boolean },
): Promise<{ chave: string; valor: string; publico: boolean }> {
  return apiFetch(`/api/instituicao/${encodeURIComponent(chave)}`, {
    method: 'PUT',
    body: JSON.stringify(corpo),
  })
}

// ---- Regras do sistema (v5.4h): os limites e prazos que o sistema usa (configurações da categoria "regras"), ajustáveis pela presidência.
export type RegraDoSistema = {
  chave: string
  valor: string
  tipo: string
  categoria: string
  descricao: string | null
  atualizado_em: string | null
}

/** Todas as configurações do sistema; a tela de regras mostra só as da categoria "regras". */
export function listarConfiguracoes(): Promise<RegraDoSistema[]> {
  return apiFetch('/api/configuracoes/')
}

export function editarRegraDoSistema(
  chave: string,
  valor: string,
): Promise<{ chave: string; valor: string }> {
  return apiFetch(`/api/configuracoes/${encodeURIComponent(chave)}`, {
    method: 'PUT',
    body: JSON.stringify({ valor }),
  })
}

// ---- Auditoria financeira do Conselho Fiscal (v5.4h): o Conselho aprova, reprova ou ressalva cada título do mês.
export type DecisaoNaAuditoria =
  'Aprovado' | 'Reprovado' | 'Com ressalva' | 'Reaberto'

export type RegistroDaAuditoria = {
  id_auditoria: number
  conselheiro: string
  decisao: DecisaoNaAuditoria
  observacao: string | null
  em: string | null
  vigente: boolean
  id_questionamento: number | null
  questionamento: 'Aberto' | 'Respondido' | null
}

export type SituacaoNaAuditoria = 'Pendente' | 'Suspenso' | 'Aprovado'

export type TituloNaAuditoria = {
  id_titulo: number
  tipo_titulo: string
  descricao: string
  conta_contabil: string
  beneficiario: string
  valor_original: number
  saldo_devedor: number
  data_vencimento: string | null
  status: string
  // os documentos que o conselheiro abre para conferir, e quantos dias a despesa esperou até ser lançada (só a saída registrada)
  nota_fiscal: string | null
  comprovantes: string[]
  dias_ate_o_lancamento: number | null
  lancamento_tardio: boolean
  situacao: SituacaoNaAuditoria
  aprovacoes: number
  quorum: number
  minha_decisao: DecisaoNaAuditoria | null
  // alguém do Conselho reprovou ou ressalvou (o título pode estar Aprovado pela maioria mesmo assim)
  com_discordancia: boolean
  sou_parte: boolean
  decisoes: RegistroDaAuditoria[]
}

export type ListaDaAuditoriaFinanceira = {
  itens: TituloNaAuditoria[]
  total: number
  pagina: number
  por_pagina: number
  resumo: Record<SituacaoNaAuditoria, number> & {
    total: number
    com_discordancia: number
  }
  quorum: number
  pode_decidir: boolean
}

export type FiltrosDaAuditoriaFinanceira = {
  mes?: string
  tipo_titulo?: string
  id_conta_contabil?: number
  situacao?: string
  busca?: string
  pagina?: number
  por_pagina?: number
}

function consultaDaAuditoriaFinanceira(
  filtros: FiltrosDaAuditoriaFinanceira,
): string {
  const params = new URLSearchParams()
  for (const [chave, valor] of Object.entries(filtros)) {
    if (valor !== undefined && valor !== '' && valor !== null)
      params.set(chave, String(valor))
  }
  const query = params.toString()
  return query ? `?${query}` : ''
}

export function listarAuditoriaFinanceira(
  filtros: FiltrosDaAuditoriaFinanceira,
): Promise<ListaDaAuditoriaFinanceira> {
  return apiFetch(
    `/api/conselho-fiscal/auditoria-financeira/${consultaDaAuditoriaFinanceira(filtros)}`,
  )
}

export function decidirTituloNaAuditoria(
  idTitulo: number,
  dados: { decisao: DecisaoNaAuditoria; observacao?: string },
): Promise<{
  id_auditoria: number
  decisao: DecisaoNaAuditoria
  situacao: SituacaoNaAuditoria
  aprovacoes: number
  quorum: number
  id_questionamento: number | null
}> {
  return apiFetch(
    `/api/conselho-fiscal/auditoria-financeira/titulos/${idTitulo}/decisao`,
    { method: 'POST', body: JSON.stringify(dados) },
  )
}

export type ResultadoDoLote = {
  aprovados: number
  ignorados: {
    ja_aprovados_por_voce: number
    suspensos: number
    ja_travados: number
    seus: number
    com_decisao_sua_diferente: number
  }
}

export function aprovarEmLoteNaAuditoria(corpo: {
  mes: string
  tipo_titulo?: string
  id_conta_contabil?: number
  busca?: string
}): Promise<ResultadoDoLote> {
  return apiFetch('/api/conselho-fiscal/auditoria-financeira/aprovar-em-lote', {
    method: 'POST',
    body: JSON.stringify(corpo),
  })
}

// ---- Registrar saída (v5.4h): a saída que JÁ ACONTECEU entra de uma vez só (lança e dá a baixa), com categoria, nota fiscal e comprovante.
// O sistema é só o registro: não há fila de assinatura (a dupla assinatura é do banco).
export type DadosDaSaida = {
  id_conta_contabil: number
  descricao: string
  valor: number
  data_despesa: string
  data_pagamento: string
  forma_pagamento: string
  id_conta_contabil_contrapartida: number
  id_fornecedor?: number
  id_associado?: number
  id_centro_custo?: number
  nota_fiscal: string
  comprovante: string
}

export type SaidaRegistrada = {
  mensagem: string
  id_titulo: number
  id_lancamento: number
  numero_sequencial: number
  dias_ate_o_lancamento: number
  lancamento_tardio: boolean
}

// ---- Filiação proposta por 3 sócios (v5.4h, Estatuto Art. 12, par. único VI) e o sino do painel.
export type PedidoParaPropor = {
  id_proposta: number
  nome_completo: string
  idade: number | null
  criado_em: string
  total_propoem: number
  exigidos: number
  faltam: number
  minha_decisao: 'Propõe' | 'Recusa' | null
  meu_motivo: string | null
}

// Os pedidos abertos como o SÓCIO apto os vê: sem CPF, e-mail nem telefone do candidato.
export function listarPedidosParaPropor(): Promise<PedidoParaPropor[]> {
  return apiFetch('/api/filiacao/para-propor')
}

export function proporCandidato(
  idProposta: number,
  dados: { decisao: 'Propõe' | 'Recusa'; observacao?: string },
): Promise<{
  decisao: string
  total_propoem: number
  exigidos: number
  faltam: number
}> {
  return apiFetch(`/api/filiacao/propostas/${idProposta}/propor`, {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export type AvisoDoPainel = {
  id_notificacao: number
  tipo: string
  titulo: string
  texto: string | null
  link: string | null
  criado_em: string
  lida: boolean
}

export type MinhasNotificacoes = {
  nao_lidas: number
  avisos: AvisoDoPainel[]
}

export function listarMinhasNotificacoes(): Promise<MinhasNotificacoes> {
  return apiFetch('/api/minhas-notificacoes/')
}

export function marcarAvisoComoLido(
  idNotificacao: number,
): Promise<AvisoDoPainel> {
  return apiFetch(`/api/minhas-notificacoes/${idNotificacao}/lida`, {
    method: 'POST',
  })
}

export function marcarTodosOsAvisosComoLidos(): Promise<{ marcadas: number }> {
  return apiFetch('/api/minhas-notificacoes/marcar-todas-lidas', {
    method: 'POST',
  })
}

// ---------------------------------------------------------------------------
// v5.5a (FASE 5) - Fila única de atendimento: tudo que chega pelo formulário do site (contato, pedido de informação sobre recursos públicos,
// solicitação de titular de dados da LGPD, voluntariado) cai numa fila só, com protocolo e prazo. Exige a permissão `atendimento`.
// (`listarAtendimentos`, mais acima, é outra coisa: o prontuário dos beneficiários de um projeto.)
// ---------------------------------------------------------------------------
export type TipoDeAtendimento =
  'CONTATO' | 'PEDIDO_INFORMACAO' | 'TITULAR_LGPD' | 'VOLUNTARIO'

export type StatusDeAtendimento =
  'Novo' | 'Em atendimento' | 'Respondido' | 'Encerrado'

export type SituacaoDoPrazo =
  | 'no_prazo'
  | 'vence_logo'
  | 'vencido'
  | 'cumprido'
  | 'cumprido_com_atraso'
  | 'encerrado'

export type AtendimentoDaFila = {
  id_atendimento: number
  protocolo: string
  tipo: TipoDeAtendimento
  tipo_rotulo: string
  subtipo: string | null
  subtipo_rotulo: string | null
  assunto: string | null
  mensagem: string
  nome_completo: string
  email_contato: string | null
  telefone_whatsapp: string | null
  cpf_mascarado: string | null
  id_pessoa: number | null
  status: StatusDeAtendimento
  prazo_dias: number
  prazo_em: string
  situacao_do_prazo: SituacaoDoPrazo
  dias_restantes: number
  id_responsavel: number | null
  assumido_em: string | null
  resposta: string | null
  respondido_em: string | null
  // true = o e-mail com a resposta saiu; false = a tentativa falhou; null = a pessoa não tem e-mail (ou ainda não foi respondido)
  resposta_enviada_por_email: boolean | null
  motivo_encerramento: string | null
  encerrado_em: string | null
  criado_em: string
  consentimento_lgpd_versao: string | null
  // v7.1a: qual aviso a pessoa leu (o do formulário do tipo, ou o da conta de visitante), para reabrir o texto exato daquela versão
  ponto_do_aviso?: string
  // v5.5b: só o pedido de voluntariado tem data de nascimento (data ISO, aaaa-mm-dd); `menor_de_idade` = a pessoa tem menos de 18 anos hoje
  data_nascimento: string | null
  idade: number | null
  menor_de_idade: boolean | null
  // v5.7f: a solicitação do titular (e só ela) exige a identidade de quem pediu validada ANTES de responder. `identidade_validacao`: AUTOMATICA_CADASTRO (o e-mail digitado é o do
  // cadastro de associado daquele CPF), CODIGO_NO_EMAIL (pedido aberto dentro da área Minha conta) ou MANUAL (a equipe conferiu e anotou o que conferiu).
  exige_identidade_validada: boolean
  identidade_validada: boolean
  identidade_validacao:
    'AUTOMATICA_CADASTRO' | 'CODIGO_NO_EMAIL' | 'MANUAL' | 'PAINEL' | null
  identidade_validacao_rotulo: string | null
  identidade_validada_em: string | null
  identidade_nota: string | null
  id_usuario_validacao: number | null
  // v7.2a: o resultado da solicitação do titular e, se não foi atendida por inteiro, o fundamento; o pedido feito por um dos pais ou pelo responsável
  resultado?: string | null
  resultado_rotulo?: string | null
  fundamento?: string | null
  fundamento_texto?: string | null
  por_representante?: boolean
  // v7.2e: de onde veio o pedido ('site' ou 'painel'): o pedido feito pelo painel é lido e baixado no painel, não na Minha conta
  origem?: string
}

// O que as ações (assumir, responder, encerrar, validar a identidade, cadastrar como voluntário) devolvem: o pedido com o CPF inteiro (só na abertura do pedido) e, se a identidade foi
// validada à mão, o e-mail de quem validou.
export type AtendimentoCompleto = AtendimentoDaFila & {
  // v7.3a: o CPF inteiro não vem; quem pode o vê por "Mostrar o CPF"
  tem_cpf: boolean
  identidade_validada_por?: string | null
  // v7.2a: os atalhos para a ficha do associado e para o beneficiário (prontuário e consentimento)
  id_associado?: number | null
  id_beneficiario?: number | null
  nome_no_cadastro?: string | null
  // v7.2c: até quando a pessoa baixa pela Minha conta o relatório liberado (só na solicitação do titular)
  relatorio_liberado_ate?: string | null
}

// v7.2a - o resultado de cada solicitação do titular e o fundamento de não atender por inteiro (decisões do Presidente, 2026-10-28)
export const RESULTADOS_DO_TITULAR = [
  { codigo: 'ATENDIDO', rotulo: 'Atendido' },
  { codigo: 'ATENDIDO_EM_PARTE', rotulo: 'Atendido em parte' },
  { codigo: 'NEGADO', rotulo: 'Não atendido' },
] as const
export const FUNDAMENTOS_DO_TITULAR = [
  {
    codigo: 'ESCRITURACAO_FINANCEIRA',
    rotulo: 'Escrituração financeira e recibos (a lei manda guardar)',
  },
  {
    codigo: 'ATAS_E_VOTACOES',
    rotulo: 'Ata ou votação de assembleia (registro permanente)',
  },
  {
    codigo: 'LIVRO_DE_ASSOCIADOS',
    rotulo: 'Livro de associados (nome e matrícula)',
  },
  {
    codigo: 'PROVA_DE_CONSENTIMENTO',
    rotulo: 'Prova do consentimento (pelo prazo dela)',
  },
  {
    codigo: 'VINCULO_ATIVO',
    rotulo: 'Ainda é associado (os dados servem ao vínculo)',
  },
  {
    codigo: 'IDENTIDADE_NAO_CONFIRMADA',
    rotulo: 'Não foi possível confirmar a identidade',
  },
  { codigo: 'OUTRO', rotulo: 'Outro (explicado na resposta)' },
] as const

export type OutroPedidoDoRemetente = {
  id_atendimento: number
  protocolo: string
  tipo_rotulo: string
  status: StatusDeAtendimento
  criado_em: string
}

export type AtendimentoAberto = AtendimentoCompleto & {
  outros_do_remetente: OutroPedidoDoRemetente[]
}

export type ResumoDaFilaDeAtendimento = {
  novos: number
  em_atendimento: number
  abertos: number
  vencidos: number
  vencem_em_3_dias: number
  por_tipo: Record<TipoDeAtendimento, number>
}

export type FiltrosDaFilaDeAtendimento = {
  tipo?: string
  // `abertos` (Novo + Em atendimento), uma situação exata ou nada (todas)
  situacao?: string
  vencidos?: boolean
  busca?: string
  pagina?: number
  por_pagina?: number
}

export type PaginaDeAtendimentos = {
  total: number
  pagina: number
  por_pagina: number
  itens: AtendimentoDaFila[]
}

export function resumirAtendimentos(): Promise<ResumoDaFilaDeAtendimento> {
  return apiFetch('/api/atendimentos/resumo')
}

export function listarAtendimentosDaFila(
  filtros: FiltrosDaFilaDeAtendimento = {},
): Promise<PaginaDeAtendimentos> {
  const params = new URLSearchParams()
  for (const [chave, valor] of Object.entries(filtros)) {
    if (
      valor !== undefined &&
      valor !== '' &&
      valor !== null &&
      valor !== false
    )
      params.set(chave, String(valor))
  }
  const query = params.toString()
  return apiFetch(`/api/atendimentos/${query ? `?${query}` : ''}`)
}

export function abrirAtendimento(
  idAtendimento: number,
): Promise<AtendimentoAberto> {
  return apiFetch(`/api/atendimentos/${idAtendimento}`)
}

export function assumirAtendimento(
  idAtendimento: number,
): Promise<AtendimentoCompleto> {
  return apiFetch(`/api/atendimentos/${idAtendimento}/assumir`, {
    method: 'POST',
  })
}

export function responderAtendimento(
  idAtendimento: number,
  resposta: string,
  // v7.2a: na solicitação do titular, o resultado e (se não atendida por inteiro) o fundamento
  extra: { resultado?: string; fundamento?: string } = {},
): Promise<AtendimentoCompleto> {
  return apiFetch(`/api/atendimentos/${idAtendimento}/responder`, {
    method: 'POST',
    body: JSON.stringify({
      resposta,
      resultado: extra.resultado || null,
      fundamento: extra.fundamento || null,
    }),
  })
}

export function encerrarAtendimento(
  idAtendimento: number,
  motivo: string,
): Promise<AtendimentoCompleto> {
  return apiFetch(`/api/atendimentos/${idAtendimento}/encerrar`, {
    method: 'POST',
    body: JSON.stringify({ motivo }),
  })
}

// v5.7f: a equipe confere, por outro meio, que quem pediu é o titular dos dados e registra o que conferiu (a Auditoria guarda quem, quando e como). Devolve o pedido já validado.
export function validarIdentidadeDoAtendimento(
  idAtendimento: number,
  nota: string,
  porRepresentante = false,
): Promise<AtendimentoCompleto> {
  return apiFetch(`/api/atendimentos/${idAtendimento}/validar-identidade`, {
    method: 'POST',
    body: JSON.stringify({ nota, por_representante: porRepresentante }),
  })
}

// v5.5b: o pedido de voluntariado vira uma pessoa no cadastro (sem precisar ser associada), ou liga à que já tem o mesmo CPF. Devolve o pedido já com `id_pessoa`.
export function cadastrarVoluntarioDoAtendimento(
  idAtendimento: number,
): Promise<AtendimentoCompleto> {
  return apiFetch(`/api/atendimentos/${idAtendimento}/cadastrar-voluntario`, {
    method: 'POST',
  })
}

// ---------------------------------------------------------------------------
// v9.6d - Títulos do Financeiro (escolhas do Presidente, rodada 7: `fin-titulos`, `fin-baixa`, `fin-novo-titulo`). A lista do mês com o "em atraso"
// (no dia de Belém, contado pelo servidor), a página do título, a entrada que já aconteceu e o título novo. Todo envio que cria um título ou dá uma
// baixa leva uma CHAVE DE ENVIO (gerada uma vez para cada formulário): o mesmo envio que chega duas vezes é recusado pelo servidor (409), além do
// botão que a tela trava enquanto espera.
// ---------------------------------------------------------------------------
export type TituloDaLista = TituloFinanceiro & {
  id_fornecedor: number | null
  em_atraso: boolean
}

export function listarTitulosDoMes(
  filtros?: FiltrosDeTitulos,
): Promise<TituloDaLista[]> {
  return apiFetch(`/api/titulos/${consultaDeTitulos(filtros)}`)
}

export type OrigemDoTitulo = {
  tipo: string
  rotulo: string
  detalhe: string
  competencia?: string | null
  competencia_fim?: string | null
  id_negociacao?: number
  id_solicitacao?: number
  id_reembolso?: number
  id_evento?: number | null
  id_titulo_de_origem?: number
}

export type BaixaDoTitulo = {
  id_lancamento: number
  numero_sequencial: number
  tipo: 'baixa' | 'credito'
  valor: number
  forma_pagamento: string | null
  data: string | null
  lancado_em: string | null
  conta: {
    id_conta: number
    codigo_contabil: string
    descricao_conta: string
  } | null
  destinacao: string | null
  comprovante: string | null
  estornado: boolean
  motivo_estorno: string | null
}

export type TituloDetalhado = {
  id_titulo: number
  tipo_titulo: 'A Receber' | 'A Pagar' | string
  descricao: string
  status: string
  em_atraso: boolean
  pode_dar_baixa: boolean
  valor_original: number
  saldo_devedor: number
  data_vencimento: string | null
  data_emissao: string | null
  categoria: {
    id_conta: number
    codigo_contabil: string
    descricao_conta: string
    tipo: string
  } | null
  associado: { id_associado: number; nome: string } | null
  fornecedor: { id_fornecedor: number; razao_social: string } | null
  nota_fiscal: string | null
  competencia: string | null
  competencia_fim: string | null
  origem: OrigemDoTitulo
  baixas: BaixaDoTitulo[]
  credito_disponivel: number
  exige_comprovante: boolean
  auditoria: {
    situacao: string
    aprovacoes: number
    quorum: number
    votos: {
      conselheiro: string | null
      decisao: string
      observacao: string | null
      data: string | null
    }[]
  }
  perguntas: {
    id_questionamento: number
    pergunta: string
    status: string
    data: string | null
    respostas: { texto: string; data: string | null }[]
  }[]
  /** o nome e o cargo de quem lançou ("Fulana de Tal, 1º Tesoureiro"); nunca o e-mail */
  lancado_por: string | null
  lancado_em: string | null
  /** o que aconteceu com o título, do mais antigo para o mais novo; `data` é só-dia (AAAA-MM-DD) */
  historico: { data: string; texto: string }[]
  dias_ate_o_lancamento: number | null
  lancamento_tardio: boolean
  hoje: string
}

export function obterTitulo(idTitulo: number): Promise<TituloDetalhado> {
  return apiFetch(`/api/titulos/${idTitulo}`)
}

/** Anexa a nota fiscal a um título já lançado; `notaFiscal` é o caminho que `enviarComprovante` devolveu. Uma vez só: não troca a que já existe. */
export function anexarNotaFiscal(
  idTitulo: number,
  notaFiscal: string,
): Promise<{ mensagem: string; nota_fiscal: string }> {
  return apiFetch(`/api/titulos/${idTitulo}/nota-fiscal`, {
    method: 'POST',
    body: JSON.stringify({ nota_fiscal: notaFiscal }),
  })
}

export type DadosDoTituloNovo = {
  tipo_titulo: 'A Receber' | 'A Pagar'
  id_conta_contabil: number
  id_associado?: number
  id_fornecedor?: number
  descricao: string
  valor_original: string
  data_vencimento: string
  chave_idempotencia: string
}

export function criarTituloNovo(
  dados: DadosDoTituloNovo,
): Promise<{ mensagem: string; id_titulo: number }> {
  return apiFetch('/api/titulos/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export type DadosDaEntrada = {
  id_conta_contabil: number
  descricao: string
  valor: string
  data_vencimento: string
  data_recebimento: string
  forma_pagamento: string
  id_conta_contabil_contrapartida: number
  id_associado?: number
  id_fornecedor?: number
  id_centro_custo?: number
  comprovante?: string
  chave_idempotencia: string
}

export type EntradaRegistrada = {
  mensagem: string
  id_titulo: number
  id_lancamento: number
  numero_sequencial: number
}

export function registrarEntrada(
  dados: DadosDaEntrada,
): Promise<EntradaRegistrada> {
  return apiFetch('/api/entradas/registrar', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export function registrarSaidaComChave(
  dados: Omit<DadosDaSaida, 'valor'> & {
    valor: number | string
    chave_idempotencia: string
  },
): Promise<SaidaRegistrada> {
  return apiFetch('/api/saidas/registrar', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

export type DadosDaBaixa = {
  id_titulo: number
  valor_pago: string
  forma_pagamento: string
  id_conta_contabil_contrapartida: number
  id_centro_custo?: number
  data_competencia?: string
  comprovante?: string
  id_conta_contabil_adiantamento?: number
  chave_idempotencia: string
}

export function darBaixaComChave(dados: DadosDaBaixa): Promise<{
  mensagem: string
  saldo_restante: number
  id_lancamento: number
  numero_sequencial: number
  id_credito_gerado: number | null
}> {
  return apiFetch('/baixar-titulo/', {
    method: 'POST',
    body: JSON.stringify(dados),
  })
}

/** O envio já tinha chegado (409 da chave repetida): devolve o número do título que o primeiro envio criou, para a tela seguir como se fosse agora. */
export function tituloDoEnvioRepetido(erro: unknown): number | null {
  if (!(erro instanceof ApiError) || erro.status !== 409) return null
  const id = erro.dados?.id_titulo
  return typeof id === 'number' ? id : null
}
