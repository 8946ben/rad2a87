# run_a87_yzj06_case.ps1 - real-machine closure for YZJ06 (A87 Caviar airship
# flight / bomb / death presentation).
#
# Fixture: maps\testing\generated\A87_STAGEF_YZJ06.map (built by
# scripts\build_a87_stagef_case.py yzj06). A ZJTR A87YZJ sits on the corridor head
# at (54,122) with mission=Hunt and a reduced health field; three authored Russian
# MTNKs on the corridor ((58,118)/(62,114)/(66,110)) are the bomb targets and one
# enemy flak cannon (NAFLAK) sits on the corridor at (74,102) for the final
# shoot-down. No player command is ever injected (docs/63 section 4.1 / docs/43
# section 9): the airship flies and bombs on its own Hunt mission.
#
# Harness: the map carries [A87.TestCase] Id=yzj06, which arms the existing
# DevBuild Stage-F case harness. That harness is reused unchanged (no ext/a87 or
# DLL edit is allowed for this task) and dumps every relevant object with
# type/owner/id/cell/z/hp/alive/mission at frames 30 (baseline), 300 (mid) and
# 1200 (final). The runner waits for all three phases, screenshots throughout so
# the crash frames can be selected afterwards, crops the selected frames to the
# game window (810x638 at the pinned top-left corner) and archives the log.
#
# ASCII only on purpose (cmd/PS 5.1). Requires that the game is NOT already running.

param(
    [string]$PythonExe = 'python.exe',
    [int]$TimeoutSeconds = 260,
    [int]$ShotIntervalMs = 200,
    # The mission camera starts on the player's home cluster far from the airship
    # corridor, so the view is scrolled with arrow keys (the reliable channel per
    # docs/36 section 3; minimap clicks do NOT register under this harness). Values
    # are calibrated with the throwaway rad2\_yzj_probe.ps1 run: 10 VK_DOWN taps move
    # the camera about 14 units of (x+y), i.e. ~0.7 iso cells.
    [int]$ScrollDown = 40,
    [int]$ScrollRight = 2
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Runtime = Join-Path $Root 'rad2'
$Generated = Join-Path $Root 'maps\testing\generated'
$Evidence = Join-Path $Root 'docs\evidence\stagef'
$Gprobe = Join-Path $Root 'tools\gprobe.ps1'
$DesktopRunner = Join-Path $Root 'tools\run_on_default_desktop.py'
$Launcher = Join-Path $Root 'scripts\launch_a87_stagef_lab.ps1'
$Deploy = Join-Path $Root 'scripts\deploy_a87_stagef_lab.ps1'
$Verifier = Join-Path $Root 'scripts\verify_a87_stagef_runtime_log.py'
$CropTool = Join-Path $Root 'tools\_fc01_crop.py'
$PowerShellExe = "$env:WINDIR\System32\WindowsPowerShell\v1.0\powershell.exe"
$LogPath = Join-Path $Runtime 'a87-grouping.log'

$Case = 'yzj06'
$MapPath = Join-Path $Generated 'A87_STAGEF_YZJ06.map'
$Prefix = 'yzj06_flight'
$PassLog = Join-Path $Evidence ("{0}_PASS_a87-grouping.log" -f $Prefix)
$PassShot = Join-Path $Evidence ("{0}_PASS_fly.png" -f $Prefix)
$FailLog = Join-Path $Evidence ("{0}_FAIL_a87-grouping.log" -f $Prefix)
$FailShot = Join-Path $Evidence ("{0}_FAIL_final.png" -f $Prefix)
$TimingPath = Join-Path $Evidence ("{0}_timing.json" -f $Prefix)
$StepLog = Join-Path $Evidence ("{0}_steps.log" -f $Prefix)
$DesktopProcess = $null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$Archive = Join-Path $Runtime ("stagef-log-archive\{0}-{1}" -f $stamp, $Case)
$ShotDir = Join-Path $Archive 'shots'

function Write-Step {
    param([string]$Text)
    $line = "{0} {1}" -f (Get-Date).ToString('HH:mm:ss.fff'), $Text
    Write-Output $line
    Add-Content -LiteralPath $StepLog -Value $line -Encoding ASCII
}

function Get-LogText {
    if (-not (Test-Path -LiteralPath $LogPath)) { return '' }
    return (Get-Content -LiteralPath $LogPath -Raw -ErrorAction SilentlyContinue)
}

function Test-LogPattern {
    param([string]$Pattern)
    if (-not (Test-Path -LiteralPath $LogPath)) { return $false }
    return $null -ne (Select-String -LiteralPath $LogPath -SimpleMatch $Pattern -ErrorAction SilentlyContinue)
}

function Invoke-GprobeRaw {
    param([string[]]$Arguments)
    $oldPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        $lines = @(& $PowerShellExe -NoProfile -ExecutionPolicy Bypass -File $Gprobe @Arguments 2>&1)
    } finally {
        $ErrorActionPreference = $oldPreference
    }
    return [pscustomobject]@{ Text = ($lines | Out-String); Lines = $lines }
}

