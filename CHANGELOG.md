# O que mudou no sistema da ASAF

Uma linha por mudança, em linguagem de quem usa. O detalhe de cada versão está no `PLANO_PROJETO.md`.

## v9.6x, a publicar: entrada em uso

- Cada conta financeira recebe, uma vez só, o saldo inicial: o dinheiro que ela já tinha quando os lançamentos começaram. Ele não conta como receita nem despesa, e o saldo e o fechamento do mês passam a bater com o extrato do banco.
- O cadastro, a ficha e a planilha de importação aceitam a data de entrada de quem já era associado; a correção fica na Auditoria.
- Ninguém é cobrado por mês anterior à sua entrada, mesmo quando a cobrança de um mês passado é gerada.
- O sistema só cobra a partir de janeiro de 2027: nenhuma contribuição de mês anterior é gerada. O mês é escolhido numa lista, e o início fica em Regras do sistema.
- Na importação, tudo o que impede a gravação aparece antes, com o número da linha na planilha: CPF, nome, data, categoria, quem já está no cadastro e quem se repete.
- E-mail ou telefone que não vale não impede mais o cadastro pela planilha: a pessoa entra sem ele, com um aviso.
- A planilha salva pelo Excel em português chega com os acentos certos; "EFETIVO" e "efetivo" são aceitos.
- A ficha de quem ainda não tem contato nem endereço pode ser salva; o que a pessoa já tem não se apaga.

## v9.6y, ainda não publicada: regras de dinheiro e de eventos (respostas do Presidente de 30/12/2026)

- O ano só se fecha depois de acabar, e o mês, a partir do dia 15 do mês seguinte, para dar tempo às notas atrasadas. As telas dizem a partir de quando, e o dia do mês se muda em Regras do sistema.
- Reserva paga em parte e cancelada: volta o que foi pago, pela regra do prazo, e o que faltava deixa de ser cobrado, também nas parcelas de um acordo. Se foi a ASAF que cancelou, volta tudo e não há taxa.
- Mensalidade ou semestre gerado depois do dia de vencimento do plano vence 10 dias depois de gerado, e a prévia já mostra a data: ninguém nasce em atraso por causa da rotina.
- Quem saiu continua devendo só o que já devia, e a devolução que a ASAF deve a ele não se perde. Do falecido, cobranças e lembretes param na hora, e nenhuma cobrança nova nasce em nome dele, nem a taxa de uma reserva cancelada; nada se apaga, e tudo volta se o falecimento foi lançado por engano.
- Quem pagou uma inscrição, foi para a lista de espera e teve o pagamento desfeito não fica devendo nada.
- No casal em que os dois são associados, cada um paga a sua contribuição, mesmo no plano com cobrança por família.
- A isenção que começa ou acaba no meio do semestre vale só nos meses dela: a cobrança que ainda não venceu muda na hora, e a que já venceu não muda.
- A baixa parcial errada de uma dívida já renegociada pode ser desfeita, com motivo: o valor volta como mais uma parcela do acordo, a vencer em 10 dias.
- Na Visão geral do Financeiro, a parcela vencida de um acordo também conta como em atraso.
- Todo lembrete de pagamento diz para desconsiderar se já pagou, e o alarme da cobrança do mês só apaga quando o cadastro estiver certo e todos cobrados.
- Quando uma rotina automática falha (a cobrança do mês, os lembretes, os prazos ou o fechamento dos eventos), o Financeiro recebe um aviso no sino e o Presidente, um e-mail.
- Só a mensalidade em atraso deixa o associado inadimplente e tira o voto. A dívida de evento, de reserva ou avulsa continua sendo cobrada, sem mexer na situação dele.
- Evento com sessões cobra um valor só: quem se inscreve no evento e nas oficinas dele paga uma vez, e só recebe de volta quando sai de tudo.
- Evento remarcado: quem já estava inscrito e não puder ir na nova data recebe o valor inteiro, e o e-mail da mudança diz isso.
- Ao cancelar pelo painel a inscrição de quem pagou (tudo ou uma parte), quem cuida do evento já pede a devolução, e o Financeiro é avisado e confirma ao pagar. Se foi engano, a inscrição volta e o pedido é desfeito.
- Quando é a ASAF que cancela uma inscrição ou uma reserva, a tela pede o motivo e confirma antes de devolver tudo. Isso só vale até o fim do evento ou da reserva.
- A devolução passa por duas pessoas: quem a pediu, ou quem vai recebê-la, não registra o pagamento; outra pessoa do Financeiro registra.
- O preço de associado nos eventos é só de quem está em dia: quem saiu e quem tem mensalidade em atraso pagam o preço comum.
- Na portaria, quem não pagou a inscrição só entra se a equipe tocar em Liberar a entrada, e isso fica na Auditoria. O certificado só sai depois do pagamento.
- Quem cuida do evento não consegue mais dar isenção de inscrição a si mesmo: outra pessoa da equipe concede.
- Quem saiu da associação sem pagar a inscrição de um evento não entra como se tivesse pago: para continuar, a secretaria cancela e refaz a inscrição.

