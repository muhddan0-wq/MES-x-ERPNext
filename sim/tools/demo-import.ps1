# Set up the simulator on a new computer (the demo PC) from a folder made by demo-export.ps1 on the computer
# where it already works. Run it from the repository root, after `git pull`:
#
#   powershell -ExecutionPolicy Bypass -File .\sim\tools\demo-import.ps1 -From E:\erpsim-transfer
#
# It loads the images, recreates every erpsim_* volume with its original labels (so the erpsim.py guards accept
# them), copies ERPSIM_HOME, rebuilds the bench image from this checkout so the sim runs the code you just pulled,
# then starts the simulator (8010) and the sim MES (8082) and checks both.
#
#   -ErpsimHome <folder>  where the settings and secrets go. Default: F:\ERPsessions\erpsim when F: exists,
#                         else C:\ERPsessions\erpsim. Saved as the user variable ERPSIM_HOME.
#   -Replace              this computer already has erpsim_* volumes (an old copy): stop the stacks and replace them.
#                         Without it the script stops and changes nothing.
#   -NoRebuild            keep the packed image as it is (skip `erpsim.py build`).
#   -NoStart              only load; do not start anything.
param(
    [Parameter(Mandatory = $true)][string]$From,
    [string]$ErpsimHome = "",
    [switch]$Replace,
    [switch]$NoRebuild,
    [switch]$NoStart
)
$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $repo
if (-not $ErpsimHome) {
    $ErpsimHome = if ($env:ERPSIM_HOME) { $env:ERPSIM_HOME } elseif (Test-Path "F:\") { "F:\ERPsessions\erpsim" } else { "C:\ERPsessions\erpsim" }
}

function Step([string]$m) { Write-Host ""; Write-Host "== $m" -ForegroundColor Cyan }
function Check([string]$what) { if ($LASTEXITCODE -ne 0) { throw "$what failed (exit code $LASTEXITCODE)" } }

# ---- Checks before anything changes ---------------------------------------------------------------------------
$From = (Resolve-Path $From).Path
$volDir = Join-Path $From "volumes"
foreach ($f in @("images.tar", "manifest.json", "erpsim-home\secrets\erpsim.env")) {
    if (-not (Test-Path (Join-Path $From $f))) { throw "$From has no $f. Make the folder with demo-export.ps1." }
}
docker info --format "{{.ServerVersion}}" *> $null
if ($LASTEXITCODE -ne 0) { throw "Docker is not running. Start Docker Desktop and run this again." }
$py = "$(python --version 2>&1)"
if ($py -notmatch 'Python 3\.(1[2-9]|[2-9]\d)') { throw "Python 3.12 or newer is needed (found: $py). Install it from python.org and tick 'Add to PATH'." }

$manifest = Get-Content (Join-Path $From "manifest.json") -Raw | ConvertFrom-Json
Write-Host "Packed $($manifest.packed_at) from commit $($manifest.commit); this checkout is $("$(git rev-parse --short HEAD)".Trim())"

$packed = @(Get-ChildItem $volDir -Filter "*.tar" | ForEach-Object { $_.BaseName })
$existing = @(docker volume ls --format "{{.Name}}" | Where-Object { $packed -contains $_ })
if ($existing.Count -gt 0) {
    if (-not $Replace) {
        throw "This computer already has $($existing -join ', '). Run again with -Replace to stop the simulator and replace them."
    }
    Step "Removing the old simulator's containers and volumes (-Replace)"
    foreach ($proj in @("erpsim-mes", "erpsim")) {
        $ids = @(docker ps -aq --filter "label=com.docker.compose.project=$proj")
        if ($ids.Count -gt 0) { docker rm -f @ids | Out-Null; Check "removing $proj containers" }
    }
    foreach ($v in $existing) { docker volume rm $v; Check "docker volume rm $v (is a container still using it?)" }
}

# ---- Images ----------------------------------------------------------------------------------------------------
Step "Loading images (a few minutes)"
docker load -i (Join-Path $From "images.tar"); Check "docker load"
$publicTar = Join-Path $From "public-images.tar"
if (Test-Path $publicTar) { docker load -i $publicTar; Check "docker load (public images)" }

# ---- Volumes ---------------------------------------------------------------------------------------------------
Step "Recreating volumes"
foreach ($v in $packed) {
    Write-Host "  $v"
    $createArgs = @("volume", "create")
    $labelFile = Join-Path $volDir "$v.labels.json"
    if (Test-Path $labelFile) {
        $labels = Get-Content $labelFile -Raw | ConvertFrom-Json
        if ($labels) { foreach ($p in $labels.PSObject.Properties) { $createArgs += @("--label", "$($p.Name)=$($p.Value)") } }
    }
    docker @createArgs $v | Out-Null; Check "docker volume create $v"
    docker run --rm --label erpsim.helper=1 -v "${v}:/v" -v "${volDir}:/in:ro" alpine:latest tar -C /v -xpf "/in/$v.tar"
    Check "unpacking volume $v"
}

# ---- ERPSIM_HOME -----------------------------------------------------------------------------------------------
Step "Copying settings and secrets to $ErpsimHome"
robocopy (Join-Path $From "erpsim-home") $ErpsimHome /E /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy failed (exit code $LASTEXITCODE)" }
$global:LASTEXITCODE = 0
[Environment]::SetEnvironmentVariable("ERPSIM_HOME", $ErpsimHome, "User")
$env:ERPSIM_HOME = $ErpsimHome
Write-Host "  ERPSIM_HOME=$ErpsimHome (saved for new terminals too)"

# The sim MES containers reach this computer at HOST_GATEWAY_IP: fixed on Docker Desktop, the bridge gateway otherwise.
$mesEnv = Join-Path $ErpsimHome "mesbox\mesbox-sim.env"
if (Test-Path $mesEnv) {
    $gw = "192.168.65.254"
    if ("$(docker info --format '{{.OperatingSystem}}')" -notmatch "Docker Desktop") {
        $gw = "$(docker network inspect bridge --format '{{(index .IPAM.Config 0).Gateway}}')".Trim()
    }
    $lines = Get-Content $mesEnv | ForEach-Object { if ($_ -match '^HOST_GATEWAY_IP=') { "HOST_GATEWAY_IP=$gw" } else { $_ } }
    [System.IO.File]::WriteAllLines($mesEnv, [string[]]$lines, (New-Object System.Text.UTF8Encoding($false)))
}

# ---- Rebuild from this checkout, start, check ------------------------------------------------------------------
if (-not $NoRebuild) {
    $base = (Select-String -Path "sim\bench\Dockerfile" -Pattern '^FROM\s+(\S+)' | Select-Object -First 1).Matches[0].Groups[1].Value
    docker image inspect $base --format "{{.Id}}" *> $null
    if ($LASTEXITCODE -eq 0) {
        Step "Rebuilding erpsim-bench:v16 from this checkout"
        docker tag erpsim-bench:v16 erpsim-bench:v16-packed; Check "docker tag"
        python sim/erpsim.py build; Check "erpsim.py build"
    } else {
        $global:LASTEXITCODE = 0
        Write-Host "  base image $base was not packed: running the packed image as it is" -ForegroundColor Yellow
    }
}
if ($NoStart) { Write-Host "Loaded. Start with: python sim/erpsim.py up ; python sim/erpsim.py mes-up"; exit 0 }

Step "Starting the simulator (first start can take a few minutes)"
python sim/erpsim.py up; Check "erpsim.py up"
Step "Starting the sim MES (the first start downloads AppSmith, about 2.5 GB)"
python sim/erpsim.py mes-up; Check "erpsim.py mes-up"

Step "Checking"
python sim/erpsim.py status
python sim/erpsim.py mes-verify; $mesOk = ($LASTEXITCODE -eq 0)
python sim/simsession.py status; $simOk = ($LASTEXITCODE -eq 0)

$admin = Select-String -Path (Join-Path $ErpsimHome "secrets\erpsim.env") -Pattern "^ERPSIM_ADMIN_PASSWORD=" -Quiet
Write-Host ""
Write-Host ("=" * 72)
if ($mesOk -and $simOk) { Write-Host "The demo PC is ready" -ForegroundColor Green }
else { Write-Host "Started, but a check above failed: read its message" -ForegroundColor Yellow }
Write-Host "  Sim console:  http://localhost:8010/sim-console   (Administrator / ERPSIM_ADMIN_PASSWORD)"
Write-Host "  Sim ERPNext:  http://localhost:8010/app"
Write-Host "  Sim MES:      http://localhost:8082               (MES_ADMIN_EMAIL / MES_ADMIN_PASSWORD)"
Write-Host "  Passwords:    $ErpsimHome\secrets\erpsim.env and $ErpsimHome\mesbox\mesbox-sim.env"
if (-not $admin) { Write-Host "  (ERPSIM_ADMIN_PASSWORD was not found in erpsim.env)" -ForegroundColor Yellow }
Write-Host ("=" * 72)
