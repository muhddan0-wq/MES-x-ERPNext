# One-shot: switch the SIMULATOR's MES from AppSmith to the web MES (docs/MES-WEB.md section 7) and test it.
# Sim only: every step goes through sim/erpsim.py / sim/simsession.py, whose guards refuse the live stack (8000, 8081,
# comp_demo). Stops at the first failing step. Everything is also written to mes-web-go.log in the repo folder.
#
#   powershell -ExecutionPolicy Bypass -File sim\mes-web-go.ps1
#
# Add -NoBrowser to skip the Chrome page checks (if Playwright is not set up), -SkipTests to stop after the install.
param([switch]$NoBrowser, [switch]$SkipTests)

$ErrorActionPreference = "Continue"      # docker and python print progress on stderr; only exit codes decide
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo
$log = Join-Path $repo "mes-web-go.log"
Start-Transcript -Path $log -Force | Out-Null

function Step($title, [scriptblock]$cmd) {
    Write-Host "`n===== $title" -ForegroundColor Cyan
    & $cmd 2>&1 | Out-Default
    if ($LASTEXITCODE -ne 0) {
        Write-Host "FAILED at: $title (exit $LASTEXITCODE). Send mes-web-go.log (in the repo folder) to Claude." -ForegroundColor Red
        Stop-Transcript | Out-Null
        exit 1
    }
}

$nb = @(); if ($NoBrowser) { $nb = @("--no-browser") }
$branch = (git rev-parse --abbrev-ref HEAD)
if ($branch -ne "claude/lucid-faraday-1te689") {
    Write-Host "Run first: git switch claude/lucid-faraday-1te689   (this folder is on $branch)" -ForegroundColor Red
    Stop-Transcript | Out-Null
    exit 1
}

# Docker on a PC short of memory can freeze (docker ps never returns). Check it answers before doing anything.
function DockerAnswers([int]$seconds) {
    $job = Start-Job { docker ps -q 2>&1 | Out-Null; $LASTEXITCODE }
    if (Wait-Job $job -Timeout $seconds) { $rc = Receive-Job $job; Remove-Job $job; return ($rc -eq 0) }
    Stop-Job $job; Remove-Job $job -Force; return $false
}
function Memory($title) {
    Write-Host "`n===== $title" -ForegroundColor Cyan
    $job = Start-Job { docker stats --no-stream --format "table {{.Name}}\t{{.MemUsage}}" 2>&1 }
    if (Wait-Job $job -Timeout 60) { Receive-Job $job | Out-Default } else { Write-Host "(docker stats did not answer in 60 s; skipped)" }
    Remove-Job $job -Force
}

Write-Host "`n===== Docker answers?" -ForegroundColor Cyan
if (-not (DockerAnswers 30)) {
    Write-Host "Docker does not answer (docker ps hangs or fails). Docker is frozen, usually WSL out of memory." -ForegroundColor Red
    Write-Host "Fix: run  wsl --shutdown , quit and reopen Docker Desktop, wait for 'Engine running', then run this script again." -ForegroundColor Red
    Stop-Transcript | Out-Null
    exit 1
}
Write-Host "ok"
Memory "memory before"
Step "stop AppSmith (sim MES)"  { python sim/erpsim.py mes-down }
Step "build the sim image"      { python sim/erpsim.py build }
Step "start the sim"            { python sim/erpsim.py up }
Step "reset to a clean sim"     { python sim/simsession.py reset --stop-active }
Step "install the web MES"      { python sim/erpsim.py mes-web-setup @nb }
Step "save as the new baseline" { python sim/erpsim.py snapshot }
if (-not $SkipTests) {
    $env:ERPSIM_MES = "web"
    Step "MES OEE vs simulator OEE" { python sim/simsession.py mes-oee-test @nb }
    Step "end-to-end test"          { python sim/simsession.py e2e-test @nb }
}
Memory "memory after"
Write-Host "`nALL DONE. Open http://localhost:8010/mes/ and sign in with your ERPNext login." -ForegroundColor Green
Stop-Transcript | Out-Null
