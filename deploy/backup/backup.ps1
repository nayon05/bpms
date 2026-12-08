<#
.SYNOPSIS
  Logical backup of the BPMS database (and, optionally, the model-artifact directory).

.DESCRIPTION
  Connection settings come from the standard libpq environment (PGHOST, PGPORT, PGUSER, PGDATABASE) and the password
  from PGPASSWORD or a pgpass.conf file (%APPDATA%\postgresql\pgpass.conf). The password is NEVER a parameter, so it
  cannot appear in the process list or in a log.

  Writes   bpms-<database>-<UTC timestamp>.dump      custom-format pg_dump (compressed, restorable selectively)
           bpms-<database>-<UTC timestamp>.dump.sha256
           artifacts-<UTC timestamp>.zip             only with -ArtifactDir
  The dump is checked with `pg_restore --list` before the script reports success, and old backups are pruned
  (-Keep newest sets); only files that match this script's own naming pattern are ever deleted.

  --no-owner/--no-privileges: ownership and grants are NOT in the dump; after a restore run
  `python -m scripts.db_grants --apply` (see docs/deployment.md "Backup and restore").

  A backup that has never been restored is a hope, not a backup: run restore-check.ps1 on a schedule.

.PARAMETER OutDir       Where backups go (created if missing). Must not be inside -ArtifactDir.
.PARAMETER Keep         How many backup sets to keep (default 14).
.PARAMETER ArtifactDir  The worker's ARTIFACT_DIR; archived next to the dump.
.PARAMETER Database     Defaults to $env:PGDATABASE.
#>
[CmdletBinding()]
param(
    [string]$OutDir = ".\backups",
    [ValidateRange(1, 3650)][int]$Keep = 14,
    [string]$ArtifactDir = "",
    [string]$Database = $env:PGDATABASE
)
$ErrorActionPreference = 'Stop'

if (-not $Database) { throw "Set PGDATABASE or pass -Database." }
foreach ($tool in 'pg_dump', 'pg_restore') {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) { throw "$tool is not on PATH (install the PostgreSQL client tools)." }
}
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$out = (Resolve-Path $OutDir).Path
if ($ArtifactDir) {
    $art = (Resolve-Path $ArtifactDir).Path
    if ($out.StartsWith($art, [System.StringComparison]::OrdinalIgnoreCase)) { throw "-OutDir must not be inside -ArtifactDir." }
}

$stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')
$dump = Join-Path $out ("bpms-{0}-{1}.dump" -f $Database, $stamp)

& pg_dump --format=custom --no-owner --no-privileges --file $dump --dbname $Database
if ($LASTEXITCODE -ne 0) { Remove-Item -Force -ErrorAction SilentlyContinue $dump; throw "pg_dump failed (exit $LASTEXITCODE)." }

& pg_restore --list $dump | Out-Null
if ($LASTEXITCODE -ne 0) { throw "The dump was written but pg_restore cannot read it: $dump" }

$hash = (Get-FileHash -Algorithm SHA256 -Path $dump).Hash.ToLower()
"$hash  $(Split-Path -Leaf $dump)" | Set-Content -Path "$dump.sha256" -Encoding ASCII

if ($ArtifactDir) {
    $zip = Join-Path $out ("artifacts-{0}.zip" -f $stamp)
    Compress-Archive -Path (Join-Path $art '*') -DestinationPath $zip -Force
}

# Retention: newest -Keep sets survive. Only our own file names are considered.
$dumps = Get-ChildItem -Path $out -File | Where-Object { $_.Name -match '^bpms-[A-Za-z0-9_]+-\d{8}T\d{6}Z\.dump$' } | Sort-Object Name -Descending
foreach ($old in ($dumps | Select-Object -Skip $Keep)) {
    $ts = [regex]::Match($old.Name, '\d{8}T\d{6}Z').Value
    Remove-Item -Force -ErrorAction SilentlyContinue $old.FullName, "$($old.FullName).sha256", (Join-Path $out "artifacts-$ts.zip")
}

Write-Host "Backup written: $dump"
Write-Host "SHA-256:        $hash"
