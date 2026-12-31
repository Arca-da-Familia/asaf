import type { LucideIcon } from 'lucide-react'
import {
  ArrowDownToLine,
  ArrowUpFromLine,
  BarChart3,
  BookOpen,
  Briefcase,
  Building2,
  CalendarCheck,
  CalendarDays,
  CalendarPlus,
  CalendarRange,
  ChartNoAxesColumn,
  ClipboardCheck,
  Coins,
  CreditCard,
  FileCheck,
  FilePlus,
  FileText,
  FileUp,
  Folder,
  FolderKanban,
  FolderOpen,
  Gavel,
  Globe,
  GraduationCap,
  Handshake,
  Headset,
  Heart,
  HeartHandshake,
  IdCard,
  Inbox,
  Landmark,
  LayoutGrid,
  List,
  ListChecks,
  ListTree,
  Lock,
  LockKeyhole,
  Megaphone,
  MessagesSquare,
  Palette,
  PartyPopper,
  ReceiptText,
  Repeat,
  Scale,
  ScrollText,
  Sheet,
  Shield,
  ShieldAlert,
  ShieldCheck,
  ShoppingCart,
  Signature,
  SlidersHorizontal,
  Tag,
  UserCheck,
  UserPlus,
  Users,
  UserSearch,
  Vault,
  Wallet,
} from 'lucide-react'

// Endereço do Directus (CMS do site). Definitivo — a chave do plano gratuito do Directus fica
// amarrada a este endereço (PUBLIC_URL do Container App), então não se troca à toa.
export const URL_DIRECTUS =
  import.meta.env.VITE_DIRECTUS_URL ?? 'https://cms.asaf.org.br'

export type ItemModulo = {
  rota: string
  rotulo: string
  icone: LucideIcon
  fim?: boolean // NavLink "end" - só a rota exata fica ativa, não qualquer sub-rota
  // v5.4a - só mostra o item a quem tem esta permissão (ex.: quem só aprova não vê "Novo documento").
  permissao?: string
  // outras permissões que também mostram o item (como no módulo)
  permissoesAlternativas?: string[]
  // v9.5c - o grupo do item na coluna do módulo (lista suspensa). Os módulos ganham grupos um a um, na rodada de desenho de cada um; sem grupo, a lista
  // fica como sempre foi (components/layout/MenuDoModulo.tsx).
  grupo?: string
  // v9.6b - fora dos grupos, sempre no alto da coluna (a "Visão geral" do módulo)
  fixo?: boolean
  // v9.6b - a chave do número de pendências mostrado ao lado do nome (os números de cada módulo: lib/pendencias-do-modulo.ts)
  pendencia?: string
}

// v9.6b (decisão do Presidente, 19/11: o menu do Financeiro é o PADRÃO de todos os módulos) - os grupos do módulo, na ordem da coluna, cada um com o seu
// ícone: é o ícone da faixa recolhida, que abre a lista do grupo ao lado.
export type GrupoDeModulo = { nome: string; icone: LucideIcon }

// v9.5b - a área do módulo dá a cor do ícone no Início (pessoas = azul, dinheiro = ouro, vida da associação = verde, administração = neutro) e a descrição
// é a frase curta embaixo do nome (desenho aprovado pelo Presidente, rodada 3)
export type AreaDoModulo =
  'pessoas' | 'dinheiro' | 'associacao' | 'administracao'

export type Modulo = {
  rota: string
  rotulo: string
  area?: AreaDoModulo
  descricao?: string
  permissao: string
  // v5.4a - outras permissões que TAMBÉM dão acesso ao módulo (ex.: quem só aprova ou só baixa originais
  // enxerga a biblioteca de documentos sem precisar de `documentos`). O backend revalida cada ação.
  permissoesAlternativas?: string[]
  icone: LucideIcon
  // v5.1 - módulo que NÃO é tela do painel: o cartão da tela inicial abre este endereço numa
  // nova aba (ex.: o Directus, onde se edita o conteúdo do site). `rota` vira só um
  // identificador, nunca é registrada no roteador.
  externo?: string
  // v2.5.1d (achado do usuário 2026-09-15) - funções do módulo (Listar, Novo, Gráficos…).
  // Renderizadas na MESMA barra lateral única do painel (Shell.tsx), nunca numa segunda
  // barra ao lado do conteúdo - duas colunas de navegação é ruim em qualquer tela e péssimo
  // no celular, onde a maioria de quem usa o painel está. Módulo sem `itens` (ainda
  // `<EmConstrucao>`) simplesmente não troca a barra - continua mostrando o menu global.
  itens?: ItemModulo[]
  // v9.6b - módulo já desenhado com o menu novo (grupos com ícone, "Seus mais usados" no alto, recolhido por grupo). Sem `grupos`, a coluna fica como era.
  grupos?: GrupoDeModulo[]
}

