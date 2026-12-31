# O que mudou no sistema da ASAF

Uma linha por mudança, em linguagem de quem usa. O detalhe de cada versão está no `PLANO_PROJETO.md`.

## Correção do dinheiro e da cobrança, 31/12/2026

- Cada lançamento entra no exercício do ano da data dele. Na virada do ano, o que termina e o seguinte ficam abertos juntos.
- O mês conferido e fechado na Conciliação não recebe mais lançamento naquela conta. A tela já propõe o último mês encerrado e avisa antes de fechar um mês que ainda não acabou.
- Fechar um exercício agora pede confirmação, com o ano e o que deixa de ser aceito.
- Estornar um lançamento desfaz também o que nasceu dele: a dívida, o crédito, a receita do semestre e o recibo da doação.
- A saída registrada só aceita nota e comprovante enviados, e o mesmo envio repetido não é lançado duas vezes.
- Gerar cobranças diz quem ficou sem cobrança e por quê, e o problema de um plano não impede a cobrança dos outros.
- Quem é readmitido volta a ser cobrado pelo resto do período, sem perder o que já tinha pago; a parcela de uma negociação paga também vira receita.

## v9.6u, 30/12/2026: componentes atualizados e histórico do encarregado

- No histórico do encarregado de dados, o ato que foi trocado por outro aparece como "Substituído", com a etiqueta certa.
- Os componentes do sistema foram para a última versão estável.

## v9.6s, 23/12/2026: segurança de acesso

- Quem recebe acesso entra sempre no nível Associado; outro nível, só quem cuida dos acessos concede.
- Com a senha provisória, a única coisa que se consegue fazer é trocar a senha.
- Ao trocar a senha, as outras sessões abertas daquela conta são encerradas.
- Quem precisa do segundo passo do login só usa o sistema depois de cadastrá-lo, e cada código vale uma vez só.
