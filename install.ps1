# Defilade_zh: keep the published command stable even when GitHub caches this launcher.
[CmdletBinding()]
param(
    [string]$Lang,
    [switch]$NoMenu,
    [switch]$Uninstall,
    [string]$Target,
    [string]$GameDir,
    [string]$ZipPath,
    [string]$Repo
)

# Use a child scope: irm | iex must never reuse a response left in this window.
& {
    param($options)
    $ErrorActionPreference = "Stop"
    $ProgressPreference = "SilentlyContinue"
    $uri = "https://api.github.com/repos/Minidoracat/Defilade_zh/contents/scripts/install.ps1?ref=main&t=$([DateTime]::UtcNow.Ticks)"
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri $uri -Headers @{Accept="application/vnd.github.raw+json"} -TimeoutSec 30
    } catch {
        if ([int]$_.Exception.Response.StatusCode -notin 403, 429) { throw }
        Write-Warning "GitHub API unavailable. GitHub Raw may serve a cached installer."
        $response = Invoke-WebRequest -UseBasicParsing -Uri "https://raw.githubusercontent.com/Minidoracat/Defilade_zh/main/scripts/install.ps1" -TimeoutSec 30
    }
    $installer = [Text.Encoding]::UTF8.GetString($response.RawContentStream.ToArray())
    if ($response.StatusCode -ne 200 -or -not $installer.TrimEnd().EndsWith("`n# Defilade_zh install.ps1 EOF")) {
        throw "Defilade_zh: incomplete or invalid installer. Please retry."
    }
    & ([scriptblock]::Create($installer)) @options
} $PSBoundParameters
