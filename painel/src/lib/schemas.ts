import { z } from 'zod'

import { validarCpf } from '@/lib/cpf'
import { hojeParaCampoDeData } from '@/lib/atendimentos'
import { paraUtcIso } from '@/lib/datas'
import { lerValorEmReais } from '@/lib/valores'

// Campo opcional de formulário deixado em branco ("" num select ou num campo numérico) = "não informado": nunca vai à API
// como "" nem como 0. Antes, um `z.coerce.number()` transformava "" em 0 e o servidor respondia "Projeto/Espaço/Centro de
// custo nº 0 não encontrado"; e o "" do tipo de projeto era recusado como código inválido.
const emBrancoVira = (v: unknown) => (v === '' || v === null ? undefined : v)
const numeroOpcional = z.preprocess(emBrancoVira, z.coerce.number().optional())
const inteiroOpcional = z.preprocess(
  emBrancoVira,
  z.coerce.number().int().optional(),
)
const inteiroPositivoOpcional = z.preprocess(
  emBrancoVira,
  z.coerce.number().int().positive().optional(),
)
const textoOpcional = z.preprocess(emBrancoVira, z.string().optional())
// data do campo de data (aaaa-mm-dd), que se compara como texto
const naoNoFuturo = (dia: string) => dia <= hojeParaCampoDeData()
const dataDeEntrada = z.preprocess(
  emBrancoVira,
  z
    .string()
    .refine(naoNoFuturo, 'A data de entrada não pode estar no futuro.')
    .optional(),
)

// v0.2.8 — schemas Zod compartilhados entre formulário (validação de entrada) e contrato de
// API (validação da resposta em lib/api.ts). O objetivo: se o backend mudar/remover um campo,
// a quebra aparece no `apiFetch` (e no teste de contrato) antes do usuário ver a tela travada
// com `undefined` em algum lugar.

export const enderecoSchema = z.object({
  cep: z.string().nullish(),
  logradouro: z.string().nullish(),
  numero: z.string().nullish(),
  bairro: z.string().nullish(),
  cidade: z.string().nullish(),
  estado: z.string().nullish(),
})

// Usado pelo formulário "Novo associado" (pages/AssociadoNovo.tsx) — o backend valida de
// verdade (dígito verificador do CPF, CEP com 8 dígitos, etc.); estas regras aqui são só a
// primeira barreira, pra dar erro na hora em vez de esperar o round-trip da API.
export const associadoMasterSchema = z.object({
  nome_completo: z.string().min(3, 'Informe o nome completo.'),
  // v9.5e: no cadastro em passos, o CPF errado é avisado já no 1º passo (antes, só o servidor recusava, ao fim do formulário)
  cpf: z
    .string()
    .min(11, 'CPF deve ter 11 dígitos.')
    .max(14)
    .refine(validarCpf, 'CPF inválido: confira os números.'),
  email_contato: z.string().email('E-mail inválido.'),
  telefone_whatsapp: z.string().min(10, 'Informe um telefone válido.'),
  categoria: z.string().min(1, 'Selecione uma categoria.'),
  cep: z.string().min(8, 'CEP deve ter 8 dígitos.').max(9),
  logradouro: z.string().min(1, 'Informe o logradouro.'),
  numero: z.string().min(1, 'Informe o número.'),
  bairro: z.string().min(1, 'Informe o bairro.'),
  cidade: z.string().min(1, 'Informe a cidade.'),
  estado: z.string().length(2, 'UF com 2 letras.'),
  data_nascimento: textoOpcional,
  data_admissao: dataDeEntrada,
  estado_civil: z.string().optional(),
  profissao: z.string().optional(),
  naturalidade: z.string().optional(),
})

// Usado por "Conceder acesso" (pages/ConcederAcesso.tsx) - o backend também recusa senha curta
// (validar_senha_forte, mínimo 8 hoje) - repetido aqui só pra feedback imediato no formulário.
export const concederAcessoSchema = z.object({
  email: z.string().email('E-mail inválido.'),
  senha_provisoria: z
    .string()
    .min(8, 'A senha deve ter pelo menos 8 caracteres.'),
})

// Usado pelo formulário "Editar associado" (pages/AssociadoDetalhe.tsx, v2.5.1) - mesmos campos
// de associadoMasterSchema, sem CPF (nunca editável depois do cadastro).
export const associadoEditarSchema = z.object({
  nome_completo: z.string().min(3, 'Informe o nome completo.'),
  email_contato: z.string().email('E-mail inválido.'),
  telefone_whatsapp: z.string().min(10, 'Informe um telefone válido.'),
  categoria: z.string().min(1, 'Selecione uma categoria.'),
  cep: z.string().min(8, 'CEP deve ter 8 dígitos.').max(9),
  logradouro: z.string().min(1, 'Informe o logradouro.'),
  numero: z.string().min(1, 'Informe o número.'),
  bairro: z.string().min(1, 'Informe o bairro.'),
  cidade: z.string().min(1, 'Informe a cidade.'),
  estado: z.string().length(2, 'UF com 2 letras.'),
  data_nascimento: textoOpcional,
  data_admissao: dataDeEntrada,
  estado_civil: z.string().optional(),
  profissao: z.string().optional(),
  naturalidade: z.string().optional(),
})

export const cargoCriarSchema = z.object({
  titulo_cargo: z.string().min(1, 'Informe o cargo.'),
  data_posse: z.string().min(1, 'Informe a data de posse.'),
})

export const dependenteCriarSchema = z
  .object({
    grau_parentesco: z.string().min(1, 'Selecione o grau de parentesco.'),
    id_pessoa_vinculada: inteiroOpcional,
    nome_completo: z.string().optional(),
    data_nascimento: textoOpcional,
  })
  .refine(
    (d) =>
      d.id_pessoa_vinculada || (d.nome_completo && d.nome_completo.length >= 3),
    {
      message:
        'Selecione uma pessoa existente ou informe o nome de uma pessoa nova.',
      path: ['nome_completo'],
    },
  )

// Usado pelo formulário "Dados cadastrais" (pages/Perfil.tsx) — os únicos campos editáveis do
// próprio associado nesta versão.
export const perfilEditavelSchema = z.object({
  email_contato: z.string().email('E-mail inválido.'),
  telefone_whatsapp: z.string().min(10, 'Informe um telefone válido.'),
  cep: z.string(),
  logradouro: z.string(),
  numero: z.string(),
  bairro: z.string(),
  cidade: z.string(),
  estado: z.string(),
})

// Resposta de GET /auth/perfil — reaproveita perfilEditavelSchema.shape para os campos que
// também existem no formulário, e é mais permissivo (nullable) porque cadastro incompleto é
// um estado real de leitura, não um erro.
export const perfilResponseSchema = z.object({
  id_associado: z.number().nullish(),
  nome_completo: z.string().nullish(),
  cpf: z.string().nullish(),
  email_contato: z.string().nullish(),
  telefone_whatsapp: z.string().nullish(),
  categoria: z.string().nullish(),
  status_arrolamento: z.string().nullish(),
  data_admissao: z.string().nullish(),
  endereco: enderecoSchema.nullish(),
})

// Usado por "Nova assembleia" (pages/AssembleiaNova.tsx, v2.5.2) - `tipo` é um enum fechado do
// estatuto (Art. 5º: Ordinária/Extraordinária/Solene), por isso não vem de catálogo editável.
export const assembleiaCriarSchema = z.object({
  tipo: z.string().min(1, 'Selecione o tipo.'),
  pauta: z.string().min(3, 'Informe a ordem do dia.'),
  data_hora_convocacao: z
    .string()
    .min(1, 'Informe a data e hora da convocação.')
    .transform(paraUtcIso),
  local_fisico: z.string().optional(),
  link_remoto: z.string().optional(),
})

// Usado por "Nova petição" (pages/PeticoesConvocacao.tsx, v2.5.2).
export const peticaoCriarSchema = z.object({
  pauta_proposta: z.string().min(3, 'Descreva a pauta proposta.'),
})

// Usado pelo painel da sessão (pages/SessaoAssembleia.tsx, v2.5.2) - credenciamento por busca
// manual do associado (o QR da carteirinha é outro caminho do mesmo endpoint, sem tela ainda).
export const credenciarSchema = z.object({
  id_associado: z.coerce
    .number()
    .int({ message: 'Selecione um associado.' })
    .min(1, 'Selecione um associado.'),
  modalidade: z.enum(['Presencial', 'Remoto']),
})

