# One command that brings every site of this demo up on this PC, checks each one, and ends with the links.
#
#   powershell -ExecutionPolicy Bypass -File .\setup-all.ps1
#
# Safe to run again at any time: every step first checks what is already there and only does what is missing.
#
#   Live ERPNext        http://localhost:8000            (comp_demo containers, erpnext-v16-integrations-demo)
#   Simulator ERPNext   http://localhost:8010            (erpsim, sim/erpsim.py)
#   Sim console         http://localhost:8010/sim-console
#   Web MES on the sim  http://localhost:8010/mes/       (mes_web app on the simulator: the MES, no AppSmith)
#   Lowdefy copilot     http://localhost:3011            (erpnext-copilot, Node on Windows, reads the live ERPNext)
#
# No AppSmith by default: Docker has ~2 GB here, and the web MES on 8010 replaces it. The AppSmith MES containers
# (8081 live, 8082 sim) are stopped and the 8081 container is removed; their data volumes are kept.
#
# Options:
#   -WithLiveAppSmith  keep / start the AppSmith MES on 8081 (needs ~600 MB more; start.ps1 creates it if missing).
#   -KeepSimAppSmith   leave the simulator's AppSmith (8082) running.
#   -RebuildSimImage   rebuild the simulator image even when it already has the web MES app.
#   -SkipSim           no simulator.
#   -SkipCopilot       do not start Lowdefy copilot.
param([switch]$WithLiveAppSmith, [switch]$KeepSimAppSmith, [switch]$RebuildSimImage, [switch]$SkipSim, [switch]$SkipCopilot)

$ErrorActionPreference = "Continue"      # docker and python print progress on stderr; exit codes decide
$repo = $PSScriptRoot
Set-Location $repo
$log = Join-Path $repo "setup-all.log"
Start-Transcript -Path $log -Force | Out-Null
$problems = New-Object System.Collections.Generic.List[string]

function Title($t) { Write-Host "`n===== $t" -ForegroundColor Cyan }
function Ok($t)    { Write-Host "ok    $t" -ForegroundColor Green }
function Warn($t)  { Write-Host "WARN  $t" -ForegroundColor Yellow; $script:problems.Add($t) }
function Stop-Setup($t) {
    Write-Host "`nSTOPPED: $t" -ForegroundColor Red
    Write-Host "Everything this run printed is in $log" -ForegroundColor Red
    Stop-Transcript | Out-Null
    exit 1
}
# HTTP status of a URL without following redirects ("000" = no answer).
function Http($url, [int]$seconds = 20) {
    $code = & curl.exe -s -o NUL -w "%{http_code}" --max-time $seconds $url 2>$null
    if (-not $code) { return "000" }
    return "$code"
}
function Wait-Http($url, [string[]]$want, [int]$minutes, $what) {
    $deadline = (Get-Date).AddMinutes($minutes); $t0 = Get-Date
    Write-Host -NoNewline "      waiting for $what "
    while ((Get-Date) -lt $deadline) {
        if ($want -contains (Http $url 15)) { Write-Host (" up after {0:N0}s" -f ((Get-Date) - $t0).TotalSeconds); return $true }
        Write-Host -NoNewline "."; Start-Sleep -Seconds 5
    }
    Write-Host " no answer after $minutes min"; return $false
}
function Docker-Answers([int]$seconds) {
    $job = Start-Job { docker ps -q 2>&1 | Out-Null; $LASTEXITCODE }
    if (Wait-Job $job -Timeout $seconds) { $rc = Receive-Job $job; Remove-Job $job; return ($rc -eq 0) }
    Stop-Job $job; Remove-Job $job -Force; return $false
}
function Container-Exists($name) { $n = docker ps -a --filter "name=^/$name$" --format "{{.Names}}"; return [bool]$n }
function Image-Exists($name) { docker image inspect $name *> $null; return ($LASTEXITCODE -eq 0) }

# ---------------------------------------------------------------------------------------------------- 1. Docker
Title "1/6  Docker"
if (-not (Docker-Answers 30)) {
    # Docker Desktop installs per machine (Program Files) or per user (AppData\Local\Programs\DockerDesktop).
    $dd = @("$env:ProgramFiles\Docker\Docker\Docker Desktop.exe",
            "$env:LOCALAPPDATA\Programs\DockerDesktop\Docker Desktop.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($dd) {
        Write-Host "      Docker does not answer; starting Docker Desktop (up to 4 minutes)"
        Start-Process $dd
        $deadline = (Get-Date).AddMinutes(4)
        while ((Get-Date) -lt $deadline -and -not (Docker-Answers 20)) { Start-Sleep -Seconds 10 }
    }
    if (-not (Docker-Answers 30)) {
        Stop-Setup ("Docker does not answer. It is usually frozen because WSL ran out of memory. Run  wsl --shutdown ,`n" +
                    "quit and reopen Docker Desktop, wait for 'Engine running', then run this script again.")
    }
}
$mem = [math]::Round(([double](docker info --format "{{.MemTotal}}")) / 1GB, 1)
Ok "Docker answers ($mem GB for containers)"

