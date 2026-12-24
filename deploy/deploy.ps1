# KNARIS one-command deploy for Windows. Uses only PowerShell (built into Windows) - installs nothing, needs no git.
# Creates / updates: GitHub repo (pushed via API) -> Neon PostgreSQL -> Netlify site -> Render API service.
param([switch]$Rollback)
$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
[Net.ServicePointManager]::Expect100Continue = $false
$Root = Split-Path -Parent $PSScriptRoot
$EnvFile = Join-Path $PSScriptRoot 'knaris.env'
$CredFile = Join-Path $PSScriptRoot 'knaris-credentials.txt'

$Tokens = [ordered]@{
  GITHUB_TOKEN   = @('GitHub',  'https://github.com/settings/tokens/new?scopes=repo,workflow&description=KNARIS+deploy', "Click 'Generate token' (repo + workflow are pre-ticked), then paste the token")
  NEON_API_KEY   = @('Neon',    'https://console.neon.tech/app/settings/api-keys', "Sign up with 'Continue with GitHub', create an API key, paste it")
  NETLIFY_TOKEN  = @('Netlify', 'https://app.netlify.com/user/applications#personal-access-tokens', "Sign up with 'Continue with GitHub', create a personal access token, paste it")
  RENDER_API_KEY = @('Render',  'https://dashboard.render.com/u/settings/api-keys', "Sign up with 'Continue with GitHub', create an API key, paste it")
}
$E = @{}
if (Test-Path $EnvFile) { Get-Content $EnvFile | Where-Object { $_ -match '^[A-Za-z_]+=' } | ForEach-Object { $k, $v = $_ -split '=', 2; $E[$k.Trim()] = $v.Trim() } }
foreach ($k in $Tokens.Keys) { $ev = [Environment]::GetEnvironmentVariable($k); if ($ev) { $E[$k] = $ev } }

function Save-Env { $lines = @('# KNARIS local deploy settings - DO NOT SHARE'); foreach ($k in $E.Keys) { $lines += "$k=$($E[$k])" }; Set-Content -Path $EnvFile -Value $lines -Encoding ASCII }

function Need-Token($key) {
  if ($E[$key]) { return $true }
  $name, $url, $hint = $Tokens[$key]
  Write-Host "`n[$name] no token saved yet. Opening $url`n  $hint (press Enter to skip $name)."
  try { Start-Process $url } catch {}
  $sec = Read-Host "  $name token" -AsSecureString
  $plain = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
  if ($plain) { $E[$key] = $plain.Trim(); Save-Env; return $true }
  return $false
}

function KCall($method, $url, $token, $body = $null, $raw = $null, $ctype = 'application/json', [switch]$Ok404) {
  $h = @{ 'User-Agent' = 'knaris-deploy'; 'Accept' = 'application/json' }
  if ($token) { $h['Authorization'] = "Bearer $token" }
  $p = @{ Method = $method; Uri = $url; Headers = $h; UseBasicParsing = $true; DisableKeepAlive = $true }
  if ($null -ne $raw) { $p['Body'] = $raw; $p['ContentType'] = $ctype }
  elseif ($null -ne $body) { $p['Body'] = [Text.Encoding]::UTF8.GetBytes((ConvertTo-Json -InputObject $body -Depth 12 -Compress)); $p['ContentType'] = 'application/json' }
  for ($i = 1; $i -le 5; $i++) {
    try { return Invoke-RestMethod @p }
    catch {
      $code = 0; if ($_.Exception.Response) { $code = [int]$_.Exception.Response.StatusCode }
      if ($code -eq 404 -and $Ok404) { return $null }
      # code 0 = connection dropped. Retry unless repeating the POST could create a duplicate.
      $safe = ($method -ne 'POST') -or ($url -match '/git/(blobs|trees|commits)$')
      if (($code -ge 500 -or ($code -eq 0 -and $safe)) -and $i -lt 5) { Write-Host "  connection problem, retry $i of 4..."; Start-Sleep (3 * $i); continue }
      $msg = if ($_.ErrorDetails) { $_.ErrorDetails.Message } else { $_.Exception.Message }
      throw "$method $url -> $code : $msg"
    }
  }
}