export const itemPautaCriarSchema = z.object({
  titulo: z.string().min(2, 'Informe o título do item.'),
  descricao: z.string().optional(),
  // Number('') = 0 (não NaN) - campo em branco chega como 0, tratado como "sem tempo definido"
  // do mesmo jeito que undefined (ver criarItemPauta em lib/api.ts).
  tempo_fala_minutos: inteiroOpcional,
})

export const ocorrenciaCriarSchema = z.object({
  descricao: z.string().min(3, 'Descreva a ocorrência.'),
})

// Usado por "Abrir votação" (pages/SessaoAssembleia.tsx, v2.5.3) - `opcoes` fica como texto
// separado por vírgula neste formulário (o campo do backend é uma lista) e é convertido em
// array só no submit; o nome do campo é o MESMO do backend (`opcoes`) para o mapeamento
// automático de erro 422 do FormShell funcionar mesmo com essa conversão.
export const votacaoAbrirSchema = z.object({
  titulo: z.string().min(2, 'Informe o título da votação.'),
  tipo: z.enum(['Aberta/Nominal', 'Secreta', 'Aclamação']),
  escrutinio: z.enum(['Maioria simples', 'Maioria absoluta', 'Qualificada']),
  opcoes: z.string().min(1, 'Informe as opções separadas por vírgula.'),
  fracao_qualificada: z.string().optional(),
  considerar_abstencao_na_base: z.boolean().optional(),
})

export const votoSchema = z.object({
  opcao: z.string().min(1, 'Selecione uma opção.'),
})

export const impugnacaoCriarSchema = z.object({
  motivo: z.string().min(5, 'Descreva o motivo da impugnação.'),
})

export const resolverEmpateSchema = z.object({
  vencedor: z.string().min(1, 'Selecione o vencedor.'),
  justificativa: z.string().min(5, 'Justifique a resolução do empate.'),
})

export const resolverImpugnacaoSchema = z.object({
  resolucao: z.string().min(3, 'Descreva a resolução da impugnação.'),
})

// Usado por "Bater presença" (pages/MinhasAssembleias.tsx, v2.5.3b) - código anunciado/
// projetado na sala pelo coordenador (`obterCodigoChamada`).
export const baterPresencaSchema = z.object({
  codigo: z.string().min(1, 'Informe o código de chamada.'),
  modalidade: z.enum(['Presencial', 'Remoto']),
})

export const credenciamentoManualSchema = z.object({
  id_associado: z.coerce
    .number()
    .int({ message: 'Selecione um associado.' })
    .min(1, 'Selecione um associado.'),
  modalidade: z.enum(['Presencial', 'Remoto']),
})

export const justificativaCriarSchema = z.object({
  motivo: z.string().min(5, 'Descreva o motivo da justificativa.'),
})

// Usado por "Lançar em nome de associado" (pages/AssembleiaDetalhe.tsx, v2.5.3b) - só quem tem
// a permissão `governanca` chama esse caminho (o backend também exige).
export const justificativaManualSchema = z.object({
  motivo: z.string().min(5, 'Descreva o motivo da justificativa.'),
  id_associado: z.coerce
    .number()
    .int({ message: 'Selecione um associado.' })
    .min(1, 'Selecione um associado.'),
})

// Usado por "Ata" (pages/Ata.tsx, v2.5.4) - relato_secretaria é o único texto livre da ata,
// só editável enquanto ela está em rascunho (o backend recusa depois de assinada).
export const relatoSecretariaSchema = z.object({
  relato_secretaria: z.string(),
})

export const ataRetificarSchema = z.object({
  motivo: z.string().min(5, 'Descreva o motivo da retificação.'),
})

export const deliberacaoCriarSchema = z
  .object({
    tipo: z.enum([
      'Eleição',
      'Reforma de estatuto',
      'Aprovação de contas',
      'Dissolução',
      'Genérica',
    ]),
    texto: z.string().min(5, 'Descreva a deliberação.'),
    ano_exercicio: inteiroOpcional,
  })
  .refine((d) => d.tipo !== 'Aprovação de contas' || !!d.ano_exercicio, {
    message: 'Informe o ano de exercício.',
    path: ['ano_exercicio'],
  })

export const deliberacaoConcluirSchema = z.object({
  observacao: z.string().optional(),
})

// Usado tanto quando a deliberação concluída é do tipo "Eleição" (cria o mandato de uma vez,
// sem os dois campos opcionais abaixo) quanto pelo formulário standalone "Registrar mandato"
// (pages/Mandatos.tsx, v2.5.5) - `data_fim_previsto`/`ato_origem` ficam de fora do fluxo da
// Eleição de propósito (o backend deriva o fim a partir de `DURACAO_MANDATO_ANOS` quando omitido).
export const mandatoCriarSchema = z.object({
  id_associado: z.coerce
    .number()
    .int({ message: 'Selecione um associado.' })
    .min(1, 'Selecione um associado.'),
  orgao_codigo: z.string().min(1, 'Selecione o órgão.'),
  cargo_codigo: z.string().min(1, 'Selecione o cargo.'),
  data_inicio: z.string().min(1, 'Informe a data de início.'),
  data_fim_previsto: textoOpcional,
  ato_origem: z.string().optional(),
})

// Usado por "Encerrar mandato" (pages/Mandatos.tsx, v2.5.5) - `motivo` é o enum real do backend
// (app/models/mandatos.py::MOTIVOS_ENCERRAMENTO_ANTECIPADO), nunca texto livre.
export const mandatoEncerrarSchema = z.object({
  motivo: z.enum(['Renúncia', 'Destituição', 'Impedimento temporário']),
  referencia_ato: z.string().optional(),
  // v9.6t - só no mandato do Presidente: a Presidência nunca fica vaga, quem assume entra no mesmo ato.
  quem_assume: z
    .object({
      forma: z.enum(['INTERINO', 'ELEITO']),
      id_associado: z.coerce
        .number()
        .int({ message: 'Selecione quem assume a Presidência.' })
        .min(1, 'Selecione quem assume a Presidência.'),
      data_fim_previsto: textoOpcional,
    })
    .optional(),
})

// Usado por "Declarar conflito de interesse" (pages/Mandatos.tsx, v2.5.5).
export const declaracaoConflitoCriarSchema = z.object({
  id_associado: z.coerce
    .number()
    .int({ message: 'Selecione um associado.' })
    .min(1, 'Selecione um associado.'),
  descricao: z.string().min(3, 'Descreva o conflito de interesse.'),
})

// Usado por "Emitir parecer" (pages/ConselhoFiscal.tsx, v2.5.5) - `tipo` é o enum real do
// backend (app/models/conselho_fiscal.py::TIPOS_PARECER).
export const parecerCriarSchema = z.object({
  ano_exercicio: z.coerce
    .number()
    .int()
    .min(2013, 'Ano inválido - a ASAF existe desde 2013.'),
  tipo: z.enum(['Favorável', 'Com ressalva', 'Contrário']),
  texto: z.string().min(10, 'Descreva o parecer.'),
})

export const questionamentoCriarSchema = z.object({
  pergunta: z.string().min(5, 'Descreva o questionamento.'),
})

export const respostaQuestionamentoSchema = z.object({
  texto: z.string().min(3, 'Escreva a resposta.'),
})

// Usado por "Abrir processo" (pages/Disciplina.tsx, v2.5.6) - `motivo_codigo` vem do catálogo
// `motivo_processo_disciplinar` (Art. 16, §1º), nunca texto livre.
export const processoDisciplinarCriarSchema = z.object({
  id_associado: z.coerce
    .number()
    .int({ message: 'Selecione um associado.' })
    .min(1, 'Selecione um associado.'),
  motivo_codigo: z.string().min(1, 'Selecione o motivo.'),
  descricao: z.string().min(10, 'Descreva os fatos que motivam o processo.'),
})

export const defesaApresentarSchema = z.object({
  texto: z.string().min(5, 'Apresente a defesa.'),
})

// `pena_proposta` vazio = propõe arquivar, sem pena (o próprio backend trata assim - ver
// app/schemas/disciplina.py::ManifestacaoCriar). `''` é convertido pra `undefined` no submit.
export const manifestacaoCriarSchema = z.object({
  pena_proposta: z.string().optional(),
  justificativa: z.string().optional(),
})

export const decisaoExecutarSchema = z.object({
  texto_decisao: z.string().min(10, 'Fundamente a decisão.'),
  suspensao_dias: inteiroOpcional,
})

