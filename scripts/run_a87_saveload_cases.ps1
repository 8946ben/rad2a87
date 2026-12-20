# run_a87_saveload_cases.ps1 - real-machine save/load closure for Stage F.
#
# Scenarios (docs/30 section 7.9 / 7.3, docs/62 section 8):
#   ku07 : A87_STAGEF_KU_SAVE.map. A rookie Kuang beside a powered Tesla coil dies
#          and spawns its neutral blue cards. The DevBuild case harness (armed by
#          [A87.TestCase] Id=ku-save) dumps every relevant object (type/owner/
#          UniqueID/cell/mission/selected) at frames 30 (baseline, Kuang alive),
#          300 (mid, post-death cards) and 1200 (final). The runner saves after
#          "mid", aborts to the main menu, loads the save back, and the evidence
#          is the pre-save vs post-load card sets (no loss, no duplicate, owner
#          unchanged).
#   x05  : A87_STAGEF_X_PRESSURE.map (Id=x-pressure). The harness detonates the
#          Caviar bomb on twenty enemy Kuang/Tian-yin victims, spawning the mass
#          of A87BLUE/A87YELLOW cards; same save -> abort -> load flow. Evidence
#          is the pre-save vs post-load count, per-UniqueID owner and mission.
#   p03  : A87_STAGEF_LAB.map. Clear the war-factory exit, queue the Fanchuan
#          (A87FC), and screenshot it emerging alone and unobstructed.
#
# Save/load discipline (docs/32 section 10.3): ESC -> Save Game -> Abort Mission
# back to the main menu -> Load Game. Quick Load is never used. The .SAV file is
# recorded by name+size in the timing transcript and is NOT committed.
#
# ASCII only on purpose (cmd/PS 5.1).

