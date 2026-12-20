# Build the project-maintained Phobos DLL that carries the A87 runtime extension.
#
# Upstream Phobos lives in the third_party/Phobos git submodule and is pinned by the
# parent commit. The submodule working tree is never the source of truth:
#
#   * patches/*.patch    every modification to an existing upstream file
#   * ext/a87/*          every A87 file, copied into src/Ext/A87 before building
#
# This script resets the submodule to the pinned commit, applies the patches, copies
# the extension sources and then runs MSBuild. Re-running it is safe and idempotent;
# use -KeepLocalChanges while developing a change that is not yet captured as a patch.
#
# Usage:
#   powershell -File scripts/build_phobos.ps1                       # DevBuild
#   powershell -File scripts/build_phobos.ps1 -Configuration Release
#   powershell -File scripts/build_phobos.ps1 -PrepareOnly           # only sync sources

[CmdletBinding()]
param(
	[ValidateSet('DevBuild', 'Release')]
	[string]$Configuration = 'DevBuild',

	# Version stamps embedded into the DLL. Defaults to the parent repository state.
	[string]$GitCommit,
	[string]$GitBranch,

	# Keep local edits in third_party/Phobos instead of resetting it first.
	[switch]$KeepLocalChanges,

	# Only synchronise the submodule, patches and extension sources; do not build.
	[switch]$PrepareOnly
)

$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
$submodulePath = 'third_party/Phobos'
$phobosDir = Join-Path $root 'third_party\Phobos'
$extDir = Join-Path $root 'ext\a87'
$patchDir = Join-Path $root 'patches'
$generatedDir = Join-Path $phobosDir 'src\Ext\A87'

# Git writes progress and diagnostics to stderr; with $ErrorActionPreference = 'Stop'
# Windows PowerShell turns that into a terminating NativeCommandError, so every native
# call runs with the preference lowered and is checked through $LASTEXITCODE instead.
function Invoke-Native {
	param(
		[Parameter(Mandatory = $true)][string]$FilePath,
		[Parameter(Mandatory = $true)][string[]]$Arguments
	)

	$previous = $ErrorActionPreference
	$ErrorActionPreference = 'Continue'
	try {
		$output = & $FilePath @Arguments 2>&1
		$code = $LASTEXITCODE
	}
	finally {
		$ErrorActionPreference = $previous
	}

	return [pscustomobject]@{
		ExitCode = $code
		Output   = @($output | ForEach-Object { "$_" })
	}
}

