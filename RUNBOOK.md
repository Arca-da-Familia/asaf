# Manual de operação do sistema da ASAF (runbook)

Escrito para quem **não** construiu o sistema e precisa mantê-lo de pé (v8.4b, 2026-11-03). Cada seção diz **quando** usar, **o que fazer** e **como
conferir**. Os comandos são do Azure CLI (`az`), rodados num computador com o `az` instalado e logado na conta que administra o Azure
(`az login --use-device-code`, com o e-mail do domínio arcadafamilia.org.br; o login pelo navegador às vezes abre a conta errada). Tudo o que dá para
fazer pelo GitHub (botões em **Actions**) vem primeiro, porque não precisa instalar nada.

> **Regra de ouro:** mudança arriscada se faz **primeiro na homologação** (o ambiente de teste, com dados inventados) e só depois na produção. A
> produção nunca recebe dado de teste.

## 1. O que é o quê

| Parte | Endereço | Onde fica no Azure (grupo `Associacao-RG`) |
|---|---|---|
| Site público | asaf.org.br | Static Web App `asaf-site` |
| Painel (a área de quem trabalha) | painel.asaf.org.br | Static Web App `asaf-painel` |
| API (o "motor" do painel e do site) | api.asaf.org.br | Container App `asaf-api` |
| Editor de notícias do site | cms.asaf.org.br | Container App `asaf-directus` |
| Banco de dados | — | PostgreSQL `asaf-pg-server` (bancos `asaf` e, para teste, `asaf_hml`) |
| Arquivos (fotos, atas, documentos) | — | Conta de armazenamento `stasafprivado` (privada) |
| Senhas e chaves | — | Cofre `kv-asaf-arca` |
| Endereço (DNS) do domínio | — | Zona `asaf.org.br` (com DNSSEC; o código DS está no Registro.br) |
| Homologação (teste) | hml-site / hml-painel / hml-api .asaf.org.br | `asaf-site-hml`, `asaf-painel-hml`, `asaf-api-hml`, `stasafhmlprivado` |

O código está no GitHub (`Arca-da-Familia/asaf`). **Toda publicação é automática**: o que entra na `main` vai para a produção pelos fluxos `Deploy API`,
`Deploy Painel` e `Deploy Site`.

## 2. Está tudo no ar?

- **O monitor automático** confere o site, o painel, a API e o exame de saúde a cada 15 minutos. Se algo ficar fora do ar por mais de uma rodada, ele abre
  um aviso no GitHub (Issues) com o título **"ALERTA: o site, o painel ou a API da ASAF não está respondendo"**, e o fecha sozinho quando volta.
- **Exame de saúde da API:** abra https://api.asaf.org.br/health. O certo é `{"status":"ok","banco":"ok","armazenamento":"ok"}`. Se vier `falha`,
  ele diz o quê (o banco ou o armazenamento). A primeira resposta pode levar até ~40 segundos: a API dorme quando ninguém usa.
- **Qual versão está no ar:** https://painel.asaf.org.br/version.json e https://asaf.org.br/version.json mostram o código (`commit`) publicado.

## 3. Ver o que deu errado (os registros)

- **Pelo Portal do Azure:** Container Apps > `asaf-api` > **Fluxo de log** (Log stream) mostra o que a API está escrevendo agora; **Application Insights**
  (`asaf-appinsights`) > Falhas mostra os erros dos últimos dias.
- **Pelo `az`:** `az containerapp logs show --name asaf-api --resource-group Associacao-RG --tail 100` (acrescente `--follow` para acompanhar ao vivo).
- **As rotinas automáticas** (lembretes, prazos, retenção) rodam no GitHub Actions: abra a execução vermelha em **Actions**. O registro delas é público e
  não traz dado pessoal (v7.3d): para o detalhe de um erro, rode a mesma rotina na homologação.

## 4. Reiniciar a API

Quando: a API não responde e o exame de saúde não volta sozinho em alguns minutos (as sondas já reiniciam sozinhas uma cópia travada, v8.4a).

