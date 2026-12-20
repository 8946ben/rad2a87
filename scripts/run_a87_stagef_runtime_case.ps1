# Run one deterministic Stage F case in the real game and archive its evidence.
param(
    [Parameter(Mandatory = $true)][string]$Case,
    # 0.8.20: e-disarm has three modes and they answer different questions, so
    # the mode is a runner parameter instead of a hand-edited map. "attack" is the
    # feature run (Mission::Attack onto the carrier). "observe" is the no-command
    # control: it plants the bomb and issues no order at all, so it is verified
    # by e-disarm-observe, which asserts a normal detonation rather than a defuse.
    # "probe" plants and only reads engine state. Only valid for e-disarm.
    [ValidateSet('', 'observe', 'probe', 'attack')]
    [string]$DisarmMode = '',
    [string]$PythonExe = 'python.exe',
    [int]$TimeoutSeconds = 210,
    # 0.8.19: every run must produce its own evidence file name. docs/68 recorded
    # that this runner used to write "<case>_PASS_a87-grouping.log" with no version,
    # so a new run silently overwrote the previous formal evidence and the batch had
    # to restore the history with `git checkout --`. The batch tag is part of every
    # archived name now; Batch defaults to a timestamp and is only overridden when a
    # caller wants to name the batch explicitly.
    [string]$Batch = '',
    # Written into the run log so an archived file can be traced back to the code
    # that produced it.
    [string]$BuildVersion = ''
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
if ($DisarmMode -and $Case -ne 'e-disarm') {
    throw "-DisarmMode is only meaningful for e-disarm, got $Case"
}
$Runtime = Join-Path $Root 'rad2'
$Generated = Join-Path $Root 'maps\testing\generated'
$Evidence = Join-Path $Root 'docs\evidence\stagef'
$Gprobe = Join-Path $Root 'tools\gprobe.ps1'
$DesktopRunner = Join-Path $Root 'tools\run_on_default_desktop.py'
$Launcher = Join-Path $Root 'scripts\launch_a87_stagef_lab.ps1'
$Deploy = Join-Path $Root 'scripts\deploy_a87_stagef_lab.ps1'
$Verifier = Join-Path $Root 'scripts\verify_a87_stagef_runtime_log.py'
$PowerShellExe = "$env:WINDIR\System32\WindowsPowerShell\v1.0\powershell.exe"
$MapName = 'A87_STAGEF_{0}.map' -f $Case.ToUpperInvariant().Replace('-', '_')
$MapPath = Join-Path $Generated $MapName
$LogPath = Join-Path $Runtime 'a87-grouping.log'
$SafeCase = $Case.Replace('-', '_')
# 0.8.19: unique batch name. Evidence is never written to a fixed name again, so a
# failed run cannot erase the previous PASS/FAIL evidence of the same case. The
# tag is <version or 'run'>_<timestamp> plus an optional caller-supplied Batch,
# and it is sanitised so it can only produce a plain file name.
$Stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$VersionTag = if ($BuildVersion) { $BuildVersion -replace '[^0-9A-Za-z._-]', '' } else { 'run' }
$BatchTag = if ($Batch) { $Batch -replace '[^0-9A-Za-z._-]', '' } else { $Stamp }
if (-not $BatchTag) { $BatchTag = $Stamp }
$EvidenceTag = '{0}_{1}-{2}' -f $VersionTag, $Stamp, $BatchTag
$PassLog = Join-Path $Evidence ("{0}_PASS_{1}_a87-grouping.log" -f $SafeCase, $EvidenceTag)
$PassShot = Join-Path $Evidence ("{0}_PASS_{1}_final.png" -f $SafeCase, $EvidenceTag)
$FailLog = Join-Path $Evidence ("{0}_FAIL_{1}_a87-grouping.log" -f $SafeCase, $EvidenceTag)
$FailShot = Join-Path $Evidence ("{0}_FAIL_{1}_final.png" -f $SafeCase, $EvidenceTag)
$DesktopProcess = $null

# Refuse to overwrite: if any target of this batch already exists the run is
# aborted before the game starts, because a silent overwrite is exactly the
# evidence loss this parameter exists to prevent.
foreach ($candidate in @($PassLog, $PassShot, $FailLog, $FailShot)) {
    if (Test-Path -LiteralPath $candidate) {
        throw "evidence file already exists, refusing to overwrite: $candidate"
    }
}

Write-Output "EVIDENCE BATCH case=$Case tag=$EvidenceTag"
Write-Output "  pass log: $PassLog"
Write-Output "  fail log: $FailLog"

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
        Start-Sleep -Seconds 3
    } while ((Get-Date) -lt $deadline)
    throw "button did not become ready: $Text"
}

