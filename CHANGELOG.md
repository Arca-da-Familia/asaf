# O que mudou no sistema da ASAF

Uma linha por mudança, em linguagem de quem usa. O detalhe de cada versão está no `PLANO_PROJETO.md`.

## v9.6f (ainda não publicada): Compras e Alçadas de aprovação

- Compras virou um quadro do mês com três colunas: o que espera assinatura, o que foi aprovado e o que foi reprovado. Cada pedido diz o que falta, e o botão "Aprovar" só aparece para quem pode assinar.
- Um pedido de mês anterior que ainda espera assinatura continua aparecendo, numa faixa amarela, até ser decidido.
- No celular, Compras abre no que espera a sua assinatura, com "Reprovar" e "Aprovar" no próprio cartão.
- Quem pede, quem assina e quem delega uma compra aparecem com nome e cargo.
- As alçadas aparecem numa régua de valores, da menor para a maior faixa, que avisa quando um valor fica sem quem aprove. Agora dá para editar uma faixa.
- A delegação de aprovação vale o dia inteiro: do começo do primeiro dia ao fim do último, no horário de Belém.
- Quem pede uma compra não a aprova, nem por meio de quem recebeu a delegação dele.
- As duas assinaturas de uma compra são de pessoas diferentes: quem delega e quem recebe a delegação contam como uma só.
- O conflito de interesse vale também para a delegação: quem recebe não aprova a compra de um fornecedor com quem a pessoa que delegou declarou conflito.
- Quem vai pedir uma compra é avisado, antes de enviar, quando a assinatura dele faz falta para concluir a aprovação (nas faixas de duas assinaturas e nas de uma só) e o pedido deve ser feito por outra pessoa. O pedido já feito mostra o mesmo motivo.
- O saldo de um centro de custo com destinação restrita é respeitado também quando duas compras, dois remanejamentos ou uma compra e um remanejamento são feitos ao mesmo tempo.
- Quem não tem nome cadastrado aparece como "Usuário sem nome cadastrado" em Compras e na Visão geral do Financeiro.
- Se a faixa muda e o pedido já tem a assinatura que precisa, quem pode aprovar conclui, sem assinar de novo.
- Duas pessoas decidindo a mesma compra ao mesmo tempo: vale a primeira decisão, e a outra pessoa é avisada.
- Ao escrever uma faixa de alçada, a tela avisa se ela repete valores de outra, ou se pede duas assinaturas com um cargo só marcado.
- Valor maior do que o sistema guarda é recusado com a explicação.
- A caixa de busca de Compras acompanha o endereço da tela, inclusive ao voltar e avançar.
- Em todas as telas: o título com descrição comprida quebra em duas linhas, e os botões do alto continuam ao lado dele no computador e no tablet.

## v9.6d, ainda não publicada: Títulos do Financeiro

- Entradas, Saídas e Todos ficam numa tela só, mês a mês, com as setas; "Todo o período" mostra todos os meses.
- Cada título tem a sua página: de onde ele veio, o histórico, as baixas, a nota fiscal e a situação na Auditoria do Conselho Fiscal.
- A nota fiscal pode ser anexada a um título já lançado, e "Lançado por" mostra o nome e o cargo da pessoa.
- O título que o Conselho Fiscal já aprovou só recebe a nota fiscal depois que um conselheiro reabrir a auditoria dele, como já era no estorno.
- O arquivo vazio, ou que não é PDF, JPG nem PNG de verdade, é recusado na hora do envio, em todos os comprovantes do Financeiro.
- No celular, cada título é um cartão com "Dar baixa", e "Procurar e filtrar" fica no começo da tela.
- O cartão do título pago em parte diz quanto ainda falta.
- No novo título pelo celular, a pergunta "Já foi recebido?" (ou "Já foi pago?") vem sem resposta marcada, e só depois dela o título é criado.
- A baixa abre numa janela (no celular, numa tela própria) com o Pix e o crédito do associado ao lado.
- No novo título, quem já recebeu ou já pagou lança e dá a baixa de uma vez.
- O mesmo envio repetido, por queda da internet ou clique duplo, não lança nem baixa duas vezes.
- Título cancelado ou renegociado não aceita baixa, e a baixa não aceita data no futuro.
- O comprovante e a nota mostram o nome do arquivo e podem ser tirados; enquanto o arquivo sobe, o botão de confirmar espera.

## v9.6t, ainda não publicada: cargos e mandatos

- Só o Presidente e o 1º Secretário em exercício registram e encerram mandatos (o 2º Secretário, quando não há 1º), e ninguém registra o próprio.
- A Presidência nunca fica vaga: o mandato do Presidente só se encerra dizendo, no mesmo ato, quem assume.
- Quem tem cargo na Diretoria ou no Conselho Fiscal só usa o sistema com o segundo passo do login cadastrado.
- Antes de registrar um mandato que passa a outra pessoa o poder de registrar, a tela avisa, diz se ela já tem acesso e mostra a ordem certa.
- Cinco tentativas erradas de entrar bloqueiam a conta por 15 minutos.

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
