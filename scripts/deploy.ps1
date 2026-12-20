<#
.SYNOPSIS
    把 mod\ 下的文件部署（复制）到尤里的复仇游戏目录。
.DESCRIPTION
    首次使用指定 -GameDir，之后路径会记在 scripts\config.local.json。
    被覆盖的游戏侧同名文件会先备份到 backups\<时间戳>\（含 manifest.json 哈希清单）。
    mod\Phobos.dll 是官方 0.4.0.2 基线，会被显式排除；游戏侧 Phobos.dll 一律改为部署
    third_party\Phobos\DevBuild 的 A87 DevBuild，大小/版本串校验失败即中止，绝不静默
    降级回官方 DLL（docs/41 阶段 1）。
.PARAMETER GameDir
    尤里的复仇安装目录（含 gamemd.exe）。
.PARAMETER DryRun
    只显示将要复制什么，不实际写入。
.PARAMETER SkipRuntime
    只部署 INI/素材，不部署 A87 DevBuild 的 Phobos.dll。
.PARAMETER RuntimeDllSize
    A87 DevBuild 期望字节数（防呆，默认当前 0.8.57 产物）。
.PARAMETER RuntimeDllVersion
    A87 DevBuild 必须包含的版本串（防呆，默认当前 0.8.57）。
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\deploy.ps1 -GameDir "D:\Games\YR"
    powershell -ExecutionPolicy Bypass -File scripts\deploy.ps1
    powershell -ExecutionPolicy Bypass -File scripts\deploy.ps1 -DryRun
    powershell -ExecutionPolicy Bypass -File scripts\deploy.ps1 -SkipRuntime
#>
param(
    [string]$GameDir,
    [switch]$DryRun,
    [switch]$SkipRuntime,
    [int]$RuntimeDllSize = 1225728,
    [string]$RuntimeDllVersion = 'A87-EXT-0.8.57'
)

$ErrorActionPreference = 'Stop'
$scriptsDir = $PSScriptRoot
$root      = Split-Path -Parent $scriptsDir
$modDir    = Join-Path $root 'mod'
$configPath = Join-Path $scriptsDir 'config.local.json'

# ---- 读取/解析游戏目录 ----
if (-not $GameDir -and (Test-Path $configPath)) {
    $GameDir = (Get-Content $configPath -Raw | ConvertFrom-Json).GameDir
}
if (-not $GameDir) {
    throw '首次使用请指定游戏目录：deploy.ps1 -GameDir "D:\path\to\YR"'
}
if (-not (Test-Path $GameDir)) {
    throw "游戏目录不存在：$GameDir"
}
$GameDir = (Resolve-Path $GameDir).Path

if (-not (Test-Path (Join-Path $GameDir 'gamemd.exe'))) {
    Write-Warning "该目录没找到 gamemd.exe，请确认这是《尤里的复仇》目录（当前：$GameDir）"
}

# ---- 记住路径 ----
if (-not $DryRun) {
    @{ GameDir = $GameDir } | ConvertTo-Json | Set-Content -Path $configPath -Encoding UTF8
}

# ---- 收集部署文件 ----
if (-not (Test-Path $modDir)) { throw "缺少 mod 目录：$modDir" }
# mod\Phobos.dll 是官方 0.4.0.2 基线，整份部署时必须排除（Phobos.pdb 同理，官方符号
# 与 A87 DevBuild 不匹配，只会误导转储分析）；游戏侧运行时改由下方的 A87 DevBuild
# 流程负责，避免 A87 扩展被静默覆盖（docs/37 §4.2、docs/41 阶段 1）。
$files = Get-ChildItem -Path $modDir -Recurse -File |
    Where-Object { $_.Name -ne 'README.md' -and $_.Extension -ne '.bak' -and $_.Name -ne 'Phobos.dll' -and $_.Name -ne 'Phobos.pdb' }
if (-not $files) {
    Write-Warning 'mod\ 下没有可部署的文件（请先把参考片段合并成 mod\rulesmd.ini 等成品）'
    return
}

$backupRoot = Join-Path $root ('backups\{0:yyyyMMdd-HHmmss}' -f (Get-Date))
$deployed = 0
$sha256 = [System.Security.Cryptography.SHA256]::Create()
$manifest = New-Object System.Collections.Generic.List[object]

function Get-FileSha256([string]$Path) {
    $bytes = [System.IO.File]::ReadAllBytes($Path)
    $hash = $script:sha256.ComputeHash($bytes)
    return ([BitConverter]::ToString($hash) -replace '-', '')
}

