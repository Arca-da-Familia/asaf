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
| Rotinas automáticas que usam o banco | — | Tarefas (Container Apps jobs) `asaf-rotina-*` (seção 10) |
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
- **As rotinas automáticas** (cobrança, lembretes, prazos, retenção): seção 10.3. O registro delas não traz dado pessoal (v7.3d): para o detalhe de um erro,
  rode a mesma rotina na homologação.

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
homologação em 2026-11-03. As rotinas do Azure voltam junto, para a mesma imagem; se a versão escolhida for de antes delas existirem, o fluxo avisa e elas
ficam na imagem em que estão.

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
(2) gravar no **cofre** (para não se perder), (3) gravar no **Container App** e (4) reiniciar. As rotinas do Azure são o contrário: leem do cofre, sem cópia. Depois
de trocar, rode uma à mão (seção 10.3) e confira que terminou certo. Faça antes na homologação (`asaf-api-hml`, segredos `HML-*`).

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
- **As rotinas no Azure** (preços da região Brazil South em 31/12/2026, 0,5 CPU e 1 GiB, US$ 0,000015 por segundo): `avisos`, 2.920 execuções de até 1 minuto por
  mês, US$ 2,63; `lembretes`, US$ 0,05; `eventos`, US$ 0,03; `mensal`, menos de um centavo; o alerta, US$ 0,65. Total perto de US$ 3,40 (uns R$ 20). Se toda rodada
  da `avisos` fosse até o limite de 14 minutos, seriam US$ 37 (uns R$ 216).

## 10. Rotinas automáticas

**As que usam o banco rodam no Azure**, em Container Apps > Jobs (tarefas), com a mesma imagem da API. O que cada uma recebe, a hora e o tempo limite estão em
`infra/rotinas.json`; a publicação da API leva a imagem nova a elas.

| Tarefa no Azure | Quando (Belém) | Limite | O que faz | O mesmo, à mão, em Actions |
|---|---|---|---|---|
| `asaf-rotina-avisos` | a cada 15 min | 14 min | vagas, prazos de atendimento, retenção de dados, avisos agendados e por e-mail | Tarefa Periódica (expira promoções...) |
| `asaf-rotina-eventos` | todo dia, 03:05 | 15 min | fecha os eventos encerrados | Tarefa Periódica (fecha financeiramente...) |
| `asaf-rotina-mensal` | dia 1, 06:05 | 30 min | cobrança do mês e contas a pagar recorrentes | Tarefa Mensal |
| `asaf-rotina-lembretes` | todo dia, 09:05 | 60 min | lembretes de mensalidade; do dia 2 em diante, confere se a cobrança do mês saiu | Tarefa Diária |

Rodar de novo, ou no Azure e no GitHub ao mesmo tempo, não cobra nem avisa em dobro: cada roteiro tem uma trava no banco (`app/uma_rodada_por_vez.py`), e quem
chega com ela ocupada diz "outra rodada deste roteiro está em andamento" e termina sem fazer nada.

**As que não usam o banco ficam no GitHub Actions:**

| Fluxo (nome em Actions) | Quando (hora UTC) | O que faz |
|---|---|---|
| Monitorar o site (está no ar?) | a cada 15 min | confere site, painel, API e `/health`; abre e fecha o aviso |
| Réplicas da API em dia de evento | a cada 3 horas | sobe o mínimo de cópias da API em dia de evento |
| Sincronizar site com o sistema | a cada 15 min | republica o site quando o conteúdo muda |
| Voltar a API a uma versão anterior | só à mão | seção 5 |
| Revisão de desempenho (gatilhos de escala) | dia 15 de jan., abr., jul. e out., 12:00 | mede 90 dias e abre aviso se um gatilho for atingido (seção 11) |

No GitHub a hora é a marcada, não a garantida: o agendador dele já começou rotinas mais de 20 horas depois, já pulou dias e, em dezembro de 2026, rodou a de
15 minutos só umas 3 vezes por dia. Foi por isso que as do banco saíram de lá. Os lembretes toleram até 2 dias sem rodada (o aviso do vencimento sai
depois, com o texto certo).