# ---------------------------------------------------------------------------------------------------- 2. Live ERPNext
Title "2/6  Live ERPNext (8000)"
$live = @("comp_demo-db-1", "comp_demo-redis-cache-1", "comp_demo-redis-queue-1", "comp_demo-bench-1")
$liveUrl = "http://localhost:8000"
if ((Http "$liveUrl/api/method/ping") -eq "200") {
    Ok "already running"
} elseif (Container-Exists "comp_demo-bench-1") {
    docker start @live | Out-Null
    if (Wait-Http "$liveUrl/api/method/ping" @("200") 6 "ERPNext on 8000") { Ok "started" }
    else { Warn "live ERPNext did not answer on 8000. Check: docker logs comp_demo-bench-1" }
} else {
    Warn ("the live ERPNext containers do not exist on this PC. Create them once (25-40 min) with:`n" +
          "      cd C:\Users\Admin\ERPNext-Demo\erpnext-v16-integrations-demo ; powershell -ExecutionPolicy Bypass -File .\up.ps1")
}

# ---------------------------------------------------------------------------------------------------- 3. AppSmith
$mesUrl = "http://localhost:8081"
$mesLink = $mesUrl
if ($WithLiveAppSmith) {
    Title "3/6  Live MES in AppSmith (8081)"
    if ((Http "$mesUrl/api/v1/health") -eq "200") {
        Ok "already running"
    } elseif (Container-Exists "mesbox-appsmith-1") {
        docker start mesbox-appsmith-1 | Out-Null
        if (Wait-Http "$mesUrl/api/v1/health" @("200") 10 "AppSmith on 8081 (1-3 min)") { Ok "started" }
        else { Warn "AppSmith did not become healthy on 8081. Check: docker logs mesbox-appsmith-1" }
    } else {
        Write-Host "      creating the AppSmith MES with start.ps1 (asks for the ERPNext key the first time)"
        & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $repo "start.ps1")
        if ($LASTEXITCODE -ne 0) { Warn "start.ps1 did not finish; run it on its own to see why" }
    }
    if (Container-Exists "mesbox-setup-1") {
        $open = docker logs mesbox-setup-1 2>&1 | Select-String -Pattern '^\s*Open:\s+(\S+)' | Select-Object -Last 1
        if ($open) { $mesLink = $open.Matches[0].Groups[1].Value }
    }
} else {
    Title "3/6  AppSmith MES off (the web MES on 8010 replaces it)"
    if (Container-Exists "mesbox-appsmith-1") {
        docker rm -f mesbox-appsmith-1 | Out-Null       # the volume mesbox_appsmith_stacks is kept
        Ok "removed the AppSmith container on 8081 (data volume kept; -WithLiveAppSmith brings it back)"
    } else { Ok "AppSmith on 8081 is not running" }
}