export const homologarSchema = z.object({
  aprovado: z.enum(['sim', 'nao']),
  justificativa: z.string().min(5, 'Justifique a homologação (ou recusa).'),
})

// Usado por "Abrir processo de dissolução" (pages/Dissolucao.tsx, v2.5.6, Art. 31).
export const processoDissolucaoCriarSchema = z.object({
  motivo: z
    .string()
    .min(
      10,
      'Descreva o motivo (Art. 31: impossibilidade de manutenção dos objetivos, desvirtuamento de finalidade, ou carência de recursos).',
    ),
})

export const deliberarDissolucaoSchema = z.object({
  id_deliberacao: z.coerce
    .number()
    .int({
      message: 'Informe o nº da deliberação de dissolução já concluída.',
    })
    .min(1, 'Informe o nº da deliberação de dissolução já concluída.'),
})

export const liquidacaoConcluirSchema = z.object({
  observacao: z.string().min(10, 'Descreva como o passivo foi liquidado.'),
})

export const destinarPatrimonioSchema = z.object({
  entidade_nome: z.string().min(3, 'Informe o nome da entidade destinatária.'),
  entidade_cnpj: z.string().optional(),
  justificativa: z
    .string()
    .min(
      10,
      'Justifique por que a entidade atende aos critérios do Art. 31, Parágrafo Único.',
    ),
  confirma_sede_parauapebas: z.boolean(),
  confirma_anos_minimos: z.boolean(),
  confirma_credenciada: z.boolean(),
})

export const baixaCadastralSchema = z.object({
  observacao: z.string().min(5, 'Descreva a baixa cadastral realizada.'),
})

export const cancelarDissolucaoSchema = z.object({
  motivo: z.string().min(5, 'Descreva o motivo do cancelamento.'),
})

export const deliberacaoRevogarSchema = z.object({
  motivo: z.string().min(5, 'Descreva o motivo da revogação.'),
})

export const justificativaDecidirSchema = z.object({
  motivo_decisao: z.string().optional(),
})

// Usado por "Agendar evento" (pages/Calendario.tsx, v2.5.7) - `categoria` vem do catálogo
// `categoria_evento_calendario`.
export const eventoCalendarioCriarSchema = z.object({
  titulo: z.string().min(3, 'Informe o título do evento.'),
  descricao: z.string().optional(),
  categoria: z.string().min(1, 'Selecione a categoria.'),
  data_inicio: z
    .string()
    .min(1, 'Informe a data de início.')
    .transform(paraUtcIso),
  data_fim: z
    .string()
    .optional()
    .transform((v) => (v ? paraUtcIso(v) : v)),
})

// Usado por "Nova opção" (pages/Configuracoes.tsx, v2.5.8) - `codigo` nunca muda depois de
// criado (o backend recusa até tentativa via payload, mas nem expõe o campo na edição).
export const opcaoCatalogoCriarSchema = z.object({
  codigo: z
    .string()
    .min(1, 'Informe o código.')
    .regex(/^[A-Z0-9_]+$/, 'Use só letras maiúsculas, números e underscore.'),
  rotulo: z.string().min(1, 'Informe o rótulo.'),
})

// v9.3g (pedido do Presidente, 06/11: nada de nome técnico na tela): quem cria a opção só escreve o nome; o código interno sai do nome
// (`codigoDoRotulo` em pages/Configuracoes.tsx)
export const opcaoCatalogoNovaSchema = z.object({
  rotulo: z
    .string()
    .trim()
    .min(1, 'Informe o nome da opção.')
    .regex(/[\p{L}\d]/u, 'O nome precisa ter ao menos uma letra ou número.'),
})

export const opcaoCatalogoEditarSchema = z.object({
  rotulo: z.string().min(1, 'Informe o rótulo.'),
})

// Usado por "Plano de Contas" (pages/PlanoContas.tsx, v2.5.8) - `tipo` é o RÓTULO do catálogo
// `tipo_conta_contabil` ("Ativo", "Despesa"...), nunca o código técnico (ver lib/api.ts).
export const contaContabilCriarSchema = z.object({
  codigo_contabil: z.string().min(1, 'Informe o código contábil.'),
  descricao_conta: z.string().min(1, 'Informe a descrição.'),
  tipo: z.string().min(1, 'Selecione o tipo.'),
  // v3.1 - conta hierárquica: quando preenchida, esta conta vira filha (analítica) da conta de
  // código informado, que passa a ser sintética. Vazio = conta sem pai (raiz ou solta).
  codigo_contabil_pai: textoOpcional,
})

// Usado por "Centros de Custo" (pages/CentrosCusto.tsx, v3.1) - "quanto custou o projeto X".
// v4.9 - `id_evento` espelha `id_projeto` (financeiro de projeto/evento): um centro de custo
// pode ficar ligado a um projeto OU a um evento - acompanhando isto, o formulário (achado real:
// `id_projeto` já existia em `criarCentroCusto`/api.ts desde sempre, mas nunca tinha um seletor
// nesta tela) ganhou os dois seletores juntos, não só o de evento.
export const centroDeCustoCriarSchema = z.object({
  codigo: z.string().min(1, 'Informe o código.'),
  nome: z.string().min(1, 'Informe o nome.'),
  id_projeto: numeroOpcional,
  id_evento: numeroOpcional,
})

// Usado por "Contas Financeiras" (pages/ContasFinanceiras.tsx, v3.1) - especialização de
// PlanoDeContas tipo Ativo (Caixa/Banco); o backend recusa conta que não seja Ativo.
export const contaFinanceiraCriarSchema = z.object({
  id_conta: z.coerce
    .number()
    .int({ message: 'Selecione a conta contábil.' })
    .positive({ message: 'Selecione a conta contábil.' }),
  tipo_conta_financeira: z.string().min(1, 'Selecione o tipo.'),
  banco: z.string().optional(),
  agencia: z.string().optional(),
  numero_conta: z.string().optional(),
})

// Usado por "Nova transferência" (pages/RazaoContabil.tsx, v3.1) - entre duas Contas
// Financeiras; o backend recusa origem igual a destino.
export const transferenciaCriarSchema = z.object({
  id_conta_financeira_origem: z.coerce
    .number()
    .int({ message: 'Selecione a conta de origem.' })
    .positive({ message: 'Selecione a conta de origem.' }),
  id_conta_financeira_destino: z.coerce
    .number()
    .int({ message: 'Selecione a conta de destino.' })
    .positive({ message: 'Selecione a conta de destino.' }),
  valor: z.coerce.number().positive('Informe um valor maior que zero.'),
  historico: z.string().min(3, 'Informe o histórico da transferência.'),
})

// Usado por "Fornecedores" (pages/Fornecedores.tsx, v2.5.8) - o backend normaliza o CNPJ pra
// só-dígitos e exige exatamente 14; aqui só barra o óbvio (campo vazio) antes do round-trip.
export const fornecedorCriarSchema = z.object({
  razao_social: z.string().min(1, 'Informe a razão social.'),
  cnpj: z.string().min(14, 'CNPJ deve ter 14 dígitos.'),
  categoria_servico: z.string().min(1, 'Informe a categoria de serviço.'),
  telefone: z.string().min(1, 'Informe o telefone.'),
})

// Usado por "Exercícios" (pages/Exercicios.tsx, v2.5.8) - o backend também recusa ano fora de
// 2000-2200 e exercício duplicado/já aberto (mensagem real vem do erro da mutation).
export const exercicioAbrirSchema = z.object({
  ano: z.coerce.number().min(2000, 'Ano inválido.').max(2200, 'Ano inválido.'),
})

// Usado por "Títulos" (pages/Titulos.tsx, v2.5.9) - `beneficiario_tipo` é só do formulário
// (nunca vai pro backend); a página decide, na hora de montar o body, se manda `id_associado`
// ou `id_fornecedor` (nunca os dois) com base nele. O backend valida a compatibilidade entre
// `tipo_titulo` e o `tipo` da conta contábil escolhida - a mensagem real de erro é mostrada.
export const tituloCriarSchema = z.object({
  tipo_titulo: z.enum(['A Pagar', 'A Receber'], {
    message: 'Selecione o tipo do título.',
  }),
  id_conta_contabil: z.coerce
    .number()
    .int({ message: 'Selecione a conta contábil.' })
    .positive({ message: 'Selecione a conta contábil.' }),
  beneficiario_tipo: z.enum(['nenhum', 'associado', 'fornecedor']),
  id_associado: numeroOpcional,
  id_fornecedor: numeroOpcional,
  descricao: z.string().min(1, 'Informe a descrição.'),
  valor_original: z.coerce
    .number()
    .positive('Informe um valor maior que zero.'),
  data_vencimento: z.string().min(1, 'Informe a data de vencimento.'),
})

