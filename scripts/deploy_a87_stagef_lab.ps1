# deploy_a87_stagef_lab.ps1 - deploy/restore the A87 stage F lab test map.
# Docs: docs/32-阶段F专用实机验收地图规划.md (section 5)
#
# Usage:
#   powershell -File scripts\deploy_a87_stagef_lab.ps1 -Mode Check
#   powershell -File scripts\deploy_a87_stagef_lab.ps1 -Mode Install
#   powershell -File scripts\deploy_a87_stagef_lab.ps1 -Mode Restore
#
# Install temporarily overrides the YR allied first mission with the lab map
# (loose ALL01UMD.MAP). Restore puts back exactly what Install changed, using
# the manifest written at install time. ASCII only on purpose (cmd/PS 5.1).
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('Check', 'Install', 'Restore')]
    [string]$Mode,
    [string]$MapSource = ''
)

$ErrorActionPreference = 'Stop'

$Root    = Split-Path -Parent $PSScriptRoot
$GameDir = Join-Path $Root 'rad2'
$MapSrc  = if ([string]::IsNullOrWhiteSpace($MapSource)) {
    Join-Path $Root 'maps\testing\A87_STAGEF_LAB.map'
} elseif ([IO.Path]::IsPathRooted($MapSource)) {
    $MapSource
} else {
    Join-Path $Root $MapSource
}
$Target  = Join-Path $GameDir 'ALL01UMD.MAP'
$Backups = Join-Path $Root 'backups\a87-stagef-lab'
$Active  = Join-Path $Backups 'active.json'
$Log     = Join-Path $GameDir 'a87-grouping.log'
$Verifier = Join-Path $Root 'scripts\verify_a87_stagef_map.py'

function Find-Python {
    $onPath = Get-Command python -ErrorAction SilentlyContinue
    if ($null -ne $onPath) { return $onPath.Source }

    $bundled = Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
    if (Test-Path $bundled) { return $bundled }

    return $null
}

function Get-Sha256([string]$Path) {
    if (-not (Test-Path $Path)) { return $null }
    (Get-FileHash -Path $Path -Algorithm SHA256).Hash
}

function Test-GameRunning {
    return ($null -ne (Get-Process -Name 'gamemd' -ErrorAction SilentlyContinue))
}

if ($Mode -eq 'Check') {
    Write-Output "map source : $MapSrc -> exists=$(Test-Path $MapSrc)"
    Write-Output "loose map  : $Target -> exists=$(Test-Path $Target)"
    Write-Output "game running: $(Test-GameRunning)"
    Write-Output "install active: $(Test-Path $Active)"
    if (Test-Path $MapSrc) { Write-Output "map sha256 : $(Get-Sha256 $MapSrc)" }
    exit 0
}

if ($Mode -eq 'Install') {
    if (Test-GameRunning) { Write-Error 'gamemd.exe is running. Close the game first.' }
    if (-not (Test-Path $MapSrc)) { Write-Error "lab map not found: $MapSrc" }

    Write-Output 'running static map verifier...'
    $py = Find-Python
    if ($null -eq $py) { Write-Error 'python not found on PATH or in the Codex bundled runtime' }
    & $py -X utf8 $Verifier $MapSrc
    if ($LASTEXITCODE -ne 0) { Write-Error 'map static verification FAILED - install aborted.' }

    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    if (Test-Path $Active) {
        # A lab override is already active. Replace only the deployed test map and
        # rotate the current log; never create a backup-of-a-backup chain.
        $activeManifest = Get-Content $Active -Raw | ConvertFrom-Json
        $backupDir = $activeManifest.backupDir
        if (-not (Test-Path $backupDir)) {
            Write-Error "active manifest backup directory is missing: $backupDir"
        }
        if (Test-Path $Log) {
            Move-Item $Log (Join-Path $backupDir "a87-grouping-$stamp.log") -Force
        }
        Copy-Item $MapSrc $Target -Force
        $activeManifest | Add-Member -NotePropertyName lastInstallTimestamp -NotePropertyValue $stamp -Force
        $activeManifest | Add-Member -NotePropertyName currentMapSha256 -NotePropertyValue (Get-Sha256 $MapSrc) -Force
        $activeManifest | ConvertTo-Json | Set-Content -Path $Active -Encoding ASCII
        Write-Output "reinstalled over active lab override. original backup: $backupDir"
        exit 0
    }

    $backupDir = Join-Path $Backups $stamp
    New-Item -ItemType Directory -Force -Path $backupDir | Out-Null

    $hadLoose = Test-Path $Target
    if ($hadLoose) {
        Copy-Item $Target (Join-Path $backupDir 'ALL01UMD.MAP') -Force
    }

    if (Test-Path $Log) {
        Move-Item $Log (Join-Path $backupDir 'a87-grouping.log') -Force
    }

    Copy-Item $MapSrc $Target -Force

    $manifest = [ordered]@{
        timestamp      = $stamp
        backupDir      = $backupDir
        hadLooseAll01  = $hadLoose
        mapSha256      = (Get-Sha256 $MapSrc)
        targetSha256   = (Get-Sha256 $Target)
        phobosSha256   = (Get-Sha256 (Join-Path $GameDir 'Phobos.dll'))
        rulesSha256    = (Get-Sha256 (Join-Path $GameDir 'rulesmd.ini'))
        expandSha256   = (Get-Sha256 (Join-Path $GameDir 'expandmd99.mix'))
    }
    $manifest | ConvertTo-Json | Set-Content -Path (Join-Path $backupDir 'manifest.json') -Encoding ASCII
    $manifest | ConvertTo-Json | Set-Content -Path $Active -Encoding ASCII

    Write-Output "installed. backup: $backupDir"
    Write-Output "start via tools\启动A87阶段F实验地图.bat -> 单人游戏 -> 新战役 -> 盟军"
    exit 0
}

if ($Mode -eq 'Restore') {
    if (Test-GameRunning) { Write-Error 'gamemd.exe is running. Close the game first.' }

    if (-not (Test-Path $Active)) {
        Write-Error "no active lab override manifest at $Active - nothing to restore."
    }
    $manifestPath = $Active
    $manifest = Get-Content $manifestPath -Raw | ConvertFrom-Json
    $backupDir = $manifest.backupDir

    if ($manifest.hadLooseAll01) {
        $saved = Join-Path $backupDir 'ALL01UMD.MAP'
        if (Test-Path $saved) {
            Copy-Item $saved $Target -Force
            Write-Output "restored previous loose ALL01UMD.MAP from $backupDir"
        } else {
            Write-Error "manifest says a loose map existed but $saved is missing"
        }
    } else {
        if (Test-Path $Target) {
            Remove-Item $Target -Force
            Write-Output "removed lab ALL01UMD.MAP (no loose map existed before install)"
        }
    }
    Remove-Item $Active -Force
    Write-Output "restore complete (manifest: $manifestPath)"
    exit 0
}
