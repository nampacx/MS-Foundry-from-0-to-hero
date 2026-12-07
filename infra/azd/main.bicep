// azd entry point (subscription scope): creates the resource group and deploys ../main.bicep into it.
targetScope = 'subscription'

@minLength(1)
@maxLength(32)
@description('azd environment name, e.g. "dev". Becomes the resource group `rg-stark-<environmentName>`.')
param environmentName string

@description('Azure region. Pick one that offers the models in infra/config/stark.json (default: swedencentral).')
param location string

@description('Signed-in azd user (AZURE_PRINCIPAL_ID): gets the Foundry and Log Analytics roles for the notebooks.')
param principalId string = ''

@description('Type of principalId (AZURE_PRINCIPAL_TYPE).')
param principalType string = 'User'

@description('"true" to deploy the stark-mcp Function (chapter 06).')
param enableMcp string = 'true'

@description('"true" to also deploy the models Content Understanding needs (chapter 14).')
param enableContentUnderstanding string = 'false'

@description('"true" to also deploy Azure AI Search for chapter 11 (billed while it exists).')
param enableSearch string = 'false'

@description('"true" to also deploy a container registry for advanced chapter A2, the autopilot.')
param enableAutopilot string = 'false'

resource rg 'Microsoft.Resources/resourceGroups@2024-03-01' = {
  name: 'rg-stark-${environmentName}'
  location: location
  tags: {
    project: 'stark'
    'azd-env-name': environmentName
  }
}

module stark '../main.bicep' = {
  name: 'stark'
  scope: rg
  params: {
    location: location
    environment: environmentName
    principalId: principalId
    principalType: principalType
    enableMcp: toLower(enableMcp) == 'true'
    enableContentUnderstanding: toLower(enableContentUnderstanding) == 'true'
    enableSearch: toLower(enableSearch) == 'true'
    enableAutopilot: toLower(enableAutopilot) == 'true'
  }
}

output AZURE_RESOURCE_GROUP string = rg.name
output STARK_FOUNDRY_ACCOUNT string = stark.outputs.foundryAccountName
output STARK_FOUNDRY_PROJECT string = stark.outputs.foundryProjectName
output STARK_PROJECT_ENDPOINT string = stark.outputs.foundryProjectEndpoint
output AZURE_AI_PROJECT_ID string = stark.outputs.foundryProjectId
output FOUNDRY_PROJECT_ENDPOINT string = stark.outputs.foundryProjectEndpoint
output AZURE_AI_PROJECT_ENDPOINT string = stark.outputs.foundryProjectEndpoint
output AZURE_AI_PROJECT_NAME string = stark.outputs.foundryProjectName
output AZURE_AI_ACCOUNT_NAME string = stark.outputs.foundryAccountName
output STARK_ACCOUNT_ENDPOINT string = stark.outputs.foundryAccountEndpoint
output STARK_APPINSIGHTS string = stark.outputs.appInsightsName
output STARK_LOG_WORKSPACE_ID string = stark.outputs.logAnalyticsWorkspaceId
output STARK_CHAT_MODEL string = stark.outputs.chatModel
output STARK_JUDGE_MODEL string = stark.outputs.judgeModel
output STARK_FAST_MODEL string = stark.outputs.fastModel
output STARK_EMBEDDING_MODEL string = stark.outputs.embeddingModel
output STARK_MCP_FUNCTION string = stark.outputs.mcpFunctionName
output STARK_MCP_URL string = stark.outputs.mcpUrl
output STARK_ENABLE_CU bool = stark.outputs.contentUnderstandingEnabled
output STARK_ENABLE_SEARCH bool = stark.outputs.searchEnabled
output STARK_SEARCH_ENDPOINT string = stark.outputs.searchEndpoint
output STARK_SEARCH_CONNECTION string = stark.outputs.searchConnectionName
output STARK_ENABLE_AUTOPILOT bool = stark.outputs.autopilotEnabled
output STARK_ACR_NAME string = stark.outputs.registryName
output STARK_ACR_LOGIN_SERVER string = stark.outputs.registryLoginServer