```bash
az containerapp revision list --name asaf-api --resource-group Associacao-RG -o table
az containerapp revision restart --name asaf-api --resource-group Associacao-RG --revision <nome da revisão ativa>
```

Conferir: https://api.asaf.org.br/health volta a dizer `ok`.

## 5. Voltar a API a uma versão anterior

Quando: uma versão nova da API quebrou algo e é preciso voltar enquanto se corrige.

**GitHub > Actions > "Voltar a API a uma versão anterior" > Run workflow**: escolha o ambiente e cole o código da versão boa (os 7 primeiros caracteres do
`commit`, por exemplo o que o `version.json` mostrava antes). O fluxo recoloca a imagem guardada daquela versão e confere que a API responde. Testado na
homologação em 2026-11-03.

Cuidado: voltar a API **não volta o banco**. Até hoje as mudanças de banco deste sistema só acrescentam (tabela, coluna), e a versão anterior funciona com o
banco mais novo; se um dia uma versão apagar ou renomear algo no banco, voltar a imagem não basta (peça ajuda técnica). O painel e o site voltam pelo
caminho normal: desfazer o commit na `main` (`git revert`) e deixar a publicação automática rodar.

## 6. Restaurar uma cópia de segurança

**Banco:** o Azure guarda cópias por **35 dias**, com uma cópia em outra região. A restauração cria um **servidor novo** (nunca escreve por cima do atual):

```bash
az postgres flexible-server restore --resource-group Associacao-RG --name asaf-pg-restaurado \
  --source-server asaf-pg-server --restore-time "2026-11-03T12:00:00Z"
```

Use a hora em UTC (Belém + 3 horas) de um momento **antes** do problema. Depois, confira os dados no servidor novo e só então decida, com a Diretoria,
se a API passa a usar ele (trocar a senha de conexão `dburl`, seção 7). Faça um ensaio na homologação antes de precisar de verdade.

**Arquivos:** a conta `stasafprivado` tem **lixeira de 25 dias** e guarda as versões anteriores de cada arquivo. Portal > Contas de armazenamento >
`stasafprivado` > Contêineres > (o contêiner) > ligue "Mostrar blobs excluídos" > selecione > **Restaurar**.

## 7. Trocar uma chave do sistema (rotação)

**Isto NÃO é a senha das pessoas.** As "senhas" do cofre são **chaves de máquina**: a que a API usa para entrar no banco, a do e-mail automático, a que
publica o site. Ninguém as digita nem as decora; são sorteadas pelo computador e ficam no cofre. A senha de cada pessoa para entrar no painel **não tem
troca obrigatória** (troca forçada leva a senha fraca ou anotada em papel); só se troca quando há suspeita de vazamento.

Quando trocar as chaves de máquina: **só** quando alguém com acesso técnico ao Azure sair e na hora em que houver suspeita de vazamento (registre em
Privacidade > Incidentes). **Não há troca periódica** (decisão do Presidente, 2026-11-03).

**Atenção:** as senhas da API ficam **copiadas** dentro do Container App (não são lidas do cofre a cada vez). Trocar uma senha é sempre: (1) gerar a nova,
(2) gravar no **cofre** (para não se perder), (3) gravar no **Container App** e (4) reiniciar. Faça antes na homologação (`asaf-api-hml`, segredos `HML-*`).

```bash
# exemplo: a chave dos logins (JWT). Efeito: todo mundo precisa entrar de novo no painel.
NOVA=$(python -c "import secrets; print(secrets.token_urlsafe(48))")
az keyvault secret set --vault-name kv-asaf-arca --name JWT-SECRET --value "$NOVA" -o none
az containerapp secret set --name asaf-api --resource-group Associacao-RG --secrets jwtsecret="$NOVA" -o none
az containerapp revision restart --name asaf-api --resource-group Associacao-RG --revision <revisão ativa>
```