O que pede cada falha da rotina **lembretes** (a **Tarefa Diária**):

- **Enviar os lembretes**, com `parou: login`: o servidor de e-mail recusou a senha (ou houve tentativas demais): confira o segredo `SMTP-SENHA` no cofre;
  `parou: configuracao`: falta a chave Pix em Instituição; `parou: conexao`, `limite` ou `remetente`: o servidor de e-mail; "JWT-SECRET não veio do cofre": o
  segredo que assina o link de descadastro; "a API não reconhece o link de descadastro": a chave do cofre é diferente da que está no Container App: ponha
  no cofre a chave que a API já usa, sem gerar uma nova (gerar outra, seção 7, tira todos do sistema); "não consegui perguntar à API" ou "a API respondeu"
  com um número: a API estava fora do ar ou com erro. Em todos esses casos nenhum e-mail saiu; vale também para o passo dos e-mails do mural na Tarefa Periódica. Nada se perde se for resolvido em até 2 dias: a rodada seguinte manda o que faltou.
- **Conferir se a cobrança do mês saiu**: a rotina do dia 1 não rodou, ou deixou alguém de fora e o cadastro já foi acertado. Rode a rotina **mensal** à mão (seção 10.3) ou gere a cobrança
  pela tela do Financeiro; repetir não cobra em dobro. O passo fica vermelho todo dia até a cobrança sair.

Uma rotina vermelha não para o sistema: abra a execução, leia o erro e, se não for passageiro (rede, Azure), corrija pelo caminho normal (homologação
primeiro).

A rotina **mensal** também acusa falha quando gerou as cobranças mas alguém ficou de fora ("FALTOU COBRAR") ou quando falta reconhecer receita. Quem são está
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

### 10.2 Quem avisa quando uma rotina falha

| O que aconteceu | Quem avisa | Como |
|---|---|---|
| A rotina rodou e um roteiro falhou | a própria rotina | sino do Financeiro e e-mail ao Presidente, uma vez por dia |
| A rotina não começou, passou do tempo limite, ou o banco ou o nosso e-mail está fora do ar | o alerta do Azure `asaf-rotina-parada` | e-mail do próprio Azure, um quando para e outro quando volta, por rotina |

O alerta procura, a cada 15 minutos, a linha `[rotina] terminou: <rotina>, certo` nos registros. Prazos sem ela: `avisos`, 1 hora; `eventos` e `lembretes`,
26 horas; `mensal`, só no dia 1, a partir de 07:30. No dia 2 o alerta da `mensal` se encerra sozinho **mesmo que a cobrança não tenha saído**: daí em diante quem
acusa, todo dia, é a `lembretes`.

### 10.3 Ver, rodar à mão e parar uma rotina

- **Ver:** Portal > `asaf-rotina-<nome>` > **Histórico de execuções** > a execução > **Registros do console**. Ou:
  `az containerapp job execution list --name asaf-rotina-avisos --resource-group Associacao-RG -o table`.
- **Rodar agora:** no Portal, **Executar agora**; ou `az containerapp job start --name asaf-rotina-mensal --resource-group Associacao-RG`. Sem o Azure à mão, o
  fluxo de mesmo nome em **Actions** > Run workflow faz o mesmo.
- **Parar todas:** apague as quatro (`az containerapp job delete --name asaf-rotina-<nome> --resource-group Associacao-RG --yes`). A publicação não as recria
  enquanto a `asaf-rotina-avisos` não existir. Apagar só outra não basta: a publicação seguinte a traz de volta. Para religar, o passo 5 da seção 10.4.

### 10.4 Criar as rotinas no Azure (uma vez)

Os passos 1 e 4 são de quem é **dono** da assinatura; os outros, a identidade do GitHub também poderia fazer. Rode na pasta do projeto, na `main` atualizada, com a
assinatura da ASAF escolhida (`az account set --subscription <id>`). No Git Bash, antes: `export MSYS_NO_PATHCONV=1`. Para ver o que um comando faria, sem criar nada,
troque `create` por `what-if` (ele não mostra a permissão do cofre).

**1. Os acessos da homologação** (grátis): duas identidades, a leitura do cofre, a de baixar a imagem e a de mexer em três contêineres de arquivos.