## v9.6w, ainda não publicada: filtros e rapidez

- Escolher um filtro logo depois do outro não apaga mais o primeiro: Associados, Gráficos dos associados, Atendimentos, Auditoria, Auditoria financeira e Títulos.
- Na Auditoria financeira e em Títulos, digitar na busca e escolher um filtro em seguida mantém os dois.
- A Visão geral do Financeiro e as Contas financeiras abrem mais rápido, mesmo com muitos pedidos de compra e muitas contas. Quem pode aprovar cada compra não mudou.
- Quando duas faixas das Alçadas de Aprovação começam no mesmo valor, vale sempre a que foi cadastrada primeiro (antes a ordem não era garantida).

## v9.6v, ainda não publicada: correções de tela

- Nos Gráficos dos associados, no celular, a barra "Por categoria" volta a mostrar todas as categorias.
- No tema escuro, o calendário, as listas de escolha, o botão de anexar arquivo e as barras de rolagem também ficam escuros, em todas as telas do painel.

## Correção do dinheiro e da cobrança, 31/12/2026

- Cada lançamento entra no exercício do ano da data dele. Na virada do ano, o que termina e o seguinte ficam abertos juntos.
- O mês conferido e fechado na Conciliação não recebe mais lançamento naquela conta. A tela já propõe o último mês encerrado e avisa antes de fechar um mês que ainda não acabou.
- Fechar um exercício agora pede confirmação, com o ano e o que deixa de ser aceito.
- Estornar um lançamento desfaz também o que nasceu dele: a dívida, o crédito, a receita do semestre e o recibo da doação.
- A saída registrada só aceita nota e comprovante enviados, e o mesmo envio repetido não é lançado duas vezes.
- Gerar cobranças diz quem ficou sem cobrança e por quê, e o problema de um plano não impede a cobrança dos outros.
- Quem é readmitido volta a ser cobrado pelo resto do período, sem perder o que já tinha pago; a parcela de uma negociação paga também vira receita.

## Dinheiro dos eventos, 31/12/2026

- Cancelar uma inscrição que não foi paga encerra a cobrança; se a pessoa já pagou, a secretaria vê um aviso com o valor para tratar com a tesouraria.
- Quando o evento é cancelado, as cobranças em aberto são encerradas; se ele voltar, elas voltam.
- A isenção concedida depois da inscrição muda a cobrança que ainda não foi paga, e a tela diz o valor novo.
- Cada pagamento gera no máximo uma devolução; se o pagamento for estornado, a devolução é ajustada ou cancelada junto.
- Na inscrição pelo site, o preço e a isenção de associado não valem: para usá-los, o associado se inscreve pelo painel ou com a secretaria.
- A nova edição de um evento pago já nasce com a cobrança da anterior, e a tela lembra de conferir o preço.
- O percentual padrão de devolução fica em Regras do sistema e só aceita de 0 a 100, com vírgula ou ponto.
- O percentual de devolução de cada espaço também só aceita de 0 a 100.
- Quem sai da lista de espera e ocupa a vaga de um evento pago recebe a cobrança da inscrição nessa hora.
- Devolução que a ASAF ainda não pagou não conta mais como dívida do associado: não tira o voto nem muda a credencial.
- O fechamento do evento conta tudo o que entrou e saiu das inscrições dele, com ou sem centro de custo, e é refeito se a tesouraria registrar algo depois.
- A cobrança da inscrição mostra o número dela, para achar mais rápido.

## Rotinas, lembretes e Pix, 31/12/2026

- O lembrete de vencimento que não saiu no dia é enviado na rodada seguinte, uma vez só, e o texto só diz o que vale para aquela pessoa.
- Quando a conta de e-mail falha, a rotina para e avisa, em vez de seguir como se tivesse enviado.
- Todo dia o sistema confere se a cobrança do mês saiu para todos e avisa quem cuida das rotinas se faltou alguém.
- O código Pix das cobranças e das doações segue à risca o padrão do Banco Central.
- Antes de enviar e-mails, a rotina confere se o link "não quero mais receber" funciona; se não funcionar, nada é enviado.

## v9.6u, 30/12/2026: componentes atualizados e histórico do encarregado

- No histórico do encarregado de dados, o ato que foi trocado por outro aparece como "Substituído", com a etiqueta certa.
- Os componentes do sistema foram para a última versão estável.

## v9.6s, 23/12/2026: segurança de acesso

- Quem recebe acesso entra sempre no nível Associado; outro nível, só quem cuida dos acessos concede.
- Com a senha provisória, a única coisa que se consegue fazer é trocar a senha.
- Ao trocar a senha, as outras sessões abertas daquela conta são encerradas.
- Quem precisa do segundo passo do login só usa o sistema depois de cadastrá-lo, e cada código vale uma vez só.