# ---- A87 扩展运行时：先校验后写入，绝不回退官方基线（docs/41 阶段 1） ----
# mod\Phobos.dll 是官方 0.4.0.2 基线，已在收集阶段排除；游戏侧 Phobos.dll 只能来自
# third_party\Phobos\DevBuild，且大小/版本串校验必须先通过，否则整个部署直接中止。
$devDll  = Join-Path $root 'third_party\Phobos\DevBuild\Phobos.dll'
$gameDll = Join-Path $GameDir 'Phobos.dll'
$devBytes = $null
if ($SkipRuntime) {
    Write-Host 'SkipRuntime：将跳过 A87 DevBuild 的 Phobos.dll 部署（游戏侧运行时保持原样）'
} elseif ($DryRun) {
    Write-Host "[DryRun] Phobos.dll <- A87 DevBuild（校验 $RuntimeDllVersion / $RuntimeDllSize 字节，通过后部署）"
} else {
    if (-not (Test-Path $devDll)) {
        throw "找不到 A87 DevBuild：$devDll —— 先运行 scripts\build_phobos.ps1，拒绝回退官方 DLL"
    }
    $devBytes = [System.IO.File]::ReadAllBytes($devDll)
    if ($devBytes.Length -ne $RuntimeDllSize) {
        throw "DevBuild 大小 $($devBytes.Length) != 期望 $RuntimeDllSize，拒绝部署（产物过期或被替换？）"
    }
    $latin1 = [System.Text.Encoding]::GetEncoding('ISO-8859-1')
    if (-not $latin1.GetString($devBytes).Contains($RuntimeDllVersion)) {
        throw "DevBuild 不含版本串 $RuntimeDllVersion，拒绝部署（请核对构建版本或 -RuntimeDllVersion 参数）"
    }
    Write-Host ("A87 DevBuild 校验通过（{0}，{1} 字节）" -f $RuntimeDllVersion, $devBytes.Length)
}

foreach ($f in $files) {
    $rel  = $f.FullName.Substring($modDir.Length + 1)
    $dest = Join-Path $GameDir $rel

    if ($DryRun) {
        Write-Host "[DryRun] $rel"
        continue
    }

    # 覆盖前备份游戏侧原文件
    if (Test-Path $dest) {
        $bak = Join-Path $backupRoot $rel
        $bakDir = Split-Path -Parent $bak
        if (-not (Test-Path $bakDir)) { New-Item -ItemType Directory -Path $bakDir -Force | Out-Null }
        Copy-Item -Path $dest -Destination $bak -Force
        $script:manifest.Add([ordered]@{
            file = $rel
            backup = $bak
            sha256_before = Get-FileSha256 $dest
        }) | Out-Null
    }

    $destDir = Split-Path -Parent $dest
    if (-not (Test-Path $destDir)) { New-Item -ItemType Directory -Path $destDir -Force | Out-Null }
    Copy-Item -Path $f.FullName -Destination $dest -Force
    Write-Host "已部署 $rel"
    $deployed++
}

# ---- 部署已校验的 A87 DevBuild ----
if (-not $SkipRuntime -and -not $DryRun) {
    if (Test-Path $gameDll) {
        $bak = Join-Path $backupRoot 'Phobos.dll'
        if (-not (Test-Path $backupRoot)) { New-Item -ItemType Directory -Path $backupRoot -Force | Out-Null }
        Copy-Item -Path $gameDll -Destination $bak -Force
        $script:manifest.Add([ordered]@{
            file = 'Phobos.dll'
            backup = $bak
            sha256_before = Get-FileSha256 $gameDll
        }) | Out-Null
    }

    Copy-Item -Path $devDll -Destination $gameDll -Force
    $afterBytes = [System.IO.File]::ReadAllBytes($gameDll)
    if ($afterBytes.Length -ne $devBytes.Length) {
        throw '部署后校验失败：游戏侧 Phobos.dll 与 DevBuild 大小不一致'
    }
    for ($i = 0; $i -lt $devBytes.Length; $i += 4096) {
        $take = [Math]::Min(4096, $devBytes.Length - $i)
        $a = [BitConverter]::ToString($devBytes, $i, $take)
        $b = [BitConverter]::ToString($afterBytes, $i, $take)
        if ($a -ne $b) { throw '部署后校验失败：游戏侧 Phobos.dll 与 DevBuild 内容不一致' }
    }
    Write-Host ("已部署 A87 DevBuild Phobos.dll（{0}，{1} 字节）" -f $RuntimeDllVersion, $devBytes.Length)
}

# ---- 备份清单 ----
if (-not $DryRun -and $script:manifest.Count -gt 0) {
    if (-not (Test-Path $backupRoot)) { New-Item -ItemType Directory -Path $backupRoot -Force | Out-Null }
    $manifestPath = Join-Path $backupRoot 'manifest.json'
    $script:manifest | ConvertTo-Json -Depth 3 | Set-Content -Path $manifestPath -Encoding UTF8
    Write-Host "备份清单：$manifestPath"
}

if ($DryRun) {
    Write-Host "`nDryRun 结束（未写入任何文件）"
} else {
    Write-Host "`n完成：共部署 $deployed 个文件到 $GameDir"
    Write-Host '进游戏验证改动；出问题可用 backups\ 里的备份与 manifest.json 还原。'
}