A senha do banco (`DATABASE-URL` no cofre, `dburl` na API) se troca também no servidor do banco (`az postgres flexible-server update --admin-password`),
na mesma hora; a do e-mail (`SMTP-SENHA`/`smtp-senha`) é a senha de app do Google. Depois de trocar, anote a data na tabela abaixo.

**Datas da última troca** (do cofre, conferidas em 2026-11-03; nenhuma tem data de validade):

| Chave (cofre) | Última troca |
|---|---|
| DATABASE-URL, STORAGE-ACCOUNT-KEY, STORAGE-CONNECTION-STRING, DIRECTUS-KEY, DIRECTUS-ADMIN-PASSWORD, SWA-SITE-DEPLOY-TOKEN, SWA-PAINEL-DEPLOY-TOKEN | 2026-09-10 |
| JWT-SECRET | 2026-09-11 |
| SMTP-HOST, SMTP-PORTA, SMTP-USUARIO, SMTP-SENHA, SMTP-REMETENTE | 2026-09-17 |
| DIRECTUS-SECRET | 2026-10-02 |
| DIRECTUS-SITE-TOKEN | 2026-10-03 |
| HML-DATABASE-URL, HML-JWT-SECRET, HML-ADMIN-SENHA, SWA-PAINEL-HML-DEPLOY-TOKEN, SWA-SITE-HML-DEPLOY-TOKEN | 2026-10-05 |
| HML-USUARIOS | 2026-10-19 |

Para atualizar a tabela: `az keyvault secret list --vault-name kv-asaf-arca --query "[].{nome:name, atualizado:attributes.updated}" -o table`.

## 8. O site ou o painel caiu

1. Abra o aviso do monitor (Issues) ou confira os três endereços e o `/health` (seção 2).
2. Só a API fora? Seção 3 (o que diz o registro) e seção 4 (reiniciar). Começou depois de uma publicação? Seção 5 (voltar a versão).
3. O site e o painel são páginas estáticas: se só eles caíram e a API está bem, veja em **Actions** se o último `Deploy Site`/`Deploy Painel` falhou e
   rode de novo (Re-run).
4. Nada abre (nem o domínio)? Confira o DNS (Portal > Zonas DNS > `asaf.org.br`) e o Registro.br (o domínio está pago? o DS do DNSSEC continua lá?).
5. Se houver risco a dados pessoais, registre em **Privacidade > Incidentes de segurança** (o prazo de 3 dias úteis conta de quando se soube).

## 9. Custo

- **Onde ver:** Portal > Gerenciamento de Custos > Análise de custo (assinatura). O **orçamento de US$ 150/mês** manda aviso por e-mail para
  asaf@arcadafamilia.org.br.
- **Revisão a cada 3 meses**, registrada no `PLANO_PROJETO.md` (v8.4). A primeira (2026-11-03): agosto R$ 23,39; setembro R$ 28,87; outubro R$ 119,38
  (Container Apps R$ 79,23, registro de imagens R$ 37,18, DNS R$ 2,76); novembro até o dia 3, R$ 2,65. Bem abaixo do teto de US$ 100/mês. Próxima
  revisão: fevereiro de 2027 (o crédito de ONG de US$ 2.000 vence em 05/02/2027; renovação não confirmada).

## 10. Rotinas automáticas (GitHub Actions)

| Fluxo (nome em Actions) | Quando (hora UTC) | O que faz |
|---|---|---|
| Monitorar o site (está no ar?) | a cada 15 min | confere site, painel, API e `/health`; abre e fecha o aviso |
| Tarefa Diária (lembretes de mensalidade por e-mail) | todo dia, 12:00 | lembretes de mensalidade; do dia 2 em diante, confere se a cobrança do mês saiu |
| Tarefa Periódica (expira promoções de lista de espera vencidas) | a cada 15 min | vagas, prazos de atendimento, retenção de dados, avisos agendados e por e-mail |
| Tarefa Periódica (fecha financeiramente eventos encerrados) | todo dia, 06:00 | fecha os eventos encerrados e refaz o fechamento quando a tesouraria registra algo depois |
| Tarefa Mensal (cobrança do mês + contas a pagar recorrentes) | dia 1, 09:00 | rotina financeira do mês |
| Réplicas da API em dia de evento | a cada 3 horas | sobe o mínimo de cópias da API em dia de evento |
| Sincronizar site com o sistema | a cada 15 min | republica o site quando o conteúdo muda |
| Voltar a API a uma versão anterior | só à mão | seção 5 |
| Revisão de desempenho (gatilhos de escala) | dia 15 de jan., abr., jul. e out., 12:00 | mede 90 dias e abre aviso se um gatilho for atingido (seção 11) |

