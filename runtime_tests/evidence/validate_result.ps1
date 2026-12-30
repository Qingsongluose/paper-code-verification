param(
    [Parameter(Mandatory = $true)]
    [string]$ResultPath,

    [string]$SchemaPath = (Join-Path $PSScriptRoot 'schema\run-result.schema.json')
)

$ErrorActionPreference = 'Stop'
$valid = Get-Content -LiteralPath $ResultPath -Raw -Encoding UTF8 |
    Test-Json -SchemaFile $SchemaPath

if (-not $valid) {
    throw "Schema validation failed: $ResultPath"
}

Write-Output "Schema validation passed: $ResultPath"