function Remove-CaseDuplicateEnvironmentVariables {
    $seen = @{}
    foreach ($name in @([Environment]::GetEnvironmentVariables().Keys)) {
        $key = $name.ToLowerInvariant()
        if ($seen.ContainsKey($key)) {
            Remove-Item -LiteralPath "Env:\$name" -Force -ErrorAction SilentlyContinue
        } else {
            $seen[$key] = $true
        }
    }
}

function Wait-GprobeDialogText {
    param([string]$Text, [int]$Seconds = 45)
    $deadline = (Get-Date).AddSeconds($Seconds)
    do {
        $result = Invoke-GprobeRaw -Arguments @('-Action', 'dlg')
        if ($result.Text.Contains($Text)) { return }
        Start-Sleep -Seconds 2
    } while ((Get-Date) -lt $deadline)
    throw "dialog text did not become ready: $Text"
}

try {
    if (Get-Process -Name 'gamemd' -ErrorAction SilentlyContinue) {
        throw 'gamemd.exe is already running'
    }
    if ($DisarmMode) {
        # Regenerate even if the file exists: reusing a map generated for a
        # different DisarmMode would silently run the wrong experiment, which is
        # the failure this parameter exists to prevent.
        & $PythonExe (Join-Path $Root 'scripts\build_a87_stagef_case.py') $Case --disarm-mode $DisarmMode
        if ($LASTEXITCODE -ne 0) { throw "map generation failed for $Case --disarm-mode $DisarmMode" }
        & $PythonExe (Join-Path $Root 'scripts\verify_a87_stagef_map.py') $MapPath
        if ($LASTEXITCODE -ne 0) { throw "static map verification failed for $Case" }
        $actual = (Select-String -LiteralPath $MapPath -Pattern '^Mode=(\S+)$').Matches.Value
        if ($actual -ne "Mode=$DisarmMode") {
            throw "the generated map does not carry Mode=$DisarmMode (found: $actual)"
        }
    }
    elseif (-not (Test-Path -LiteralPath $MapPath)) {
        & $PythonExe (Join-Path $Root 'scripts\build_a87_stagef_case.py') $Case
        if ($LASTEXITCODE -ne 0) { throw "map generation failed for $Case" }
    }

    $archive = Join-Path $Runtime ('stagef-log-archive\{0}-{1}-{2}' -f $Stamp, $SafeCase, $VersionTag)
    New-Item -ItemType Directory -Force -Path $archive | Out-Null
    foreach ($name in @('a87-grouping.log', 'debug.log', 'except.txt')) {
        $source = Join-Path $Runtime $name
        if (Test-Path -LiteralPath $source) {
            Move-Item -LiteralPath $source -Destination (Join-Path $archive $name)
        }
    }

    & $PowerShellExe -NoProfile -ExecutionPolicy Bypass -File $Deploy -Mode Install -MapSource $MapPath
    if ($LASTEXITCODE -ne 0) { throw "map deployment failed for $Case" }

    # 0.8.27: PowerShell 5.1's Start-Process copies the process environment into a
    # CASE-SENSITIVE dictionary, so any host that exports both the lower- and the
    # upper-case spelling of a variable (http_proxy/HTTP_PROXY is the usual one)
    # makes it throw "An item with the same key has already been added" before the
    # game is ever started. The duplicates always carry the same value, so dropping
    # the later spelling is safe and keeps the runner usable under such a host.
    Remove-CaseDuplicateEnvironmentVariables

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

    # Pin the real game window to the top-left corner and verify it before any
    # menu input. The desktop centre must stay usable (the human shares it), and
    # a centred window would cover it. The ddraw config already requests
    # posX=posY=0; this is the belt-and-braces confirmation step.
    $placed = $false
    for ($attempt = 1; $attempt -le 8 -and -not $placed; $attempt++) {
        $placeResult = Invoke-GprobeRaw -Arguments @('-Action', 'place', '-X', '0', '-Y', '0')
        $placeResult.Lines | Write-Output
        $m = [regex]::Match($placeResult.Text, 'placed hwnd=\d+ rect=\((-?\d+),(-?\d+)\)')
        if ($m.Success -and [int]$m.Groups[1].Value -le 8 -and [int]$m.Groups[2].Value -le 48) {
            $placed = $true
        } else {
            Start-Sleep -Seconds 2
        }
    }
    if (-not $placed) {
        throw 'game window is not at the top-left corner (place could not be confirmed); aborting to avoid covering the desktop centre'
    }

    Invoke-GprobeButtonWhenReady -Text 'GUI:SinglePlayer'
    Invoke-GprobeButtonWhenReady -Text 'GUI:NewCampaign'
    Wait-GprobeDialogText -Text 'GUI:CampaignMenu'
    Invoke-Gprobe -Arguments @('-Action', 'dlgclick', '-X', '315', '-Y', '126')

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    $finalPattern = "[A87] stagef case=$Case phase=final end"
    do {
        Start-Sleep -Seconds 5
        if (Test-Path -LiteralPath (Join-Path $Runtime 'except.txt')) {
            throw 'except.txt was created'
        }
        if (-not (Get-Process -Id $game.Id -ErrorAction SilentlyContinue)) {
            throw 'gamemd.exe exited before final evidence'
        }
        $finished = (Test-Path -LiteralPath $LogPath) -and
            ($null -ne (Select-String -LiteralPath $LogPath -SimpleMatch $finalPattern -ErrorAction SilentlyContinue))
    } while (-not $finished -and (Get-Date) -lt $deadline)
    if (-not $finished) { throw "timed out waiting for $finalPattern" }

    # Mode=observe is judged as a control, not as the feature: its verifier case
    # expects a detonation, so reusing the e-disarm feature acceptance here would
    # report the expected explosion as a disarm failure.
    $VerifierCase = if ($DisarmMode -eq 'observe') { 'e-disarm-observe' } else { $Case }
    & $PythonExe $Verifier $VerifierCase $LogPath
    if ($LASTEXITCODE -ne 0) { throw "runtime verifier rejected $VerifierCase" }

    Invoke-Gprobe -Arguments @('-Action', 'shot', '-Path', $PassShot)
    Copy-Item -LiteralPath $LogPath -Destination $PassLog -Force
    foreach ($name in @('debug.log', 'except.txt')) {
        $extra = Join-Path $Runtime $name
        if (Test-Path -LiteralPath $extra) {
            Copy-Item -LiteralPath $extra -Destination (Join-Path $Evidence ("{0}_{1}_{2}" -f $SafeCase, $EvidenceTag, $name)) -Force
        }
    }
    Write-Output "CASE PASS $VerifierCase (disarmMode=$DisarmMode)"
    Write-Output "  evidence: $PassLog"
    Write-Output "  evidence: $PassShot"
    Write-Output "  raw logs: $archive"
}
catch {
    if (Test-Path -LiteralPath $LogPath) {
        Copy-Item -LiteralPath $LogPath -Destination $FailLog -Force
    }
    foreach ($name in @('debug.log', 'except.txt')) {
        $extra = Join-Path $Runtime $name
        if (Test-Path -LiteralPath $extra) {
            Copy-Item -LiteralPath $extra -Destination (Join-Path $Evidence ("{0}_{1}_{2}" -f $SafeCase, $EvidenceTag, $name)) -Force
        }
    }
    try { Invoke-Gprobe -Arguments @('-Action', 'shot', '-Path', $FailShot) } catch { }
    Write-Error "CASE FAIL ${Case}: $($_.Exception.Message)"
    Write-Error "  evidence: $FailLog"
    Write-Error "  evidence: $FailShot"
    Write-Error "  raw logs: $archive"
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
    & $PowerShellExe -NoProfile -ExecutionPolicy Bypass -File $Deploy -Mode Restore
    & $PowerShellExe -NoProfile -ExecutionPolicy Bypass -File $Deploy -Mode Check
    & $PowerShellExe -NoProfile -ExecutionPolicy Bypass -File $Launcher -Mode Check
}