function Project-Files {
  $skipDirs = @('.git', '__pycache__', 'node_modules'); $skipFiles = @('knaris.env', 'knaris-credentials.txt')
  foreach ($f in (Get-ChildItem -Path $Root -Recurse -File -Force)) {
    $rel = $f.FullName.Substring($Root.Length).TrimStart('\', '/').Replace('\', '/')
    $parts = @($rel.Split('/'))
    $dirs = @(); if ($parts.Count -gt 1) { $dirs = $parts[0..($parts.Count - 2)] }
    $badDir = (@($dirs | Where-Object { $skipDirs -contains $_ }).Count -gt 0) -or ($parts[0] -eq 'data')
    if (-not $badDir -and ($skipFiles -notcontains $f.Name) -and ($f.Extension -ne '.db') -and ($f.Extension -ne '.pyc')) {
      [pscustomobject]@{ Rel = $rel; Path = $f.FullName }
    }
  }
}

function Do-GitHub {
  $t = $E.GITHUB_TOKEN; $api = 'https://api.github.com'
  $login = (KCall GET "$api/user" $t).login
  $name = if ($E.REPO_NAME) { $E.REPO_NAME } else { 'knaris' }
  $repo = KCall GET "$api/repos/$login/$name" $t -Ok404
  if (-not $repo) {
    $priv = ($E.REPO_VISIBILITY -eq 'private')
    $repo = KCall POST "$api/user/repos" $t @{ name = $name; private = $priv; auto_init = $true; description = 'KNARIS - Kenya National Resource Intelligence System (prototype)' }
    Write-Host "  created repo $login/$name"; Start-Sleep 3
  }
  $branch = $repo.default_branch
  $head = (KCall GET "$api/repos/$login/$name/git/ref/heads/$branch" $t).object.sha
  $oldTree = (KCall GET "$api/repos/$login/$name/git/commits/$head" $t).tree.sha
  $tree = @()
  foreach ($f in (Project-Files)) {
    $b64 = [Convert]::ToBase64String([IO.File]::ReadAllBytes($f.Path))
    $blob = KCall POST "$api/repos/$login/$name/git/blobs" $t @{ content = $b64; encoding = 'base64' }
    $mode = if ($f.Rel.EndsWith('.sh')) { '100755' } else { '100644' }
    $tree += @{ path = $f.Rel; mode = $mode; type = 'blob'; sha = $blob.sha }
  }
  $newTree = (KCall POST "$api/repos/$login/$name/git/trees" $t @{ tree = $tree }).sha
  if ($newTree -eq $oldTree) { Write-Host '  GitHub already up to date' }
  else {
    $c = KCall POST "$api/repos/$login/$name/git/commits" $t @{ message = "KNARIS deploy $(Get-Date -Format 'yyyy-MM-dd HH:mm')"; tree = $newTree; parents = @($head) }
    KCall PATCH "$api/repos/$login/$name/git/refs/heads/$branch" $t @{ sha = $c.sha } | Out-Null
    Write-Host "  pushed $($tree.Count) files to $branch"
  }
  $E.REPO_NAME = $name; $E.BRANCH = $branch
  return "https://github.com/$login/$name"
}

function Ask-DatabaseUrl {
  $url = 'https://vercel.com/dashboard/stores'
  Write-Host "`n  Neon will not let this script create the database (the account is managed by Vercel)."
  Write-Host "  Opening $url"
  Write-Host "  There: Create Database -> Neon (free) -> name it knaris -> copy the connection string (unpooled if offered)."
  Write-Host "  Use a new, empty database. Right-click in this window to paste; the text stays hidden."
  try { Start-Process $url } catch {}
  for ($i = 1; $i -le 3; $i++) {
    $sec = Read-Host '  Connection string (press Enter to stop)' -AsSecureString
    $plain = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
    if (-not $plain) { break }
    if ($plain -match 'postgres(ql)?://[^\s''"]+') { $E.DATABASE_URL = $Matches[0]; Save-Env; Write-Host '  database address saved'; return }
    Write-Host '  That does not look right. It must start with postgresql://'
  }
  throw 'no database connection string given'
}

function Do-Neon {
  $t = $E.NEON_API_KEY; $api = 'https://console.neon.tech/api/v2'; $pname = if ($E.NEON_PROJECT) { $E.NEON_PROJECT } else { 'knaris' }
  if ($E.DATABASE_URL) { Write-Host '  reusing saved Neon database'; return }
  try {
    # try every organization: some (for example Vercel-managed ones) refuse new projects
    $orgs = @(@((KCall GET "$api/users/me/organizations" $t).organizations) | ForEach-Object { $_.id })
    if ($E.NEON_ORG_ID) { $orgs = @($E.NEON_ORG_ID) }
    foreach ($org in $orgs) {
      $proj = @((KCall GET "$api/projects?limit=100&org_id=$org" $t).projects) | Where-Object { $_.name -eq $pname } | Select-Object -First 1
      if ($proj) {
        $pid2 = $proj.id; $brs = @((KCall GET "$api/projects/$pid2/branches" $t).branches)
        $br = $brs | Where-Object { $_.default -or $_.primary } | Select-Object -First 1; if (-not $br) { $br = $brs[0] }
        $db = @((KCall GET "$api/projects/$pid2/branches/$($br.id)/databases" $t).databases)[0].name
        $role = @((KCall GET "$api/projects/$pid2/branches/$($br.id)/roles" $t).roles)[0].name
        $E.DATABASE_URL = (KCall GET "$api/projects/$pid2/connection_uri?database_name=$db&role_name=$role" $t).uri
        Write-Host "  found existing Neon project $pname"; Save-Env; return
      }
    }
    foreach ($org in $orgs) {
      try {
        $res = KCall POST "$api/projects" $t @{ project = @{ name = $pname; org_id = $org } }
        $E.DATABASE_URL = $res.connection_uris[0].connection_uri; Write-Host "  created Neon project $pname"; Save-Env; return
      } catch { if ("$_" -notmatch 'action restricted|managed by') { throw } }
    }
  } catch {
    if ("$_" -notmatch 'action restricted|managed by') { throw }
  }
  Ask-DatabaseUrl
}

function Do-NetlifySite {
  $t = $E.NETLIFY_TOKEN; $api = 'https://api.netlify.com/api/v1'
  if ($E.NETLIFY_SITE_ID) { $s = KCall GET "$api/sites/$($E.NETLIFY_SITE_ID)" $t -Ok404; if ($s) { return $s } }
  $base = if ($E.NETLIFY_NAME) { $E.NETLIFY_NAME } else { 'knaris' }
  for ($i = 0; $i -lt 6; $i++) {
    $name = if ($i -eq 0) { $base } else { "$base-" + (-join ((48..57) + (97..122) | Get-Random -Count 6 | ForEach-Object { [char]$_ })) }
    try { $s = KCall POST "$api/sites" $t @{ name = $name }; $E.NETLIFY_SITE_ID = $s.id; Save-Env; Write-Host "  created Netlify site $name"; return $s }
    catch { if ("$_" -notmatch '422') { throw } }
  }
  throw 'could not find a free Netlify site name'
}

function Do-NetlifyDeploy($site, $apiUrl) {
  $tmp = Join-Path ([IO.Path]::GetTempPath()) ('knaris-web-' + [guid]::NewGuid().ToString('N'))
  New-Item -ItemType Directory -Path $tmp | Out-Null
  Copy-Item -Path (Join-Path $Root 'apps\web\*') -Destination $tmp -Recurse
  Set-Content -Path (Join-Path $tmp 'config.js') -Value "window.KNARIS_API = `"$apiUrl`";" -Encoding ASCII
  $zip = "$tmp.zip"
  tar.exe -a -cf $zip -C $tmp @((Get-ChildItem $tmp).Name)
  KCall POST "https://api.netlify.com/api/v1/sites/$($site.id)/deploys" $E.NETLIFY_TOKEN -raw ([IO.File]::ReadAllBytes($zip)) -ctype 'application/zip' | Out-Null
  Remove-Item $tmp -Recurse -Force; Remove-Item $zip -Force
  if ($site.ssl_url) { return $site.ssl_url } else { return $site.url }
}

function Ensure-Vendor {
  $dir = Join-Path $Root 'apps\web\vendor'; New-Item -ItemType Directory -Force -Path $dir | Out-Null
  $libs = [ordered]@{
    'react.production.min.js'     = 'https://cdnjs.cloudflare.com/ajax/libs/react/18.3.1/umd/react.production.min.js'
    'react-dom.production.min.js' = 'https://cdnjs.cloudflare.com/ajax/libs/react-dom/18.3.1/umd/react-dom.production.min.js'
    'leaflet.js'                  = 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.js'
    'leaflet.css'                 = 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.css' }
  foreach ($n in $libs.Keys) {
    $f = Join-Path $dir $n
    if ((Test-Path $f) -and ((Get-Item $f).Length -gt 1000)) { continue }
    try { Invoke-WebRequest -UseBasicParsing -Uri $libs[$n] -OutFile $f -TimeoutSec 60 } catch { Write-Host "  note: could not save $n; the site will load it from the CDN instead" }
  }
}

function Rand-Hex($n) { -join ((1..$n) | ForEach-Object { '{0:x}' -f (Get-Random -Maximum 16) }) }

function Do-RenderService($repoUrl, $name, $rootDir, $runtime, $build, $start, $vars, $health) {
  $t = $E.RENDER_API_KEY; $api = 'https://api.render.com/v1'
  $evars = @(); foreach ($k in $vars.Keys) { $evars += @{ key = $k; value = $vars[$k] } }
  $svc = $null
  foreach ($item in @(KCall GET "$api/services?name=$name&limit=20" $t)) { if ($item.service.name -eq $name) { $svc = $item.service } }
  if ($svc) {
    KCall PUT "$api/services/$($svc.id)/env-vars" $t $evars | Out-Null
    KCall POST "$api/services/$($svc.id)/deploys" $t @{} | Out-Null
    Write-Host "  updated Render service $name and triggered deploy"
  } else {
    $owner = @(KCall GET "$api/owners?limit=1" $t)[0].owner.id
    $body = @{ type = 'web_service'; name = $name; ownerId = $owner; repo = $repoUrl; branch = $E.BRANCH; autoDeploy = 'yes'; rootDir = $rootDir; envVars = $evars
      serviceDetails = @{ runtime = $runtime; plan = 'free'; region = 'oregon'; healthCheckPath = $health
        envSpecificDetails = @{ buildCommand = $build; startCommand = $start } } }
    $svc = (KCall POST "$api/services" $t $body).service
    Write-Host "  created Render service $name"
  }
  if (-not $svc.serviceDetails -or -not $svc.serviceDetails.url) { $svc = KCall GET "$api/services/$($svc.id)" $t }
  return $svc.serviceDetails.url
}

# Two services: the Python API (core rules + data) and the Node.js gateway (public entry point that enforces policy again).
function Do-Render($repoUrl, $webUrl) {
  $WebhookSystems = @('collection', 'customs', 'laboratory', 'cadastre', 'nema', 'kpa', 'knbs', 'kebs', 'land', 'county', 'kenha', 'eac', 'identity', 'docs', 'marketdata', 'ministry')
  $secretSpecs = @(@('SECRET_KEY', 32), @('GATEWAY_KEY', 24)); foreach ($ws in $WebhookSystems) { $secretSpecs += ,@(($ws.ToUpper() + '_WEBHOOK_SECRET'), 24) }
  foreach ($p in $secretSpecs) {
    if (-not $E[$p[0]]) { $E[$p[0]] = Rand-Hex ($p[1] * 2) }
  }
  if (-not $E.ADMIN_PASSWORD) { $E.ADMIN_PASSWORD = -join ((48..57) + (65..90) + (97..122) | Get-Random -Count 14 | ForEach-Object { [char]$_ }) }
  Save-Env
  $apiVars = [ordered]@{}
  foreach ($k in (@('DATABASE_URL', 'SECRET_KEY', 'ADMIN_PASSWORD', 'GATEWAY_KEY') + ($WebhookSystems | ForEach-Object { $_.ToUpper() + '_WEBHOOK_SECRET' }))) { $apiVars[$k] = $E[$k] }
  $apiVars['SEED_DEMO'] = '1'; $apiVars['PYTHON_VERSION'] = '3.12.3'; $apiVars['WEB_DIR'] = '/nonexistent'; $apiVars['REQUIRE_MFA'] = '1'; $apiVars['INTEGRATION_MODE'] = 'sandbox'
  $an = if ($E.RENDER_NAME) { $E.RENDER_NAME } else { 'knaris-api' }
  $apiUrl = Do-RenderService $repoUrl $an 'services/api' 'python' 'pip install -r requirements.txt' 'python -m app' $apiVars '/api/v1/health'
  $gwVars = [ordered]@{ UPSTREAM_URL = $apiUrl; GATEWAY_KEY = $E.GATEWAY_KEY; SECRET_KEY = $E.SECRET_KEY; CORS_ORIGINS = $webUrl; REQUIRE_MFA = '1'; NODE_VERSION = '22' }
  $gn = if ($E.RENDER_GATEWAY_NAME) { $E.RENDER_GATEWAY_NAME } else { 'knaris-gateway' }
  $gwUrl = Do-RenderService $repoUrl $gn 'services/gateway' 'node' 'node --version' 'node server.js' $gwVars '/health'
  return @($apiUrl, $gwUrl)
}

function Wait-Healthy($url) {
  Write-Host "  waiting for $url to build and start (free tier: a few minutes)..."
  $end = (Get-Date).AddMinutes(15)
  while ((Get-Date) -lt $end) {
    try { if ((Invoke-WebRequest -Uri "$url/api/v1/health" -UseBasicParsing -TimeoutSec 30).StatusCode -eq 200) { return } } catch {}
    Start-Sleep 10
  }
}

if ($Rollback) {
  if (-not (Need-Token 'GITHUB_TOKEN')) { Write-Host 'A GitHub token is needed to roll back.'; exit 1 }
  try {
    $t = $E.GITHUB_TOKEN; $api = 'https://api.github.com'
    $login = (KCall GET "$api/user" $t).login; $name = if ($E.REPO_NAME) { $E.REPO_NAME } else { 'knaris' }
    $branch = (KCall GET "$api/repos/$login/$name" $t).default_branch
    $commits = @(KCall GET "$api/repos/$login/$name/commits?sha=$branch&per_page=2" $t)
    if ($commits.Count -lt 2) { throw 'no earlier commit to roll back to' }
    KCall PATCH "$api/repos/$login/$name/git/refs/heads/$branch" $t @{ sha = $commits[1].sha; force = $true } | Out-Null
    Write-Host "Rolled $login/$name@$branch back to $($commits[1].sha.Substring(0,7)) - Render will redeploy it."
    Write-Host 'NOTE: running deploy again re-publishes your CURRENT local files. The web portal is not rolled back by this command.'
  } catch { Write-Host "ERROR: $_" -ForegroundColor Red; exit 1 }
  exit 0
}
Write-Host 'KNARIS deploy - GitHub -> Neon -> Netlify -> Render (nothing is installed on this computer)'
$on = @{}; foreach ($k in $Tokens.Keys) { $on[$k] = Need-Token $k; if (-not $on[$k]) { Write-Host "  skipping $($Tokens[$k][0]) (no token)" } }
$result = [ordered]@{}; $repoUrl = $null; $dbOk = $false; $site = $null; $apiUrl = ''; $gwUrl = ''
try {
  Ensure-Vendor
  if ($on.GITHUB_TOKEN)  { Write-Host "`n[1/4] GitHub"; $repoUrl = Do-GitHub; $result['GitHub'] = $repoUrl }
  if ($on.NEON_API_KEY)  { Write-Host "`n[2/4] Neon PostgreSQL"; Do-Neon; $dbOk = $true; $result['Neon'] = "project 'knaris' (connection string saved locally)" }
  if ($on.NETLIFY_TOKEN) { Write-Host "`n[3/4] Netlify"; $site = Do-NetlifySite }
  if ($on.RENDER_API_KEY -and $repoUrl -and $dbOk) {
    Write-Host "`n[4/4] Render (API + gateway)"
    $web = ''; if ($site) { $web = if ($site.ssl_url) { $site.ssl_url } else { $site.url } }
    $urls = Do-Render $repoUrl $web; $apiUrl = $urls[0]; $gwUrl = $urls[1]
    $result['API (private to gateway)'] = $apiUrl; $result['Gateway (public API address)'] = $gwUrl
  } elseif ($on.RENDER_API_KEY) { Write-Host '  Render needs GitHub + Neon in the same run; skipped' }
  if ($site) { $result['Web portal'] = Do-NetlifyDeploy $site $gwUrl }
  if ($gwUrl) { Write-Host "`n  Backend is building on Render..."; Wait-Healthy $gwUrl }
} catch {
  Write-Host "`nERROR: $_`nFix the cause above and run deploy.bat again - it picks up where it left off." -ForegroundColor Red
  Save-Env; exit 1
}
Save-Env
$lines = @(); foreach ($k in $result.Keys) { $lines += "${k}: $($result[$k])" }
$lines += 'Login users: admin, officer, revenue, auditor, security, inspector, lab, county, company, company2, exporter, geologist, enviro, investigator, executive, asm, transport'
$lines += 'Privileged roles (admin, revenue, auditor, security) must enrol an authenticator app on first sign-in.'
$lines += 'Partner webhook secrets (HMAC-SHA256 of raw body in header X-Signature) are in deploy/knaris.env: <SYSTEM>_WEBHOOK_SECRET (one per integrated system)'
$lines += "Password: $(if ($E.ADMIN_PASSWORD) { $E.ADMIN_PASSWORD } else { '(see Render env)' })"
Set-Content -Path $CredFile -Value $lines
Write-Host "`n=== DONE ==="; $lines | ForEach-Object { Write-Host $_ }; Write-Host "(saved in $CredFile)"
