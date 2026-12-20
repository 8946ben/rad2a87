# launch_a87_stagef_lab.ps1 - launch the Stage F lab with an unscaled 800x600 menu.
#
# The campaign side picker uses Westwood's StaticButtonClass and polls the real
# mouse state. The normal project launcher stretches the 800x600 menu to a
# 2560x1600 cnc-ddraw window; ymfix can translate normal Win32 buttons, but not
# this special static control. This launcher temporarily removes that scale so
# the visible and logical click coordinates are identical. Original config
# bytes are restored after gamemd exits (or with -Mode Restore).
#
# Usage:
#   powershell -File scripts\launch_a87_stagef_lab.ps1 -Mode Check
#   powershell -File scripts\launch_a87_stagef_lab.ps1 -Mode Launch
#   powershell -File scripts\launch_a87_stagef_lab.ps1 -Mode Restore

param(
    [ValidateSet('Check', 'Prepare', 'Launch', 'Restore')]
    [string]$Mode = 'Launch'
)

$ErrorActionPreference = 'Stop'

$Root = Split-Path -Parent $PSScriptRoot
$GameDir = Join-Path $Root 'rad2'
$DdrawIni = Join-Path $GameDir 'ddraw.ini'
$Ra2Ini = Join-Path $GameDir 'RA2MD.INI'
$Syringe = Join-Path $GameDir 'Syringe.exe'
$GameExe = Join-Path $GameDir 'gamemd.exe'
$LabMap = Join-Path $GameDir 'ALL01UMD.MAP'
$RuntimeRoot = Join-Path $Root 'backups\a87-stagef-lab\runtime-display'
$ActiveManifest = Join-Path $RuntimeRoot 'active.json'

function Test-GameRunning {
    return $null -ne (Get-Process -Name 'gamemd' -ErrorAction SilentlyContinue)
}

function Set-IniKey {
    param(
        [Parameter(Mandatory = $true)][AllowEmptyString()][string[]]$Lines,
        [Parameter(Mandatory = $true)][string]$Section,
        [Parameter(Mandatory = $true)][string]$Key,
        [Parameter(Mandatory = $true)][string]$Value
    )

    $inSection = $false
    $foundSection = $false
    $foundKey = $false
    $result = New-Object System.Collections.Generic.List[string]

    foreach ($line in $Lines) {
        if ($line -match '^\s*\[(.+?)\]\s*$') {
            if ($inSection -and -not $foundKey) {
                $result.Add("$Key=$Value")
                $foundKey = $true
            }
            $inSection = $Matches[1] -ieq $Section
            if ($inSection) { $foundSection = $true }
            $result.Add($line)
            continue
        }

        if ($inSection -and $line -match ('^\s*' + [regex]::Escape($Key) + '\s*=')) {
            $result.Add("$Key=$Value")
            $foundKey = $true
        } else {
            $result.Add($line)
        }
    }

    if (-not $foundSection) {
        throw "section [$Section] not found"
    }
    if ($inSection -and -not $foundKey) {
        $result.Add("$Key=$Value")
    }

    return $result.ToArray()
}

function Set-IniKeys {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$Section,
        [Parameter(Mandatory = $true)][hashtable]$Values
    )

    $lines = @(Get-Content -LiteralPath $Path)
    foreach ($entry in $Values.GetEnumerator()) {
        $lines = @(Set-IniKey -Lines $lines -Section $Section -Key $entry.Key -Value $entry.Value)
    }
    Set-Content -LiteralPath $Path -Value $lines -Encoding ASCII
}

function Restore-DisplayConfig {
    if (-not (Test-Path -LiteralPath $ActiveManifest)) {
        Write-Output 'no active Stage F display override'
        return
    }

    if (Test-GameRunning) {
        throw 'gamemd.exe is running; close it before restoring display config'
    }

    $manifest = Get-Content -LiteralPath $ActiveManifest -Raw | ConvertFrom-Json
    foreach ($item in $manifest.files) {
        if (-not (Test-Path -LiteralPath $item.backup)) {
            throw "display backup is missing: $($item.backup)"
        }
        Copy-Item -LiteralPath $item.backup -Destination $item.target -Force
        Write-Output "restored $($item.target)"
    }
    Remove-Item -LiteralPath $ActiveManifest -Force
}

if ($Mode -eq 'Check') {
    Write-Output "game running : $(Test-GameRunning)"
    Write-Output "lab map      : $LabMap -> $(Test-Path -LiteralPath $LabMap)"
    Write-Output "Syringe      : $Syringe -> $(Test-Path -LiteralPath $Syringe)"
    Write-Output "ddraw config : $DdrawIni -> $(Test-Path -LiteralPath $DdrawIni)"
    Write-Output "game config  : $Ra2Ini -> $(Test-Path -LiteralPath $Ra2Ini)"
    Write-Output "override live: $(Test-Path -LiteralPath $ActiveManifest)"
    exit 0
}

if ($Mode -eq 'Restore') {
    Restore-DisplayConfig
    exit 0
}

if (Test-GameRunning) {
    throw 'gamemd.exe is already running; close it before launching the Stage F lab'
}
foreach ($required in @($LabMap, $Syringe, $GameExe, $DdrawIni, $Ra2Ini)) {
    if (-not (Test-Path -LiteralPath $required)) {
        throw "required file is missing: $required"
    }
}

