# One login for ERPNext and the MES: makes the admin and the sample users agree on both (mesbox.py accounts).
# Asks for the passwords and the API key, so nothing secret is written to disk. Needs Python 3 on this computer.
#
#   .\box\setup\sync-accounts.ps1                                  # live: ERPNext on 8000, MES on 8081
#   .\box\setup\sync-accounts.ps1 -ErpUrl http://localhost:8010 -SiteName sim.localhost -MesPort 8082
#
# The admin's ERPNext password is set to the MES admin password you type (the MES password must already work).
param(
    [string]$ErpUrl = "http://localhost:8000",
    [string]$SiteName = "",
    [int]$MesPort = 8081,
    [string]$AdminEmail = "",
    [string]$AdminName = "MES Admin"
)

function Read-Secret([string]$Prompt) {
    $s = Read-Host $Prompt -AsSecureString
    [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($s))
}

if (-not $AdminEmail) { $AdminEmail = Read-Host "Admin email (the MES admin login)" }
$env:ERPNEXT_URL = $ErpUrl
$env:ERPNEXT_SITE_NAME = $SiteName
$env:ERPNEXT_API_KEY = Read-Host "ERPNext API key of a System Manager (or Administrator)"
$env:ERPNEXT_API_SECRET = Read-Secret "ERPNext API secret"
$env:MES_ADMIN_EMAIL = $AdminEmail
$env:MES_ADMIN_NAME = $AdminName
$env:MES_ADMIN_PASSWORD = Read-Secret "MES admin password for $AdminEmail (becomes the ERPNext password too)"
$env:MES_SAMPLE_PASSWORD = Read-Secret "Password for the sample users (8+ characters, blank = no sample users)"
$env:MES_PORT = "$MesPort"
$env:MESBOX_STATE_DIR = Join-Path $env:TEMP "mesbox-accounts"
try {
    python (Join-Path $PSScriptRoot "mesbox.py") accounts
} finally {
    foreach ($n in "ERPNEXT_API_SECRET", "MES_ADMIN_PASSWORD", "MES_SAMPLE_PASSWORD", "ERPNEXT_API_KEY") {
        Remove-Item "Env:$n" -ErrorAction SilentlyContinue
    }
}