```bash
az deployment group create -g Associacao-RG -n rotinas-acessos-homologacao -f infra/rotinas-acessos.bicep -p ambiente=homologacao -o none
```

**2. As quatro tarefas da homologação**, sem horário (centavos por execução). Antes, publique na homologação uma versão que já tenha `scripts/rodar_rotina.py`. As
permissões do passo 1 podem levar alguns minutos para valer: se der erro de permissão, espere e repita.

```bash
IMG=$(az containerapp show -g Associacao-RG -n asaf-api-hml --query "properties.template.containers[0].image" -o tsv)
az deployment group create -g Associacao-RG -n rotinas-homologacao -f infra/rotinas.bicep -p ambiente=homologacao imagem="$IMG" -o none
```

**3. A prova na homologação.** Rode cada uma, e a `avisos` duas vezes seguidas (uma das duas deve dizer "outra rodada", ou as duas terminam certo se não coincidirem). A
`lembretes` termina com falha se houver título para lembrar: a homologação não tem e-mail, de propósito.

```bash
for r in avisos avisos eventos mensal lembretes; do az containerapp job start -g Associacao-RG -n asaf-rotina-$r-hml -o none; done
az containerapp job execution list -g Associacao-RG -n asaf-rotina-avisos-hml -o table
```

Confira também que os registros chegam, porque o alerta do passo 4 vive deles (Portal > `workspace-ssociacaoPYDO` > Logs; podem levar uns minutos):

```
ContainerAppConsoleLogs_CL | where ContainerGroupName_s startswith "asaf-rotina-" and Log_s startswith "[rotina]" | project TimeGenerated, ContainerGroupName_s, Log_s
```

**4. Os acessos da produção e o alerta** (cerca de US$ 0,65 por mês). O alerta nasce **antes** das tarefas de propósito: em até meia hora chegam três e-mails dizendo
que as rotinas estão paradas. É a prova de que ele funciona. Se não chegarem, pare aqui.

```bash
az deployment group create -g Associacao-RG -n rotinas-acessos-producao -f infra/rotinas-acessos.bicep -p ambiente=producao emailDoAlerta=<e-mail do responsável> -o none
```

**5. As quatro tarefas da produção**, que começam a rodar no horário (cerca de US$ 2,70 por mês):

```bash
IMG=$(az containerapp show -g Associacao-RG -n asaf-api --query "properties.template.containers[0].image" -o tsv)
az deployment group create -g Associacao-RG -n rotinas-producao -f infra/rotinas.bicep -p ambiente=producao imagem="$IMG" -o none
```

**6. Um dia com os dois agendadores**, o do Azure e o do GitHub (a trava impede o dobro). Confira que as três rotinas do dia terminaram certo e que chegaram os e-mails
de "resolvido" do alerta.

**7. Tire o horário dos quatro fluxos do GitHub.** Eles continuam em Actions, para rodar à mão.

**Desfazer**, na ordem: volte o horário dos fluxos do GitHub (`git revert` do passo 7); apague as tarefas (seção 10.3); e, se não for tentar de novo:

```bash
az resource delete -g Associacao-RG -n asaf-rotina-parada --resource-type Microsoft.Insights/scheduledQueryRules
az monitor action-group delete -g Associacao-RG -n asaf-rotina-parada
for i in asaf-rotinas-cofre asaf-rotinas-arquivos; do   # na homologação, com -hml no fim
  QUEM=$(az identity show -g Associacao-RG -n $i --query principalId -o tsv)
  az keyvault delete-policy --name kv-asaf-arca --object-id "$QUEM" -o none 2>/dev/null || true
  az role assignment list --all --assignee "$QUEM" --query "[].id" -o tsv | tr -d '\r' | while read -r ID; do az role assignment delete --ids "$ID"; done
  az identity delete -g Associacao-RG -n $i
done
```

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
do site e as rotinas (até 3 cada; as diárias começam às h05 para não coincidir com a de 15 minutos). A conta está em `tests/test_orcamento_de_conexoes.py`, que **recusa** uma configuração que estoure: hoje a API usa 4 conexões fixas +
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
