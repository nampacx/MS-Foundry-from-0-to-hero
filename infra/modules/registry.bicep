// Optional Azure Container Registry for advanced chapter A2 (the F.R.I.D.A.Y. autopilot).
// An autopilot is a hosted agent in container mode: scripts/autopilot.py builds the image here with `az acr build`
// (no Docker on your machine) and the project pulls it. Not run on a live subscription yet: check it with
// `azd provision --preview` first.
param location string
param registryName string
param projectPrincipalId string
param tags object

@description('Object id of the operator; empty = no role assignment for the operator.')
param principalId string
param principalType string

// AcrPull: the project's managed identity pulls the image when the hosted agent starts.
var acrPullRoleId = '7f951dda-4ed3-4680-a7ca-43fe172d538d'
// Container Registry Tasks Contributor: the operator runs `az acr build` (a remote build is an ACR Tasks quick build).
var acrTasksContributorRoleId = 'fb382eab-e894-4461-af04-94435c366c3f'

resource registry 'Microsoft.ContainerRegistry/registries@2023-07-01' = {
  name: registryName
  location: location
  tags: tags
  sku: { name: 'Basic' }
  properties: {
    adminUserEnabled: false // Entra ID only: no admin password
    publicNetworkAccess: 'Enabled'
  }
}

resource projectPull 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(registry.id, projectPrincipalId, acrPullRoleId)
  scope: registry
  properties: {
    principalId: projectPrincipalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', acrPullRoleId)
  }
}

resource operatorBuild 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(principalId)) {
  name: guid(registry.id, principalId, acrTasksContributorRoleId)
  scope: registry
  properties: {
    principalId: principalId
    principalType: principalType
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', acrTasksContributorRoleId)
  }
}

output name string = registry.name
output loginServer string = registry.properties.loginServer
