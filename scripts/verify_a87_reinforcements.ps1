[CmdletBinding()]
param(
	[string]$PythonExe = 'python'
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$msvcRoot = Get-ChildItem 'C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Tools\MSVC' -Directory |
	Sort-Object Name -Descending | Select-Object -First 1
$sdkRoot = 'C:\Program Files (x86)\Windows Kits\10'
$sdkVersion = Get-ChildItem (Join-Path $sdkRoot 'Lib') -Directory |
	Where-Object { $_.Name -match '^10\.' } | Sort-Object Name -Descending | Select-Object -First 1

if (-not $msvcRoot -or -not $sdkVersion) {
	throw 'Visual Studio C++ Build Tools or Windows 10 SDK was not found.'
}

$cl = Join-Path $msvcRoot.FullName 'bin\Hostx64\x86\cl.exe'
$buildDir = Join-Path ([IO.Path]::GetTempPath()) 'a87-reinforcement'
New-Item -ItemType Directory -Force -Path $buildDir | Out-Null
$exe = Join-Path $buildDir 'a87_reinforcement_cpp_driver.exe'

$include = @(
	Join-Path $msvcRoot.FullName 'include'
	Join-Path $sdkRoot "Include\$($sdkVersion.Name)\ucrt"
	Join-Path $sdkRoot "Include\$($sdkVersion.Name)\shared"
	Join-Path $sdkRoot "Include\$($sdkVersion.Name)\um"
)
$libs = @(
	Join-Path $msvcRoot.FullName 'lib\x86'
	Join-Path $sdkRoot "Lib\$($sdkVersion.Name)\ucrt\x86"
	Join-Path $sdkRoot "Lib\$($sdkVersion.Name)\um\x86"
)

$arguments = @(
	'/nologo', '/std:c++20', '/EHsc', '/W4', '/WX',
	"/Fo:$buildDir\", "/Fd:$buildDir\a87_reinforcement_cpp_driver.pdb"
)
$arguments += $include | ForEach-Object { "/I$_" }
$arguments += @(
	(Join-Path $root 'scripts\a87_reinforcement_cpp_driver.cpp')
	(Join-Path $root 'ext\a87\A87Reinforcements.cpp')
	"/Fe:$exe"
	'/link'
)
$arguments += $libs | ForEach-Object { "/LIBPATH:$_" }

& $cl @arguments
if ($LASTEXITCODE -ne 0) {
	throw "C++ reinforcement-rule compilation failed with exit code $LASTEXITCODE"
}

& $PythonExe (Join-Path $root 'scripts\verify_a87_reinforcements.py') --exe $exe
if ($LASTEXITCODE -ne 0) {
	throw "C++/Python reinforcement-rule comparison failed with exit code $LASTEXITCODE"
}