function Invoke-GprobeShot {
    param([string]$Path)
    Invoke-GprobeRaw -Arguments @('-Action', 'shot', '-Path', $Path) | ForEach-Object { $_.Lines | Write-Output } | Out-Null
}

function Wait-ForPattern {
    param([string]$Pattern, [int]$Seconds = 90, [int]$GamePid = 0)
    $deadline = (Get-Date).AddSeconds($Seconds)
    do {
        if (Test-Path -LiteralPath (Join-Path $Runtime 'except.txt')) { throw 'except.txt was created while waiting' }
        if ($GamePid -ne 0 -and -not (Get-Process -Id $GamePid -ErrorAction SilentlyContinue)) {
            throw 'gamemd.exe exited while waiting for a log pattern'
        }
        if (Test-LogPattern $Pattern) { return $true }
        Start-Sleep -Milliseconds 500
    } while ((Get-Date) -lt $deadline)
    return $false
}

function Invoke-GprobeButtonWhenReady {
    param([string]$Text, [int]$Seconds = 75)
    $deadline = (Get-Date).AddSeconds($Seconds)
    do {
        $result = Invoke-GprobeRaw -Arguments @('-Action', 'button', '-Text', $Text)
        if ($result.Text.Contains('posted BM_CLICK')) {
            $result.Lines | Write-Output
            return
        }
        Start-Sleep -Seconds 2
    } while ((Get-Date) -lt $deadline)
    throw "button did not become ready: $Text"
}

function Invoke-GprobePostKey {
    param([int]$VK, [int]$Count)
    if ($Count -le 0) { return }
    Invoke-GprobeRaw -Arguments @('-Action', 'postkey', '-VK', "$VK", '-Wait', "$Count") |
        ForEach-Object { $_.Lines | Write-Output } | Out-Null
}

function Enter-SkirmishMap {
    Invoke-GprobeButtonWhenReady -Text 'GUI:SinglePlayer'
    Invoke-GprobeButtonWhenReady -Text 'GUI:NewCampaign'
    $deadline = (Get-Date).AddSeconds(45)
    do {
        $result = Invoke-GprobeRaw -Arguments @('-Action', 'dlg')
        if ($result.Text.Contains('GUI:CampaignMenu')) { break }
        Start-Sleep -Seconds 2
    } while ((Get-Date) -lt $deadline)
    Invoke-GprobeRaw -Arguments @('-Action', 'dlgclick', '-X', '315', '-Y', '126') | ForEach-Object { $_.Lines | Write-Output } | Out-Null
}

function Get-DllHash {
    $dll = Join-Path $Runtime 'Phobos.dll'
    if (-not (Test-Path -LiteralPath $dll)) { return $null }
    return (Get-FileHash -LiteralPath $dll -Algorithm SHA256).Hash.ToLower()
}

$result = [ordered]@{ case = $Case; map = $MapPath; pass = $false }
$started = Get-Date
$pidStart = 0
$shotCount = 0
$phaseTimes = [ordered]@{}
$bombShotIndex = -1
$flyShotIndex = -1

