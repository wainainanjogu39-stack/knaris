# KNARIS self-host installer for Windows SERVERS / PCs. Downloads a portable Python (no installer, no pip needed), registers
# a startup task, opens the firewall. Run:  right-click install-windows.bat > Run as administrator (it will ask automatically).
param([int]$Port = 8000, [string]$PythonVersion = '3.12.8')
$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
  Start-Process powershell -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Port $Port -PythonVersion $PythonVersion"; exit
}
$Src = Split-Path -Parent $PSScriptRoot; $Dest = 'C:\KNARIS'; $PyDir = "$Dest\python"; $App = "$Dest\app"
New-Item -ItemType Directory -Force -Path $Dest, "$Dest\data" | Out-Null

if (-not (Test-Path "$PyDir\python.exe")) {
  Write-Host "Downloading portable Python $PythonVersion ..."
  $zip = Join-Path $env:TEMP "py-embed.zip"
  Invoke-WebRequest -UseBasicParsing -Uri "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-embed-amd64.zip" -OutFile $zip
  Expand-Archive -Path $zip -DestinationPath $PyDir -Force; Remove-Item $zip
}
if (Test-Path $App) { Remove-Item $App -Recurse -Force }
New-Item -ItemType Directory -Force -Path $App | Out-Null
Copy-Item "$Src\apps", "$Src\services" -Destination $App -Recurse
# save React + Leaflet locally so the portal works without internet (falls back to the CDN if a download fails)
$vend = "$App\apps\web\vendor"; New-Item -ItemType Directory -Force -Path $vend | Out-Null
$libs = @{ 'react.production.min.js' = 'https://cdnjs.cloudflare.com/ajax/libs/react/18.3.1/umd/react.production.min.js'; 'react-dom.production.min.js' = 'https://cdnjs.cloudflare.com/ajax/libs/react-dom/18.3.1/umd/react-dom.production.min.js'
  'leaflet.js' = 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.js'; 'leaflet.css' = 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.css' }
foreach ($n in $libs.Keys) { if (-not (Test-Path "$vend\$n") -or (Get-Item "$vend\$n").Length -lt 1000) { try { Invoke-WebRequest -UseBasicParsing -Uri $libs[$n] -OutFile "$vend\$n" } catch { Write-Host "note: could not download $n (the portal will use the CDN copy)" } } }
# embeddable Python ignores the working dir, so add the API folder to its search path
$pth = Get-ChildItem $PyDir -Filter 'python*._pth' | Select-Object -First 1
Set-Content -Path $pth.FullName -Value @((Get-ChildItem $PyDir -Filter 'python*.zip' | Select-Object -First 1).Name, '.', "$App\services\api") -Encoding ASCII

$cfg = "$Dest\run.cmd"
if (-not (Test-Path $cfg)) {
  $pw = -join ((48..57) + (65..90) + (97..122) | Get-Random -Count 14 | ForEach-Object { [char]$_ })
  $sk = -join ((1..64) | ForEach-Object { '{0:x}' -f (Get-Random -Maximum 16) })
  $lines = @('@echo off', "set SECRET_KEY=$sk", "set ADMIN_PASSWORD=$pw", "set DATABASE_URL=sqlite:///C:/KNARIS/data/knaris.db",
    "set PORT=$Port", "set WEB_DIR=$App\apps\web", 'set SEED_DEMO=1', 'set REQUIRE_MFA=1', 'set INTEGRATION_MODE=sandbox') + @('collection', 'customs', 'laboratory', 'cadastre', 'nema', 'kpa', 'knbs', 'kebs', 'land', 'county', 'kenha', 'eac', 'identity', 'docs', 'marketdata', 'ministry' | ForEach-Object { "set $($_.ToUpper())_WEBHOOK_SECRET=$(-join ((1..48) | ForEach-Object { '{0:x}' -f (Get-Random -Maximum 16) }))" }) + @("cd /d $App\services\api", "`"$PyDir\python.exe`" -m app >> C:\KNARIS\server.log 2>&1")
  Set-Content -Path $cfg -Encoding ASCII -Value $lines
  icacls $cfg /inheritance:r /grant 'SYSTEM:F' 'Administrators:F' | Out-Null
  Write-Host "Password for all demo users (admin, officer, revenue, auditor, security, inspector, lab, county, company, company2, exporter, geologist, enviro, investigator, executive, asm, transport): $pw   (stored in $cfg)"; Write-Host 'Privileged roles enrol an authenticator app at first sign-in. Partner webhook secrets are in the same file.'
}
schtasks /End /TN KNARIS 2>$null | Out-Null
schtasks /Create /TN KNARIS /TR "`"$cfg`"" /SC ONSTART /RU SYSTEM /RL HIGHEST /F | Out-Null
schtasks /Run /TN KNARIS | Out-Null
netsh advfirewall firewall delete rule name="KNARIS" 2>$null | Out-Null
netsh advfirewall firewall add rule name="KNARIS" dir=in action=allow protocol=TCP localport=$Port | Out-Null
Start-Sleep 4
try { Invoke-RestMethod "http://127.0.0.1:$Port/api/v1/health" | Out-Host; Write-Host "KNARIS is running: http://localhost:$Port" } catch { Write-Host "Started; check C:\KNARIS\server.log if the page does not load yet." }