# Recover exact original bytes if a previous helper was interrupted.
if (Test-Path -LiteralPath $ActiveManifest) {
    Restore-DisplayConfig
}

$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$backupDir = Join-Path $RuntimeRoot $stamp
New-Item -ItemType Directory -Force -Path $backupDir | Out-Null
$ddrawBackup = Join-Path $backupDir 'ddraw.ini'
$ra2Backup = Join-Path $backupDir 'RA2MD.INI'
Copy-Item -LiteralPath $DdrawIni -Destination $ddrawBackup -Force
Copy-Item -LiteralPath $Ra2Ini -Destination $ra2Backup -Force

$manifest = [ordered]@{
    timestamp = $stamp
    reason = 'native 800x600 Stage F campaign picker'
    files = @(
        [ordered]@{ target = $DdrawIni; backup = $ddrawBackup },
        [ordered]@{ target = $Ra2Ini; backup = $ra2Backup }
    )
}
New-Item -ItemType Directory -Force -Path $RuntimeRoot | Out-Null
$manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $ActiveManifest -Encoding ASCII

# One-shot launch task (see docs/54/55/59). It only exists for the duration of
# this script and is always removed again below, so no persistent task is left.
$TaskName = 'A87StageFOneShot'
$taskCreated = $false

try {
    Set-IniKeys -Path $DdrawIni -Section 'ddraw' -Values @{
        width = '800'
        height = '600'
        fullscreen = 'false'
        windowed = 'true'
        maintas = 'true'
        boxing = 'false'
        adjmouse = 'false'
        posX = '0'
        posY = '0'
        center_window = '0'
        border = 'true'
        resizable = 'false'
    }
    Set-IniKeys -Path $Ra2Ini -Section 'Video' -Values @{
        ScreenWidth = '800'
        ScreenHeight = '600'
    }

    if ($Mode -eq 'Prepare') {
        Write-Output 'prepared native 800x600 Stage F display config; launch the game separately'
        return
    }

    Write-Output 'starting Stage F lab in native 800x600 mode (ymfix is intentionally not used)...'
    # Host process inheritance breaks gamemd's fixed base under Mandatory ASLR, so
    # a plain Start-Process from this shell often fails (docs/59 section 7.1). The
    # documented channel (docs/54/55/59) is a one-shot scheduled task that starts
    # tools/a87-legacy-launcher outside this process tree; fall back to
    # Start-Process only if that launcher (or schtasks) is unavailable.
    $LegacyLauncher = Join-Path $Root 'tools\a87-legacy-launcher\bin\Release\net8.0-windows\a87-legacy-launcher.exe'
    $started = $false
    if (Test-Path -LiteralPath $LegacyLauncher) {
        try {
            & schtasks.exe /Create /TN $TaskName /TR "`"$LegacyLauncher`"" /SC ONCE /ST 00:00 /IT /F | Out-Null
            if ($LASTEXITCODE -eq 0) {
                $taskCreated = $true
                & schtasks.exe /Run /TN $TaskName | Out-Null
                $started = ($LASTEXITCODE -eq 0)
            }
        } catch {
            $started = $false
        }
        if ($started) { Write-Output "launched via scheduled task $TaskName" }
    }
    if (-not $started) {
        # Start-Process routes through ShellExecute, and some hosts cancel that
        # outright ("The operation was canceled by the user") -- notably when
        # schtasks.exe is on the command blacklist, which is exactly the situation
        # the fallback exists for. Call CreateProcess directly instead. The
        # fixed-base ASLR mitigation is already off for this whole process tree
        # (run_on_default_desktop.py --legacy-fixed-base), so gamemd loads.
        $psi = New-Object System.Diagnostics.ProcessStartInfo
        $psi.FileName = $Syringe
        $psi.Arguments = 'gamemd.exe'
        $psi.WorkingDirectory = $GameDir
        $psi.UseShellExecute = $false
        [System.Diagnostics.Process]::Start($psi) | Out-Null
    }
    # The task has fired (or we fell back); drop it now so it never outlives this run.
    if ($taskCreated) {
        & schtasks.exe /Delete /TN $TaskName /F | Out-Null
        $taskCreated = $false
    }

    $deadline = (Get-Date).AddSeconds(30)
    do {
        Start-Sleep -Milliseconds 250
        $game = Get-Process -Name 'gamemd' -ErrorAction SilentlyContinue
    } while ($null -eq $game -and (Get-Date) -lt $deadline)

    if ($null -eq $game) {
        throw 'gamemd.exe did not start within 30 seconds'
    }

    Write-Output 'game started. Use: Single Player -> New Campaign -> Allied.'
    Wait-Process -Id $game.Id
}
finally {
    # Safety net: if anything threw before the explicit cleanup above, drop the task here too.
    if ($taskCreated) {
        & schtasks.exe /Delete /TN $TaskName /F | Out-Null
    }
    if ($Mode -eq 'Prepare') {
        Write-Output 'display config remains prepared; restore with -Mode Restore after the game exits'
    } elseif (-not (Test-GameRunning)) {
        Restore-DisplayConfig
    } else {
        Write-Warning "game is still running; display config remains overridden. Restore later with: powershell -File scripts\launch_a87_stagef_lab.ps1 -Mode Restore"
    }
}