// Manifesto único dos módulos do painel (v0.2.3). O shell monta o menu filtrando esta lista
// pelas permissões devolvidas por /auth/me — NUNCA há `if (nivel === 'Presidente')` no código.
// Cada módulo de negócio das FASES 1-20 se registra aqui; o shell não precisa saber mais nada.
// Visível se o usuário tem a permissão do módulo OU uma das alternativas. Nunca `if (nivel === ...)`.
export function moduloVisivel(modulo: Modulo, permissoes: string[]): boolean {
  return [modulo.permissao, ...(modulo.permissoesAlternativas ?? [])].some(
    (p) => permissoes.includes(p),
  )
}

// Os itens do módulo que a pessoa vê: sem `permissao` própria, todos de quem entra no módulo; com ela, só de quem a tem (v5.4a; v5.7e usa para o Conselho Fiscal ver só o que audita).
export function itensVisiveis(
  modulo: Modulo,
  permissoes: string[],
): ItemModulo[] {
  return (modulo.itens ?? []).filter(
    (item) =>
      !item.permissao ||
      [item.permissao, ...(item.permissoesAlternativas ?? [])].some((p) =>
        permissoes.includes(p),
      ),
  )
}

export const modulos: Modulo[] = [
  {
    rota: '/associados',
    rotulo: 'Associados',
    area: 'pessoas',
    descricao: 'Cadastro, filiação e carteirinha',
    permissao: 'associados',
    icone: Users,
    // v9.6b: o mesmo menu do Financeiro (o padrão de todos os módulos), com os grupos que o Associados já tinha
    grupos: [
      { nome: 'Cadastro', icone: Users },
      { nome: 'Filiação', icone: Inbox },
      { nome: 'Credenciais', icone: IdCard },
      { nome: 'Análises', icone: BarChart3 },
    ],
    itens: [
      // v9.5c (rodada 4 do desenho): os grupos Cadastro, Filiação e Análises
      {
        rota: '/associados',
        rotulo: 'Lista de associados',
        icone: Users,
        fim: true,
        grupo: 'Cadastro',
      },
      {
        rota: '/associados/novo',
        rotulo: 'Novo associado',
        icone: UserPlus,
        grupo: 'Cadastro',
      },
      {
        rota: '/associados/importar',
        rotulo: 'Importar em lote',
        icone: FileUp,
        grupo: 'Cadastro',
      },
      {
        rota: '/associados/propostas',
        rotulo: 'Propostas de filiação',
        icone: Inbox,
        grupo: 'Filiação',
      },
      // v9.5j: o grupo Credenciais (rodada 6); v9.5k: o criador de credencial
      {
        rota: '/associados/credenciais',
        rotulo: 'Credenciais emitidas',
        icone: IdCard,
        grupo: 'Credenciais',
      },
      {
        rota: '/associados/credenciais/criador',
        rotulo: 'Criador de credencial',
        icone: Palette,
        grupo: 'Credenciais',
      },
      {
        rota: '/associados/qualidade',
        rotulo: 'Qualidade da base',
        icone: ShieldCheck,
        grupo: 'Análises',
      },
      {
        rota: '/associados/graficos',
        rotulo: 'Gráficos',
        icone: BarChart3,
        grupo: 'Análises',
      },
    ],
  },
  // v5.5a - fila única de atendimento: o que chega pelo formulário do site (contato, pedido de informação sobre recursos públicos, solicitação
  // de titular de dados da LGPD, voluntariado) com protocolo e prazo. Só quem tem a permissão `atendimento`.
  {
    rota: '/atendimentos',
    rotulo: 'Atendimento',
    area: 'pessoas',
    descricao: 'Pedidos e solicitações na fila',
    permissao: 'atendimento',
    icone: Headset,
  },
  // v6.1 - comunicação interna: publicar avisos no mural de um grupo calculado e acompanhar quem leu e confirmou. Só quem tem `comunicar`
  // (por padrão o Presidente e os Secretários); o mural e "Meus avisos" de cada pessoa ficam fora do módulo (menu pessoal e Início).
  {
    rota: '/comunicacao',
    rotulo: 'Comunicação',
    area: 'associacao',
    descricao: 'Avisos e mural',
    permissao: 'comunicar',
    icone: Megaphone,
    itens: [
      {
        rota: '/comunicacao',
        rotulo: 'Avisos publicados',
        icone: Megaphone,
        fim: true,
      },
      { rota: '/comunicacao/novo', rotulo: 'Novo aviso', icone: FilePlus },
      {
        rota: '/comunicacao/agendados',
        rotulo: 'Agendados',
        icone: CalendarRange,
      },
      {
        rota: '/comunicacao/modelos',
        rotulo: 'Modelos',
        icone: FileText,
      },
    ],
  },
  // v7.0a - o programa de privacidade (LGPD): o encarregado pelo tratamento de dados e o ato de designação. Só quem tem `privacidade` (a Presidência e,
  // pelo cargo, o Presidente e os Vice-Presidentes, que o substituem).
  {
    rota: '/privacidade',
    rotulo: 'Privacidade',
    area: 'administracao',
    descricao: 'Dados pessoais e LGPD',
    permissao: 'privacidade',
    icone: LockKeyhole,
    itens: [
      {
        rota: '/privacidade',
        rotulo: 'Encarregado',
        icone: UserCheck,
        fim: true,
      },
      {
        rota: '/privacidade/inventario',
        rotulo: 'Inventário de dados',
        icone: ListChecks,
      },
      {
        rota: '/privacidade/relatorio-de-impacto',
        rotulo: 'Relatório de impacto',
        icone: ShieldAlert,
      },
      {
        rota: '/privacidade/avisos',
        rotulo: 'Avisos de privacidade',
        icone: ScrollText,
      },
      {
        rota: '/privacidade/consentimentos',
        rotulo: 'Consentimentos',
        icone: Signature,
      },
      // v7.2b: o relatório dos dados de uma pessoa, só para o encarregado
      {
        rota: '/privacidade/titulares',
        rotulo: 'Dados de uma pessoa',
        icone: UserSearch,
        permissao: 'privacidade_gerir',
      },
      // v7.2f: o relatório de atendimento das solicitações do titular, para a Diretoria
      {
        rota: '/privacidade/solicitacoes',
        rotulo: 'Relatório de atendimento',
        icone: ChartNoAxesColumn,
        permissao: 'privacidade',
      },
      // v7.4b: o registro de incidentes de segurança e o plano de resposta (o encarregado registra; quem tem o módulo lê)
      {
        rota: '/privacidade/incidentes',
        rotulo: 'Incidentes de segurança',
        icone: ShieldAlert,
        permissao: 'privacidade',
      },
      // v7.5a: quem precisa do treinamento de privacidade e em que pé está
      {
        rota: '/privacidade/treinamentos',
        rotulo: 'Treinamento de privacidade',
        icone: GraduationCap,
        permissao: 'privacidade',
      },
      // v7.5b: a revisão anual do programa (o encarregado aprova; a Diretoria lê)
      {
        rota: '/privacidade/revisao-anual',
        rotulo: 'Revisão anual',
        icone: ClipboardCheck,
        permissao: 'privacidade',
      },
    ],
  },
  {
    rota: '/financeiro',
    rotulo: 'Financeiro',
    area: 'dinheiro',
    descricao: 'Entradas, saídas e contas',
    permissao: 'financeiro',
    // v5.7e (decisão do Presidente, 2026-10-19): o Conselho Fiscal AUDITA, não opera. `financeiro_auditar` é a permissão SECUNDÁRIA do módulo: abre só Conselho Fiscal,
    // Auditoria financeira e Relatórios (cada item sem `permissao` própria); o resto do módulo pede `financeiro`. O servidor revalida cada ação.
    permissoesAlternativas: ['financeiro_auditar'],
    icone: Wallet,
    // v9.6b (escolha do Presidente, rodada 7b, `fin-menu-2`: "Os cinco grupos, com os seus mais usados no alto"): a Visão geral fixa no alto e os 5 grupos, na
    // ordem do dia a dia. Os números ao lado de Compras, Doações, Reembolsos e Conciliação bancária vêm de `GET /api/financeiro/pendencias`.
    grupos: [
      { nome: 'Dia a dia', icone: Wallet },
      { nome: 'Rotina do mês', icone: CalendarDays },
      { nome: 'Cadastros', icone: Folder },
      { nome: 'Relatórios', icone: BarChart3 },
      { nome: 'Controle', icone: Shield },
    ],
    itens: [
      {
        rota: '/financeiro',
        rotulo: 'Visão geral',
        permissao: 'financeiro',
        icone: LayoutGrid,
        fim: true,
        fixo: true,
      },
      {
        rota: '/financeiro/entradas',
        permissao: 'financeiro',
        rotulo: 'Entradas',
        icone: ArrowDownToLine,
        grupo: 'Dia a dia',
      },
      {
        rota: '/financeiro/saidas',
        permissao: 'financeiro',
        rotulo: 'Saídas',
        icone: ArrowUpFromLine,
        grupo: 'Dia a dia',
      },
      {
        rota: '/financeiro/registrar-saida',
        permissao: 'financeiro',
        rotulo: 'Registrar saída',
        icone: ReceiptText,
        grupo: 'Dia a dia',
      },
      {
        rota: '/financeiro/titulos',
        permissao: 'financeiro',
        rotulo: 'Todos os títulos',
        icone: List,
        grupo: 'Dia a dia',
      },
      {
        rota: '/financeiro/doacoes',
        permissao: 'financeiro',
        rotulo: 'Doações',
        icone: Heart,
        grupo: 'Dia a dia',
        pendencia: 'doacoes',
      },
      {
        rota: '/financeiro/compras',
        permissao: 'financeiro',
        rotulo: 'Compras',
        icone: ShoppingCart,
        grupo: 'Dia a dia',
        pendencia: 'compras',
      },
      {
        rota: '/financeiro/reembolso-despesa',
        permissao: 'financeiro',
        rotulo: 'Reembolsos',
        icone: Coins,
        grupo: 'Dia a dia',
        pendencia: 'reembolsos',
      },
      {
        rota: '/financeiro/gerar-cobrancas',
        permissao: 'financeiro',
        rotulo: 'Gerar cobranças',
        icone: Repeat,
        grupo: 'Rotina do mês',
      },
      {
        rota: '/financeiro/contas-a-pagar-recorrentes',
        permissao: 'financeiro',
        rotulo: 'Contas fixas do mês',
        icone: CalendarDays,
        grupo: 'Rotina do mês',
      },
      {
        rota: '/financeiro/conciliacao',
        permissao: 'financeiro',
        rotulo: 'Conciliação bancária',
        icone: Landmark,
        grupo: 'Rotina do mês',
        pendencia: 'conciliacao',
      },
      {
        rota: '/financeiro/negociacao-divida',
        permissao: 'financeiro',
        rotulo: 'Negociação de dívida',
        icone: MessagesSquare,
        grupo: 'Rotina do mês',
      },
      {
        rota: '/financeiro/planos-contribuicao',
        permissao: 'financeiro',
        rotulo: 'Planos de contribuição',
        icone: CreditCard,
        grupo: 'Cadastros',
      },
      {
        rota: '/financeiro/fornecedores',
        permissao: 'financeiro',
        rotulo: 'Fornecedores',
        icone: Briefcase,
        grupo: 'Cadastros',
      },
      {
        rota: '/financeiro/contas-financeiras',
        permissao: 'financeiro',
        rotulo: 'Contas financeiras',
        icone: Vault,
        grupo: 'Cadastros',
      },
      {
        rota: '/financeiro/plano-contas',
        permissao: 'financeiro',
        rotulo: 'Plano de contas',
        icone: ListTree,
        grupo: 'Cadastros',
      },
      {
        rota: '/financeiro/centros-custo',
        permissao: 'financeiro',
        rotulo: 'Centros de custo',
        icone: Tag,
        grupo: 'Cadastros',
      },
      {
        rota: '/financeiro/exercicios',
        permissao: 'financeiro',
        rotulo: 'Exercícios',
        icone: BookOpen,
        grupo: 'Cadastros',
      },
      {
        rota: '/financeiro/relatorios',
        rotulo: 'Relatórios',
        icone: BarChart3,
        grupo: 'Relatórios',
      },
      {
        rota: '/financeiro/orcamento',
        permissao: 'financeiro',
        rotulo: 'Orçamento e fluxo de caixa',
        icone: Wallet,
        grupo: 'Relatórios',
      },
      {
        rota: '/financeiro/razao-contabil',
        permissao: 'financeiro',
        rotulo: 'Razão contábil',
        icone: Sheet,
        grupo: 'Relatórios',
      },
      {
        rota: '/financeiro/conselho-fiscal',
        rotulo: 'Conselho Fiscal',
        icone: Shield,
        grupo: 'Controle',
      },
      {
        rota: '/financeiro/auditoria-financeira',
        rotulo: 'Auditoria financeira',
        icone: FileCheck,
        grupo: 'Controle',
      },
      {
        rota: '/financeiro/alcadas-aprovacao',
        permissao: 'financeiro',
        rotulo: 'Alçadas de aprovação',
        icone: Lock,
        grupo: 'Controle',
      },
    ],
  },
  {
    rota: '/governanca',
    rotulo: 'Governança',
    area: 'associacao',
    descricao: 'Assembleias, atas e mandatos',
    permissao: 'governanca',
    permissoesAlternativas: ['registrar_mandatos'], // v9.6t: quem só registra mandatos vê só o item "Mandatos" (e as atas, com `redigir_atas`)
    icone: Landmark,
    itens: [
      {
        rota: '/governanca',
        permissao: 'governanca',
        permissoesAlternativas: ['redigir_atas'], // o 2º Secretário no lugar do 1º
        rotulo: 'Assembleias',
        icone: Gavel,
        fim: true,
      },
      {
        rota: '/governanca/nova',
        permissao: 'governanca',
        rotulo: 'Nova assembleia',
        icone: CalendarPlus,
      },
      {
        rota: '/governanca/peticoes',
        permissao: 'governanca',
        rotulo: 'Petições de convocação',
        icone: Handshake,
      },
      {
        rota: '/governanca/atas',
        permissao: 'governanca',
        permissoesAlternativas: ['redigir_atas'],
        rotulo: 'Atas',
        icone: FileText,
      },
      {
        rota: '/governanca/deliberacoes',
        permissao: 'governanca',
        permissoesAlternativas: ['redigir_atas'],
        rotulo: 'Deliberações pendentes',
        icone: ListChecks,
      },
      {
        rota: '/governanca/mandatos',
        rotulo: 'Mandatos',
        icone: UserCheck,
      },
      {
        rota: '/governanca/estatuto',
        permissao: 'governanca',
        rotulo: 'Regras do Estatuto',
        icone: Scale,
      },
      {
        rota: '/governanca/disciplina',
        permissao: 'governanca',
        rotulo: 'Disciplina',
        icone: ShieldAlert,
      },
      {
        rota: '/governanca/dissolucao',
        permissao: 'governanca',
        rotulo: 'Dissolução',
        icone: Building2,
      },
    ],
  },
  // v5.4a - biblioteca de documentos institucionais: original privado, versão pública verificada e aprovação
  // de publicação por outra pessoa (Presidente ou Secretário). Dá acesso: preparar (`documentos`), aprovar
  // (`aprovar_publicacao`) ou baixar originais sigilosos (`documentos_originais`).
  {
    rota: '/documentos',
    rotulo: 'Documentos',
    area: 'associacao',
    descricao: 'Biblioteca de documentos',
    permissao: 'documentos',
    permissoesAlternativas: ['aprovar_publicacao', 'documentos_originais'],
    icone: FolderOpen,
    itens: [
      {
        rota: '/documentos',
        rotulo: 'Biblioteca',
        icone: FolderOpen,
        fim: true,
      },
      {
        rota: '/documentos/novo',
        rotulo: 'Novo documento',
        icone: FileUp,
        permissao: 'documentos',
      },
    ],
  },
  // v5.4a - parcerias e emendas parlamentares: o dinheiro vem do livro-caixa (centro de custo exclusivo) e o site
  // de transparência só mostra o que o Presidente ou o Secretário aprovar. Gerir: `parcerias`; aprovar:
  // `aprovar_publicacao`.
  {
    rota: '/parcerias',
    rotulo: 'Parcerias e emendas',
    area: 'dinheiro',
    descricao: 'Convênios e emendas',
    permissao: 'parcerias',
    permissoesAlternativas: ['aprovar_publicacao'],
    icone: Handshake,
    itens: [
      {
        rota: '/parcerias',
        rotulo: 'Parcerias e emendas',
        icone: Handshake,
        fim: true,
      },
      {
        rota: '/parcerias/nova',
        rotulo: 'Nova parceria',
        icone: CalendarPlus,
        permissao: 'parcerias',
      },
    ],
  },
  {
    rota: '/projetos',
    rotulo: 'Projetos',
    area: 'dinheiro',
    descricao: 'Projetos e as suas equipes',
    permissao: 'projetos',
    icone: FolderKanban,
  },
  {
    rota: '/reserva-espaco',
    rotulo: 'Reserva de Espaço',
    area: 'associacao',
    descricao: 'Reservas dos espaços',
    permissao: 'projetos',
    icone: CalendarCheck,
  },
  {
    rota: '/beneficiarios',
    rotulo: 'Beneficiários',
    area: 'pessoas',
    descricao: 'Famílias e pessoas atendidas',
    permissao: 'projetos',
    icone: HeartHandshake,
  },
  {
    rota: '/eventos',
    rotulo: 'Eventos',
    area: 'associacao',
    descricao: 'Inscrições e vagas',
    permissao: 'projetos',
    icone: PartyPopper,
  },
  {
    rota: '/documentos-emitidos',
    rotulo: 'Documentos emitidos',
    area: 'associacao',
    descricao: 'Documentos que a ASAF emitiu',
    permissao: 'projetos',
    icone: FileCheck,
  },
  {
    rota: '/instituicao',
    rotulo: 'Instituição',
    area: 'administracao',
    descricao: 'Dados da associação e diretoria',
    permissao: 'gerenciar_acesso',
    icone: Building2,
  },
  {
    rota: '/regras',
    rotulo: 'Regras do sistema',
    area: 'administracao',
    descricao: 'Prazos e regras que o sistema segue',
    permissao: 'gerenciar_acesso',
    icone: SlidersHorizontal,
  },
  {
    rota: '/acesso',
    rotulo: 'Níveis e permissões',
    area: 'administracao',
    descricao: 'Quem pode fazer o quê',
    permissao: 'gerenciar_acesso',
    icone: ShieldCheck,
  },
  {
    rota: '/auditoria',
    rotulo: 'Auditoria',
    area: 'administracao',
    descricao: 'Tudo o que foi feito no sistema',
    permissao: 'auditoria',
    icone: ScrollText,
  },
  // v5.1 - atalho para o Directus (CMS do site). Mostrar o cartão é só conveniência: quem
  // protege o conteúdo é o login do próprio Directus (usuário, papel e MFA lá). v5.7g: a permissão
  // é a própria (`editar_site`), que a secretaria/comunicação recebe pela tela Níveis e permissões
  // sem ganhar nenhum poder sobre o acesso do sistema (antes o atalho reaproveitava `gerenciar_acesso`).
  {
    rota: '/editar-site',
    rotulo: 'Editar o site',
    area: 'administracao',
    descricao: 'Notícias e páginas do site',
    permissao: 'editar_site',
    icone: Globe,
    externo: URL_DIRECTUS,
  },
]