try {
    New-Item -ItemType Directory -Force -Path $Evidence | Out-Null
    New-Item -ItemType Directory -Force -Path $ShotDir | Out-Null
    if (Test-Path -LiteralPath $StepLog) { Remove-Item -LiteralPath $StepLog -Force }

    if (Get-Process -Name 'gamemd' -ErrorAction SilentlyContinue) { throw 'gamemd.exe is already running' }
    if (-not (Test-Path -LiteralPath $MapPath)) { throw "map not found: $MapPath" }

    foreach ($name in @('a87-grouping.log', 'debug.log', 'except.txt')) {
        $source = Join-Path $Runtime $name
        if (Test-Path -LiteralPath $source) { Move-Item -LiteralPath $source -Destination (Join-Path $Archive $name) }
    }
    Write-Step "rotated logs into $Archive"

    & $PowerShellExe -NoProfile -ExecutionPolicy Bypass -File $Deploy -Mode Install -MapSource $MapPath
    if ($LASTEXITCODE -ne 0) { throw 'map deployment failed' }
    Write-Step "installed $MapPath"

    $desktopArgs = @(
        $DesktopRunner, '--legacy-fixed-base', '--cwd', $Root, $PowerShellExe,
        '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $Launcher, '-Mode', 'Launch'
    )
    $DesktopProcess = Start-Process -FilePath $PythonExe -ArgumentList $desktopArgs -PassThru -NoNewWindow

    $startDeadline = (Get-Date).AddSeconds(45)
    do {
        Start-Sleep -Milliseconds 500
        $game = Get-Process -Name 'gamemd' -ErrorAction SilentlyContinue | Select-Object -First 1
    } while (-not $game -and (Get-Date) -lt $startDeadline)
    if (-not $game) { throw 'gamemd.exe did not start within 45 seconds' }
    $pidStart = $game.Id
    Write-Step "gamemd pid=$pidStart"

    $placed = $false
    for ($attempt = 1; $attempt -le 8 -and -not $placed; $attempt++) {
        $placeResult = Invoke-GprobeRaw -Arguments @('-Action', 'place', '-X', '0', '-Y', '0')
        $m = [regex]::Match($placeResult.Text, 'placed hwnd=\d+ rect=\((-?\d+),(-?\d+)\)')
        if ($m.Success -and [int]$m.Groups[1].Value -le 8 -and [int]$m.Groups[2].Value -le 48) { $placed = $true }
        else { Start-Sleep -Seconds 2 }
    }
    if (-not $placed) { throw 'game window is not at the top-left corner' }
    Write-Step 'window pinned to top-left'

    Enter-SkirmishMap
    Write-Step 'entered map'

    # Scroll the view onto the airship corridor before any evidence is captured.
    Start-Sleep -Seconds 3
    Invoke-GprobePostKey -VK 0x28 -Count $ScrollDown
    Start-Sleep -Milliseconds 500
    Invoke-GprobePostKey -VK 0x27 -Count $ScrollRight
    Start-Sleep -Seconds 1
    Write-Step ("view scrolled down={0} right={1}" -f $ScrollDown, $ScrollRight)

    if (-not (Wait-ForPattern -Pattern ("[A87] stagef harness armed case={0}" -f $Case) -Seconds 90 -GamePid $game.Id)) {
        throw 'yzj06 harness never armed (map not loaded or wrong case)'
    }
    Write-Step 'harness armed'
    if (-not (Wait-ForPattern -Pattern ("[A87] stagef case={0} phase=baseline" -f $Case) -Seconds 60 -GamePid $game.Id)) {
        throw 'baseline dump never appeared'
    }
    Write-Step 'baseline dump seen'

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    $midSeen = $false
    $finalSeen = $false
    while ((Get-Date) -lt $deadline) {
        if (Test-Path -LiteralPath (Join-Path $Runtime 'except.txt')) { throw 'except.txt was created' }
        if (-not (Get-Process -Id $game.Id -ErrorAction SilentlyContinue)) { throw 'gamemd.exe exited before the final dump' }

        $shotPath = Join-Path $ShotDir ("seq_{0:D3}.png" -f $shotCount)
        Invoke-GprobeShot $shotPath
        $shotCount++
        $lineCount = 0
        if (Test-Path -LiteralPath $LogPath) {
            $lineCount = @(Get-Content -LiteralPath $LogPath -ErrorAction SilentlyContinue).Count
        }

        if (-not $midSeen -and (Test-LogPattern ("[A87] stagef case={0} phase=mid" -f $Case))) {
            $midSeen = $true
            $flyShotIndex = $shotCount - 1
            $phaseTimes.midShot = $flyShotIndex
            Write-Step ("mid dump seen at shot {0}" -f $flyShotIndex)
        }
        if ($bombShotIndex -lt 0 -and (Test-LogPattern '[A87] reinforce trigger=A87YZJ ')) {
            $bombShotIndex = $shotCount - 1
            $phaseTimes.bombShot = $bombShotIndex
            Write-Step ("first A87YZJ bomb kill at shot {0}" -f $bombShotIndex)
        }

        Add-Content -LiteralPath $StepLog -Value ("{0} shot={1} logLines={2}" -f (Get-Date).ToString('HH:mm:ss.fff'), ($shotCount - 1), $lineCount) -Encoding ASCII

        if (Test-LogPattern ("[A87] stagef case={0} phase=final" -f $Case)) {
            $finalSeen = $true
            Write-Step ("final dump seen at shot {0}" -f ($shotCount - 1))
            # A few extra frames so the post-death state is on disk too.
            for ($i = 0; $i -lt 3; $i++) {
                Start-Sleep -Milliseconds 400
                Invoke-GprobeShot (Join-Path $ShotDir ("seq_{0:D3}.png" -f $shotCount))
                $shotCount++
            }
            break
        }

        Start-Sleep -Milliseconds $ShotIntervalMs
    }

    $result.shotCount = $shotCount
    $result.midSeen = $midSeen
    $result.finalSeen = $finalSeen
    $result.phaseTimes = $phaseTimes
    $result.pidStart = $pidStart
    $result.pidEnd = (Get-Process -Name 'gamemd' -ErrorAction SilentlyContinue | Select-Object -First 1).Id
    $result.dllSha256 = Get-DllHash
    $result.elapsedSec = [int]((Get-Date) - $started).TotalSeconds

    Invoke-GprobeShot (Join-Path $Evidence ("{0}_final_raw.png" -f $Prefix))

    if (-not $finalSeen) { throw 'timed out waiting for the final dump (frame 1200)' }

    # Crop the cruising airship frame to the game window for the fly evidence.
    if ($flyShotIndex -ge 0) {
        $flyRaw = Join-Path $ShotDir ("seq_{0:D3}.png" -f $flyShotIndex)
        if (Test-Path -LiteralPath $flyRaw) {
            & $PythonExe $CropTool $flyRaw 0 0 810 638 $PassShot
        }
    }

    $result.elapsedSec = [int]((Get-Date) - $started).TotalSeconds
    $result | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $TimingPath -Encoding ASCII
    Write-Step "transcript written: $TimingPath"

    $passLogTarget = $PassLog
    $pass = $false
    try {
        & $PythonExe $Verifier $Case $LogPath
        $pass = ($LASTEXITCODE -eq 0)
    } catch {
        $pass = $false
    }
    if (-not $pass) {
        if (Test-Path -LiteralPath $LogPath) { Copy-Item -LiteralPath $LogPath -Destination $FailLog -Force }
        Invoke-GprobeShot $FailShot
        $result.pass = $false
        $result | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $TimingPath -Encoding ASCII
        throw 'runtime verifier rejected yzj06'
    }

    if (Test-Path -LiteralPath $LogPath) { Copy-Item -LiteralPath $LogPath -Destination $passLogTarget -Force }
    else { Set-Content -LiteralPath $passLogTarget -Value '' -Encoding ASCII }
    $result.pass = $true
    $result | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $TimingPath -Encoding ASCII
    Write-Output "SCENARIO PASS $Case"
}
catch {
    if (Test-Path -LiteralPath $LogPath) { Copy-Item -LiteralPath $LogPath -Destination $FailLog -Force -ErrorAction SilentlyContinue }
    try { Invoke-GprobeShot $FailShot } catch { }
    Write-Step ("FAILED: {0}" -f $_.Exception.Message)
    if (-not (Test-Path -LiteralPath $TimingPath)) {
        $result.pass = $false
        $result.error = $_.Exception.Message
        $result | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $TimingPath -Encoding ASCII
    }
    Write-Error "SCENARIO FAIL ${Case}: $($_.Exception.Message)"
    exit 1
}
finally {
    Get-Process -Name 'gamemd' -ErrorAction SilentlyContinue | Stop-Process -Force
    Start-Sleep -Seconds 4
    if ($DesktopProcess) {
        try { $DesktopProcess.WaitForExit(15000) } catch { }
        if (-not $DesktopProcess.HasExited) { $DesktopProcess | Stop-Process -Force }
    }
    if (Test-Path -LiteralPath (Join-Path $Root 'backups\a87-stagef-lab\runtime-display\active.json')) {
        & $PowerShellExe -NoProfile -ExecutionPolicy Bypass -File $Launcher -Mode Restore
    }
    if (Test-Path -LiteralPath (Join-Path $Root 'backups\a87-stagef-lab\active.json')) {
        & $PowerShellExe -NoProfile -ExecutionPolicy Bypass -File $Deploy -Mode Restore
    }
}