# ---------------------------------------------------------------------------------------------------- 4. Simulator
$simUrl = "http://localhost:8010"
if (-not $SkipSim) {
    Title "4/6  Simulator ERPNext (8010) and the web MES (/mes)"
    # Where the simulator keeps its secrets and baseline (outside git).
    if (-not $env:ERPSIM_HOME) {
        foreach ($c in @("F:\ERPsessions\erpsim", "C:\Users\Admin\erpsim", (Join-Path $HOME "erpsim"))) {
            if (Test-Path (Join-Path $c "secrets\erpsim.env")) { $env:ERPSIM_HOME = $c; break }
        }
    }
    if (-not $env:ERPSIM_HOME -or -not (Test-Path (Join-Path $env:ERPSIM_HOME "secrets\erpsim.env"))) {
        Warn "no simulator home with secrets\erpsim.env found (looked in F:\ERPsessions\erpsim and $HOME\erpsim); simulator skipped"
    } elseif (-not (Image-Exists "erpsim-bench:v16")) {
        Warn "the simulator image erpsim-bench:v16 is not on this PC; import the erpsim bundle first. Simulator skipped"
    } else {
        Ok "simulator home: $env:ERPSIM_HOME"

        if (-not $KeepSimAppSmith) {
            python sim/erpsim.py mes-down
            if ($LASTEXITCODE -ne 0) { Warn "could not stop the simulator's AppSmith (8082)" }
        }

        # The web MES needs the mes_web app inside the image.
        docker run --rm --entrypoint test erpsim-bench:v16 -f /home/frappe/frappe-bench/apps/mes_web/mes_web/hooks.py *> $null
        $hasWeb = ($LASTEXITCODE -eq 0)
        if ($hasWeb -and -not $RebuildSimImage) {
            Ok "simulator image has the web MES app"
        } elseif ((Test-Path (Join-Path $env:ERPSIM_HOME "build\Dockerfile")) -and (Image-Exists "comp_demo-bench:v16.61-live")) {
            Write-Host "      full rebuild of the simulator image (python sim/erpsim.py build)"
            python sim/erpsim.py build
            if ($LASTEXITCODE -ne 0) { Stop-Setup "building the simulator image failed (see above)" }
        } else {
            # No full build context here (the image came from a bundle): add the sim apps on top of the existing image.
            $base = $null
            foreach ($b in @("erpsim-bench:v16-share", "erpsim-bench:v16-base")) { if (Image-Exists $b) { $base = $b; break } }
            if (-not $base) { docker tag erpsim-bench:v16 erpsim-bench:v16-base; $base = "erpsim-bench:v16-base" }
            Write-Host "      adding the simulator apps (mes_web included) to the image, on top of $base"
            $ctx = Join-Path $env:ERPSIM_HOME "build-thin"
            if (Test-Path $ctx) { Remove-Item -Recurse -Force $ctx }
            New-Item -ItemType Directory -Force (Join-Path $ctx "sim-apps") | Out-Null
            $apps = [ordered]@{ "erpsim_session" = "sim\apps\erpsim_session"; "mes_oee" = "repos\mes_oee";
                                "bil_ai" = "repos\bil_ai"; "mes_web" = "repos\mes_web" }
            foreach ($a in $apps.Keys) {
                $dst = Join-Path $ctx "sim-apps\$a"
                robocopy (Join-Path $repo $apps[$a]) $dst /E /NFL /NDL /NJH /NJS /NP /XD .git __pycache__ node_modules | Out-Null
                if ($LASTEXITCODE -ge 8) { Stop-Setup "copying $a into the build folder failed" }
            }
            if (Test-Path (Join-Path $ctx "sim-apps\mes_oee\tests")) { Remove-Item -Recurse -Force (Join-Path $ctx "sim-apps\mes_oee\tests") }
            [System.IO.File]::WriteAllText((Join-Path $ctx "sim-apps.txt"), (($apps.Keys -join "`n") + "`n"))
            docker build -t erpsim-bench:v16 --build-arg "BASE=$base" -f (Join-Path $repo "sim\bench\Dockerfile.add-sim-apps") $ctx
            if ($LASTEXITCODE -ne 0) { Stop-Setup "building the simulator image failed (see above). The old image is $base" }
        }

        python sim/erpsim.py up
        if ($LASTEXITCODE -ne 0) { Stop-Setup "the simulator did not start (see above)" }
        # The sim API user's role (simsession.py and the console's host tools need it); installs the web MES if missing.
        python sim/erpsim.py ensure-sim
        if ($LASTEXITCODE -ne 0) { Warn "ensure-sim failed (see above)" }

        # Signed out, an installed web MES sends /mes/<page> to the login (302); 404 means it is not on the site yet.
        $mesCode = Http "$simUrl/mes/plant-dashboard" 60
        if ($mesCode -eq "404") {
            Write-Host "      installing the web MES on the simulator (a few minutes)"
            python sim/erpsim.py mes-web-setup --no-browser
            if ($LASTEXITCODE -ne 0) { Warn "installing the web MES failed (see above)" } else { Ok "web MES installed and verified" }
        } else {
            python sim/erpsim.py mes-web-verify --no-browser | Out-Null
            if ($LASTEXITCODE -ne 0) {
                Write-Host "      web MES check failed; installing it again"
                python sim/erpsim.py mes-web-setup --no-browser
                if ($LASTEXITCODE -ne 0) { Warn "the web MES does not pass its check (see above)" } else { Ok "web MES repaired and verified" }
            } else { Ok "web MES verified: all pages load signed in, no secrets in them, login required" }
        }
    }
}

