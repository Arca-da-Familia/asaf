# O que mudou no sistema da ASAF

Uma linha por mudança, em linguagem de quem usa. O detalhe de cada versão está no `PLANO_PROJETO.md`.

## Rotinas automáticas no horário certo (data da publicação)

- A cobrança do mês, os lembretes, os avisos e o fechamento dos eventos rodam na hora marcada: até aqui podiam atrasar horas e pular dias. Se uma rotina parar, o responsável recebe um e-mail.

## Correção do dinheiro e da cobrança, 31/12/2026

- Cada lançamento entra no exercício do ano da data dele. Na virada do ano, o que termina e o seguinte ficam abertos juntos.
- O mês conferido e fechado na Conciliação não recebe mais lançamento naquela conta. A tela já propõe o último mês encerrado e avisa antes de fechar um mês que ainda não acabou.
- Fechar um exercício agora pede confirmação, com o ano e o que deixa de ser aceito.
- Estornar um lançamento desfaz também o que nasceu dele: a dívida, o crédito, a receita do semestre e o recibo da doação.
- A saída registrada só aceita nota e comprovante enviados, e o mesmo envio repetido não é lançado duas vezes.
- Gerar cobranças diz quem ficou sem cobrança e por quê, e o problema de um plano não impede a cobrança dos outros.
- Quem é readmitido volta a ser cobrado pelo resto do período, sem perder o que já tinha pago; a parcela de uma negociação paga também vira receita.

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
