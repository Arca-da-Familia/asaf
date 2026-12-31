// v9.3 (plano: "ajuda contextual por módulo, no lugar de manual em PDF que ninguém lê"): o "Como usar esta tela" de cada tela, em linguagem simples.
// Cada texto descreve o que a tela FAZ hoje (conferido no código da tela); tela sem texto aqui não mostra o botão. A chave é o endereço da tela; endereço
// com número (/associados/12) usa a chave com `:id`.
export type AjudaDaTela = {
  /** para que a tela serve, numa frase */
  paraQue: string
  /** os primeiros passos, na ordem */
  passos: string[]
  /** o que merece cuidado (opcional) */
  atencao?: string
}

export const AJUDA: Record<string, AjudaDaTela> = {
  '/': {
    paraQue:
      'A página de entrada: os seus avisos e os módulos que o seu nível de acesso libera.',
    passos: [
      'Em "Mural de avisos", clique no título para ler; "Pede a sua confirmação" marca o aviso que espera a sua confirmação.',
      '"Todos os meus avisos" abre a lista completa.',
      'Em "Módulos", clique no cartão do módulo que quer usar.',
    ],
  },
  '/associados': {
    paraQue:
      'O cadastro dos associados: categoria, situação e acesso ao painel.',
    passos: [
      'Busque por nome, CPF, e-mail, telefone ou matrícula e use os filtros "Situação" e "Categoria".',
      'Clique no nome ou em "Ver / editar" para abrir a ficha.',
      'Quem ainda não entra no painel tem o botão "Conceder acesso".',
      '"Novo associado" cadastra uma pessoa; "Importar em lote" traz várias de uma vez.',
    ],
    atencao:
      'Na lista o CPF fica escondido; o completo só aparece na ficha, em "Mostrar o CPF", para quem tem permissão.',
  },
  '/associados/novo': {
    paraQue:
      'Cadastro completo de um novo associado: dados pessoais e endereço.',
    passos: [
      'Preencha os campos com asterisco: "Nome completo", "CPF", "E-mail", "Telefone (WhatsApp)" e "Categoria".',
      'Em "Endereço", preencha "CEP", "Logradouro", "Número", "Bairro", "Cidade" e "Estado (UF)".',
      'Clique em "Cadastrar associado"; a tela volta para a lista.',
    ],
    atencao:
      'Se já existir um cadastro parecido, o sistema recusa; só quem tem a permissão para isso vê "Cadastrar mesmo assim (confirmo que é outra pessoa)".',
  },
  '/minha-carteirinha': {
    paraQue:
      'A sua credencial de associado: o cartão com a foto, o nome, a matrícula e o QR que mostra a quem confere a sua situação de agora.',
    passos: [
      'No celular, mostre a frente e toque em "Mostrar o QR" para quem vai conferir; "Ver a frente" volta.',
      '"Imprimir a carteirinha" leva o cartão (frente e verso) para o papel; o QR impresso não vence.',
      'Algum dado errado? Use "Abrir Meu perfil" ou fale com a secretaria.',
    ],
    atencao:
      'Se perder o cartão, peça à secretaria para emitir outro: o QR do antigo deixa de valer na hora.',
  },
  '/associados/credenciais': {
    paraQue:
      'A credencial de cada associado: ver quem falta imprimir, imprimir várias de uma vez numa folha A4 e emitir outra para quem perdeu o cartão.',
    passos: [
      'Use "Falta imprimir", "Impressas" ou "Emitidas de novo" para ver só uma parte, e "Procurar" para achar pelo nome ou pela matrícula.',
      'Marque quem imprimir e clique em "Imprimir as marcadas (folha A4)": a folha abre numa segunda aba; lá, confira e clique em "Imprimir" (ou salve em PDF).',
      'Cartão com foto ou matrícula faltando só sai com uma justificativa, que fica na Auditoria.',
      '"Emitir outra" é para quem perdeu o cartão: o QR do antigo deixa de valer na hora.',
    ],
    atencao:
      'Na janela da impressora, deixe a escala em 100% (tamanho real) para os cartões saírem no tamanho de cartão de banco.',
  },
  '/associados/credenciais/criador': {
    paraQue:
      'O desenho da credencial de todos os associados (a folha A4 e a impressão da Minha carteirinha, e a cor do cabeçalho dela no celular).',
    passos: [
      'No alto está o modelo em uso agora. "Editar uma cópia" abre o editor com ele, sem mudar nada até você escolher.',
      'Em "Modelos guardados": "Usar para todos" troca o desenho de todas as credenciais (o QR de cada uma não muda), "Editar" abre o editor e "Apagar" tira da lista.',
      'Em "Começar de um modelo pronto", escolha faixa no alto, faixa do lado ou foto no centro.',
    ],
    atencao:
      'O modelo em uso não se altera nem se apaga: guarde uma cópia, ajuste e use-a para todos. O anterior fica guardado.',
  },
  '/associados/credenciais/criador/novo': {
    paraQue:
      'Montar o desenho da credencial: onde fica cada parte (faixa, logo, foto, nome, matrícula, categoria, "associado desde", QR e textos), o tamanho e a cor.',
    passos: [
      'Arraste cada parte para onde quiser; o quadradinho no canto da parte escolhida muda o tamanho. As linhas azuis aparecem quando a parte se alinha com o centro, a borda ou outra parte.',
      'Pelo teclado ou pelo leitor de tela: escolha a parte na lista "Partes do cartão", embaixo do cartão, e use as setas (Shift move mais). A lista também ajuda a pegar as partes miúdas no celular. No painel da parte, os números ajustam lugar, tamanho, letra e cor.',
      '"Cores prontas da faixa" troca a cor das faixas e a letra que fica em cima delas; "Acrescentar parte" põe um texto, uma faixa ou um dado que falta.',
      '"Guardar" guarda o modelo sem mudar nada nas credenciais; "Guardar e usar para todos" passa a valer para todas (o QR de cada uma não muda).',
    ],
    atencao:
      'O QR precisa de pelo menos 18 mm e nada por cima, e toda letra precisa de contraste com o que fica atrás: enquanto houver aviso, o "Guardar" fica travado.',
  },
  '/associados/credenciais/criador/:id': {
    paraQue:
      'Montar o desenho da credencial: onde fica cada parte (faixa, logo, foto, nome, matrícula, categoria, "associado desde", QR e textos), o tamanho e a cor.',
    passos: [
      'Arraste cada parte para onde quiser; o quadradinho no canto da parte escolhida muda o tamanho. As linhas azuis aparecem quando a parte se alinha com o centro, a borda ou outra parte.',
      'Pelo teclado ou pelo leitor de tela: escolha a parte na lista "Partes do cartão", embaixo do cartão, e use as setas (Shift move mais). A lista também ajuda a pegar as partes miúdas no celular. No painel da parte, os números ajustam lugar, tamanho, letra e cor.',
      '"Cores prontas da faixa" troca a cor das faixas e a letra que fica em cima delas; "Acrescentar parte" põe um texto, uma faixa ou um dado que falta.',
      '"Guardar" guarda o modelo sem mudar nada nas credenciais; "Guardar e usar para todos" passa a valer para todas (o QR de cada uma não muda).',
    ],
    atencao:
      'O QR precisa de pelo menos 18 mm e nada por cima, e toda letra precisa de contraste com o que fica atrás: enquanto houver aviso, o "Guardar" fica travado.',
  },
  '/associados/graficos': {
    paraQue:
      'O retrato do quadro de associados: quantos são, quantos estão em dia, quem entrou e saiu, a idade, a categoria e a filiação. Só números, sem nome de ninguém.',
    passos: [
      'Use "Período", "Situação", "Categoria" e "Bairro" para olhar só uma parte do quadro; todos os números e gráficos mudam juntos.',
      'Em "Por situação" ou "Por categoria", clique numa linha para abrir a lista dessas pessoas.',
      '"Ver em tabela" mostra os números de cada gráfico; "Imprimir" leva o painel para o papel.',
      'Em "Personalizar", marque o que aparece e mude a ordem; "Guardar para mim" deixa assim sempre que você abrir, "Usar só desta vez" vale até sair da tela e "Voltar ao painel padrão" desfaz.',
    ],
    atencao:
      'O que você guarda em "Personalizar" fica só neste navegador: em outro computador ou celular o painel abre no padrão.',
  },
  '/associados/propostas': {
    paraQue:
      'Os pedidos de quem quer virar associado: conferir a documentação e aprovar ou recusar.',
    passos: [
      'Use "Situação da proposta" para ver só um tipo de pedido.',
      'Conferidos os papéis, clique em "Marcar documentação conferida".',
      'Depois, em "Aprovar e efetivar", escolha a "Categoria" e clique em "Efetivar associado" (cria o cadastro e a matrícula).',
      'Para negar, use "Recusar proposta", escreva o "Motivo da recusa" e clique em "Confirmar recusa".',
    ],
    atencao:
      '"Aprovar e efetivar" só é liberado quando há o número de sócios propondo que o Estatuto pede (veja "Sócios que propõem").',
  },
  '/financeiro': {
    paraQue: 'O retrato do dia no Financeiro e o que precisa de você.',
    passos: [
      'O quadro verde mostra o saldo de cada conta hoje e, embaixo, as receitas e as despesas do mês escolhido nas setas "Mês anterior" e "Próximo mês".',
      'Os lugares mudam sozinhos: primeiro o que está em atraso (faixa vermelha), depois o que precisa de você (faixa amarela) e, no que sobrar, as telas que você mais abriu nos últimos 30 dias (faixa verde). Clique no lugar para fazer o que ele pede: "Ver quem", "Dar baixa", "Conferir", "Abrir"…',
      '"Aprovar" abre a janela com cada compra que espera a sua assinatura: confira o valor, o fornecedor, a regra da alçada e quem já assinou, e só então clique em "Aprovar este pedido".',
      '"Registrar saída" lança uma despesa já paga; "Novo título" abre o formulário de uma conta a pagar ou a receber. "Próximos vencimentos em aberto" mostra o que vence a partir de hoje.',
    ],
    atencao:
      'No menu do módulo, "Seus mais usados" e o número ao lado de Compras, Doações, Reembolsos e Conciliação bancária mudam com o uso e com o que está esperando alguém.',
  },
  '/financeiro/titulos': {
    paraQue:
      'Todos os títulos, a pagar e a receber, mês a mês, e a baixa de cada um (o registro de que foi pago ou recebido).',
    passos: [
      'No alto, escolha "Entradas", "Saídas" ou "Todos" e o mês nas setas (começa no mês atual); "Todo o período" mostra todos os meses.',
      'Filtre por situação, tipo, categoria ou busca (no celular, em "Procurar e filtrar", no começo da tela). "Em atraso" marca o que venceu e não foi pago.',
      'Clique na descrição para abrir a página do título: de onde ele veio, as baixas, a nota fiscal e a situação na Auditoria do Conselho Fiscal.',
      'Num título em aberto, "Baixar" abre a janela da baixa; termine em "Confirmar baixa". "Novo título" abre a página de uma conta nova.',
      'A cobrança de um evento traz o número da inscrição. Quem desiste pelo link, depois de pagar, gera a devolução a pagar, na parte que a regra do evento manda.',
    ],
    atencao:
      'Com o menu verde fechado ou numa tela larga, a lista fica à esquerda e o título escolhido aparece ao lado. No celular, cada título é um cartão com "Dar baixa".',
  },
  '/financeiro/entradas': {
    paraQue:
      'As entradas (títulos a receber): mensalidades, doações e taxas, mês a mês.',
    passos: [
      'Escolha o mês nas setas ou "Todo o período" e filtre por situação, categoria ou busca.',
      '"Pix" mostra o QR e o código "copia e cola", com o botão "Copiar código Pix", para mandar a quem vai pagar. O Pix não dá baixa sozinho: quando o dinheiro entrar, dê a baixa.',
      'Quando o dinheiro entrar, clique em "Baixar" (no celular, "Dar baixa") e termine em "Confirmar baixa".',
      '"Novo título" lança uma entrada nova; se o dinheiro já entrou, marque "Sim, já entrou" e o sistema lança e dá a baixa de uma vez.',
    ],
    atencao:
      'Se o valor pago passar do saldo, a sobra vira crédito do associado e a janela pede a conta onde registrá-la. Quando o associado tem crédito, a janela mostra "Usar crédito": escolha o crédito e a conta e termine em "Aplicar crédito".',
  },
  '/financeiro/saidas': {
    paraQue:
      'As saídas (títulos a pagar): despesas, compras e reembolsos, mês a mês.',
    passos: [
      'Escolha o mês nas setas ou "Todo o período" e filtre por situação, categoria ou busca.',
      'Para uma despesa que já foi paga, use "Registrar saída (já paga)".',
      '"Novo título" lança uma conta a pagar; quando pagar, use "Baixar" e "Confirmar baixa".',
      '"Ver nota fiscal" abre a nota anexada ao título pago.',
    ],
    atencao:
      'A baixa de uma saída pede o comprovante do pagamento; sem ele, o sistema recusa.',
  },
  '/financeiro/titulos/:id': {
    paraQue:
      'Tudo sobre um título: valor, vencimento, quem paga ou recebe, a categoria e de onde ele veio.',
    passos: [
      'Em "Origem", veja de onde o título veio: a mensalidade e o mês, a parcela de uma negociação, uma compra, um reembolso, uma conta fixa ou um evento.',
      'Se falta a nota fiscal, anexe o PDF ou a foto, confira e clique em "Guardar a nota fiscal". Depois de guardada, ela não pode ser trocada por aqui. Se o Conselho Fiscal já aprovou o título, um conselheiro precisa reabrir a auditoria dele antes.',
      'Em "Histórico deste título", veja quando ele foi lançado e por quem, se passou do vencimento, as baixas e os estornos.',
      'Em "Baixas", cada pagamento aparece com a forma, a data, a conta e o comprovante.',
      'Se o título está em aberto, "Dar baixa" registra o pagamento; em entradas, "Ver Pix" mostra o código.',
      'Embaixo, a situação na Auditoria do Conselho Fiscal e as perguntas do Conselho sobre este título.',
    ],
  },
  '/financeiro/titulos/:id/baixa': {
    paraQue:
      'Registrar que um título foi pago ou recebido (a baixa), no celular.',
    passos: [
      'Confira o valor (começa com o que falta pagar) e escolha a forma de pagamento e a conta de onde saiu ou para onde foi o dinheiro.',
      'Data vazia é hoje; data no futuro não é aceita. Anexe o comprovante quando a tela pedir; se escolheu o arquivo errado, clique em "Tirar".',
      'Termine em "Confirmar baixa": a tela volta para a página do título.',
    ],
    atencao:
      'O botão trava enquanto o sistema registra: um segundo toque não lança a baixa duas vezes.',
  },
  '/financeiro/titulos/novo': {
    paraQue:
      'Lançar uma conta nova, a receber ou a pagar. Se o dinheiro já entrou ou saiu, tudo de uma vez.',
    passos: [
      'Escolha "A receber" ou "A pagar", escreva a "Descrição" e escolha a "Categoria".',
      'Preencha "Valor (R$)", "Vencimento" e, se houver, de quem (um associado ou um fornecedor).',
      'Em "Já foi recebido?" ou "Já foi pago?", "Não, vai vencer" deixa o título em aberto; "Sim" pede a data, a forma de pagamento e a conta, e o sistema lança e dá a baixa juntos.',
      'No celular, a página vai passo a passo: "Continuar" passa para o próximo.',
    ],
    atencao:
      'Uma saída já paga segue as regras do Registrar saída: nota fiscal e comprovante obrigatórios, e a que for lançada muitos dias depois do pagamento fica marcada como lançamento tardio.',
  },
  '/financeiro/registrar-saida': {
    paraQue:
      'Registrar uma saída que já aconteceu (por exemplo, um Pix feito no banco). Aqui não há fila de aprovação: é só o registro.',
    passos: [
      'Escolha a "Categoria da saída", escreva a "Descrição" e diga em "Quem recebeu" se foi um fornecedor ou um associado (reembolso).',
      'Preencha "Valor (R$)", "Forma de pagamento", "Data da despesa", "Data do pagamento" e "De onde saiu o dinheiro".',
      'Anexe a "Nota fiscal" e o "Comprovante do pagamento" (os dois são obrigatórios) e clique em "Registrar saída".',
    ],
    atencao:
      'Saída lançada muitos dias depois do pagamento fica marcada como lançamento tardio para o Conselho Fiscal.',
  },
  '/financeiro/conciliacao': {
    paraQue:
      'Comparar o extrato do banco com os títulos em aberto e fechar o mês conferido.',
    passos: [
      'Escolha o arquivo do extrato (.ofx ou .csv) no campo do alto.',
      'Para cada movimento, a tela sugere o título que corresponde; a baixa é feita na tela Títulos.',
      'Em "Fechamento mensal", informe o mês, a conta financeira e o "Saldo do extrato (R$)" e clique em "Fechar mês".',
    ],
    atencao:
      'Se o saldo do extrato não bater com o saldo calculado pelo sistema, o fechamento é recusado. Feche só o mês que já acabou: fechado, a conta não recebe mais lançamento com data até o fim dele.',
  },
  '/financeiro/gerar-cobrancas': {
    paraQue:
      'Gerar de uma vez as contribuições de um mês, sempre com uma prévia antes de confirmar: quem paga mensal é cobrado todo mês; quem paga semestral, em janeiro (janeiro a junho) e em julho (julho a dezembro).',
    passos: [
      'Preencha "Competência (AAAA-MM)", por exemplo 2026-10, e clique em "Ver prévia".',
      'Confira quantas cobranças serão geradas, o total, as já existentes e os isentos; no semestral, a linha mostra o período cobrado. Se estiver certo, clique em "Confirmar geração".',
      'Se aparecer "Atenção: nem todos foram cobrados", leia o motivo (por exemplo, a categoria não tem o plano semestral) e veja em "Quem ficou sem cobrança".',
      'Para quem paga vários meses adiantado com desconto, use "Gerar cobrança em bloco", com o associado, o plano e o mês-gatilho.',
    ],
    atencao:
      'Gerar o mesmo mês de novo não duplica: quem já tem cobrança naquela competência fica de fora. Quem passa a semestral no meio do semestre paga só o resto dele.',
  },
  '/financeiro/compras': {
    paraQue:
      'O caminho de uma compra: o pedido, a aprovação pela alçada e o pagamento, num quadro com o que espera assinatura, o que foi aprovado e o que foi reprovado no mês.',
    passos: [
      'Em "Nova solicitação", informe o que comprar, o valor estimado, a conta contábil e, se quiser, o fornecedor e o porquê; termine em "Criar solicitação".',
      'O cartão diz o que falta. Em "Abrir" ficam a regra da alçada, quem já assinou, quem falta e as cotações (registre cada uma em "Adicionar cotação").',
      'Quem pode assinar vê "Aprovar" no cartão; para negar, "Reprovar", com o motivo, e "Confirmar reprovação".',
      'Os filtros mostram quem pediu, a faixa de valor ou só o que espera a sua assinatura. Os outros meses ficam em "Arquivadas".',
      'No celular a tela abre no que espera a sua assinatura; "Ver todos os pedidos" mostra o quadro.',
    ],
    atencao:
      'Quem solicita nunca aprova a própria compra: se a sua assinatura faz falta para concluir, a tela avisa para outra pessoa fazer o pedido. O pedido de um mês anterior que ainda espera assinatura continua aparecendo, na faixa amarela, até ser decidido.',
  },
  '/financeiro/reembolso-despesa': {
    paraQue:
      'O reembolso de despesa que um voluntário ou dirigente pagou do próprio bolso, com comprovante e aprovação.',
    passos: [
      'Clique em "Solicitar reembolso" e informe o associado que vai receber, o valor, a descrição e a conta contábil.',
      'Anexe o comprovante (obrigatório) e clique em "Solicitar reembolso".',
      'Num pedido "Solicitado", outra pessoa clica em "Aprovar", ou em "Reprovar", com o motivo, e em "Confirmar".',
    ],
    atencao:
      'Nem quem pediu o reembolso nem quem vai recebê-lo podem aprová-lo ou reprová-lo.',
  },
  '/financeiro/relatorios': {
    paraQue:
      'Os relatórios do Financeiro, um por aba: balancete, receitas e despesas, inadimplência, extrato por conta, por projeto, padrões suspeitos e prestação de contas.',
    passos: [
      'Clique na aba do relatório que quer ver.',
      'Em "Balancete", "Receitas x despesas" e "Por projeto", ajuste o período em "De" e "Até".',
      'Em "Receitas x despesas", "Ver por centro de custo" troca o agrupamento.',
      'Em "Prestação de contas", informe o "Ano do exercício" e clique em "Gerar nova versão"; "Ver" abre cada versão.',
    ],
    atencao:
      'Quem só audita (Conselho Fiscal) lê as versões da prestação de contas, mas não gera uma nova.',
  },
  '/financeiro/orcamento': {
    paraQue:
      'O orçamento anual aprovado em assembleia (realizado x previsto), o fluxo de caixa projetado e a reserva de contingência.',
    passos: [
      'Em "Novo orçamento", informe o ano, o valor previsto, a conta contábil e a deliberação da assembleia que aprovou; termine em "Cadastrar orçamento".',
      'Cada linha compara o realizado com o previsto: "Dentro do previsto", "Estourado", "Meta atingida" ou "Abaixo do previsto".',
      '"Fluxo de caixa projetado" mostra, mês a mês, entradas, saídas e o saldo projetado.',
      '"Nova reserva" marca uma conta financeira como reserva, com a regra de uso e, se quiser, um valor mínimo.',
    ],
    atencao:
      'Todo orçamento precisa estar ligado à deliberação da assembleia que o aprovou.',
  },
  '/financeiro/conselho-fiscal': {
    paraQue:
      'A tela do Conselho Fiscal: leitura completa dos títulos e do razão contábil, pareceres e questionamentos à tesouraria.',
    passos: [
      'Em "Títulos financeiros (leitura irrestrita)", busque pela descrição ou filtre pela situação.',
      'Para perguntar sobre um título, clique em "Ver questionamentos", depois em "Questionar" e em "Enviar questionamento"; a tesouraria responde ali mesmo.',
      'Em "Pareceres sobre prestação de contas", "Emitir parecer" registra o parecer do ano: Favorável, Com ressalva ou Contrário.',
    ],
    atencao:
      'Toda consulta nesta tela fica registrada na Auditoria: o Conselho lê tudo, mas deixa rastro de quem viu o quê.',
  },
  '/governanca': {
    paraQue:
      'A lista das assembleias: convocação, condução da sessão e habilitação dos associados.',
    passos: [
      'Cada linha mostra o tipo, a ordem do dia, a 1ª convocação e o status; use "Filtrar…" para achar uma.',
      'Clique no tipo da assembleia para abrir os detalhes.',
      '"Nova assembleia" cadastra uma assembleia; "Petições de convocação" reúne os pedidos de convocação feitos por um quinto dos associados ativos.',
    ],
  },
  '/governanca/mandatos': {
    paraQue:
      'Quem ocupa cada cargo nos órgãos da associação: posse, encerramento e conflito de interesse.',
    passos: [
      '"Mandatos vencendo" mostra os mandatos que terminam no prazo escolhido (de 30 a 365 dias).',
      'Para dar posse, use "Registrar mandato" com associado, órgão, cargo e "Data de início"; "Data de fim previsto (opcional)" em branco usa a duração padrão do mandato.',
      'Na primeira vez, com nenhum cargo registrado, siga a ordem: os Vice-Presidentes, os Tesoureiros e o Conselho Fiscal; por último o 1º Secretário, já com acesso ao sistema, que registra o Presidente e o 2º Secretário.',
      '"Encerrar mandato" pede o motivo (Renúncia, Destituição ou Impedimento temporário) e "Confirmar encerramento".',
      'O mandato do Presidente só se encerra com quem assume no mesmo ato: um Vice-Presidente, interinamente, ou o novo Presidente eleito.',
      '"Declarar conflito" registra um conflito de interesse; "Encerrar" o encerra.',
    ],
    atencao:
      'Só o Presidente e o 1º Secretário em exercício registram e encerram mandatos (o 2º Secretário, quando não há 1º em exercício), e ninguém registra o próprio. Quem fica sem nenhum mandato tem a foto do site apagada; se voltar a ter mandato, é preciso enviar a foto de novo.',
  },
  '/projetos': {
    paraQue:
      'Os projetos da associação, cada um com cronograma, equipe, voluntariado, beneficiários, indicadores, orçamento e encerramento formal.',
    passos: [
      '"Novo projeto" pede nome, foco, tipo, datas, responsável, centro de custo, público-alvo, descrição e quem pode ver; termine em "Criar projeto".',
      'Clique num projeto para abri-lo; com a lista grande, use "Procurar projeto" (nome ou número).',
      'No projeto aberto, troque a situação na caixa junto ao nome e use "Editar projeto" para corrigir os dados.',
      'No fim, "Gerar nova versão" em "Encerramento formal (relatório final)" cria o relatório final.',
    ],
    atencao:
      'Projeto "Pública (site institucional)" leva nome, descrição e público-alvo ao site: não escreva telefone, e-mail nem documento de pessoas.',
  },
  '/eventos': {
    paraQue:
      'Os eventos da associação: programação, inscritos, cobrança, presença e certificado. O mesmo cadastro é lido pelo site.',
    passos: [
      '"Novo evento" pede título, categoria, quem pode ver, local, responsável, vagas e descrição; termine em "Criar evento".',
      'Clique num evento para abri-lo; com a lista grande, use "Procurar evento" (título ou número).',
      'O evento aberto tem as abas "Programação", "Inscritos", "Cobrança" e "Presença e certificado"; "Editar evento" corrige os dados.',
      'Em "Presença e certificado", "Gerar link da portaria" cria o link de check-in, que abre no celular sem entrar no painel.',
      'Em "Cobrança", "Conceder isenção" vale também para quem já está inscrito e ainda não pagou: a cobrança muda na hora, e a tela diz o valor novo.',
      '"Criar nova edição" leva a cobrança, os preços por categoria e a regra de devolução, sem a promoção: confira o preço antes de divulgar.',
    ],
    atencao:
      'Cancelar a inscrição de quem não pagou encerra a cobrança. Quem já pagou aparece com um aviso e o valor: a devolução é tratada com a tesouraria.',
  },
  '/comunicacao': {
    paraQue:
      'Os avisos publicados no mural do painel e quem recebeu, leu e confirmou cada um.',
    passos: [
      '"Novo aviso" publica um aviso no mural de um grupo.',
      'Use "Buscar pelo título" e "Situação" (No mural, Vencido, Retirado) para achar um aviso.',
      'A tabela mostra para quem foi e quantos receberam, leram e confirmaram; clique no título para ver quem leu e confirmou.',
    ],
  },
  '/privacidade': {
    paraQue:
      'Quem responde pelos dados pessoais da associação (o encarregado, pela LGPD), o substituto e o ato de designação assinado.',
    passos: [
      '"Hoje, pelos mandatos" mostra o encarregado (o Presidente) e o substituto, vindos dos mandatos de Governança; "O que falta" lista as pendências.',
      'Clique em "Gerar o ato de designação" e depois em "Abrir o PDF para imprimir".',
      'Colha as assinaturas, escolha o arquivo em "Cópia assinada (PDF, JPG ou PNG)" e clique em "Registrar a assinatura".',
      'Com o ato valendo, use "Ver o texto em PDF" ou "Baixar a cópia assinada"; os anteriores ficam em "Histórico dos atos".',
    ],
    atencao:
      'O ato só vale depois que a cópia assinada é registrada, e só o Presidente gera o ato e registra a assinatura.',
  },
  '/acesso': {
    paraQue: 'Os níveis de acesso do painel e as permissões de cada um.',
    passos: [
      'Marque ou desmarque a caixinha no cruzamento do nível com a permissão: vale na hora, sem botão de salvar.',
      'No celular, escolha o nível em "Nível" e marque as permissões dele.',
      '"Ver como" mostra o painel como aquele nível vê, só para leitura; "Encerrar", na faixa do alto, volta ao seu acesso.',
      '"Novo nível de acesso" cria um nível novo.',
    ],
    atencao:
      'Nível marcado com "Segundo passo" exige o segundo passo de segurança de quem o tem.',
  },
  '/auditoria': {
    paraQue:
      'O registro de quem mudou o quê e quando. É só leitura: nada pode ser apagado por aqui.',
    passos: [
      'Filtre por "Nº do usuário", "Assunto", "O que aconteceu" e pelo período em "Desde" e "Até".',
      'Cada linha mostra quando, o usuário, o que aconteceu, o assunto, o número do registro e o endereço de rede de onde veio.',
    ],
  },
  '/atendimentos': {
    paraQue:
      'Aqui chega o que as pessoas mandam pelo site: contato, pedido de informação sobre recursos públicos, pedido sobre os próprios dados e oferta de voluntariado. Cada pedido tem um número de protocolo e um prazo.',
    passos: [
      'Os quadros do alto mostram quantos pedidos estão novos, em atendimento, vencidos e perto de vencer.',
      'Use "Buscar atendimento" (nome, e-mail ou protocolo) e os filtros de tipo e situação para achar um pedido.',
      'Abra o pedido e clique em "Assumir" para dizer que é você quem cuida dele.',
      'Escreva a resposta em "Responder"; quando não houver mais nada a fazer, use "Encerrar", com o motivo.',
    ],
    atencao:
      'Pedido sobre os próprios dados (LGPD) tem prazo de até 15 dias e, antes de responder, é preciso validar a identidade de quem pediu.',
  },
  '/financeiro/fornecedores': {
    paraQue:
      'O cadastro das empresas e pessoas de quem a associação compra, usado nos títulos a pagar e nas compras.',
    passos: [
      'Para achar um fornecedor, use "Procurar fornecedor" (razão social ou CNPJ).',
      'Para cadastrar, clique em "Novo fornecedor" e preencha razão social, CNPJ, categoria e telefone.',
      '"Validar situação" consulta a situação do CNPJ nos dados públicos da Receita Federal.',
      'Em "Dados bancários" fica o histórico da conta para pagamento: a troca só vale depois que outra pessoa aprova.',
    ],
    atencao:
      'Quem pediu a troca de dados bancários nunca pode aprová-la: é a proteção contra o golpe mais comum em organizações.',
  },
  '/financeiro/alcadas-aprovacao': {
    paraQue:
      'Quem pode aprovar cada compra, conforme o valor (as faixas), e as delegações temporárias (por exemplo, nas férias de quem aprova).',
    passos: [
      'A régua mostra as faixas que valem hoje, do menor valor para o maior, e avisa quando um valor fica sem quem aprove.',
      'Para criar uma faixa, clique em "Nova alçada", informe os valores, marque os cargos que podem aprovar e, se for o caso, a dupla assinatura.',
      '"Editar" muda a faixa (no celular, toque no cartão) e também é onde ela pode ser inativada; a inativada fica em "Faixas inativas", de onde pode ser reativada.',
      'Em "Delegações temporárias", registre quem aprova no lugar de quem, até quando e por quê: vale até o fim do último dia. Ela não serve para a compra que quem delegou pediu nem para a de um fornecedor com quem ele tem conflito de interesse declarado, e, na dupla assinatura, quem delega e quem recebe contam como uma pessoa só.',
    ],
  },
  '/financeiro/planos-contribuicao': {
    paraQue:
      'As contribuições por categoria de associado (mensal e semestral), as isenções e a campanha de desconto para quem paga vários meses de uma vez.',
    passos: [
      'Na aba "Planos", veja o valor de cada plano e quando ele é cobrado; "Reajustar" cria um valor novo a partir de uma data (o anterior fica no histórico).',
      'Plano semestral pede a "Conta de receita a reconhecer (Passivo)": o valor do semestre entra nela e vira receita mês a mês.',
      'Cada categoria tem um plano ativo por forma de pagamento: para trocar, "Desativar" o atual e cadastrar o novo (nada é apagado).',
      'Na aba "Isenções", registre o desconto de um associado, com o motivo e o período.',
      'Na aba "Desconto por pagamento antecipado", fica a campanha decidida em assembleia.',
    ],
  },
  '/financeiro/centros-custo': {
    paraQue:
      'Os centros de custo agrupam receitas e despesas por projeto, evento ou área, para saber quanto cada um custou.',
    passos: [
      'Use "Procurar centro de custo" (código ou nome) para achar um centro.',
      '"Novo centro de custo" cria um, opcionalmente ligado a um projeto ou a um evento.',
      '"Marcar como destinação restrita" serve para doação com finalidade específica: o saldo só pode ser usado nela.',
      'Na aba "Remanejamentos de destinação" fica o registro formal de quando um saldo restrito muda de finalidade.',
    ],
  },
  '/financeiro/contas-financeiras': {
    paraQue:
      'O caixa, as contas no banco e as aplicações. O saldo de cada uma é sempre a soma do que foi lançado nela.',
    passos: [
      'Use "Procurar conta financeira" (código ou nome) para achar uma conta.',
      '"Nova conta financeira" liga uma conta do plano de contas (do tipo Ativo) a um caixa, conta corrente ou aplicação.',
    ],
  },
  '/documentos': {
    paraQue:
      'O arquivo da associação: estatuto, atas, balanços, certidões e termos. O original fica guardado em área privada; ao site só vai a versão pública, aprovada por outra pessoa.',
    passos: [
      'Na aba "Biblioteca", cada tipo mostra os primeiros documentos; "Ver todos" abre a lista inteira daquele tipo.',
      'Use "Buscar" e os filtros (tipo, ano, situação, classificação) para achar um documento.',
      '"Novo documento" cadastra um documento novo.',
      'As abas "Contas do exercício" e "Relatório anual" preparam o que vai para o site de transparência.',
    ],
  },
}

/** A ajuda da tela no endereço `caminho`: a da chave exata ou, para endereço com número, a da chave com `:id`. */
export function ajudaDaTela(caminho: string): AjudaDaTela | undefined {
  const limpo = caminho.replace(/\/+$/, '') || '/'
  return AJUDA[limpo] ?? AJUDA[limpo.replace(/\/\d+(?=\/|$)/g, '/:id')]
}