# ---------------------------------------------------------------------------------------------------- 5. Copilot
$copilotDir = "C:\Users\Admin\ERPNext-Demo\erpnext-v16-integrations-demo\erpnext-copilot"
$copilotUrl = "http://localhost:3011"
if (-not $SkipCopilot) {
    Title "5/6  Lowdefy copilot (3011, helper 4010)"
    if (-not (Test-Path (Join-Path $copilotDir "start.ps1"))) {
        Warn "erpnext-copilot not found at $copilotDir; copilot skipped"
    } elseif (-not (Get-Command node -ErrorAction SilentlyContinue)) {
        Warn "Node.js is not installed (copilot needs Node 20 or newer); copilot skipped"
    } elseif ((Http $copilotUrl 10) -match "^(200|30[0-9])$") {
        Ok "already running"
    } else {
        # start.ps1 keeps running (Lowdefy dev server), so it gets its own minimised window. Close that window to stop it.
        Start-Process powershell -WorkingDirectory $copilotDir -WindowStyle Minimized `
            -ArgumentList "-NoProfile", "-NoExit", "-ExecutionPolicy", "Bypass", "-File", ".\start.ps1", "-NoOpen"
        if (Wait-Http $copilotUrl @("200", "301", "302", "307", "308") 8 "Lowdefy on 3011 (first start downloads Lowdefy, a few minutes)") {
            Ok "started in its own minimised window ('Windows PowerShell'); close that window to stop Lowdefy"
        } else { Warn "Lowdefy did not answer on 3011; look at its minimised PowerShell window" }
    }
}

# ---------------------------------------------------------------------------------------------------- 6. Final check
Title "6/6  Final check"
$rows = @(
    @{ n = "Live ERPNext";              u = "$liveUrl/app";     c = "$liveUrl/api/method/ping"; w = @("200") }
)
if ($WithLiveAppSmith) { $rows += @{ n = "Live MES (AppSmith)"; u = $mesLink; c = "$mesUrl/api/v1/health"; w = @("200") } }
if (-not $SkipSim) {
    $rows += @{ n = "Simulator ERPNext";      u = "$simUrl/app";            c = "$simUrl/api/method/ping";      w = @("200") }
    $rows += @{ n = "Simulator console";      u = "$simUrl/sim-console";    c = "$simUrl/sim-console";          w = @("200", "301", "302") }
    $rows += @{ n = "Web MES (on simulator)"; u = "$simUrl/mes/work-orders"; c = "$simUrl/mes/work-orders";  w = @("302") }
    $rows += @{ n = "Web MES Plant Dashboard"; u = "$simUrl/mes/plant-dashboard"; c = "$simUrl/mes/plant-dashboard"; w = @("302") }
    if ($KeepSimAppSmith) {
        $rows += @{ n = "Sim MES (AppSmith)"; u = "http://localhost:8082";  c = "http://localhost:8082/api/v1/health"; w = @("200") }
    }
}
if (-not $SkipCopilot) {
    $rows += @{ n = "Lowdefy copilot";        u = $copilotUrl;                    c = $copilotUrl;                    w = @("200", "301", "302", "307", "308") }
    $rows += @{ n = "Copilot scanner";        u = "http://127.0.0.1:4010/scanner"; c = "http://127.0.0.1:4010/health"; w = @("200") }
}
$allOk = $true
foreach ($r in $rows) {
    $code = Http $r.c 30
    $r.ok = $r.w -contains $code
    if (-not $r.ok) { $allOk = $false; $problems.Add("$($r.n) does not answer as expected (HTTP $code from $($r.c))") }
}

$simEnv = if ($env:ERPSIM_HOME) { Join-Path $env:ERPSIM_HOME "mesbox\mesbox-sim.env" } else { "" }
Write-Host ""
Write-Host ("=" * 96)
if ($allOk -and $problems.Count -eq 0) { Write-Host "Everything is up" -ForegroundColor Green }
else { Write-Host "Up, with problems (listed below the links)" -ForegroundColor Yellow }
Write-Host ""
foreach ($r in $rows) {
    $mark = if ($r.ok) { "[ up ]" } else { "[DOWN]" }
    $col = if ($r.ok) { "Green" } else { "Red" }
    Write-Host ("  {0}  {1,-24} {2}" -f $mark, $r.n, $r.u) -ForegroundColor $col
}
Write-Host ""
Write-Host "  Sign-ins (passwords are kept in these files, never printed):"
if ($WithLiveAppSmith) { Write-Host "    Live MES (AppSmith):  MES_ADMIN_EMAIL / MES_ADMIN_PASSWORD in $repo\.env" }
if (-not $SkipSim) {
    Write-Host "    Simulator ERPNext:    Administrator / ERPSIM_ADMIN_PASSWORD in $env:ERPSIM_HOME\secrets\erpsim.env"
    Write-Host "    Web MES:              MES_ADMIN_EMAIL / MES_ADMIN_PASSWORD in $simEnv"
}
Write-Host "    Live ERPNext:         your ERPNext login"
if (-not $SkipCopilot) { Write-Host "    Lowdefy copilot:      no sign-in; it reads the live ERPNext with the token in erpnext-copilot\.env" }
if ($problems.Count) {
    Write-Host ""
    Write-Host "  Problems:" -ForegroundColor Yellow
    foreach ($p in $problems) { Write-Host "    - $p" -ForegroundColor Yellow }
}
Write-Host ("=" * 96)
Write-Host "Log: $log"
Stop-Transcript | Out-Null
if (-not $allOk) { exit 1 }
