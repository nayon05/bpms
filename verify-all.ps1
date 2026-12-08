<#
.SYNOPSIS
  BPMS verification gate: runs every backend and frontend check and writes ONE report to paste back.

.DESCRIPTION
  Place this file in the project root (next to CLAUDE.md, backend/ and frontend/) and run:

      powershell -ExecutionPolicy Bypass -File .\verify-all.ps1

  It never stops at the first failure. It writes:
      verify-output\<step>.log   full output of each step (passwords redacted)
      verify-report.txt          summary table + tails of every step  <-- paste this file's contents

  What it changes on disk:
      - npm install may create/update frontend\package-lock.json and node_modules (unless -SkipInstall).
      - Nothing else in the project. It does NOT touch the database except through the pytest suite.

  SAFETY: the integration suite ends with a downgrade to base (test_migrations). The script therefore
  REFUSES to run pytest if TEST_DATABASE_URL is set and its database name does not contain "test".
  Use a throwaway database, for example:
      $env:TEST_DATABASE_URL = "postgresql+psycopg://USER:PASSWORD@localhost:5432/bpms_test"
  If TEST_DATABASE_URL is not set, pytest still runs but all integration tests are SKIPPED
  (the report says so; a skipped run proves nothing).

.PARAMETER SkipBackend   Run only the frontend steps.
.PARAMETER SkipFrontend  Run only the backend steps.
.PARAMETER SkipInstall   Do not run npm install (use the existing node_modules).
.PARAMETER TailLines     Lines of output kept per step in the report (default 40).
#>
[CmdletBinding()]
param(
    [switch]$SkipBackend,
    [switch]$SkipFrontend,
    [switch]$SkipInstall,
    [int]$TailLines = 40
)

$ErrorActionPreference = 'Continue'
$Root = $PSScriptRoot
$OutDir = Join-Path $Root 'verify-output'
$ReportFile = Join-Path $Root 'verify-report.txt'
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$Results = New-Object System.Collections.Generic.List[object]

function Protect-Line([string]$Line) {
    # Redact passwords in URLs such as postgresql+psycopg://user:SECRET@host/db
    return ($Line -replace '(://[^:/@\s]+):[^@\s]+@', '$1:***@')
}

function Add-Result($Name, $Status, $Code, $Seconds, $Lines, $Note, $LogFile) {
    $Results.Add([pscustomobject]@{
        Name = $Name; Status = $Status; Code = $Code; Seconds = $Seconds
        Lines = $Lines; Note = $Note; LogFile = $LogFile
    })
}