// Usado por "Baixar título" (pages/Titulos.tsx, v2.5.9) - o backend exige a conta de
// contrapartida do tipo "Ativo" (Caixa/Banco); a mensagem real de erro é mostrada se não for.
export const baixarTituloSchema = z.object({
  valor_pago: z.coerce.number().positive('Informe um valor maior que zero.'),
  forma_pagamento: z.string().min(1, 'Informe a forma de pagamento.'),
  id_conta_contabil_contrapartida: z.coerce
    .number()
    .int({ message: 'Selecione a conta de contrapartida.' })
    .positive({ message: 'Selecione a conta de contrapartida.' }),
  // v3.1 - opcionais: centro de custo, data de competência (quando ausente, o backend usa a
  // data de caixa) e comprovante (caminho já enviado por `enviarComprovante`, obrigatório
  // quando a conta do título exige - a mensagem real de erro do backend é mostrada).
  id_centro_custo: numeroOpcional,
  data_competencia: textoOpcional,
  comprovante: z.string().optional(),
  // v3.2 - "pagamento a maior": só exigido quando o valor pago excede o saldo devedor (checado
  // no backend, não aqui - a mensagem real de erro é mostrada quando falta).
  id_conta_contabil_adiantamento: numeroOpcional,
})

// Usado por "Planos de Contribuição" (pages/PlanosContribuicao.tsx, v3.2) - mensalidade por
// categoria de associado. `valor_inicial` só é usado na criação; reajuste depois é
// `reajustePlanoContribuicaoSchema`.
export const planoContribuicaoCriarSchema = z
  .object({
    categoria: z.string().min(1, 'Informe a categoria.'),
    descricao: z.string().min(1, 'Informe a descrição.'),
    periodicidade: z.string().min(1, 'Selecione a periodicidade.'),
    dia_vencimento: z.coerce
      .number()
      .int()
      .min(1, 'Dia inválido.')
      .max(31, 'Dia inválido.'),
    cobranca_por_nucleo_familiar: z.boolean(),
    id_conta_contabil: z.coerce
      .number()
      .int({ message: 'Selecione a conta contábil (Receita).' })
      .positive({ message: 'Selecione a conta contábil (Receita).' }),
    valor_inicial: z.coerce
      .number()
      .positive('Informe um valor maior que zero.'),
    // v9.6a - plano que não é mensal (semestral, anual): o valor do período entra numa conta de Passivo e vira receita mês a mês
    id_conta_contabil_receita_diferida: z.coerce.number().int().optional(),
  })
  .superRefine((v, ctx) => {
    if (
      v.periodicidade.trim().toLowerCase() !== 'mensal' &&
      !(
        v.id_conta_contabil_receita_diferida &&
        v.id_conta_contabil_receita_diferida > 0
      )
    ) {
      ctx.addIssue({
        code: 'custom',
        path: ['id_conta_contabil_receita_diferida'],
        message: 'Selecione a conta de receita a reconhecer (Passivo).',
      })
    }
  })

// Usado por "Reajustar" (pages/PlanosContribuicao.tsx, v3.2) - o backend recusa vigência igual
// ou anterior à vigência atual (nunca reabre um período já fechado).
export const reajustePlanoContribuicaoSchema = z.object({
  valor: z.coerce.number().positive('Informe um valor maior que zero.'),
  data_vigencia_inicio: z
    .string()
    .min(1, 'Informe a data de início da vigência.'),
  motivo: z.string().min(3, 'Informe o motivo do reajuste.'),
})

// Usado por "Isenções" (pages/PlanosContribuicao.tsx, v3.2) - `id_plano` vazio = isenção vale
// para qualquer plano do associado.
export const isencaoContribuicaoCriarSchema = z.object({
  id_associado: z.coerce
    .number()
    .int({ message: 'Selecione o associado.' })
    .positive({ message: 'Selecione o associado.' }),
  id_plano: numeroOpcional,
  motivo: z.string().min(1, 'Selecione o motivo.'),
  percentual_desconto: z.coerce
    .number()
    .positive('Informe um percentual maior que zero.')
    .max(100, 'No máximo 100%.'),
  data_fim: textoOpcional,
})

// Usado por "Gerar Cobranças" (pages/GerarCobrancas.tsx, v3.2) - sempre roda como prévia
// primeiro (confirmar=false); "Confirmar" é uma ação separada, nunca o mesmo clique.
export const gerarCobrancasSchema = z.object({
  competencia: z.string().regex(/^\d{4}-\d{2}$/, 'Use o formato AAAA-MM.'),
})

// Usado por "Campanha de Desconto por Pagamento Antecipado" (pages/PlanosContribuicao.tsx,
// v3.2.3) - `meses_gatilho` fica como texto ("1,7") no formulário, convertido pra número[] só na
// hora de chamar a API (ver `criarCampanhaDescontoAntecipado`), igual o resto deste projeto faz
// coerção fora do schema quando o formato de tela é mais simples que o da API.
export const campanhaDescontoAntecipadoCriarSchema = z.object({
  percentual_desconto: z.coerce
    .number()
    .positive('Informe um percentual maior que zero.')
    .max(100, 'No máximo 100%.'),
  quantidade_meses: z.coerce
    .number()
    .int()
    .min(2, 'Mínimo 2 meses.')
    .max(12, 'Máximo 12 meses.'),
  meses_gatilho: z.string().min(1, 'Informe os meses-gatilho (ex.: 1,7).'),
  id_conta_contabil_receita_diferida: z.coerce
    .number()
    .int({ message: 'Selecione a conta de receita diferida (Passivo).' })
    .positive({ message: 'Selecione a conta de receita diferida (Passivo).' }),
  motivo: z.string().optional(),
})

// Usado por "Gerar cobrança em bloco" (pages/GerarCobrancas.tsx, v3.2.3) - só oferecido quando
// há campanha vigente e ativa cujo mês-gatilho bate com a competência escolhida.
export const gerarCobrancaBlocoSchema = z.object({
  id_associado: z.coerce
    .number()
    .int({ message: 'Selecione o associado.' })
    .positive({ message: 'Selecione o associado.' }),
  id_plano_contribuicao: z.coerce
    .number()
    .int({ message: 'Selecione o plano.' })
    .positive({ message: 'Selecione o plano.' }),
  competencia_inicio: z
    .string()
    .regex(/^\d{4}-\d{2}$/, 'Use o formato AAAA-MM.'),
})

// Usado por "Negociação de Dívida" (pages/NegociacaoDivida.tsx, v3.2.2) - a seleção de títulos
// vencidos é feita por checkbox em estado local do componente (lista de ids), fora deste schema.
export const negociacaoDividaCriarSchema = z.object({
  quantidade_parcelas: z.coerce
    .number()
    .int()
    .min(1, 'Mínimo 1 parcela.')
    .max(60, 'Máximo 60 parcelas.'),
  termo: z
    .string()
    .min(10, 'Descreva os termos da negociação (mínimo 10 caracteres).'),
})

// Usado por "Razão Contábil" (pages/RazaoContabil.tsx, v2.5.10) - o backend também recusa
// motivo com menos de 5 caracteres e lançamento já estornado (mensagem real é mostrada).
export const saldoInicialSchema = z.object({
  valor: z
    .string()
    .refine(
      (v) => lerValorEmReais(v) !== null,
      'Informe o saldo da conta, maior que zero (ex.: 1.250,40).',
    ),
  data: z
    .string()
    .min(1, 'Informe a data.')
    .refine(naoNoFuturo, 'A data não pode estar no futuro.'),
  id_conta_patrimonio: z.coerce
    .number()
    .positive({ message: 'Escolha a conta de patrimônio.' }),
  origem: z.string().trim().min(3, 'Diga de onde vem este valor.').max(200),
})

export const estornoCriarSchema = z.object({
  motivo: z.string().min(5, 'Informe o motivo (mínimo 5 caracteres).'),
})

// v0.2.9 — presente só durante o modo "ver como" (impersonação de papel).
export const impersonandoSchema = z.object({
  id_nivel: z.number(),
  nome_nivel: z.string(),
  nivel_real: z.string(),
})