function Invoke-Git {
	param([Parameter(Mandatory = $true)][string[]]$Arguments)

	$result = Invoke-Native -FilePath 'git' -Arguments $Arguments
	if ($result.ExitCode -ne 0) {
		throw "git $($Arguments -join ' ') failed (exit $($result.ExitCode)):`n$($result.Output -join "`n")"
	}
	return $result.Output
}

function Get-PinnedCommit {
	# Prefer the committed pin; fall back to the index so the script also works before
	# the submodule addition has been committed.
	$fromHead = Invoke-Native -FilePath 'git' -Arguments @('-C', $root, 'ls-tree', 'HEAD', $submodulePath)
	if ($fromHead.ExitCode -eq 0 -and $fromHead.Output.Count -gt 0) {
		return ($fromHead.Output[0] -split '\s+')[2]
	}

	$fromIndex = Invoke-Native -FilePath 'git' -Arguments @('-C', $root, 'ls-files', '-s', '--', $submodulePath)
	if ($fromIndex.ExitCode -eq 0 -and $fromIndex.Output.Count -gt 0) {
		return ($fromIndex.Output[0] -split '\s+')[1]
	}

	throw "'$submodulePath' is not recorded in HEAD or the index. Add it with: git submodule add <url> $submodulePath"
}

function Find-MSBuild {
	$known = 'C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\MSBuild\Current\Bin\MSBuild.exe'
	if (Test-Path $known) {
		return $known
	}

	$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
	if (Test-Path $vswhere) {
		$found = Invoke-Native -FilePath $vswhere -Arguments @(
			'-latest', '-products', '*', '-requires', 'Microsoft.Component.MSBuild',
			'-find', 'MSBuild\**\Bin\MSBuild.exe')
		if ($found.ExitCode -eq 0 -and $found.Output.Count -gt 0) {
			return $found.Output[0]
		}
	}

	throw 'MSBuild.exe not found. Install Visual Studio 2022 Build Tools with the C++ workload.'
}

function Get-PatchState {
	param([Parameter(Mandatory = $true)][string]$PatchFile)

	$forward = Invoke-Native -FilePath 'git' -Arguments @('-C', $phobosDir, 'apply', '--check', $PatchFile)
	if ($forward.ExitCode -eq 0) {
		return 'pending'
	}

	$reverse = Invoke-Native -FilePath 'git' -Arguments @('-C', $phobosDir, 'apply', '--reverse', '--check', $PatchFile)
	if ($reverse.ExitCode -eq 0) {
		return 'applied'
	}

	return 'conflict'
}

# --- synchronise the submodule -------------------------------------------------

$pinned = Get-PinnedCommit
if (-not (Test-Path (Join-Path $phobosDir 'Phobos.sln'))) {
	Write-Host "[prepare] initialising $submodulePath at $pinned"
	Invoke-Git -Arguments @('submodule', 'update', '--init', '--recursive') | Out-Null
}

$head = @(Invoke-Git -Arguments @('-C', $phobosDir, 'rev-parse', 'HEAD'))[0].Trim()
if ($KeepLocalChanges) {
	if ($head -ne $pinned) {
		Write-Warning "third_party/Phobos is at $head, not the pinned $pinned (-KeepLocalChanges)"
	}
}
else {
	if ($head -ne $pinned) {
		Write-Host "[prepare] checking out pinned commit $pinned"
		Invoke-Git -Arguments @('-C', $phobosDir, 'checkout', '--force', $pinned) | Out-Null
	}

	# Drop tracked modifications only; build output under DevBuild/ and Release/ stays.
	Invoke-Git -Arguments @('-C', $phobosDir, 'checkout', '--', '.') | Out-Null
}

if (-not (Test-Path (Join-Path $phobosDir 'YRpp\YRpp.h'))) {
	Write-Host '[prepare] initialising the YRpp nested submodule'
	Invoke-Git -Arguments @('submodule', 'update', '--init', '--recursive') | Out-Null
}

# --- apply upstream modifications ----------------------------------------------

$patches = @(Get-ChildItem -Path $patchDir -Filter '*.patch' -ErrorAction SilentlyContinue | Sort-Object Name)
foreach ($patch in $patches) {
	switch (Get-PatchState -PatchFile $patch.FullName) {
		'applied' {
			Write-Host "[prepare] $($patch.Name) already applied"
		}
		'pending' {
			Write-Host "[prepare] applying $($patch.Name)"
			Invoke-Git -Arguments @('-C', $phobosDir, 'apply', '--whitespace=nowarn', $patch.FullName) | Out-Null
		}
		default {
			throw "$($patch.Name) does not apply cleanly. Re-generate it against $pinned."
		}
	}
}

# --- copy the A87 extension sources --------------------------------------------

$extensionSources = @(
	Get-ChildItem -Path $extDir -File -ErrorAction SilentlyContinue |
		Where-Object { $_.Extension -in '.h', '.cpp' }
)
if ($extensionSources.Count -eq 0) {
	throw "no extension sources found in $extDir"
}

New-Item -ItemType Directory -Force -Path $generatedDir | Out-Null
foreach ($file in $extensionSources) {
	Copy-Item -Path $file.FullName -Destination (Join-Path $generatedDir $file.Name) -Force
}
Write-Host "[prepare] copied $($extensionSources.Count) file(s) to src/Ext/A87"

if ($PrepareOnly) {
	Write-Host '[prepare] done (-PrepareOnly)'
	return
}

# --- build ---------------------------------------------------------------------

if (-not $GitCommit) {
	$GitCommit = @(Invoke-Git -Arguments @('-C', $root, 'rev-parse', '--short=16', 'HEAD'))[0].Trim()
}
if (-not $GitBranch) {
	$GitBranch = @(Invoke-Git -Arguments @('-C', $root, 'rev-parse', '--abbrev-ref', 'HEAD'))[0].Trim()
}

# 0.8.27: MSBuild builds its child-process environment through
# StringDictionaryWithComparer, which is case-SENSITIVE, so a host that exports
# both the lower- and the upper-case spelling of a variable (http_proxy and
# HTTP_PROXY) makes every compiler invocation fail with MSB6001 "An item with
# the same key has already been added" before a single file is compiled. The
# duplicates always carry the same value, so dropping the later spelling is
# safe; it has to be done here, in the process MSBuild inherits from.
$seenEnvKeys = @{}
foreach ($envName in @([Environment]::GetEnvironmentVariables().Keys)) {
	$envKey = $envName.ToLowerInvariant()
	if ($seenEnvKeys.ContainsKey($envKey)) {
		Remove-Item -LiteralPath "Env:\$envName" -Force -ErrorAction SilentlyContinue
	} else {
		$seenEnvKeys[$envKey] = $true
	}
}

$msbuild = Find-MSBuild
Write-Host "[build] $Configuration  commit=$GitCommit  branch=$GitBranch"
$build = Invoke-Native -FilePath $msbuild -Arguments @(
	'/m', '/nologo',
	"/p:Configuration=$Configuration",
	"/p:GitCommit=$GitCommit",
	"/p:GitBranch=$GitBranch",
	(Join-Path $phobosDir 'Phobos.sln')
)
$build.Output | ForEach-Object { Write-Host $_ }
if ($build.ExitCode -ne 0) {
	throw "MSBuild failed with exit code $($build.ExitCode)"
}

$dll = Join-Path $phobosDir "$Configuration\Phobos.dll"
if (-not (Test-Path $dll)) {
	throw "expected output $dll was not produced"
}

$hash = (Get-FileHash -Algorithm SHA256 -Path $dll).Hash
$size = (Get-Item $dll).Length
Write-Host "[build] $dll"
Write-Host "[build] size $size  sha256 $hash"