A hora da tabela é a marcada, não a garantida: o agendador do GitHub já começou rotinas mais de 20 horas depois e já pulou dias. Os lembretes toleram até
2 dias sem rodada (o aviso do vencimento sai depois, com o texto certo).

O que cada passo vermelho da **Tarefa Diária** pede:

- **Enviar os lembretes**, com `parou: login`: o servidor de e-mail recusou a senha (ou houve tentativas demais): confira o segredo `SMTP-SENHA` no cofre;
  `parou: configuracao`: falta a chave Pix em Instituição; `parou: conexao`, `limite` ou `remetente`: o servidor de e-mail; "JWT-SECRET não veio do cofre": o
  segredo que assina o link de descadastro; "a API não reconhece o link de descadastro": a chave do cofre é diferente da que está no Container App: ponha
  no cofre a chave que a API já usa, sem gerar uma nova (gerar outra, seção 7, tira todos do sistema); "não consegui perguntar à API" ou "a API respondeu"
  com um número: a API estava fora do ar ou com erro. Em todos esses casos nenhum e-mail saiu; vale também para o passo dos e-mails do mural na Tarefa Periódica. Nada se perde se for resolvido em até 2 dias: a rodada seguinte manda o que faltou.
- **Conferir se a cobrança do mês saiu**: a rotina do dia 1 não rodou, ou a última geração do mês deixou alguém de fora. "N associado(s) a cobrar": rode a **Tarefa
  Mensal** à mão (Run workflow) ou gere a cobrança pela tela do Financeiro; repetir não cobra em dobro. "N associado(s) sem cobrança": o cadastro não deixa
  cobrar; a prévia de **Gerar cobranças** diz quem são e por quê; acerte e gere de novo. O passo fica vermelho todo dia até a cobrança sair para todos.

Uma rotina vermelha não para o sistema: abra a execução, leia o erro e, se não for passageiro (rede, Azure), corrija pelo caminho normal (homologação
primeiro).

A **Tarefa Mensal** também fica vermelha quando gerou as cobranças mas alguém ficou de fora ("FALTOU COBRAR") ou quando falta reconhecer receita. Quem são está
no painel, na prévia de **Gerar cobranças** do mês. Acerte o plano, a forma de pagamento, a família ou o exercício contábil e rode a tarefa de novo: ela não
cobra ninguém duas vezes.

### 10.1 A virada do ano no Financeiro

Cada lançamento entra no exercício do **ano da data dele**. Sem o exercício daquele ano aberto, o sistema recusa o lançamento e diz qual abrir. O passo, todo ano:

1. **Em dezembro, abra o ano que vem:** Financeiro → Exercícios → **Abrir exercício** → o ano (em dezembro de 2026, `2027`). Os dois ficam abertos juntos; nunca
   mais que dois. Tem de estar feito antes de 01/01: dali em diante todo lançamento do dia é do ano novo, inclusive o que a rotina do dia 1 reconhece.
2. **Em janeiro, termine o ano que passou:** lance o que ainda é dele e, em Conciliação, feche dezembro com o saldo do extrato. Feche sempre o mês que já acabou:
   o mês fechado não recebe mais lançamento naquela conta.
3. **Só então feche o exercício que terminou.** Confira o ano no botão e na pergunta: haverá dois botões **Fechar** na tela. O exercício fechado não reabre pelo
   sistema, e nenhum lançamento com data daquele ano entra mais.

