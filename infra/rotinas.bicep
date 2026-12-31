// As rotinas automáticas que usam o banco (scripts/rodar_rotina.py) como tarefas agendadas do Container Apps, com a MESMA imagem da API. Uma tarefa por rotina; a
// hora, o tempo limite e o que cada uma recebe estão em infra/rotinas.json. Quando e como criar, custo e volta: RUNBOOK.md, seção 10.
//
// Quem aplica: a primeira vez, uma pessoa (RUNBOOK); depois, a publicação e a volta de versão, que só trocam a imagem. O que estiver aqui é o que vale.
//
// - A hora é UTC (Belém é UTC-3, sem horário de verão). As diárias começam às h05 para não disputar o banco com a de 15 minutos.
// - Na homologação nada é agendado: só dispara à mão.
// - Os segredos são lidos do cofre pela identidade "cofre"; `lifecycle: None` faz com que o programa de dentro da tarefa não consiga usar essa identidade. Só a
//   rotina que apaga fotos recebe a identidade "arquivos".
// - Nova tentativa só na do mês, que é tudo ou nada no banco. Nas que enviam, quem recupera é a rodada seguinte.

@allowed(['producao', 'homologacao'])
param ambiente string

@description('A imagem da API, com a marca do commit: asafregistry.azurecr.io/asaf-api:<commit>')
param imagem string

param cofre string = 'kv-asaf-arca'
param registro string = 'asafregistry'
param ambienteDeApps string = 'asaf-env'

var sufixo = ambiente == 'producao' ? '' : '-hml'
var rotinas = loadJsonContent('rotinas.json')

var segredosDoAmbiente = {
  producao: {
    banco: [{ variavel: 'DATABASE_URL', noCofre: 'DATABASE-URL' }]
    // o aviso de falha também sai por e-mail: por isso as quatro rotinas recebem a conta de e-mail
    email: [
      { variavel: 'SMTP_HOST', noCofre: 'SMTP-HOST' }
      { variavel: 'SMTP_PORTA', noCofre: 'SMTP-PORTA' }
      { variavel: 'SMTP_USUARIO', noCofre: 'SMTP-USUARIO' }
      { variavel: 'SMTP_SENHA', noCofre: 'SMTP-SENHA' }
      { variavel: 'SMTP_REMETENTE', noCofre: 'SMTP-REMETENTE' }
    ]
    links: [{ variavel: 'JWT_SECRET', noCofre: 'JWT-SECRET' }]
  }
  // a homologação não tem conta de e-mail, de propósito: nada sai para fora
  homologacao: {
    banco: [{ variavel: 'DATABASE_URL', noCofre: 'HML-DATABASE-URL' }]
    email: []
    links: [{ variavel: 'JWT_SECRET', noCofre: 'HML-JWT-SECRET' }]
  }
}
var meusSegredos = segredosDoAmbiente[ambiente]
var enderecos = {
  producao: { api: 'https://api.asaf.org.br', site: 'https://asaf.org.br', arquivos: 'stasafprivado' }
  homologacao: { api: 'https://hml-api.asaf.org.br', site: 'https://hml-site.asaf.org.br', arquivos: 'stasafhmlprivado' }
}
var meusEnderecos = enderecos[ambiente]

resource ambienteDoContainerApps 'Microsoft.App/managedEnvironments@2025-07-01' existing = {
  name: ambienteDeApps
}
resource servidorDeImagens 'Microsoft.ContainerRegistry/registries@2023-07-01' existing = {
  name: registro
}
resource cofreDeSegredos 'Microsoft.KeyVault/vaults@2023-07-01' existing = {
  name: cofre
}
resource identidadeDoCofre 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' existing = {
  name: 'asaf-rotinas-cofre${sufixo}'
}
resource identidadeDosArquivos 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' existing = {
  name: 'asaf-rotinas-arquivos${sufixo}'
}

resource tarefa 'Microsoft.App/jobs@2025-07-01' = [
  for rotina in items(rotinas): {
    name: 'asaf-rotina-${rotina.key}${sufixo}'
    location: resourceGroup().location
    identity: {
      type: 'UserAssigned'
      userAssignedIdentities: union(
        { '${identidadeDoCofre.id}': {} },
        rotina.value.mexeEmArquivos ? { '${identidadeDosArquivos.id}': {} } : {}
      )
    }
    properties: {
      environmentId: ambienteDoContainerApps.id
      workloadProfileName: 'Consumption'
      configuration: {
        triggerType: ambiente == 'producao' ? 'Schedule' : 'Manual'
        scheduleTriggerConfig: ambiente == 'producao'
          ? { cronExpression: rotina.value.cron, parallelism: 1, replicaCompletionCount: 1 }
          : null
        manualTriggerConfig: ambiente == 'producao' ? null : { parallelism: 1, replicaCompletionCount: 1 }
        replicaTimeout: rotina.value.limiteSegundos
        replicaRetryLimit: rotina.value.novasTentativas
        registries: [{ server: servidorDeImagens.properties.loginServer, identity: identidadeDoCofre.id }]
        identitySettings: concat(
          [{ identity: identidadeDoCofre.id, lifecycle: 'None' }],
          rotina.value.mexeEmArquivos ? [{ identity: identidadeDosArquivos.id, lifecycle: 'Main' }] : []
        )
        secrets: map(
          concat(meusSegredos.banco, meusSegredos.email, rotina.value.assinaLinks ? meusSegredos.links : []),
          segredo => {
            name: toLower(segredo.noCofre)
            keyVaultUrl: '${cofreDeSegredos.properties.vaultUri}secrets/${segredo.noCofre}'
            identity: identidadeDoCofre.id
          }
        )
      }
      template: {
        containers: [
          {
            name: 'rotina'
            image: imagem
            command: ['python', '-m', 'scripts.rodar_rotina', rotina.key]
            resources: { cpu: json('0.5'), memory: '1Gi' }
            env: concat(
              map(
                concat(meusSegredos.banco, meusSegredos.email, rotina.value.assinaLinks ? meusSegredos.links : []),
                segredo => { name: segredo.variavel, secretRef: toLower(segredo.noCofre) }
              ),
              [
                { name: 'ASAF_REGISTRO_SEGURO', value: '1' }
                { name: 'PYTHONUNBUFFERED', value: '1' }
                { name: 'DB_POOL_SIZE', value: '2' } // uma conexão para a trava da rodada e uma para o trabalho (tests/test_orcamento_de_conexoes.py)
                { name: 'DB_MAX_OVERFLOW', value: '1' }
                { name: 'API_PUBLICA_URL', value: meusEnderecos.api }
                { name: 'URL_BASE_SITE_PUBLICO', value: meusEnderecos.site }
              ],
              rotina.value.mexeEmArquivos
                ? [
                    { name: 'ARMAZENAMENTO_BLOB_URL', value: 'https://${meusEnderecos.arquivos}.blob.${environment().suffixes.storage}' }
                    { name: 'AZURE_CLIENT_ID', value: identidadeDosArquivos.properties.clientId }
                  ]
                : []
            )
          }
        ]
      }
    }
  }
]
