# run_a87_inputdiag_cases.ps1 - real-machine closure for the DevBuild InputDiag timer.
#
# Scenarios (docs/61):
#   off    : ordinary map without [A87.Debug] InputDiag=yes -> whole session must
#            write zero "inputdiag registered" and zero "inputdiag tick" lines.
#   on     : the inputdiag case map (InputDiag=yes) -> exactly one
#            "inputdiag registered interval=500ms" line per load and a single
#            ~2Hz tick stream (>=4 ticks).
#   reload : the same inputdiag map loaded twice inside ONE gamemd PID. The
#            second load must KillTimer the previous instance before registering,
#            so each epoch still carries exactly one registered line and the
#            tick rate stays ~2Hz (never doubling). Both epochs are observed for
#            the same wall-clock window so the per-window tick delta is the proof.
#
# The runner records, per epoch, the wall-clock start/end of a fixed observation
# window and the tick-line count at those two instants; scripts\verify_a87_inputdiag_log.py
# turns that transcript plus the raw log into the verdict.
#
# ASCII only on purpose (cmd/PS 5.1).
param(
    [Parameter(Mandatory = $true)][ValidateSet('off', 'on', 'reload')][string]$Scenario,
    [string]$PythonExe = 'python.exe',
    [int]$ObserveSeconds = 60,
    [int]$TimeoutSeconds = 240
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
$Verifier = Join-Path $Root 'scripts\verify_a87_inputdiag_log.py'
$PowerShellExe = "$env:WINDIR\System32\WindowsPowerShell\v1.0\powershell.exe"
$LogPath = Join-Path $Runtime 'a87-grouping.log'
$PassLog = Join-Path $Evidence ("inputdiag_{0}_PASS_a87-grouping.log" -f $Scenario)
$PassShot = Join-Path $Evidence ("inputdiag_{0}_PASS_final.png" -f $Scenario)
$FailLog = Join-Path $Evidence ("inputdiag_{0}_FAIL_a87-grouping.log" -f $Scenario)
$FailShot = Join-Path $Evidence ("inputdiag_{0}_FAIL_final.png" -f $Scenario)
$TimingPath = Join-Path $Evidence ("inputdiag_{0}_timing.json" -f $Scenario)
$StepLog = Join-Path $Evidence ("inputdiag_{0}_steps.log" -f $Scenario)
$DesktopProcess = $null

if ($Scenario -eq 'off') {
    $MapPath = Join-Path $Root 'maps\testing\A87_STAGEF_LAB.map'
} else {
    $MapPath = Join-Path $Generated 'A87_STAGEF_INPUTDIAG.map'
}

function Write-Step {
    param([string]$Text)
    $line = "{0} {1}" -f (Get-Date).ToString('HH:mm:ss.fff'), $Text
    Write-Output $line
    Add-Content -LiteralPath $StepLog -Value $line -Encoding ASCII
}

function Now-Ms {
    return [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
}

function Get-TickCount {
    if (-not (Test-Path -LiteralPath $LogPath)) { return 0 }
    return @(Select-String -LiteralPath $LogPath -SimpleMatch '[A87] inputdiag tick=' -ErrorAction SilentlyContinue).Count
}

function Get-RegisteredCount {
    if (-not (Test-Path -LiteralPath $LogPath)) { return 0 }
    return @(Select-String -LiteralPath $LogPath -SimpleMatch '[A87] inputdiag registered' -ErrorAction SilentlyContinue).Count
}

function Get-LeftDownTickCount {
    if (-not (Test-Path -LiteralPath $LogPath)) { return 0 }
    return @(Select-String -LiteralPath $LogPath -SimpleMatch ' l=1 ' -ErrorAction SilentlyContinue).Count
}

function Get-SelectedMidCount {
    if (-not (Test-Path -LiteralPath $LogPath)) { return 0 }
    $n = 0
    foreach ($l in (Select-String -LiteralPath $LogPath -SimpleMatch '[A87] stagef object ' -ErrorAction SilentlyContinue)) {
        if ($l.Line.Contains('phase=mid') -and $l.Line.Contains('selected=1')) { $n++ }
    }
    return $n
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

function Invoke-Gprobe {
    param([string[]]$Arguments)
    $result = Invoke-GprobeRaw -Arguments $Arguments
    $action = $Arguments[1]
    $marker = switch ($action) {
        'dlgclick' { 'posted dialog click' }
        'shot' { 'saved ' }
        'place' { 'placed hwnd=' }
        default { $null }
    }
    if ($marker -and -not $result.Text.Contains($marker)) {
        throw "gprobe failed: $($Arguments -join ' '): $($result.Text.Trim())"
    }
    $result.Lines | Write-Output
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

function Invoke-GprobeButtonOptional {
    param([string]$Text, [int]$Seconds = 6)
    $deadline = (Get-Date).AddSeconds($Seconds)
    do {
        $result = Invoke-GprobeRaw -Arguments @('-Action', 'button', '-Text', $Text)
        if ($result.Text.Contains('posted BM_CLICK')) {
            $result.Lines | Write-Output
            return $true
        }
        Start-Sleep -Milliseconds 500
    } while ((Get-Date) -lt $deadline)
    return $false
}

function Wait-InputDiagRegistered {
    param([int]$Minimum, [int]$Seconds = 90)
    $deadline = (Get-Date).AddSeconds($Seconds)
    do {
        if ((Get-RegisteredCount) -ge $Minimum) { return $true }
        if (-not (Get-Process -Name 'gamemd' -ErrorAction SilentlyContinue)) {
            throw 'gamemd.exe exited while waiting for inputdiag registration'
        }
        Start-Sleep -Milliseconds 500
    } while ((Get-Date) -lt $deadline)
    return $false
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
    Invoke-Gprobe -Arguments @('-Action', 'dlgclick', '-X', '315', '-Y', '126')
}

function Write-DlgDump {
    param([string]$Tag)
    $dump = Invoke-GprobeRaw -Arguments @('-Action', 'dlg')
    Add-Content -LiteralPath $StepLog -Value ("===== DLG {0} =====" -f $Tag) -Encoding ASCII
    Add-Content -LiteralPath $StepLog -Value $dump.Text -Encoding ASCII
}

function Open-PauseMenu {
    # The ESC keystroke only reaches the game while the game window owns the
    # foreground; another app on this shared desktop can hold it. Focus the game
    # physically (title-bar click) plus the Alt-key forcefocus trick, then send
    # ESC and confirm the pause dialog actually appeared before giving up.
    for ($attempt = 1; $attempt -le 6; $attempt++) {
        Invoke-GprobeRaw -Arguments @('-Action', 'click', '-X', '400', '-Y', '12') | ForEach-Object { $_.Lines | Write-Output } | Out-Null
        Start-Sleep -Milliseconds 300
        $ff = Invoke-GprobeRaw -Arguments @('-Action', 'forcefocus')
        Add-Content -LiteralPath $StepLog -Value ("focus attempt {0}: {1}" -f $attempt, $ff.Text.Trim()) -Encoding ASCII
        Start-Sleep -Milliseconds 300
        Invoke-GprobeRaw -Arguments @('-Action', 'key', '-VK', '27') | ForEach-Object { $_.Lines | Write-Output } | Out-Null
        Start-Sleep -Seconds 2
        $dlg = Invoke-GprobeRaw -Arguments @('-Action', 'dlg')
        if ($dlg.Text.Contains('GUI:AbortMission')) { return $true }
        Write-Step ("pause menu not open after attempt {0}" -f $attempt)
    }
    return $false
}

function Exit-ToMainMenu {
    # ESC -> Abort Mission -> confirm (first blank button = Yes). Path documented
    # in 开发日志 261004 (save/load automation) and reused here for the reload.
    if (-not (Open-PauseMenu)) {
        Write-DlgDump 'pause-menu-failed'
        throw 'could not open the in-game pause menu'
    }
    Write-DlgDump 'pause-menu'
    $aborted = Invoke-GprobeButtonOptional -Text 'GUI:AbortMission' -Seconds 12
    if (-not $aborted) {
        throw 'could not find GUI:AbortMission in the pause menu'
    }
    Start-Sleep -Seconds 2
    Write-DlgDump 'after-abort'
    foreach ($text in @('GUI:Blank', 'GUI:Yes', 'GUI:OK')) {
        if (Invoke-GprobeButtonOptional -Text $text -Seconds 4) {
            Write-Step ("confirmed abort via button {0}" -f $text)
            break
        }
    }
    Start-Sleep -Seconds 3
    # Confirm we are back on the main menu (detect only - do NOT click, or the
    # subsequent Enter-SkirmishMap sequence would start one step ahead).
    $deadline = (Get-Date).AddSeconds(30)
    do {
        $result = Invoke-GprobeRaw -Arguments @('-Action', 'dlg')
        if ($result.Text.Contains('GUI:SinglePlayer')) { return }
        Start-Sleep -Seconds 2
    } while ((Get-Date) -lt $deadline)
    throw 'main menu did not become ready after abort'
}

$epochs = @()
$channelSelfCheck = $null
$pidStart = 0
$pidEnd = 0

try {
    New-Item -ItemType Directory -Force -Path $Evidence | Out-Null
    if (Test-Path -LiteralPath $StepLog) { Remove-Item -LiteralPath $StepLog -Force }

    if (Get-Process -Name 'gamemd' -ErrorAction SilentlyContinue) {
        throw 'gamemd.exe is already running'
    }
    if (-not (Test-Path -LiteralPath $MapPath)) {
        throw "map not found: $MapPath"
    }

    $archive = Join-Path $Runtime ('stagef-log-archive\{0}-inputdiag-{1}' -f (Get-Date -Format 'yyyyMMdd-HHmmss'), $Scenario)
    New-Item -ItemType Directory -Force -Path $archive | Out-Null
    foreach ($name in @('a87-grouping.log', 'debug.log', 'except.txt')) {
        $source = Join-Path $Runtime $name
        if (Test-Path -LiteralPath $source) {
            Move-Item -LiteralPath $source -Destination (Join-Path $archive $name)
        }
    }
    Write-Step "rotated logs into $archive"

    & $PowerShellExe -NoProfile -ExecutionPolicy Bypass -File $Deploy -Mode Install -MapSource $MapPath
    if ($LASTEXITCODE -ne 0) { throw "map deployment failed for $Scenario" }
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
        if ($m.Success -and [int]$m.Groups[1].Value -le 8 -and [int]$m.Groups[2].Value -le 48) {
            $placed = $true
        } else {
            Start-Sleep -Seconds 2
        }
    }
    if (-not $placed) { throw 'game window is not at the top-left corner' }
    Write-Step 'window pinned to top-left'

    Enter-SkirmishMap
    Write-Step 'entered map (epoch 1)'

    if ($Scenario -eq 'off') {
        $t0 = Now-Ms
        $ts = Get-TickCount
        $rs = Get-RegisteredCount
        Start-Sleep -Seconds $ObserveSeconds
        $t1 = Now-Ms
        $te = Get-TickCount
        $re = Get-RegisteredCount
        Invoke-Gprobe -Arguments @('-Action', 'shot', '-Path', $PassShot) | Out-Null
        $epochs += [ordered]@{
            index = 1; tStart = $t0; tEnd = $t1
            tickStart = $ts; tickEnd = $te
            registeredStart = $rs; registeredEnd = $re
        }
        Write-Step ("off window {0}s tick {1}->{2} registered {3}->{4}" -f $ObserveSeconds, $ts, $te, $rs, $re)
    }
    elseif ($Scenario -eq 'on') {
        if (-not (Wait-InputDiagRegistered -Minimum 1 -Seconds 90)) {
            throw 'no inputdiag registered line appeared for the on scenario'
        }
        # Input-channel self-proof: hold the left button long enough that the 500ms
        # sampler must observe GetAsyncKeyState(VK_LBUTTON) as down (a short tap can
        # be missed, so selection success / l=1 - not a single sample - is the test).
        $downBefore = Get-LeftDownTickCount
        Invoke-GprobeRaw -Arguments @('-Action', 'hold', '-X', '400', '-Y', '300', '-Wait', '1400') | ForEach-Object { $_.Lines | Write-Output } | Out-Null
        Start-Sleep -Seconds 2
        $downAfter = Get-LeftDownTickCount
        Write-Step ("channel self-check: l=1 ticks {0}->{1}" -f $downBefore, $downAfter)
        $t0 = Now-Ms
        $ts = Get-TickCount
        $rs = Get-RegisteredCount
        Write-Step ("epoch1 registered={0} tickStart={1}" -f $rs, $ts)
        Start-Sleep -Seconds $ObserveSeconds
        $t1 = Now-Ms
        $te = Get-TickCount
        $re = Get-RegisteredCount
        $epochs += [ordered]@{
            index = 1; tStart = $t0; tEnd = $t1
            tickStart = $ts; tickEnd = $te
            registeredStart = $rs; registeredEnd = $re
        }
        Write-Step ("epoch1 window {0}s tick {1}->{2} registered {3}->{4}" -f $ObserveSeconds, $ts, $te, $rs, $re)
        $channelSelfCheck = [ordered]@{
            heldLeftMs = 1400
            leftDownTicks = $downAfter - $downBefore
            selectedMidObjects = Get-SelectedMidCount
        }
        Write-Step ("channel self-check result: l=1 ticks={0} selectedMidObjects={1}" -f $channelSelfCheck.leftDownTicks, $channelSelfCheck.selectedMidObjects)
        Invoke-Gprobe -Arguments @('-Action', 'shot', '-Path', $PassShot) | Out-Null
    }
    elseif ($Scenario -eq 'reload') {
        if (-not (Wait-InputDiagRegistered -Minimum 1 -Seconds 90)) {
            throw 'no inputdiag registered line appeared for epoch 1'
        }
        $t0 = Now-Ms
        $ts = Get-TickCount
        $rs = Get-RegisteredCount
        Write-Step ("epoch1 registered={0} tickStart={1}" -f $rs, $ts)
        Start-Sleep -Seconds $ObserveSeconds
        $t1 = Now-Ms
        $te = Get-TickCount
        $re = Get-RegisteredCount
        $epochs += [ordered]@{
            index = 1; tStart = $t0; tEnd = $t1
            tickStart = $ts; tickEnd = $te
            registeredStart = $rs; registeredEnd = $re
        }
        Write-Step ("epoch1 window {0}s tick {1}->{2} registered {3}->{4}" -f $ObserveSeconds, $ts, $te, $rs, $re)

        Write-Step 'exiting to main menu for the same-process reload'
        Exit-ToMainMenu
        Write-Step 'back on main menu'

        Enter-SkirmishMap
        Write-Step 'entered map (epoch 2)'

        if (-not (Wait-InputDiagRegistered -Minimum 2 -Seconds 90)) {
            throw 'no second inputdiag registered line appeared for epoch 2'
        }
        $s0 = Now-Ms
        $ss = Get-TickCount
        $rss = Get-RegisteredCount
        Write-Step ("epoch2 registered={0} tickStart={1}" -f $rss, $ss)
        Start-Sleep -Seconds $ObserveSeconds
        $s1 = Now-Ms
        $se = Get-TickCount
        $res = Get-RegisteredCount
        $epochs += [ordered]@{
            index = 2; tStart = $s0; tEnd = $s1
            tickStart = $ss; tickEnd = $se
            registeredStart = $rss; registeredEnd = $res
        }
        Write-Step ("epoch2 window {0}s tick {1}->{2} registered {3}->{4}" -f $ObserveSeconds, $ss, $se, $rss, $res)
        Invoke-Gprobe -Arguments @('-Action', 'shot', '-Path', $PassShot) | Out-Null
    }

    $pidEnd = (Get-Process -Name 'gamemd' -ErrorAction SilentlyContinue | Select-Object -First 1).Id
    $transcript = [ordered]@{
        scenario = $Scenario
        map = $MapPath
        observeSeconds = $ObserveSeconds
        pidStart = $pidStart
        pidEnd = $pidEnd
        registeredTotal = (Get-RegisteredCount)
        tickTotal = (Get-TickCount)
        epochs = $epochs
    }
    if ($null -ne $channelSelfCheck) { $transcript['channelSelfCheck'] = $channelSelfCheck }
    $transcript | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $TimingPath -Encoding ASCII
    Write-Step "transcript written: $TimingPath"

    & $PythonExe $Verifier $Scenario $LogPath $TimingPath
    if ($LASTEXITCODE -ne 0) { throw "inputdiag verifier rejected $Scenario" }

    # The ordinary off map may log nothing at all (no [A87.Debug] switch and no
    # test case), so the evidence file is created empty rather than copied.
    if (Test-Path -LiteralPath $LogPath) {
        Copy-Item -LiteralPath $LogPath -Destination $PassLog -Force
    } else {
        Set-Content -LiteralPath $PassLog -Value '' -Encoding ASCII
    }
    Write-Output "SCENARIO PASS $Scenario"
}
catch {
    if (Test-Path -LiteralPath $LogPath) {
        Copy-Item -LiteralPath $LogPath -Destination $FailLog -Force
    }
    try { Invoke-Gprobe -Arguments @('-Action', 'shot', '-Path', $FailShot) } catch { }
    Write-Step ("FAILED: {0}" -f $_.Exception.Message)
    Write-Error "SCENARIO FAIL ${Scenario}: $($_.Exception.Message)"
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
}
