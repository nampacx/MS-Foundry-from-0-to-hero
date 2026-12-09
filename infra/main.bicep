// STARK workshop: Foundry + monitoring, deployed into an existing resource group (see infra/azd/main.bicep).
targetScope = 'resourceGroup'

param location string = resourceGroup().location
@description('Short environment name, used in resource names.')
param environment string
param principalId string = ''
param principalType string = 'User'
@description('Deploy the stark-mcp Function (chapter 06).')
param enableMcp bool = true
@description('Also deploy the models Content Understanding needs (chapter 14). Off by default: they need extra quota.')
param enableContentUnderstanding bool = false
@description('Also deploy Azure AI Search and connect it to the project (chapter 11). Off by default: the service is billed while it exists.')
param enableSearch bool = false
@description('Also deploy a container registry for advanced chapter A2, the autopilot (billed while it exists, a few cents a day).')
param enableAutopilot bool = false

var cfg = loadJsonContent('config/stark.json')
var deployedModels = enableContentUnderstanding ? concat(cfg.models, cfg.contentUnderstandingModels) : cfg.models
var suffix = toLower(uniqueString(subscription().id, resourceGroup().id))
var tags = { project: 'stark', 'azd-env-name': environment }

var accountName = 'stark-${take(suffix, 8)}'
var projectName = 'stark-workshop'

module monitoring 'modules/monitoring.bicep' = {
  name: 'monitoring'
  params: {
    location: location
    logName: 'log-stark-${environment}'
    appInsightsName: 'appi-stark-${environment}'
    tags: tags
  }
}

module foundry 'modules/foundry.bicep' = {
  name: 'foundry'
  params: {
    location: location
    accountName: accountName
    projectName: projectName
    workspaceId: monitoring.outputs.workspaceId
    appInsightsName: monitoring.outputs.appInsightsName
    models: deployedModels
    tags: tags
  }
}

module mcp 'modules/mcp-function.bicep' = if (enableMcp) {
  name: 'mcp'
  params: {
    location: location
    functionAppName: 'func-stark-mcp-${take(suffix, 8)}'
    planName: 'plan-stark-mcp-${environment}'
    storageName: 'ststark${take(suffix, 10)}'
    appInsightsConnectionString: monitoring.outputs.appInsightsConnectionString
    tags: tags
  }
}

module search 'modules/search.bicep' = if (enableSearch) {
  name: 'search'
  params: {
    location: location
    searchName: 'srch-stark-${take(suffix, 8)}'
    foundryAccountName: foundry.outputs.accountName
    projectName: foundry.outputs.projectName
    principalId: principalId
    principalType: principalType
    tags: tags
  }
}

module registry 'modules/registry.bicep' = if (enableAutopilot) {
  name: 'registry'
  params: {
    location: location
    registryName: 'acrstark${take(suffix, 10)}'
    projectPrincipalId: foundry.outputs.projectPrincipalId
    principalId: principalId
    principalType: principalType
    tags: tags
  }
}

module rbac 'modules/rbac.bicep' = {
  name: 'rbac'
  params: {
    foundryAccountName: foundry.outputs.accountName
    workspaceName: monitoring.outputs.workspaceName
    appInsightsName: monitoring.outputs.appInsightsName
    projectPrincipalId: foundry.outputs.projectPrincipalId
    principalId: principalId
    principalType: principalType
  }
}

output foundryAccountName string = foundry.outputs.accountName
output foundryProjectName string = foundry.outputs.projectName
output foundryProjectId string = foundry.outputs.projectId
output foundryProjectEndpoint string = foundry.outputs.projectEndpoint
output foundryAccountEndpoint string = foundry.outputs.accountEndpoint
output appInsightsName string = monitoring.outputs.appInsightsName
output logAnalyticsWorkspaceId string = monitoring.outputs.workspaceCustomerId
output chatModel string = cfg.chatModel
output judgeModel string = cfg.judgeModel
output fastModel string = cfg.fastModel
output embeddingModel string = cfg.embeddingModel
output mcpFunctionName string = enableMcp ? mcp!.outputs.name : ''
output mcpUrl string = enableMcp ? 'https://${mcp!.outputs.defaultHostName}/runtime/webhooks/mcp' : ''
output contentUnderstandingEnabled bool = enableContentUnderstanding
output searchEnabled bool = enableSearch
output searchEndpoint string = enableSearch ? search!.outputs.endpoint : ''
output searchConnectionName string = enableSearch ? search!.outputs.connectionName : ''
output autopilotEnabled bool = enableAutopilot
output registryName string = enableAutopilot ? registry!.outputs.name : ''
output registryLoginServer string = enableAutopilot ? registry!.outputs.loginServer : ''