Na **homologação** vale o mesmo. O robô `v5.4e-02` lança até três meses à frente e abre sozinho o exercício seguinte quando precisa (de outubro a dezembro); para
adiantar, ou para explorar as telas, abra-o à mão como acima. Não clique em **Fechar** ao explorar: só recriando o banco de teste ele volta.

## 11. Quando crescer (gatilhos de escala)

Quando: a rotina **Revisão de desempenho** (a cada 3 meses) abriu um aviso no GitHub (Issues, rótulo `revisao-de-desempenho`), ou vem aí algo bem maior
que o normal (uma assembleia ou um evento com centenas de pessoas). Os números que disparam o aviso estão em `infra/config/gatilhos-de-escala.env`, cada
um ao lado do uso real medido quando foi escrito. Para rodar a revisão à mão: **Actions > "Revisão de desempenho" > Run workflow** (o padrão é a
homologação; escolha `producao` para a de verdade).

**O uso real medido em 2026-11-03 (30 dias de produção):** banco com 8% de CPU em média (95% das horas abaixo de 11%), memória em 55%, 10 conexões em
média (pico de 33), disco em 13% de 32 GB (4,4 GB, crescendo uns 57 MB por mês), os créditos de CPU sempre cheios; API dormindo quase o tempo todo (0,2
cópia em média, pico de 2), 7.951 pedidos no mês (pico de 290 numa hora), memória até 292 MB de 1 GB, nenhum reinício; arquivos com menos de 1 MB. O
teste de carga na homologação (2026-10-08) atendeu **150 inscrições num minuto** com uma cópia e 4 conexões, resposta típica de 0,28 s, sem nenhum erro.
**Ou seja: hoje há folga grande em tudo; nenhum gatilho está perto.**

### 11.1 O banco ficou pequeno (CPU, memória ou créditos)

Subir o plano do servidor de **B1ms** (1 vCPU, 2 GB) para **B2s** (2 vCPU, 4 GB). Portal > `asaf-pg-server` > Computação + armazenamento, ou:

```bash
az postgres flexible-server update --resource-group Associacao-RG --name asaf-pg-server --tier Burstable --sku-name Standard_B2s
```

O banco **reinicia** (alguns minutos fora do ar): faça à noite e avise. Custa mais por mês (confira o preço na tela antes de confirmar e anote na revisão de
custo, seção 9). Se um dia nem o B2s bastar, o passo seguinte é o plano **Uso Geral** (General Purpose), que também libera o PgBouncer embutido (11.2).

### 11.2 As conexões com o banco chegaram perto do limite

O servidor aceita **50** conexões, **15 reservadas** pelo Azure: sobram **35** para o próprio Azure (cerca de 5), a API de produção, a de teste, o editor
do site e as rotinas. A conta está em `tests/test_orcamento_de_conexoes.py`, que **recusa** uma configuração que estoure: hoje a API usa 4 conexões fixas +
1 de estouro por cópia (`infra/config/api-producao.env`), vezes 2 cópias no máximo. O **PgBouncer** (o "porteiro" que divide poucas conexões entre muitos
pedidos) foi avaliado em 2026-11-03: o Azure **não o oferece no plano Burstable** (recusou ligá-lo neste servidor), e com o orçamento acima ele não faz falta.
Se o gatilho disparar: (1) veja se alguma rotina ou ferramenta deixou conexões presas (reinicie a API, seção 4); (2) se o uso cresceu de verdade, suba o
plano (11.1; o limite de conexões sobe junto) e, no plano Uso Geral, ligue o PgBouncer embutido (parâmetro `pgbouncer.enabled`, porta 6432).

### 11.3 O disco do banco ou os arquivos cresceram

Banco: aumente o disco (Portal > `asaf-pg-server` > Computação + armazenamento; **só aumenta, nunca diminui**; sem parar o banco). Antes, confira na
revisão quais tabelas cresceram ("Maiores tabelas") e se as rotinas de retenção (v7.1) estão rodando. Arquivos: veja o que cresceu no Portal
(`stasafprivado` > Contêineres) e se a retenção está apagando o que já venceu.