function Invoke-Step {
    param(
        [string]$Name,
        [string]$Dir,
        [string]$Command,
        [string[]]$CmdArgs = @(),
        [switch]$Info,          # informational: never counts as FAIL
        [string]$Note = ''
    )
    $slug = ($Name -replace '[^A-Za-z0-9]+', '-').Trim('-').ToLower()
    $log = Join-Path $OutDir ($slug + '.log')
    Write-Host ("==> " + $Name + "   (" + $Command + " " + ($CmdArgs -join ' ') + ")") -ForegroundColor Cyan
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $code = -1
    $lines = @()
    try {
        Push-Location $Dir
        $lines = @(& $Command @CmdArgs 2>&1 | ForEach-Object { Protect-Line ("" + $_) })
        $code = $LASTEXITCODE
    } catch {
        $lines = @("COULD NOT RUN: " + (Protect-Line $_.Exception.Message))
        $code = -1
    } finally {
        Pop-Location
    }
    $sw.Stop()
    $lines | Set-Content -Path $log -Encoding UTF8
    if ($null -eq $code) { $code = 0 }
    $status = 'PASS'
    if ($code -ne 0) { $status = 'FAIL' }
    if ($Info) { $status = 'INFO' }
    Add-Result $Name $status $code ([math]::Round($sw.Elapsed.TotalSeconds, 1)) $lines $Note $log
    Write-Host ("    " + $status + " (exit " + $code + ", " + [math]::Round($sw.Elapsed.TotalSeconds, 1) + " s)") `
        -ForegroundColor $(if ($status -eq 'FAIL') { 'Red' } else { 'Green' })
}

function Skip-Step([string]$Name, [string]$Why) {
    Write-Host ("==> " + $Name + "   SKIPPED: " + $Why) -ForegroundColor Yellow
    Add-Result $Name 'SKIPPED' '-' 0 @($Why) $Why ''
}

# ---------------------------------------------------------------- environment header
$header = New-Object System.Collections.Generic.List[string]
$header.Add("BPMS verification report - " + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))
$header.Add("Project root: " + $Root)
function Get-Ver([string]$cmd, [string[]]$a) {
    try { return ((& $cmd @a 2>&1 | Select-Object -First 1) -join '') } catch { return 'NOT FOUND' }
}
$header.Add("node:   " + (Get-Ver 'node' @('--version')))
$header.Add("npm:    " + (Get-Ver 'npm' @('--version')))
$header.Add("python: " + (Get-Ver 'python' @('--version')))
$header.Add("uv:     " + (Get-Ver 'uv' @('--version')))
$header.Add("psql:   " + (Get-Ver 'psql' @('--version')))
$dbUrl = $env:TEST_DATABASE_URL
if ($dbUrl) { $header.Add("TEST_DATABASE_URL: set (" + (Protect-Line $dbUrl) + ")") }
else { $header.Add("TEST_DATABASE_URL: NOT SET -> integration tests will be SKIPPED") }
$header.Add("package-lock.json present: " + (Test-Path (Join-Path $Root 'frontend\package-lock.json')))
$header | ForEach-Object { Write-Host $_ }

$backend = Join-Path $Root 'backend'
$frontend = Join-Path $Root 'frontend'

# ---------------------------------------------------------------- backend
if ($SkipBackend) {
    Skip-Step 'backend (all)' '-SkipBackend'
} elseif (-not (Test-Path $backend)) {
    Skip-Step 'backend (all)' 'backend folder not found next to the script'
} else {
    Invoke-Step -Name 'backend uv sync' -Dir $backend -Command 'uv' -CmdArgs @('sync')

    # pytest, guarded: refuse a database that does not look throwaway
    $dbOk = $true
    if ($dbUrl) {
        $dbName = ($dbUrl -replace '\?.*$', '') -replace '^.*/', ''
        if ($dbName -notmatch 'test') {
            $dbOk = $false
            Skip-Step 'backend pytest' ("REFUSED: database name '" + $dbName + "' does not contain 'test'. test_migrations downgrades to base. Use a throwaway database.")
        }
    }
    if ($dbOk) {
        $n = 'integration tests RUN'
        if (-not $dbUrl) { $n = 'WARNING: TEST_DATABASE_URL not set, integration tests SKIPPED' }
        Invoke-Step -Name 'backend pytest' -Dir $backend -Command 'uv' -CmdArgs @('run', 'pytest', '-q', '-rs') -Note $n
    }

    Invoke-Step -Name 'backend ruff check (statistics)' -Dir $backend -Command 'uv' -CmdArgs @('run', 'ruff', 'check', '.', '--statistics')
    Invoke-Step -Name 'backend ruff format check' -Dir $backend -Command 'uv' -CmdArgs @('run', 'ruff', 'format', '--check', '.')
    Invoke-Step -Name 'backend mypy' -Dir $backend -Command 'uv' -CmdArgs @('run', 'mypy', 'app')
    Invoke-Step -Name 'backend pip-audit' -Dir $backend -Command 'uv' -CmdArgs @('run', 'pip-audit')
    Invoke-Step -Name 'backend contract check' -Dir $backend -Command 'uv' -CmdArgs @('run', 'python', '-m', 'scripts.export_frontend_contract', '--check')
}

# ---------------------------------------------------------------- frontend
if ($SkipFrontend) {
    Skip-Step 'frontend (all)' '-SkipFrontend'
} elseif (-not (Test-Path $frontend)) {
    Skip-Step 'frontend (all)' 'frontend folder not found next to the script'
} else {
    if ($SkipInstall) { Skip-Step 'frontend npm install' '-SkipInstall' }
    else { Invoke-Step -Name 'frontend npm install' -Dir $frontend -Command 'npm' -CmdArgs @('install') }

    Invoke-Step -Name 'frontend installed versions' -Dir $frontend -Command 'npm' `
        -CmdArgs @('ls', 'zod', 'react-router-dom', 'react', 'vite', 'vitest', '--depth=0') -Info `
        -Note 'zod 4 and react-router-dom 7 are the unverified bumps'
    Invoke-Step -Name 'frontend typecheck' -Dir $frontend -Command 'npm' -CmdArgs @('run', 'typecheck')
    Invoke-Step -Name 'frontend lint' -Dir $frontend -Command 'npm' -CmdArgs @('run', 'lint')
    Invoke-Step -Name 'frontend test (core + ui)' -Dir $frontend -Command 'npm' -CmdArgs @('test')
    Invoke-Step -Name 'frontend build' -Dir $frontend -Command 'npm' -CmdArgs @('run', 'build')
    Invoke-Step -Name 'frontend check bundle' -Dir $frontend -Command 'npm' -CmdArgs @('run', 'check:bundle')
    Invoke-Step -Name 'frontend check contract' -Dir $frontend -Command 'npm' -CmdArgs @('run', 'check:contract')
    Invoke-Step -Name 'frontend check docs' -Dir $frontend -Command 'npm' -CmdArgs @('run', 'check:docs')
    Invoke-Step -Name 'frontend npm audit (prod, high)' -Dir $frontend -Command 'npm' `
        -CmdArgs @('audit', '--omit=dev', '--audit-level=high')
}