// Resposta de GET /auth/me — usado pelo shell inteiro para montar menu e checar permissão
// (App.tsx, Shell.tsx). Um campo faltando aqui derruba o roteamento inteiro, por isso é
// validado antes de qualquer componente confiar no formato.
export const meResponseSchema = z.object({
  id_usuario: z.number(),
  id_associado: z.number().nullish(),
  nome_completo: z.string().nullish(),
  email: z.string().nullish(),
  nivel: z.string().nullish(),
  mfa_ativado: z.boolean(),
  mfa_obrigatorio: z.boolean(),
  mfa_pendente: z.boolean(),
  // opcional: o painel novo pode chegar antes da API nova (sem o campo, vale "não é provisória")
  senha_provisoria: z.boolean().optional(),
  permissoes: z.array(z.string()),
  impersonando: impersonandoSchema.nullish(),
})

// v3.3 - dados bancários de fornecedor (segundo aprovador obrigatório, nunca quem solicitou).
export const dadosBancariosFornecedorCriarSchema = z.object({
  banco: z.string().min(1, 'Informe o banco.'),
  agencia: z.string().min(1, 'Informe a agência.'),
  conta: z.string().min(1, 'Informe a conta.'),
  tipo_conta: z.string().min(1, 'Informe o tipo de conta.'),
  titular: z.string().min(1, 'Informe o titular.'),
})

// v3.3 - alçada de aprovação: cargos_autorizados fica como texto ("TESOUREIRO,PRESIDENTE") no
// formulário, convertido pra string[] só na hora de chamar a API.
export const alcadaAprovacaoCriarSchema = z
  .object({
    valor_minimo: z.coerce
      .number()
      .min(0, 'Valor mínimo não pode ser negativo.'),
    valor_maximo: textoOpcional,
    // v9.3r: marcados numa lista (antes: códigos digitados e separados por vírgula)
    cargos_autorizados: z
      .array(z.string())
      .min(1, 'Marque ao menos um cargo que pode aprovar.'),
    exige_dupla_assinatura: z.boolean(),
  })
  .superRefine((d, ctx) => {
    // o teto digitado como se escreve no Brasil ("4.999,99"); em branco = sem teto; nunca vira "sem teto" por engano
    if (d.valor_maximo === undefined) return
    const lido = lerValorEmReais(String(d.valor_maximo))
    if (lido === null) {
      ctx.addIssue({
        code: 'custom',
        path: ['valor_maximo'],
        message:
          'Informe um valor válido (ex.: 4.999,99) ou deixe em branco para "sem teto".',
      })
    } else if (Number(lido) < d.valor_minimo) {
      ctx.addIssue({
        code: 'custom',
        path: ['valor_maximo'],
        message: 'O valor máximo não pode ser menor que o mínimo.',
      })
    }
  })

export const delegacaoAprovacaoCriarSchema = z.object({
  id_associado_delegante: z.coerce
    .number()
    .int({ message: 'Selecione quem delega.' })
    .positive({ message: 'Selecione quem delega.' }),
  id_associado_delegado: z.coerce
    .number()
    .int({ message: 'Selecione o delegado.' })
    .positive({ message: 'Selecione o delegado.' }),
  data_fim: z.string().min(1, 'Informe até quando vale a delegação.'),
  motivo: z.string().min(5, 'Informe o motivo da delegação.'),
})

// v3.3 - solicitação de compra: fluxo solicitação → cotação → aprovação → pagamento.
export const solicitacaoCompraCriarSchema = z.object({
  descricao: z.string().min(3, 'Informe a descrição da compra.'),
  justificativa: z.string().optional(),
  id_fornecedor: numeroOpcional,
  valor_estimado: z.coerce
    .number()
    .positive('Valor estimado deve ser maior que zero.'),
  id_conta_contabil: z.coerce
    .number()
    .int({ message: 'Selecione a conta contábil (Despesa).' })
    .positive({ message: 'Selecione a conta contábil (Despesa).' }),
})

export const cotacaoCompraCriarSchema = z.object({
  id_fornecedor: z.coerce
    .number()
    .int({ message: 'Selecione o fornecedor.' })
    .positive({ message: 'Selecione o fornecedor.' }),
  valor: z.coerce.number().positive('Valor deve ser maior que zero.'),
  anexo: z.string().optional(),
})

export const reprovarSolicitacaoSchema = z.object({
  motivo: z.string().min(3, 'Informe o motivo.'),
})

// v3.3 - reembolso de despesa de voluntário/dirigente (comprovante obrigatório).
export const reembolsoDespesaCriarSchema = z.object({
  id_associado: z.coerce
    .number()
    .int({ message: 'Selecione o associado.' })
    .positive({ message: 'Selecione o associado.' }),
  descricao: z.string().min(3, 'Informe a descrição da despesa.'),
  valor: z.coerce.number().positive('Valor deve ser maior que zero.'),
  id_conta_contabil: z.coerce
    .number()
    .int({ message: 'Selecione a conta contábil (Despesa).' })
    .positive({ message: 'Selecione a conta contábil (Despesa).' }),
  comprovante: z.string().min(1, 'Anexe o comprovante da despesa.'),
})

// v3.3 - contas a pagar recorrentes (aluguel, energia, contador).
export const contaAPagarRecorrenteCriarSchema = z.object({
  descricao: z.string().min(3, 'Informe a descrição.'),
  valor: z.coerce.number().positive('Valor deve ser maior que zero.'),
  id_conta_contabil: z.coerce
    .number()
    .int({ message: 'Selecione a conta contábil (Despesa).' })
    .positive({ message: 'Selecione a conta contábil (Despesa).' }),
  id_fornecedor: numeroOpcional,
  dia_vencimento: z.coerce
    .number()
    .int()
    .min(1, 'Dia inválido.')
    .max(31, 'Dia inválido.'),
})

export const gerarContasAPagarSchema = z.object({
  competencia: z.string().regex(/^\d{4}-\d{2}$/, 'Use o formato AAAA-MM.'),
})

// v3.4 - campanha de arrecadação (meta, prazo, progresso) - publicação no site institucional
// fica pra FASE 5, ainda não existe.
export const campanhaArrecadacaoCriarSchema = z.object({
  titulo: z.string().min(3, 'Informe o título da campanha.'),
  descricao: z.string().optional(),
  meta_valor: z.coerce.number().positive('Meta deve ser maior que zero.'),
  prazo: textoOpcional,
  id_centro_custo: numeroOpcional,
})

// v3.4 - doação: `anonima` esconde nome/documento; destinação específica (id_centro_custo_destinacao)
// só pode ser gasta ali (ver Centros de Custo › destinação restrita).
export const doacaoCriarSchema = z.object({
  anonima: z.boolean(),
  nome_doador: z.string().optional(),
  documento_doador: z.string().optional(),
  tipo_doacao: z.enum(['Monetaria', 'Bens'], {
    message: 'Selecione o tipo de doação.',
  }),
  recorrente: z.boolean(),
  valor: z.coerce.number().positive('Valor deve ser maior que zero.'),
  descricao_bem: z.string().optional(),
  id_campanha: numeroOpcional,
  id_centro_custo_destinacao: numeroOpcional,
  id_conta_contabil: z.coerce
    .number()
    .int({ message: 'Selecione a conta contábil (Receita).' })
    .positive({ message: 'Selecione a conta contábil (Receita).' }),
  id_conta_contabil_caixa: numeroOpcional,
})

// v5.6a - confirmar o Pix de uma doação feita pelo site: o valor RECEBIDO (como se escreve no Brasil, "1.200,50"), as duas contas e a destinação
// (opcional). No formulário tudo é texto (campo de valor e selects); quem envia converte para número.
export const confirmarDoacaoDoSiteSchema = z.object({
  valor_recebido: z
    .string()
    .refine(
      (v) => lerValorEmReais(v) !== null,
      'Informe o valor que chegou no extrato, maior que zero (ex.: 50,00).',
    ),
  id_conta_contabil: z.string().min(1, 'Escolha a conta de receita.'),
  id_conta_contabil_caixa: z
    .string()
    .min(1, 'Escolha a conta de caixa ou banco onde o Pix caiu.'),
  id_centro_custo_destinacao: z.string(),
})

// v5.6a - "Pix não localizado": a observação é opcional e tem até 300 letras (o servidor corta o que passar).
export const doacaoDoSiteNaoLocalizadaSchema = z.object({
  observacao: z.string().max(300, 'Escreva até 300 letras.'),
})

