@description('Region für alle Ressourcen.')
param location string

@description('Tags für alle Ressourcen.')
param tags object

@description('Eindeutiges Kürzel zur Benennung der Ressourcen.')
param resourceToken string

// Rollen-ID: "Cognitive Services User" (Zugriff auf die Datenebene via Entra ID)
var cognitiveServicesUserRoleId = 'a97b65f3-24c7-4388-baec-2e87135dc908'

var aiName = 'ai-${resourceToken}'

// Eine Multi-Service "Azure AI Services"-Ressource: deckt Language (PII) UND
// Content Understanding (OCR) ab. Nur Entra-ID-Auth (Schlüssel deaktiviert).
resource ai 'Microsoft.CognitiveServices/accounts@2024-10-01' = {
  name: aiName
  location: location
  tags: tags
  kind: 'AIServices'
  sku: {
    name: 'S0'
  }
  properties: {
    customSubDomainName: aiName
    publicNetworkAccess: 'Enabled'
    disableLocalAuth: true
  }
}

resource plan 'Microsoft.Web/serverfarms@2023-12-01' = {
  name: 'plan-${resourceToken}'
  location: location
  tags: tags
  kind: 'linux'
  sku: {
    name: 'B1'
  }
  properties: {
    reserved: true
  }
}

// Web-App (FastAPI/uvicorn) mit System-Managed-Identity für den Zugriff auf die AI-Ressource.
resource web 'Microsoft.Web/sites@2023-12-01' = {
  name: 'app-${resourceToken}'
  location: location
  tags: union(tags, { 'azd-service-name': 'web' })
  kind: 'app,linux'
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    serverFarmId: plan.id
    httpsOnly: true
    siteConfig: {
      linuxFxVersion: 'PYTHON|3.12'
      appCommandLine: 'python -m uvicorn app:app --host 0.0.0.0 --port 8000'
      ftpsState: 'Disabled'
      minTlsVersion: '1.2'
      appSettings: [
        {
          name: 'SCM_DO_BUILD_DURING_DEPLOYMENT'
          value: 'true'
        }
        {
          name: 'LANGUAGE_ENDPOINT'
          value: ai.properties.endpoint
        }
        {
          name: 'CONTENT_UNDERSTANDING_ENDPOINT'
          value: ai.properties.endpoint
        }
      ]
    }
  }
}

// Managed Identity der Web-App darf die AI-Datenebene nutzen.
resource aiRoleAssignment 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(ai.id, web.id, cognitiveServicesUserRoleId)
  scope: ai
  properties: {
    principalId: web.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', cognitiveServicesUserRoleId)
  }
}

output AI_ENDPOINT string = ai.properties.endpoint
output WEB_URI string = 'https://${web.properties.defaultHostName}'
