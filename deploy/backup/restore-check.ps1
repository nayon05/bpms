<#
.SYNOPSIS
  Proves a backup can be restored: restores it into a THROWAWAY database and checks that the integrity machinery came back.

.DESCRIPTION
  NEVER touches the live database. The target name must contain restore, check, scratch or test and must differ from
  $env:PGDATABASE; it is dropped and recreated, so use a name nobody else uses. Connection and password come from the
  libpq environment (PGHOST, PGPORT, PGUSER, PGPASSWORD / pgpass.conf); the user must be allowed to CREATE DATABASE.

  After pg_restore it verifies what a plain row count would miss: the migration version, the exclusion constraint that
  forbids overlapping feeder assignments, the append-only/guard triggers, and the PostGIS and btree_gist extensions.

.PARAMETER DumpFile        A bpms-*.dump from backup.ps1 (its .sha256 file, if present, is verified first).
.PARAMETER TargetDatabase  Throwaway database name.
.PARAMETER KeepDatabase    Keep the restored database for inspection instead of dropping it.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$DumpFile,
    [Parameter(Mandatory)][string]$TargetDatabase,
    [switch]$KeepDatabase
)
$ErrorActionPreference = 'Stop'

# -cnotmatch: case-sensitive. Lowercase only, because an unquoted CREATE DATABASE folds case while pg_restore would not.
if ($TargetDatabase -cnotmatch '^[a-z0-9_]*(restore|check|scratch|test)[a-z0-9_]*$') {
    throw "Refusing: '$TargetDatabase' must contain restore, check, scratch or test (lowercase letters, digits, underscore only)."
}
if ($env:PGDATABASE -and $TargetDatabase -eq $env:PGDATABASE) { throw "Refusing: the target is the live database ($env:PGDATABASE)." }
foreach ($tool in 'psql', 'pg_restore') {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) { throw "$tool is not on PATH." }
}
if (-not (Test-Path $DumpFile)) { throw "No such file: $DumpFile" }
$DumpFile = (Resolve-Path $DumpFile).Path

$shaFile = "$DumpFile.sha256"
if (Test-Path $shaFile) {
    $expected = ((Get-Content $shaFile -Raw).Trim() -split '\s+')[0].ToLower()
    $actual = (Get-FileHash -Algorithm SHA256 -Path $DumpFile).Hash.ToLower()
    if ($expected -ne $actual) { throw "Checksum mismatch: the backup file was damaged or altered." }
    Write-Host "Checksum OK."
}

function Invoke-Psql([string]$Db, [string]$Sql) {
    $r = & psql --no-psqlrc --tuples-only --no-align --set ON_ERROR_STOP=1 --dbname $Db --command $Sql
    if ($LASTEXITCODE -ne 0) { throw "psql failed on: $Sql" }
    return ($r -join "`n").Trim()
}

Invoke-Psql 'postgres' "DROP DATABASE IF EXISTS $TargetDatabase" | Out-Null
Invoke-Psql 'postgres' "CREATE DATABASE $TargetDatabase" | Out-Null
try {
    & pg_restore --exit-on-error --no-owner --no-privileges --dbname $TargetDatabase $DumpFile
    if ($LASTEXITCODE -ne 0) { throw "pg_restore failed (exit $LASTEXITCODE)." }

    $checks = [ordered]@{
        'migration version'              = "SELECT version_num FROM alembic_version"
        'zones'                          = "SELECT count(*) FROM zones"
        'users'                          = "SELECT count(*) FROM users"
        'hourly entries'                 = "SELECT count(*) FROM hourly_power_entries"
        'audit log rows'                 = "SELECT count(*) FROM audit_logs"
        'no-overlap constraint present'  = "SELECT count(*) FROM pg_constraint WHERE conname = 'ex_feeder_assignment_no_overlap'"
        'user triggers present'          = "SELECT count(*) FROM pg_trigger WHERE NOT tgisinternal"
        'postgis installed'              = "SELECT count(*) FROM pg_extension WHERE extname = 'postgis'"
        'btree_gist installed'           = "SELECT count(*) FROM pg_extension WHERE extname = 'btree_gist'"
    }
    $bad = @()
    foreach ($name in $checks.Keys) {
        $value = Invoke-Psql $TargetDatabase $checks[$name]
        Write-Host ("{0,-32} {1}" -f $name, $value)
        if ($name -match 'present|installed' -and [int]$value -lt 1) { $bad += $name }
    }
    if ($bad.Count) { throw "Restored database is missing: $($bad -join ', ')" }
    Write-Host "RESTORE CHECK PASSED (database $TargetDatabase)."
}
finally {
    if (-not $KeepDatabase) { Invoke-Psql 'postgres' "DROP DATABASE IF EXISTS $TargetDatabase" | Out-Null }
}