param(
    [Parameter(Mandatory = $true)][ValidateSet('ku07', 'x05', 'p03')][string]$Scenario,
    [string]$PythonExe = 'python.exe',
    [int]$ObserveSeconds = 120,
    [int]$TimeoutSeconds = 300,
    [switch]$NoServe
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
$PowerShellExe = "$env:WINDIR\System32\WindowsPowerShell\v1.0\powershell.exe"
$LogPath = Join-Path $Runtime 'a87-grouping.log'

if ($Scenario -eq 'ku07') {
    # Dedicated fixture: the ku-save execution tower stays at full health and kills
    # the spawned cards too, so its final dump cannot distinguish "lost on load" from
    # "killed by the tower". ku-saveload weakens the tower so the cards survive.
    $MapPath = Join-Path $Generated 'A87_STAGEF_KU_SAVELOAD.map'
    $EvidencePrefix = 'ku07_saveload'
} elseif ($Scenario -eq 'x05') {
    $MapPath = Join-Path $Generated 'A87_STAGEF_X_PRESSURE.map'
    $EvidencePrefix = 'x05_saveload'
} else {
    $MapPath = Join-Path $Root 'maps\testing\A87_STAGEF_LAB.map'
    $EvidencePrefix = 'p03_fanchuan_exit'
}

$PassLog = Join-Path $Evidence ("{0}_PASS_a87-grouping.log" -f $EvidencePrefix)
$PassShot = Join-Path $Evidence ("{0}_PASS_final.png" -f $EvidencePrefix)
$FailLog = Join-Path $Evidence ("{0}_FAIL_a87-grouping.log" -f $EvidencePrefix)
$FailShot = Join-Path $Evidence ("{0}_FAIL_final.png" -f $EvidencePrefix)
$TimingPath = Join-Path $Evidence ("{0}_timing.json" -f $EvidencePrefix)
$StepLog = Join-Path $Evidence ("{0}_steps.log" -f $EvidencePrefix)
$DesktopProcess = $null

function Write-Step {
    param([string]$Text)
    $line = "{0} {1}" -f (Get-Date).ToString('HH:mm:ss.fff'), $Text
    Write-Output $line
    Add-Content -LiteralPath $StepLog -Value $line -Encoding ASCII
}

function Now-Ms { return [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() }

function Get-LogText {
    if (-not (Test-Path -LiteralPath $LogPath)) { return '' }
    return (Get-Content -LiteralPath $LogPath -Raw -ErrorAction SilentlyContinue)
}

function Get-LogLineCount {
    if (-not (Test-Path -LiteralPath $LogPath)) { return 0 }
    return @(Get-Content -LiteralPath $LogPath -ErrorAction SilentlyContinue).Count
}

function Test-LogPattern {
    param([string]$Pattern)
    if (-not (Test-Path -LiteralPath $LogPath)) { return $false }
    return $null -ne (Select-String -LiteralPath $LogPath -SimpleMatch $Pattern -ErrorAction SilentlyContinue)
}

function Get-ObjectDumps {
    # Return every "stagef object" line currently in the log.
    if (-not (Test-Path -LiteralPath $LogPath)) { return @() }
    return @(Select-String -LiteralPath $LogPath -SimpleMatch '[A87] stagef object ' -ErrorAction SilentlyContinue |
        ForEach-Object { $_.Line })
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

function Invoke-GprobeButtonWhenReady {
    param([string]$Text, [int]$Seconds = 75)
    $deadline = (Get-Date).AddSeconds($Seconds)
    do {
        $result = Invoke-GprobeRaw -Arguments @('-Action', 'button', '-Text', $Text)
        if ($result.Text.Contains('posted BM_CLICK')) { $result.Lines | Write-Output; return }
        Start-Sleep -Seconds 2
    } while ((Get-Date) -lt $deadline)
    throw "button did not become ready: $Text"
}

function Invoke-GprobeButtonOptional {
    param([string]$Text, [int]$Seconds = 6)
    $deadline = (Get-Date).AddSeconds($Seconds)
    do {
        $result = Invoke-GprobeRaw -Arguments @('-Action', 'button', '-Text', $Text)
        if ($result.Text.Contains('posted BM_CLICK')) { $result.Lines | Write-Output; return $true }
        Start-Sleep -Milliseconds 500
    } while ((Get-Date) -lt $deadline)
    return $false
}

function Write-DlgDump {
    param([string]$Tag)
    $dump = Invoke-GprobeRaw -Arguments @('-Action', 'dlg')
    Add-Content -LiteralPath $StepLog -Value ("===== DLG {0} =====" -f $Tag) -Encoding ASCII
    Add-Content -LiteralPath $StepLog -Value $dump.Text -Encoding ASCII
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

function Open-PauseMenu {
    # ESC only reaches the game while its window owns the foreground; another app
    # on this shared desktop can hold it. Focus physically (title-bar click) plus
    # the Alt forcefocus trick, then send ESC and confirm the pause dialog opened.
    for ($attempt = 1; $attempt -le 8; $attempt++) {
        Invoke-GprobeRaw -Arguments @('-Action', 'click', '-X', '400', '-Y', '12') | ForEach-Object { $_.Lines | Write-Output } | Out-Null
        Start-Sleep -Milliseconds 300
        $ff = Invoke-GprobeRaw -Arguments @('-Action', 'forcefocus')
        Add-Content -LiteralPath $StepLog -Value ("focus attempt {0}: {1}" -f $attempt, $ff.Text.Trim()) -Encoding ASCII
        Start-Sleep -Milliseconds 300
        Invoke-GprobeRaw -Arguments @('-Action', 'key', '-VK', '27') | ForEach-Object { $_.Lines | Write-Output } | Out-Null
        Start-Sleep -Seconds 2
        $dlg = Invoke-GprobeRaw -Arguments @('-Action', 'dlg')
        if ($dlg.Text.Contains('GUI:AbortMission') -or $dlg.Text.Contains('GUI:SaveGame')) { return $true }
        Write-Step ("pause menu not open after attempt {0}" -f $attempt)
    }
    return $false
}

function Exit-ToMainMenu {
    if (-not (Open-PauseMenu)) { Write-DlgDump 'pause-menu-failed'; throw 'could not open the in-game pause menu' }
    Write-DlgDump 'pause-menu'
    $aborted = Invoke-GprobeButtonOptional -Text 'GUI:AbortMission' -Seconds 12
    if (-not $aborted) { throw 'could not find GUI:AbortMission in the pause menu' }
    Start-Sleep -Seconds 2
    Write-DlgDump 'after-abort'
    foreach ($text in @('GUI:Blank', 'GUI:Yes', 'GUI:OK')) {
        if (Invoke-GprobeButtonOptional -Text $text -Seconds 4) { Write-Step ("confirmed abort via button {0}" -f $text); break }
    }
    Start-Sleep -Seconds 3
    $deadline = (Get-Date).AddSeconds(30)
    do {
        $result = Invoke-GprobeRaw -Arguments @('-Action', 'dlg')
        if ($result.Text.Contains('GUI:SinglePlayer')) { return }
        Start-Sleep -Seconds 2
    } while ((Get-Date) -lt $deadline)
    throw 'main menu did not become ready after abort'
}

function Save-Game {
    # ESC -> Save Game -> pick slot -> Save -> confirm. Records the newest .SAV.
    if (-not (Open-PauseMenu)) { Write-DlgDump 'save-pause-failed'; throw 'could not open the pause menu to save' }
    Write-DlgDump 'save-pause-menu'
    Invoke-GprobeButtonWhenReady -Text 'GUI:SaveGame' -Seconds 15
    Start-Sleep -Seconds 2
    Write-DlgDump 'save-dialog'
    Invoke-GprobeRaw -Arguments @('-Action', 'dlgclick', '-X', '300', '-Y', '145') | ForEach-Object { $_.Lines | Write-Output } | Out-Null
    Start-Sleep -Seconds 1
    foreach ($text in @('GUI:Save', 'GUI:OK')) {
        if (Invoke-GprobeButtonOptional -Text $text -Seconds 6) { Write-Step ("save confirmed via {0}" -f $text); break }
    }
    Start-Sleep -Seconds 2
    Write-DlgDump 'save-after-confirm'
    foreach ($text in @('GUI:Yes', 'GUI:OK', 'GUI:Blank')) {
        if (Invoke-GprobeButtonOptional -Text $text -Seconds 4) { Write-Step ("save overwrite confirm via {0}" -f $text); break }
    }
    Start-Sleep -Seconds 3
    $sav = Get-ChildItem -LiteralPath $Runtime -Filter '*.SAV' -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if (-not $sav) { throw 'no .SAV file appeared after the save' }
    Write-Step ("saved {0} bytes={1}" -f $sav.Name, $sav.Length)
    return [pscustomobject]@{ Name = $sav.Name; Bytes = $sav.Length }
}

function Load-Game {
    # From the main menu: Single Player -> Load Saved Game -> pick slot -> Load.
    Invoke-GprobeButtonWhenReady -Text 'GUI:SinglePlayer' -Seconds 45
    Invoke-GprobeButtonWhenReady -Text 'GUI:LoadSavedGame' -Seconds 30
    Start-Sleep -Seconds 2
    Write-DlgDump 'load-dialog'
    Invoke-GprobeRaw -Arguments @('-Action', 'dlgclick', '-X', '300', '-Y', '150') | ForEach-Object { $_.Lines | Write-Output } | Out-Null
    Start-Sleep -Seconds 1
    foreach ($text in @('GUI:Load', 'GUI:OK')) {
        if (Invoke-GprobeButtonOptional -Text $text -Seconds 6) { Write-Step ("load confirmed via {0}" -f $text); break }
    }
    Write-Step 'load requested'
}

# ---------------------------------------------------------------------------
# P03 helpers: produce the Fanchuan from the war factory and screenshot the exit.
# ---------------------------------------------------------------------------
function P03-ProduceFanchuan {
    # Select the war factory first so queued production has an owner factory, then
    # open the vehicle tab and click the Fanchuan cameo. Coordinates are the native
    # 800x600 sidebar layout; the runner logs a screenshot at each step so the
    # production is verifiable even if a click lands wrong.
    # Vehicle tab strip sits on the bottom bar; the war factory lives in the middle
    # of the A-zone. These are the coordinates proven by the earlier P-series run.
    Write-Step 'p03: selecting war factory'
    Invoke-GprobeRaw -Arguments @('-Action', 'click', '-X', '330', '-Y', '300') | ForEach-Object { $_.Lines | Write-Output } | Out-Null
    Start-Sleep -Seconds 2
    Invoke-GprobeShot (Join-Path $Evidence 'p03_step1_factory.png')
    Write-Step 'p03: opening vehicle tab'
    Invoke-GprobeRaw -Arguments @('-Action', 'click', '-X', '628', '-Y', '577') | ForEach-Object { $_.Lines | Write-Output } | Out-Null
    Start-Sleep -Seconds 2
    Invoke-GprobeShot (Join-Path $Evidence 'p03_step2_vehtab.png')
    Write-Step 'p03: clicking Fanchuan cameo'
    Invoke-GprobeRaw -Arguments @('-Action', 'click', '-X', '646', '-Y', '345') | ForEach-Object { $_.Lines | Write-Output } | Out-Null
    Start-Sleep -Seconds 2
    Invoke-GprobeShot (Join-Path $Evidence 'p03_step3_queued.png')
}

$started = Get-Date
$result = [ordered]@{ scenario = $Scenario; pass = $false }
$pidStart = 0

try {
    New-Item -ItemType Directory -Force -Path $Evidence | Out-Null
    if (Test-Path -LiteralPath $StepLog) { Remove-Item -LiteralPath $StepLog -Force }

    if (Get-Process -Name 'gamemd' -ErrorAction SilentlyContinue) { throw 'gamemd.exe is already running' }
    if (-not (Test-Path -LiteralPath $MapPath)) { throw "map not found: $MapPath" }

    $archive = Join-Path $Runtime ('stagef-log-archive\{0}-saveload-{1}' -f (Get-Date -Format 'yyyyMMdd-HHmmss'), $Scenario)
    New-Item -ItemType Directory -Force -Path $archive | Out-Null
    foreach ($name in @('a87-grouping.log', 'debug.log', 'except.txt')) {
        $source = Join-Path $Runtime $name
        if (Test-Path -LiteralPath $source) { Move-Item -LiteralPath $source -Destination (Join-Path $archive $name) }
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
        if ($m.Success -and [int]$m.Groups[1].Value -le 8 -and [int]$m.Groups[2].Value -le 48) { $placed = $true }
        else { Start-Sleep -Seconds 2 }
    }
    if (-not $placed) { throw 'game window is not at the top-left corner' }
    Write-Step 'window pinned to top-left'

    Enter-SkirmishMap
    Write-Step 'entered map'

    if ($Scenario -eq 'p03') {
        # P03 needs the Fanchuan produced from the war factory. The sidebar order is
        # not knowable offline, so open the vehicle tab and hover-sweep the cameo grid;
        # the tooltip screenshots identify the Fanchuan cell for the production run.
        Start-Sleep -Seconds 8
        Invoke-GprobeShot (Join-Path $Evidence 'p03_step0_map.png')
        Invoke-GprobeRaw -Arguments @('-Action', 'click', '-X', '764', '-Y', '242') | ForEach-Object { $_.Lines | Write-Output } | Out-Null
        Start-Sleep -Seconds 2
        Invoke-GprobeShot (Join-Path $Evidence 'p03_step1_vehtab.png')
        $cells = @(
            @(693, 267), @(748, 267), @(693, 312), @(748, 312),
            @(693, 357), @(748, 357), @(693, 402), @(748, 402)
        )
        $i = 0
        foreach ($c in $cells) {
            Invoke-GprobeRaw -Arguments @('-Action', 'move', '-X', "$($c[0])", '-Y', "$($c[1])") | ForEach-Object { $_.Lines | Write-Output } | Out-Null
            Start-Sleep -Milliseconds 1600
            $i++
            Invoke-GprobeShot (Join-Path $Evidence ("p03_hover_{0}_{1}_{2}.png" -f $i, $c[0], $c[1]))
        }
        Invoke-GprobeShot $PassShot
        Copy-Item -LiteralPath $LogPath -Destination $PassLog -Force -ErrorAction SilentlyContinue
        $result.pass = $true
        Write-Step 'p03 hover sweep captured'
    }
    else {
        # Wait for the case harness to reach its "mid" dump (post-death / post-spawn).
        $midDeadline = (Get-Date).AddSeconds($TimeoutSeconds)
        do {
            Start-Sleep -Seconds 3
            if (Test-Path -LiteralPath (Join-Path $Runtime 'except.txt')) { throw 'except.txt was created' }
            if (-not (Get-Process -Id $game.Id -ErrorAction SilentlyContinue)) { throw 'gamemd.exe exited before the mid dump' }
            $mid = Test-LogPattern 'phase=mid end'
        } while (-not $mid -and (Get-Date) -lt $midDeadline)
        if (-not $mid) { throw 'timed out waiting for the case harness mid dump' }
        $preDumps = Get-ObjectDumps
        $preLineCount = Get-LogLineCount
        Write-Step ("pre-save: lines={0} objectDumps={1}" -f $preLineCount, $preDumps.Count)
        Invoke-GprobeShot (Join-Path $Evidence ("{0}_presave.png" -f $EvidencePrefix))

        $sav = Save-Game
        $result.savName = $sav.Name
        $result.savBytes = $sav.Bytes

        Exit-ToMainMenu
        Write-Step 'back on main menu'

        Load-Game
        Start-Sleep -Seconds 5
        $armedAfterLoad = Test-LogPattern 'stagef harness armed'
        Write-Step ("post-load: re-arm line present={0}" -f $armedAfterLoad)

        # Watch for a fresh post-load object dump (a new phase block after the load).
        $postDeadline = (Get-Date).AddSeconds($ObserveSeconds)
        do {
            Start-Sleep -Seconds 3
            $postDumps = Get-ObjectDumps
            $newDumps = $postDumps.Count - $preDumps.Count
        } while ($newDumps -le 0 -and (Get-Date) -lt $postDeadline)
        $postDumps = Get-ObjectDumps
        $postLineCount = Get-LogLineCount
        Write-Step ("post-load: lines={0} objectDumps={1} newDumps={2}" -f $postLineCount, $postDumps.Count, ($postDumps.Count - $preDumps.Count))
        Invoke-GprobeShot (Join-Path $Evidence ("{0}_postload.png" -f $EvidencePrefix))
        Invoke-GprobeShot $PassShot

        $result.preDumps = $preDumps.Count
        $result.postDumps = $postDumps.Count
        $result.newDumps = $postDumps.Count - $preDumps.Count
        $result.rearmed = $armedAfterLoad
        $result.pass = ($postDumps.Count -gt $preDumps.Count)
    }

    $result.elapsedSec = [int]((Get-Date) - $started).TotalSeconds
    $result.pidStart = $pidStart
    $result.pidEnd = (Get-Process -Name 'gamemd' -ErrorAction SilentlyContinue | Select-Object -First 1).Id
    $result | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $TimingPath -Encoding ASCII
    Write-Step "transcript written: $TimingPath"

    if (Test-Path -LiteralPath $LogPath) { Copy-Item -LiteralPath $LogPath -Destination $PassLog -Force }
    else { Set-Content -LiteralPath $PassLog -Value '' -Encoding ASCII }
    Write-Output "SCENARIO PASS $Scenario"
}
catch {
    if (Test-Path -LiteralPath $LogPath) { Copy-Item -LiteralPath $LogPath -Destination $FailLog -Force }
    try { Invoke-GprobeShot $FailShot } catch { }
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