# ---------------------------------------------------------------- report
$report = New-Object System.Collections.Generic.List[string]
$header | ForEach-Object { $report.Add($_) }
$report.Add('')
$report.Add('SUMMARY')
$report.Add('-------')
foreach ($r in $Results) {
    $line = '{0,-8} exit={1,-3} {2,6}s  {3}' -f $r.Status, $r.Code, $r.Seconds, $r.Name
    if ($r.Note) { $line += '   [' + $r.Note + ']' }
    $report.Add($line)
}
$fails = @($Results | Where-Object { $_.Status -eq 'FAIL' })
$report.Add('')
$report.Add(('Steps: {0}   FAIL: {1}' -f $Results.Count, $fails.Count))
$report.Add('')
$report.Add('DETAILS (tail of each step; full logs are in verify-output\)')
$report.Add('-------')
foreach ($r in $Results) {
    $keep = $TailLines
    if ($r.Status -eq 'PASS') { $keep = 8 }
    if ($r.Status -eq 'SKIPPED') { $keep = 3 }
    if ($r.Status -eq 'FAIL' -and $r.Name -match 'ruff check|mypy|lint|typecheck') { $keep = $TailLines * 2 }
    $report.Add('')
    $report.Add('### ' + $r.Name + '  [' + $r.Status + ', exit ' + $r.Code + ']')
    $lines = @($r.Lines)
    if ($lines.Count -gt $keep) {
        $report.Add('... (' + ($lines.Count - $keep) + ' earlier lines omitted; see ' + $r.LogFile + ')')
        $lines = $lines[($lines.Count - $keep)..($lines.Count - 1)]
    }
    foreach ($l in $lines) { $report.Add($l) }
}
$report | Set-Content -Path $ReportFile -Encoding UTF8

Write-Host ''
Write-Host ('Done. FAIL: ' + $fails.Count + ' of ' + $Results.Count + ' steps.') -ForegroundColor $(if ($fails.Count) { 'Red' } else { 'Green' })
Write-Host ('Paste the contents of  ' + $ReportFile + '  into the chat.')
Write-Host 'Reminder: if the report says integration tests were SKIPPED, the backend result proves nothing.'
exit 0