// v3.4 - remanejamento formal e auditado de saldo restrito entre destinações.
export const remanejamentoDestinacaoCriarSchema = z.object({
  id_centro_custo_origem: z.coerce
    .number()
    .int({ message: 'Selecione o centro de custo de origem.' })
    .positive({ message: 'Selecione o centro de custo de origem.' }),
  id_centro_custo_destino: z.coerce
    .number()
    .int({ message: 'Selecione o centro de custo de destino.' })
    .positive({ message: 'Selecione o centro de custo de destino.' }),
  valor: z.coerce.number().positive('Valor deve ser maior que zero.'),
  motivo: z.string().min(5, 'Informe o motivo do remanejamento.'),
})

// v3.5 - orçamento anual: sempre vinculado a uma deliberação de assembleia já concluída (nunca
// orçamento "de gaveta").
export const orcamentoCriarSchema = z.object({
  ano: z.coerce
    .number()
    .int()
    .min(2000, 'Ano inválido.')
    .max(2200, 'Ano inválido.'),
  id_conta_contabil: z.coerce
    .number()
    .int({ message: 'Selecione a conta contábil.' })
    .positive({ message: 'Selecione a conta contábil.' }),
  id_centro_custo: numeroOpcional,
  valor_previsto: z.coerce
    .number()
    .positive('Valor previsto deve ser maior que zero.'),
  id_deliberacao: z.coerce
    .number()
    .int({ message: 'Selecione a deliberação que aprovou este orçamento.' })
    .positive({
      message: 'Selecione a deliberação que aprovou este orçamento.',
    }),
})

// v3.5 - reserva de contingência: uma Conta Financeira já existente, marcada como reserva, com a
// regra de uso registrada por escrito.
export const reservaContingenciaCriarSchema = z.object({
  id_conta_financeira: z.coerce
    .number()
    .int({ message: 'Selecione a conta financeira.' })
    .positive({ message: 'Selecione a conta financeira.' }),
  regra_uso: z
    .string()
    .min(10, 'Descreva a regra de uso da reserva (mínimo 10 caracteres).'),
  valor_minimo: numeroOpcional,
  id_deliberacao: numeroOpcional,
})

// v3.7 - fechamento mensal: divergência aberta entre saldo do sistema e saldo do extrato
// bancário bloqueia o fechamento (checado pelo backend, nunca só aqui).
export const fecharMesSchema = z.object({
  competencia: z.string().regex(/^\d{4}-\d{2}$/, 'Use o formato AAAA-MM.'),
  id_conta_financeira: z.coerce
    .number()
    .int({ message: 'Selecione a conta financeira.' })
    .positive({ message: 'Selecione a conta financeira.' }),
  saldo_extrato_bancario: z.coerce.number(),
})

// v4.1 - Projeto como entidade única e configurável.
export const projetoCriarSchema = z.object({
  nome_projeto: z.string().min(3, 'Informe o nome do projeto.'),
  tipo_foco: z.string().min(1, 'Informe o foco do projeto.'),
  necessita_alvara_bombeiros: z.boolean(),
  data_inicio: z.string().min(1, 'Informe a data de início.'),
  data_fim_prevista: z.string().min(1, 'Informe a data de fim prevista.'),
  descricao: z.string().optional(),
  tipo_projeto: textoOpcional,
  id_associado_responsavel: numeroOpcional,
  publico_alvo: z.string().optional(),
  id_centro_custo: numeroOpcional,
  visibilidade: z.enum(['Pública', 'Interna']),
  // v5.5 - o projeto principal (ex.: Despertai) em destaque na página inicial do site; só projeto Público.
  destaque_no_site: z.boolean().optional(),
})

export const itemCronogramaCriarSchema = z.object({
  tipo: z.enum(['Marco', 'Tarefa']),
  titulo: z.string().min(3, 'Informe o título.'),
  prazo: z.string().min(1, 'Informe o prazo.'),
  id_associado_responsavel: numeroOpcional,
})

export const equipeProjetoCriarSchema = z.object({
  id_associado: z.coerce
    .number()
    .int({ message: 'Selecione o associado.' })
    .positive({ message: 'Selecione o associado.' }),
  papel: z.string().min(1, 'Selecione o papel.'),
})

// v4.2 - Beneficiários e atendimento.
export const beneficiarioCriarSchema = z.object({
  nome_completo: z.string().min(3, 'Informe o nome do beneficiário.'),
})

export const vincularBeneficiarioSchema = z.object({
  id_beneficiario: z.coerce
    .number()
    .int({ message: 'Selecione o beneficiário.' })
    .positive({ message: 'Selecione o beneficiário.' }),
  papel: z.string().min(1, 'Selecione o papel.'),
  atendimento_por_familia: z.boolean(),
})

export const registroAtendimentoCriarSchema = z.object({
  relato: z.string().min(5, 'Descreva o atendimento.'),
})

export const encaminhamentoCriarSchema = z.object({
  tipo_rede: z.string().min(1, 'Selecione o tipo de rede.'),
  descricao: z.string().min(5, 'Descreva o encaminhamento.'),
})

// v4.10 - primeira edição de beneficiário (até aqui só existia criar). Campos são opcionais no
// backend, mas o formulário de edição sempre reenvia todos (pré-preenchidos com o valor atual).
export const beneficiarioEditarSchema = z.object({
  nome_completo: z.string().min(3, 'Informe o nome do beneficiário.'),
  data_nascimento: textoOpcional,
})

// v4.3 - reserva de espaço.
// v4.9 - `percentual_reembolso_cancelamento`: em branco = usar o padrão global do sistema, nunca
// 0% ("nunca reembolsar nada") - mesmo cuidado 0-vs-não-informado do comentário de
// `elegibilidadeConfigSchema` abaixo. O formulário (Espacos.tsx) registra este campo com
// `setValueAs` convertendo `''` em `undefined` antes da validação, pelo mesmo motivo.
export const espacoCriarSchema = z.object({
  nome: z.string().min(2, 'Informe o nome do espaço.'),
  tipo: z.string().min(1, 'Selecione o tipo de espaço.'),
  capacidade: numeroOpcional,
  recursos_disponiveis: z.string().optional(),
  regras_uso: z.string().optional(),
  exige_aprovacao: z.boolean(),
  valor_reserva: numeroOpcional,
  isento_para_associado_adimplente: z.boolean(),
  id_conta_contabil_receita: numeroOpcional,
  prazo_cancelamento_horas: z.coerce
    .number()
    .int()
    .min(0, 'Informe um prazo válido, em horas (zero ou mais).'),
  taxa_cancelamento_tardio: numeroOpcional,
  limite_no_show_bloqueio: inteiroOpcional,
  percentual_reembolso_cancelamento: z.coerce
    .number()
    .min(0, 'Informe um percentual entre 0 e 100.')
    .max(100, 'Informe um percentual entre 0 e 100.')
    .optional(),
})

export const bloqueioEspacoCriarSchema = z.object({
  data_hora_inicio: z
    .string()
    .min(1, 'Informe o início do bloqueio.')
    .transform(paraUtcIso),
  data_hora_fim: z
    .string()
    .min(1, 'Informe o fim do bloqueio.')
    .transform(paraUtcIso),
  motivo: z.string().min(1, 'Selecione o motivo.'),
  descricao: z.string().optional(),
})

export const reservaEspacoCriarSchema = z.object({
  id_associado_solicitante: z.coerce
    .number()
    .int({ message: 'Selecione o solicitante.' })
    .positive({ message: 'Selecione o solicitante.' }),
  data_hora_inicio: z
    .string()
    .min(1, 'Informe o início.')
    .transform(paraUtcIso),
  data_hora_fim: z.string().min(1, 'Informe o fim.').transform(paraUtcIso),
  finalidade: z.string().min(3, 'Descreva a finalidade.'),
})

export const reservaRecorrenteCriarSchema = reservaEspacoCriarSchema.extend({
  quantidade_semanas: z.coerce
    .number()
    .int()
    .min(2, 'Informe pelo menos 2 semanas.'),
})

// v4.10 - edição da PRÓPRIA reserva (data/hora/finalidade, não status) - só válido com a reserva
// em SOLICITADA/CONFIRMADA no backend; conflito de horário devolve 400 com "Conflito" na
// mensagem, resultado esperado do fluxo.
export const reservaEspacoEditarSchema = z.object({
  data_hora_inicio: z
    .string()
    .min(1, 'Informe o início.')
    .transform(paraUtcIso),
  data_hora_fim: z.string().min(1, 'Informe o fim.').transform(paraUtcIso),
  finalidade: z.string().min(3, 'Descreva a finalidade.'),
})