### 11.4 A API ficou pequena (cópias no máximo ou memória)

Aumente o máximo de cópias em `infra/config/api-producao-escala.env` (`MAX_REPLICAS`) pelo caminho normal (branch, homologação, `main`). **Antes**, refaça a
conta das conexões (11.2): com o conjunto de hoje, 3 cópias **não cabem**, e o teste recusa; diminua o conjunto por cópia ou suba o plano do banco junto.
Memória perto do limite: aumente `MEMORIA` no mesmo arquivo (com `CPU` na proporção que o Azure aceita: 0,5 CPU com 1 GB, 1 CPU com 2 GB). Para um evento
grande, o fluxo de dia de evento já acorda a API antes; se a expectativa for **mais de 150 inscrições por minuto**, rode antes o **teste de carga** na
homologação com o número esperado (Actions > "Testar Carga da Homologação", até 600 pessoas).

### 11.5 Uma consulta ficou lenta (índices)

A revisão lista tabelas grandes lidas por inteiro em vez de pelo índice, índices que nunca são usados e, se o `pg_stat_statements` estiver gravando, as
consultas mais pesadas. A correção é um índice novo (ou o fim de um inútil) por **migração**, pelo caminho normal, conferindo na homologação. O
`pg_stat_statements` já vem carregado no servidor, mas **não grava** (`pg_stat_statements.track = none`, o padrão do Azure). Ligá-lo é mudança na
configuração do servidor da produção (sem reiniciar) e precisa de autorização: `pg_stat_statements.track = top` e `pg_stat_statements.track_utility = off`
(para não guardar comandos de administração, que podem trazer senha), e depois `CREATE EXTENSION pg_stat_statements` no banco da produção. **Ligado em
2026-11-03 com a autorização do Presidente** (os três parâmetros mudam sem reiniciar; a extensão entra pela migração `ccf5cbf31408`).

### 11.6 Quanto custa crescer (50 ou 500 associados usando o dia todo)

Pergunta do Presidente (2026-11-03): o medo não é o hoje, é quando muita gente usar o sistema o tempo todo. Conta feita com a **tabela oficial de preços do
Azure para a região Brasil** (consultada em 2026-11-03), por mês de 30 dias, em dólar (multiplique por uns R$ 5,50):

| Peça | Como cobra | Hoje | 50 associados o dia todo | 500 associados o dia todo |
|---|---|---|---|---|
| API | pelo tempo que fica acordada (o Azure dá uma cota grátis por mês) | dorme quase sempre | 1 cópia acordada o dia todo, quase sempre esperando: ~US$ 10 | 1 a 2 cópias trabalhando o dia todo: US$ 34 a 72 |
| Banco | preço fixo por hora, use ou não | quase não aparece na conta (provavelmente a cota gratuita do 1º ano) | B1ms: ~US$ 26 + disco e cópias, ~US$ 30 | B1ms (~US$ 30) ou, se a revisão pedir, B2s (~US$ 107) |
| O resto (registro de imagens, DNS, homologação, editor do site) | quase fixo | ~US$ 22 (outubro inteiro: R$ 119) | ~US$ 22 | ~US$ 25 |
| **Total aproximado** | | **~US$ 22** | **US$ 60 a 85 (R$ 330 a 470)** | **US$ 85 a 200 (R$ 470 a 1.100)** |

O que isso quer dizer: **o custo não cresce na mesma proporção que as pessoas.** Uma cópia da API atendeu 150 inscrições num minuto no teste de carga, e 500
associados raramente estão todos clicando no mesmo instante; o que custa é a API ficar **acordada** o dia inteiro, e isso acontece já com 50 pessoas. O banco
é o maior degrau: o B2s só entra se a revisão trimestral mostrar que o B1ms não dá conta (seção 11.1), e ela avisa antes. Até 500 associados com o banco
B1ms, a conta fica dentro do teto de US$ 100/mês da FASE 8; com o B2s, passa dele, e é decisão da Diretoria. Os pedidos à API (cota grátis de 2 milhões por
mês, depois US$ 0,40 por milhão) e os arquivos custam centavos nessa escala.

