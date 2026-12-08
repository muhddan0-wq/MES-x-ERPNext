# Pack the working simulator on THIS computer so another computer (the demo PC) can run it without the live
# ERPNext stack. Run it on the computer where `python sim/erpsim.py up` already works.
#
#   powershell -ExecutionPolicy Bypass -File .\sim\tools\demo-export.ps1 -Out E:\erpsim-transfer
#
# What goes into -Out (plan on 10 to 20 GB):
#   images.tar          erpsim-bench:v16 and its base image (the base is needed to rebuild after a git pull)
#   public-images.tar   only with -IncludePublicImages: mariadb, redis and alpine, for a demo PC with poor internet
#   volumes\<name>.tar  every erpsim_* volume (sim DB, sites, baselines, sim MES AppSmith), with <name>.labels.json
#   erpsim-home\        ERPSIM_HOME: secrets, baseline, build context, sim MES settings (the live dump is left out)
#   manifest.json       what was packed, from which commit
#
# The stacks are stopped first so the database files are consistent. Nothing is deleted on this computer, and
# nothing of the live stack (comp_demo, port 8000) is read or touched. The folder holds sim-only passwords and
# API keys: move it on a drive you control, and delete it once the demo PC runs.
param(
    [Parameter(Mandatory = $true)][string]$Out,
    [string]$ErpsimHome = "",
    [switch]$IncludePublicImages,
    [switch]$NoRestart
)
$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $repo
if (-not $ErpsimHome) { $ErpsimHome = if ($env:ERPSIM_HOME) { $env:ERPSIM_HOME } else { "F:\ERPsessions\erpsim" } }

function Step([string]$m) { Write-Host ""; Write-Host "== $m" -ForegroundColor Cyan }
function Check([string]$what) { if ($LASTEXITCODE -ne 0) { throw "$what failed (exit code $LASTEXITCODE)" } }

docker info --format "{{.ServerVersion}}" *> $null
if ($LASTEXITCODE -ne 0) { throw "Docker is not running. Start Docker Desktop and run this again." }
if (-not (Test-Path (Join-Path $ErpsimHome "secrets\erpsim.env"))) {
    throw "No simulator found at $ErpsimHome (secrets\erpsim.env is missing). Pass -ErpsimHome <folder>."
}
$env:ERPSIM_HOME = $ErpsimHome

$volDir = Join-Path $Out "volumes"
New-Item -ItemType Directory -Force -Path $volDir | Out-Null
$Out = (Resolve-Path $Out).Path
$volDir = (Resolve-Path $volDir).Path

$vols = @(docker volume ls --format "{{.Name}}" | Where-Object { $_ -match '^erpsim_' -and $_ -notmatch 'guardtest' })
foreach ($need in @("erpsim_db_data", "erpsim_bench_sites", "erpsim_db_baseline", "erpsim_sites_baseline")) {
    if ($vols -notcontains $need) { throw "Volume $need is missing; this computer has no complete simulator to pack." }
}

Step "Stopping the sim MES and the simulator (volumes are kept)"
python sim/erpsim.py mes-down; Check "erpsim.py mes-down"
python sim/erpsim.py down; Check "erpsim.py down"

Step "Saving images"
$images = @("erpsim-bench:v16")
$base = (Select-String -Path "sim\bench\Dockerfile" -Pattern '^FROM\s+(\S+)' | Select-Object -First 1).Matches[0].Groups[1].Value
docker image inspect $base --format "{{.Id}}" *> $null
if ($LASTEXITCODE -eq 0) { $images += $base } else {
    Write-Host "  base image $base not found: the demo PC can run the simulator but not rebuild it" -ForegroundColor Yellow
}
Write-Host "  $($images -join ', ') -> images.tar (several GB, takes a few minutes)"
docker save -o (Join-Path $Out "images.tar") @images; Check "docker save"
if ($IncludePublicImages) {
    $public = @("mariadb:11.8", "redis:6.2-alpine", "alpine:latest")
    foreach ($p in $public) { docker pull $p; Check "docker pull $p" }
    docker save -o (Join-Path $Out "public-images.tar") @public; Check "docker save (public images)"
}

Step "Saving volumes"
foreach ($v in $vols) {
    Write-Host "  $v"
    docker volume inspect $v --format "{{json .Labels}}" | Set-Content -Encoding ASCII (Join-Path $volDir "$v.labels.json")
    Check "docker volume inspect $v"
    docker run --rm --label erpsim.helper=1 -v "${v}:/v:ro" -v "${volDir}:/out" alpine:latest tar -C /v -cf "/out/$v.tar" .
    Check "packing volume $v"
}

Step "Copying ERPSIM_HOME ($ErpsimHome) without the live dump"
robocopy $ErpsimHome (Join-Path $Out "erpsim-home") /E /XD live-dump /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy failed (exit code $LASTEXITCODE)" }
$global:LASTEXITCODE = 0

$manifest = [ordered]@{
    packed_at = (Get-Date).ToString("s")
    commit    = "$(git rev-parse --short HEAD)".Trim()
    branch    = "$(git rev-parse --abbrev-ref HEAD)".Trim()
    images    = $images
    public_images = $IncludePublicImages.IsPresent
    volumes   = $vols
}
$manifest | ConvertTo-Json | Set-Content -Encoding UTF8 (Join-Path $Out "manifest.json")

if (-not $NoRestart) {
    Step "Starting the simulator here again"
    python sim/erpsim.py up; Check "erpsim.py up"
    python sim/erpsim.py mes-up; Check "erpsim.py mes-up"
}

$size = (Get-ChildItem $Out -Recurse -File | Measure-Object Length -Sum).Sum / 1GB
Write-Host ""
Write-Host ("=" * 72)
Write-Host ("Packed into {0} ({1:N1} GB), from commit {2}" -f $Out, $size, $manifest.commit) -ForegroundColor Green
Write-Host "Copy that folder to the demo PC, then there run:"
Write-Host "  powershell -ExecutionPolicy Bypass -File .\sim\tools\demo-import.ps1 -From <copied folder>"
Write-Host ("=" * 72)
