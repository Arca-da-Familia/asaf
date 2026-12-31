// O que as rotinas do Azure (infra/rotinas.bicep) precisam ANTES de existir: as identidades, o que cada uma pode, e o alerta de rotina parada. Aplicado UMA vez por
// ambiente, por quem é dono da assinatura (a identidade do GitHub não pode dar permissão a ninguém, e assim deve continuar). RUNBOOK.md, seção 10.
//
// - "cofre": lê segredos (só `get`) e baixa a imagem. O cofre dá acesso por inteiro, não segredo a segredo; por isso as tarefas não entregam essa identidade ao
//   programa que roda nelas (`lifecycle: None`).
// - "arquivos": lê e apaga arquivos só nos contêineres listados.
// - O alerta (só na produção) procura a linha "terminou: <rotina>, certo". Sem ela no prazo, manda e-mail pela conta do próprio Azure: funciona também quando o
//   banco, o nosso e-mail ou a própria tarefa está fora do ar. Um e-mail quando para e um quando volta, por rotina.

@allowed(['producao', 'homologacao'])
param ambiente string

@description('Quem recebe o alerta de rotina parada')
param emailDoAlerta string = ''

param cofre string = 'kv-asaf-arca'
param registro string = 'asafregistry'
param espacoDeRegistros string = 'workspace-ssociacaoPYDO'

var producao = ambiente == 'producao'
var sufixo = producao ? '' : '-hml'
var contaDeArquivos = producao ? 'stasafprivado' : 'stasafhmlprivado'
var conteineres = ['fotos-diretoria', 'fotos-associados', 'documentos-emitidos']

var papelBaixarImagem = '7f951dda-4ed3-4680-a7ca-43fe172d538d' // AcrPull
var papelMexerEmArquivos = 'ba92f5b4-2d11-453d-a403-e96b0029c9fe' // Storage Blob Data Contributor

resource identidadeDoCofre 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'asaf-rotinas-cofre${sufixo}'
  location: resourceGroup().location
}
resource identidadeDosArquivos 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'asaf-rotinas-arquivos${sufixo}'
  location: resourceGroup().location
}

resource cofreDeSegredos 'Microsoft.KeyVault/vaults@2023-07-01' existing = {
  name: cofre
}
// 'add' acrescenta esta permissão e deixa as outras como estão
resource lerSegredos 'Microsoft.KeyVault/vaults/accessPolicies@2023-07-01' = {
  parent: cofreDeSegredos
  name: 'add'
  properties: {
    accessPolicies: [
      {
        tenantId: identidadeDoCofre.properties.tenantId
        objectId: identidadeDoCofre.properties.principalId
        permissions: { secrets: ['get'] }
      }
    ]
  }
}

resource servidorDeImagens 'Microsoft.ContainerRegistry/registries@2023-07-01' existing = {
  name: registro
}
resource baixarImagem 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: servidorDeImagens
  name: guid(servidorDeImagens.id, identidadeDoCofre.id, papelBaixarImagem)
  properties: {
    principalId: identidadeDoCofre.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', papelBaixarImagem)
  }
}

resource arquivos 'Microsoft.Storage/storageAccounts@2023-05-01' existing = {
  name: contaDeArquivos
  resource servico 'blobServices' existing = {
    name: 'default'
    resource conteiner 'containers' existing = [for nome in conteineres: { name: nome }]
  }
}
resource mexerEmArquivos 'Microsoft.Authorization/roleAssignments@2022-04-01' = [
  for (nome, i) in conteineres: {
    scope: arquivos::servico::conteiner[i]
    name: guid(arquivos.id, nome, identidadeDosArquivos.id, papelMexerEmArquivos)
    properties: {
      principalId: identidadeDosArquivos.properties.principalId
      principalType: 'ServicePrincipal'
      roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', papelMexerEmArquivos)
    }
  }
]

resource registros 'Microsoft.OperationalInsights/workspaces@2023-09-01' existing = {
  name: espacoDeRegistros
}
resource quemRecebe 'Microsoft.Insights/actionGroups@2023-01-01' = if (producao) {
  name: 'asaf-rotina-parada'
  location: 'global'
  properties: {
    groupShortName: 'ASAFrotina'
    enabled: true
    emailReceivers: [{ name: 'responsavel', emailAddress: emailDoAlerta, useCommonAlertSchema: true }]
  }
}
resource rotinaParada 'Microsoft.Insights/scheduledQueryRules@2023-12-01' = if (producao) {
  name: 'asaf-rotina-parada'
  location: resourceGroup().location
  kind: 'LogAlert'
  properties: {
    displayName: 'Rotina automática da ASAF parada ou com falha'
    description: 'A rotina indicada não termina certo há mais tempo do que devia. O que fazer: RUNBOOK.md, seção 10.'
    severity: 1
    enabled: true
    scopes: [registros.id]
    evaluationFrequency: 'PT15M'
    windowSize: 'PT1H'
    overrideQueryTimeRange: 'P2D'
    autoMitigate: true
    criteria: {
      allOf: [
        {
          query: loadTextContent('rotina-parada.kql')
          timeAggregation: 'Count'
          operator: 'GreaterThan'
          threshold: 0
          dimensions: [{ name: 'rotina', operator: 'Include', values: ['*'] }]
          failingPeriods: { numberOfEvaluationPeriods: 1, minFailingPeriodsToAlert: 1 }
        }
      ]
    }
    actions: { actionGroups: [quemRecebe.id] }
  }
}