export const motivoRecusaOuCancelamentoSchema = z.object({
  motivo: z.string().min(3, 'Informe o motivo.'),
})

export const retiradaEspacoSchema = z.object({
  condicao_retirada: z.string().min(3, 'Descreva a condição na retirada.'),
})

export const devolucaoEspacoSchema = z.object({
  condicao_devolucao: z.string().min(3, 'Descreva a condição na devolução.'),
  houve_avaria: z.boolean(),
  descricao_avaria: z.string().optional(),
})

// v4.4 - escala de voluntariado vinculada a projeto.
// Alocar voluntário direto num turno (sem passar por vaga e candidatura): a equipe escolhe a pessoa (associada ou não), a função e o turno. O
// servidor exige o termo de voluntariado vigente da pessoa (e recusa em português quando não há).
export const alocacaoDiretaSchema = z.object({
  id_pessoa: z.coerce.number().int().min(1, 'Escolha o voluntário.'),
  funcao_desempenhada: z.string().min(2, 'Informe a função.'),
  turno_data_hora_inicio: z
    .string()
    .min(1, 'Informe o início do turno.')
    .transform(paraUtcIso),
  turno_data_hora_fim: z
    .string()
    .min(1, 'Informe o fim do turno.')
    .transform(paraUtcIso),
  horas_previstas: z.coerce.number().min(0),
})

export const vagaEscalaCriarSchema = z.object({
  funcao_desempenhada: z.string().min(2, 'Informe a função.'),
  turno_data_hora_inicio: z
    .string()
    .min(1, 'Informe o início do turno.')
    .transform(paraUtcIso),
  turno_data_hora_fim: z
    .string()
    .min(1, 'Informe o fim do turno.')
    .transform(paraUtcIso),
  habilidades_exigidas: z.string().optional(),
  vagas_disponiveis: z.coerce.number().int().min(1, 'Pelo menos 1 vaga.'),
  horas_previstas: z.coerce.number().min(0),
})

export const trocaTurnoCriarSchema = z.object({
  id_associado_substituto: z.coerce
    .number()
    .int({ message: 'Selecione o substituto.' })
    .positive({ message: 'Selecione o substituto.' }),
  motivo: z.string().optional(),
})

export const horasVoluntariadoAutoatendimentoSchema = z.object({
  data: z.string().min(1, 'Informe a data.'),
  horas: z.coerce.number().positive('Horas precisam ser maiores que zero.'),
  descricao_atividade: z.string().optional(),
  id_alocacao: numeroOpcional,
})

// v4.5 - evento como entidade única e pontual.
export const eventoCriarSchema = z.object({
  titulo: z.string().min(3, 'Informe o título.'),
  categoria: z.string().min(1, 'Selecione a categoria.'),
  data_hora_inicio: z
    .string()
    .min(1, 'Informe o início do evento.')
    .transform(paraUtcIso),
  data_hora_fim: z
    .string()
    .optional()
    .transform((v) => (v ? paraUtcIso(v) : undefined)),
  descricao: z.string().optional(),
  id_espaco: numeroOpcional,
  endereco_avulso: z.string().optional(),
  id_associado_responsavel: numeroOpcional,
  vagas: inteiroOpcional,
  gratuito: z.boolean(),
  visibilidade: z.enum(['Pública', 'Interna']),
  // v5.5 - o projeto a que o evento pertence (ex.: uma edição do Despertai); em branco = sem projeto.
  id_projeto: numeroOpcional,
})

export const sessaoEventoCriarSchema = z.object({
  titulo: z.string().min(2, 'Informe o título da sessão.'),
  data_hora_inicio: z
    .string()
    .min(1, 'Informe o início da sessão.')
    .transform(paraUtcIso),
  data_hora_fim: z
    .string()
    .optional()
    .transform((v) => (v ? paraUtcIso(v) : undefined)),
  descricao: z.string().optional(),
  vagas: inteiroOpcional,
})

export const novaEdicaoEventoCriarSchema = z.object({
  titulo: z.string().optional(),
  data_hora_inicio: z
    .string()
    .min(1, 'Informe o início da nova edição.')
    .transform(paraUtcIso),
  data_hora_fim: z
    .string()
    .optional()
    .transform((v) => (v ? paraUtcIso(v) : undefined)),
})

// v4.6 - pergunta personalizada do formulário de inscrição pública em evento.
export const perguntaEventoCriarSchema = z.object({
  enunciado: z.string().min(3, 'Informe o enunciado da pergunta.'),
  tipo: z.enum([
    'TEXTO_CURTO',
    'TEXTO_LONGO',
    'SELECAO_UNICA',
    'SELECAO_MULTIPLA',
    'NUMERO',
    'DATA',
    'ARQUIVO',
  ]),
  opcoes: z.string().optional(),
  obrigatoria: z.boolean(),
  ordem: z.coerce.number().int().min(0),
})

// v4.7 - cota de vagas por categoria (associado x comunidade externa) num evento/sessão.
export const cotaInscricaoCriarSchema = z.object({
  categoria: z.string().min(1, 'Selecione a categoria.'),
  vagas_limite: z.coerce.number().int().min(1, 'Informe ao menos 1 vaga.'),
})

// v4.8 - emissão do token de operação da portaria (check-in sem login, ver PortariaGate.tsx).
export const tokenPortariaCriarSchema = z.object({
  descricao: z.string().optional(),
  horas_validade: z.coerce
    .number()
    .int()
    .min(1, 'Informe ao menos 1 hora de validade.')
    .optional(),
})

// v4.8 - sobrescrita, por evento, da regra de elegibilidade ao certificado. Campo vazio = não
// sobrescreve esse campo (volta a usar o padrão institucional) - nunca um formulário de "editar",
// já que a API não devolve o valor atualmente configurado (ver app/routers/eventos.py, só PUT).
// IMPORTANTE (bug real evitado aqui): `z.coerce.number()` sozinho, com o campo vazio, coagiria
// `Number('') === 0` em vez de "não informado" - deixar o campo em branco salvaria um mínimo de
// 0% (derrubando a elegibilidade de todo mundo pra zero) em vez de limpar a sobrescrita. Por isso
// o formulário (Eventos.tsx) registra estes dois campos com `setValueAs` convertendo `''` para
// `undefined` ANTES da validação, em vez de resolver isso aqui no schema (um `z.preprocess`
// mudaria o tipo de entrada do schema pra `unknown`, incompatível com `FormShell<T>`, que exige
// entrada e saída do mesmo tipo `T`).
export const elegibilidadeConfigSchema = z.object({
  percentual_minimo: z.coerce
    .number()
    .min(0, 'Informe um percentual entre 0 e 100.')
    .max(100, 'Informe um percentual entre 0 e 100.')
    .optional(),
  carga_horaria_horas: z.coerce
    .number()
    .positive('Informe uma carga horária maior que zero.')
    .optional(),
})

// v4.8 - cadastro de um novo template de documento (motor genérico da v4.0) - usado aqui só pra
// nascer os templates CRACHA_EVENTO/CERTIFICADO_EVENTO que a emissão de crachá/certificado exige
// (ver SecaoTemplatesDocumento em pages/Eventos.tsx).
export const templateDocumentoCriarSchema = z.object({
  codigo: z.string().min(3, 'Código precisa ter ao menos 3 caracteres.'),
  nome: z.string().min(1, 'Informe um nome pro template.'),
  corpo_texto: z.string().min(1, 'Informe o texto do documento.'),
})

// ==========================================
// FINANCEIRO DE EVENTO (v4.9) - cobrança de inscrição, reembolso por cancelamento, faixa de
// preço, cupom e isenção justificada. Mesmo padrão "só PUT/POST, sem leitura de volta" da
// elegibilidade (v4.8) acima: nenhum destes formulários pré-carrega o valor já configurado.
// ==========================================

// "Configurar cobrança" sempre exige um valor de verdade + a conta de receita (o próprio backend
// recusa com 422 sem ela - ver app/services/eventos.py::configurar_cobranca_evento). Tornar o
// evento gratuito de novo (`valor_base=null`) é uma ação SEPARADA e explícita na tela (um botão
// próprio, sem formulário) - nunca inferida de deixar este campo em branco.
export const cobrancaEventoConfigSchema = z.object({
  valor_base: z.coerce.number().positive('Informe um valor maior que zero.'),
  id_conta_contabil_receita: z.coerce
    .number()
    .int({ message: 'Selecione a conta contábil de receita.' })
    .positive({ message: 'Selecione a conta contábil de receita.' }),
  id_centro_custo: numeroOpcional,
})