## 12. Registrar os cargos pela primeira vez (Diretoria e Conselho Fiscal)

Quando: uma vez só, na produção, antes de a Diretoria começar a usar o sistema. Enquanto nenhum Presidente ou Secretário tiver entrado em exercício, quem
registra os mandatos é quem cuida dos acessos (o administrador). **No instante em que o primeiro deles entra em exercício, o administrador deixa de
registrar**, e daí em diante só registram o Presidente e o 1º Secretário (o 2º, quando não há 1º). Ninguém registra o próprio mandato. Por isso a ordem importa:

1. **Antes de tudo:** tenha a ata de posse à mão e confira, em **Governança > Mandatos** (desmarque "Só vigentes"), que ainda não há mandato registrado.
   **Se já houver algum, mesmo encerrado, pare e peça ajuda técnica:** o administrador pode não conseguir registrar os outros.
2. **Dê acesso** ao 1º Secretário, ao Presidente e aos demais (**Associados > Conceder acesso**). Peça ao **1º Secretário** que entre, troque a senha
   provisória e cadastre o segundo passo do login. Só siga quando ele confirmar que conseguiu. Sem o acesso dado, o sistema recusa o passo 4: a posse e o
   encerramento nunca podem deixar para registrar mandatos só quem não tem conta, ou tem a conta desativada.
3. **O administrador registra**, em **Governança > Mandatos > Registrar mandato**: o 1º e o 2º Vice-Presidente, o 1º e o 2º Tesoureiro e os três do Conselho
   Fiscal. Confira nome, cargo e data de cada um.
4. **Por último, o administrador registra o 1º Secretário.** A tela avisa que ele vai deixar de registrar; confira o nome antes de confirmar.
5. **O 1º Secretário entra e registra, no mesmo dia,** o Presidente e o 2º Secretário. O Presidente cadastra o segundo passo quando entrar.

Se o administrador for o próprio 1º Secretário, troque os papéis: o último que ele registra é o Presidente (com o acesso e o segundo passo já prontos), e o
Presidente registra os dois Secretários. O 2º Secretário nunca é o primeiro dos três.

**Nesta primeira vez, não use data de posse futura para o Presidente nem para os Secretários:** faça a carga no dia da posse ou depois. Uma posse marcada com
a data errada não se desfaz pela tela.

**As datas:** o mandato vale do começo do primeiro dia até o fim do último, no horário de Belém. **O mandato antigo termina no dia da posse do novo** (decisão do
Presidente, 30/12/2026): registre as datas como estão na ata, o fim de um e o começo do outro no mesmo dia. Nesse dia só o novo vale:
- posse registrada antes do dia: a troca acontece sozinha, à meia-noite em que o dia começa;
- posse registrada no próprio dia: a troca acontece na hora do registro, e o que quem saiu fez até ali continua valendo;
- sem ninguém registrado para depois, o antigo vale o último dia inteiro. Ele nunca vale além dele: registre a nova posse antes.

O mandato registrado antes desta regra não precisa de acerto, com uma exceção: dois mandatos do mesmo cargo, um terminando no dia em que o outro começa. Nesse
dia os dois constariam como "Vigente". Se for o caso, peça ajuda técnica antes; no próprio dia, **Encerrar mandato** no antigo deixa só o novo.

**A troca do Presidente é feita por duas pessoas** (resposta do Presidente, 30/12/2026), pelo encerramento, pela posse do eleito ou pela Ata:
1. quem registra mandatos preenche e usa **Pedir a troca**. Nada muda ainda, e o sino chama a Diretoria;
2. outra pessoa da Diretoria Executiva, que não seja quem pediu nem quem vai assumir, entra com o login dela, abre **Meu perfil > Meus cargos** e usa
   **Confirmar a troca** com a senha dela. Só então o mandato antigo termina e o novo começa.

