targetScope = 'subscription'

@minLength(1)
@maxLength(64)
@description('Name der azd-Umgebung – wird zur Benennung der Ressourcen verwendet.')
param environmentName string

@minLength(1)
@description('Region für alle Ressourcen. Muss Azure AI Content Understanding unterstützen.')
@allowed([
  'australiaeast'
  'eastus'
  'eastus2'
  'japaneast'
  'northeurope'
  'southcentralus'
  'southeastasia'
  'swedencentral'
  'uksouth'
  'westeurope'
  'westus'
  'westus3'
])
param location string

var tags = { 'azd-env-name': environmentName }
var resourceToken = toLower(uniqueString(subscription().id, environmentName, location))

resource rg 'Microsoft.Resources/resourceGroups@2024-03-01' = {
  name: 'rg-${environmentName}'
  location: location
  tags: tags
}

module resources 'resources.bicep' = {
  name: 'resources'
  scope: rg
  params: {
    location: location
    tags: tags
    resourceToken: resourceToken
  }
}

// Diese Outputs schreibt azd in die .azure/<env>/.env (u. a. für lokale Läufe).
output AZURE_LOCATION string = location
output AZURE_TENANT_ID string = tenant().tenantId
output LANGUAGE_ENDPOINT string = resources.outputs.AI_ENDPOINT
output CONTENT_UNDERSTANDING_ENDPOINT string = resources.outputs.AI_ENDPOINT
output WEB_URI string = resources.outputs.WEB_URI