// IMPORTANTE (mesmo cuidado 0-vs-não-informado do comentário de `elegibilidadeConfigSchema`):
// `percentual_reembolso_cancelamento` nulo tem um significado real ("usar o padrão do sistema"),
// bem diferente de 0 ("nunca reembolsar nada"). `usar_padrao_reembolso` decide isso explicitamente
// por um checkbox - nunca inferido de um campo numérico vazio.
export const reembolsoEventoConfigSchema = z
  .object({
    prazo_cancelamento_horas: z.coerce
      .number()
      .int()
      .min(0, 'Informe um prazo válido, em horas.'),
    usar_padrao_reembolso: z.boolean(),
    percentual_reembolso_cancelamento: z.coerce
      .number()
      .min(0, 'Informe um percentual entre 0 e 100.')
      .max(100, 'Informe um percentual entre 0 e 100.')
      .optional(),
  })
  .refine(
    (v) =>
      v.usar_padrao_reembolso || v.percentual_reembolso_cancelamento != null,
    {
      message:
        'Informe o percentual de reembolso, ou marque "usar padrão do sistema".',
      path: ['percentual_reembolso_cancelamento'],
    },
  )

// Faixa de preço por categoria/vigência - sem edição/exclusão no backend, só criar + listar.
export const faixaPrecoEventoCriarSchema = z.object({
  categoria: z.string().min(1, 'Selecione a categoria.'),
  valor: z.coerce.number().min(0, 'Valor não pode ser negativo.'),
  data_vigencia_inicio: z
    .string()
    .optional()
    .transform((v) => (v ? paraUtcIso(v) : undefined)),
  data_vigencia_fim: z
    .string()
    .optional()
    .transform((v) => (v ? paraUtcIso(v) : undefined)),
})

export const cupomDescontoCriarSchema = z.object({
  codigo: z.string().min(1, 'Informe o código do cupom.'),
  tipo_desconto: z.enum(['percentual', 'valor_fixo']),
  valor_desconto: z.coerce
    .number()
    .positive('Informe um valor de desconto maior que zero.'),
  limite_uso: z.coerce
    .number()
    .int()
    .positive('Informe um limite de uso maior que zero, ou deixe em branco.')
    .optional(),
  data_vigencia_inicio: z
    .string()
    .optional()
    .transform((v) => (v ? paraUtcIso(v) : undefined)),
  data_vigencia_fim: z
    .string()
    .optional()
    .transform((v) => (v ? paraUtcIso(v) : undefined)),
})

// Isenção justificada de taxa (inscrição de evento OU reserva de espaço, mesmo motor genérico no
// backend) - reaproveitado por Eventos.tsx e Espacos.tsx. O backend exige `id_pessoa` (não
// `id_associado`) - a maioria das concessões é pra um associado (o formulário resolve o
// `id_pessoa` por trás do associado escolhido chamando `obterAssociado`, já que `listarAssociados`
// não devolve `id_pessoa` - ver comentário em api.ts). Nada impede conceder a alguém que não é
// associado (ex.: palestrante convidado, participante externo de evento) - pra esse caso, quem
// usa a tela ainda pode informar o ID da pessoa manualmente (avançado); não existe hoje, em
// nenhuma tela do painel, um componente de busca de "Pessoa" por nome/CPF que não seja associado.
export const isencaoTaxaCriarSchema = z
  .object({
    id_associado: inteiroPositivoOpcional,
    id_pessoa_manual: inteiroPositivoOpcional,
    motivo: z.string().min(1, 'Selecione o motivo.'),
    percentual_isencao: z.coerce
      .number()
      .positive('Informe um percentual maior que 0.')
      .max(100, 'Informe um percentual entre 0 e 100.'),
  })
  .refine((v) => v.id_associado != null || v.id_pessoa_manual != null, {
    message: 'Escolha um associado ou informe o número da pessoa (avançado).',
    path: ['id_associado'],
  })

// v4.10 - motor de indicadores (KPI), scoped por contexto (aqui sempre "Projeto" + o projeto
// aberto - ver SecaoIndicadores em Projetos.tsx). `unidade`/`periodicidade` são código de
// catálogo (`unidade_medida_indicador`/`periodicidade_indicador`), preenchidos por <select>.
export const indicadorCriarSchema = z.object({
  nome: z.string().min(3, 'Informe o nome do indicador.'),
  unidade: z.string().min(1, 'Selecione a unidade.'),
  periodicidade: z.string().min(1, 'Selecione a periodicidade.'),
  meta: numeroOpcional,
})

// `periodo` é texto livre (ex.: "2026-01", "Q1 2026") - o backend rejeita uma segunda medição
// pro mesmo par (indicador, periodo) com 400, o painel só repassa a mensagem.
export const medicaoIndicadorCriarSchema = z.object({
  valor: z.coerce.number({ error: 'Informe um valor.' }),
  periodo: z.string().min(1, 'Informe o período desta medição.'),
  fonte: z.string().optional(),
})

// Situação do associado (v5.4c). As frases batem com as do servidor (app/schemas/situacao.py).
export const licencaSchema = z
  .object({
    motivo: z.string().min(1, 'Selecione o motivo da licença.'),
    data_inicio: z.string().min(1, 'Informe quando a licença começa.'),
    data_fim_prevista: z.string().min(1, 'Informe o retorno previsto.'),
    documento_referencia: z.string().optional(),
  })
  .refine(
    (d) =>
      !d.data_inicio ||
      !d.data_fim_prevista ||
      d.data_fim_prevista > d.data_inicio,
    {
      path: ['data_fim_prevista'],
      message: 'O retorno previsto precisa ser depois do início da licença.',
    },
  )

export const desligamentoSchema = z.object({
  motivo: z.string().min(1, 'Selecione o motivo do desligamento.'),
  data_efetiva: z.string().min(1, 'Informe a data do desligamento.'),
  documento_referencia: z.string().optional(),
})

export const readmissaoSchema = z.object({
  cpf: z.string().optional(),
  email_contato: z.string().optional(),
  telefone_whatsapp: z.string().optional(),
})

// Registrar saída (v5.4h): o que a pessoa preenche. O servidor repete as regras (e é ele quem manda a mensagem final); aqui só se avisa o que falta
// antes de enviar. `quem_recebeu` escolhe entre fornecedor e associado (reembolso): um dos dois, nunca os dois.
export const registrarSaidaSchema = z
  .object({
    id_conta_contabil: z.coerce
      .number()
      .int({ message: 'Escolha a categoria da saída.' })
      .positive({ message: 'Escolha a categoria da saída.' }),
    quem_recebeu: z.enum(['fornecedor', 'associado']),
    id_fornecedor: numeroOpcional,
    id_associado: numeroOpcional,
    descricao: z.string().min(3, 'Descreva a saída (pelo menos 3 letras).'),
    valor: z.coerce.number().positive('Informe um valor maior que zero.'),
    data_despesa: z.string().min(1, 'Informe a data da despesa.'),
    data_pagamento: z.string().min(1, 'Informe a data do pagamento.'),
    forma_pagamento: z.string().min(1, 'Informe a forma de pagamento.'),
    id_conta_contabil_contrapartida: z.coerce
      .number()
      .int({ message: 'Escolha de onde saiu o dinheiro.' })
      .positive({ message: 'Escolha de onde saiu o dinheiro.' }),
    id_centro_custo: numeroOpcional,
    nota_fiscal: z.string().min(1, 'Anexe a nota fiscal.'),
    comprovante: z.string().min(1, 'Anexe o comprovante do pagamento.'),
  })
  .superRefine((v, ctx) => {
    if (v.quem_recebeu === 'fornecedor' && !(Number(v.id_fornecedor) > 0)) {
      ctx.addIssue({
        code: 'custom',
        path: ['id_fornecedor'],
        message: 'Escolha o fornecedor.',
      })
    }
    if (v.quem_recebeu === 'associado' && !(Number(v.id_associado) > 0)) {
      ctx.addIssue({
        code: 'custom',
        path: ['id_associado'],
        message: 'Escolha o associado.',
      })
    }
  })