Quem confirma precisa ter **30 dias no cargo e com acesso ao sistema**, contados do dia em que foi registrado, e não pode ter recebido o cargo ou o acesso de
quem pediu nos 30 dias antes do pedido. A tela mostra quem pode confirmar, a partir de quando e até que dia, e o sino chama a pessoa no dia. **No primeiro mês
de uso ninguém tem os 30 dias:** o pedido fica à espera e o Presidente atual continua. Se o sistema recusar o pedido porque todos receberam o cargo ou o
acesso de quem pede, ele diz a partir de que dia dá certo; antes disso, outra pessoa que registra mandatos pode fazer o pedido.

**O pedido vence em 30 dias.** Vencido, nada muda: peça de novo. Os dois prazos ficam em **Regras do sistema**
(`DIAS_PARA_CONFIRMAR_TROCA_DO_PRESIDENTE` e `DIAS_DE_VALIDADE_DA_TROCA_DO_PRESIDENTE`), com mínimo de 7 dias.

**Na eleição de uma Diretoria inteira**, a Diretoria nova ainda não tem os 30 dias. Por isso, assim que houver eleitos e **antes do fim do mandato atual**,
registre a posse do Presidente em **Governança > Mandatos**, com a data marcada, e peça a confirmação a alguém da Diretoria atual; os outros cargos entram
pela ata. Se o mandato do Presidente acabar sem a confirmação, a ASAF fica sem Presidente no sistema até ela ser feita.

Com a posse marcada para depois, a confirmação também precisa ser feita **antes do dia da posse**: enquanto falta, o sistema trata o cargo como sem sucessor. O
primeiro Presidente do sistema (passo 5) e um mandato antigo, já vencido, cadastrado como histórico, não pedem a segunda pessoa. Quem pediu pode cancelar.
Se o pedido é recusado porque nenhuma outra pessoa da Diretoria tem acesso, dê o acesso (**Associados > Conceder acesso**) ou registre antes quem ocupa outro cargo.

**A mesma recusa vale para o desligamento e a junção de cadastros** (resposta do Presidente, 30/12/2026): o sistema não desativa a conta de quem é o único que
registra mandatos. Registre antes quem fica no cargo, já com acesso, e só depois faça o desligamento ou a junção. E quem tem mandato em vigor, em qualquer
cargo, só é desligado depois de deixá-lo: encerre o mandato em **Governança > Mandatos** (o do Presidente, com quem assume).

**O que ela não cobre**, e a saída de cada caso:
- **o mandato de quem tinha acesso terminou e só restou em exercício quem não tem conta:** **Associados > Conceder acesso** para essa pessoa; ela entra,
  cadastra o segundo passo e registra os outros;
- **todos os mandatos de quem registra terminaram sem a nova Diretoria registrada:** não há saída pela tela; peça ajuda técnica. Para não chegar a isso, confira
  **Mandatos vencendo** e registre a nova Diretoria assim que a ata estiver pronta: a posse pode ser marcada com antecedência. O sino do painel avisa a Diretoria
  a 90, 30, 7 e 1 dia do fim, enquanto não houver ninguém registrado para depois.

**Como conferir:** a tela Mandatos mostra os dez cargos como "Vigente", com um só Presidente; o 1º Secretário e o Presidente veem o botão "Registrar mandato", e
o administrador sem cargo não vê. A página **/diretoria/** do site mostra os nomes em 15 a 30 minutos.

**Se algo saiu errado:**
- Nos passos 3 a 5, com o 1º Secretário certo já em exercício: ele (ou o Presidente) encerra o mandato errado e registra de novo. O do Presidente só se
  encerra com quem assume no mesmo ato.
- **Pessoa errada registrada como 1º Secretário no passo 4:** o administrador já não consegue corrigir. Não tente outro caminho: peça ajuda técnica.
- Ninguém com cargo consegue entrar: peça ajuda técnica.
