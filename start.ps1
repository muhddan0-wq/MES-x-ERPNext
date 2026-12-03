# MES in a box, Windows: asks for the ERPNext connection once, then builds and starts everything.
#   powershell -ExecutionPolicy Bypass -File .\start.ps1           first start, or start again
#   powershell -ExecutionPolicy Bypass -File .\start.ps1 -Reconfigure   ask for the ERPNext values again
param([switch]$Reconfigure)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$envFile = Join-Path $PSScriptRoot ".env"

docker info --format "{{.ServerVersion}}" *> $null
if ($LASTEXITCODE -ne 0) { throw "Docker is not running. Start Docker Desktop and run this again." }

if (-not (Test-Path $envFile)) { Copy-Item (Join-Path $PSScriptRoot ".env.example") $envFile }
$lines = [System.Collections.Generic.List[string]](Get-Content $envFile)

function Get-EnvValue([string]$Name) {
    foreach ($l in $lines) { if ($l -match "^$Name=(.*)$") { return $Matches[1].Trim() } }
    return ""
}
function Set-EnvValue([string]$Name, [string]$Value) {
    for ($i = 0; $i -lt $lines.Count; $i++) {
        if ($lines[$i] -match "^$Name=") { $lines[$i] = "$Name=$Value"; return }
    }
    $lines.Add("$Name=$Value")
}
function Ask([string]$Name, [string]$Prompt, [switch]$Secret) {
    $have = Get-EnvValue $Name
    if ($have -and -not $Reconfigure) { return }
    while ($true) {
        if ($Secret) {
            $s = Read-Host -AsSecureString "$Prompt"
            $v = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($s))
        } else {
            $shown = if ($have) { " [$have]" } else { "" }
            $v = Read-Host "$Prompt$shown"
            if (-not $v) { $v = $have }
        }
        if ($v -and $v.Contains('$')) { Write-Host "  The value can't contain a dollar sign; try again."; continue }
        if ($v) { Set-EnvValue $Name $v.Trim(); return }
    }
}

Ask "ERPNEXT_URL" "ERPNext address as you open it in the browser (e.g. http://localhost:8000)"
Ask "ERPNEXT_API_KEY" "ERPNext API key"
Ask "ERPNEXT_API_SECRET" "ERPNext API secret" -Secret
Ask "MES_ADMIN_EMAIL" "MES login email (best: your ERPNext user's email)"
Ask "MES_ADMIN_PASSWORD" "MES login password (8+ characters)" -Secret

# How containers reach this computer: Docker Desktop has a fixed address; Docker Engine uses the bridge gateway.
$os = docker info --format "{{.OperatingSystem}}"
$gw = "192.168.65.254"
if ($os -notmatch "Docker Desktop") {
    $gw = (docker network inspect bridge --format "{{(index .IPAM.Config 0).Gateway}}").Trim()
}
Set-EnvValue "HOST_GATEWAY_IP" $gw

$utf8 = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllLines($envFile, $lines, $utf8)

$port = Get-EnvValue "MES_PORT"; if (-not $port) { $port = "8081" }
Write-Host "Building and starting MES in a box (first start downloads AppSmith, about 2.5 GB, and takes a few minutes)..."
docker compose build setup
if ($LASTEXITCODE -ne 0) { throw "Building the setup image failed" }
docker compose up -d appsmith
if ($LASTEXITCODE -ne 0) { throw "Starting AppSmith failed" }
# The setup job runs on every start: it is idempotent and picks up a changed key or URL.
docker compose up -d --force-recreate --no-deps setup | Out-Null
docker compose logs -f setup
$code = (docker compose ps -a setup --format "{{.ExitCode}}").Trim()
if ($code -ne "0") {
    Write-Host ""
    Write-Host "Setup did not finish (see the message above). Fix .env, then run .\start.ps1 again."
    exit 1
}
Write-Host ""
Write-Host "MES in a box is running at http://localhost:$port"
