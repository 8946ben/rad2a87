# gprobe.ps1 - game mouse/window probe (DPI aware). ASCII only on purpose (no BOM needed).
# Actions:
#   info                     list game windows + real cursor position
#   move -X -Y               set real cursor position (physical px)
#   warp -X -Y [-Wait ms]    set cursor, wait, read back real cursor (detects cnc-ddraw warping)
#   click -X -Y              move + left click (injected input)
#   key -VK <code>           send a key down/up
#   hold -X -Y [-Wait ms]    press and hold the left button at (X,Y) for Wait ms
#   shot -Path <png>         full screen screenshot, optional -Marker draws crosshair at real cursor
param(
  [string]$Action = "info",
  [int]$X = 0,
  [int]$Y = 0,
  [string]$Path = "",
  [string]$Text = "",
  [int]$VK = 0,
  [int]$Wait = 600,
  [switch]$Marker,
  [switch]$Poke,
  [int]$Lx = -1,
  [int]$Ly = -1,
  [switch]$NoMove,
  [switch]$NoFocus
)
$ErrorActionPreference = "Stop"

# Codex may start shell processes on a private desktop in WinSta0. PowerShell
# already owns USER objects by the time this script runs, so SetThreadDesktop is
# too late. Relaunch the same command with lpDesktop=WinSta0\Default instead.
Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;

public static class GPBoot {
  [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
  struct STARTUPINFO {
    public int cb;
    public string lpReserved;
    public string lpDesktop;
    public string lpTitle;
    public int dwX, dwY, dwXSize, dwYSize, dwXCountChars, dwYCountChars;
    public int dwFillAttribute, dwFlags;
    public short wShowWindow, cbReserved2;
    public IntPtr lpReserved2, hStdInput, hStdOutput, hStdError;
  }
  [StructLayout(LayoutKind.Sequential)]
  struct PROCESS_INFORMATION {
    public IntPtr hProcess, hThread;
    public int dwProcessId, dwThreadId;
  }
  [DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();
  [DllImport("user32.dll")] static extern IntPtr GetThreadDesktop(uint threadId);
  [DllImport("user32.dll", SetLastError = true)]
  static extern bool GetUserObjectInformation(IntPtr h, int index, StringBuilder text, int length, out int needed);
  [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
  static extern bool CreateProcess(string app, StringBuilder commandLine, IntPtr processAttributes,
    IntPtr threadAttributes, bool inheritHandles, uint flags, IntPtr environment, string currentDirectory,
    ref STARTUPINFO startupInfo, out PROCESS_INFORMATION processInformation);
  [DllImport("kernel32.dll")] static extern uint WaitForSingleObject(IntPtr handle, uint milliseconds);
  [DllImport("kernel32.dll")] static extern bool GetExitCodeProcess(IntPtr process, out uint exitCode);
  [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);

  public static string DesktopName() {
    var text = new StringBuilder(256);
    int needed;
    return GetUserObjectInformation(GetThreadDesktop(GetCurrentThreadId()), 2, text,
      text.Capacity * 2, out needed) ? text.ToString() : "";
  }

  static string Quote(string value) {
    if (value.Length > 0 && value.IndexOfAny(new[] { ' ', '\t', '\n', '\v', '"' }) < 0) return value;
    var result = new StringBuilder("\"");
    int slashes = 0;
    foreach (char ch in value) {
      if (ch == '\\') { slashes++; continue; }
      if (ch == '"') { result.Append('\\', slashes * 2 + 1); result.Append(ch); slashes = 0; continue; }
      result.Append('\\', slashes); result.Append(ch); slashes = 0;
    }
    result.Append('\\', slashes * 2); result.Append('"');
    return result.ToString();
  }

  public static int RunOnDefault(string executable, string[] arguments, string currentDirectory) {
    var parts = new List<string> { Quote(executable) };
    foreach (string argument in arguments) parts.Add(Quote(argument ?? ""));
    var commandLine = new StringBuilder(string.Join(" ", parts));
    var startup = new STARTUPINFO { cb = Marshal.SizeOf(typeof(STARTUPINFO)), lpDesktop = "WinSta0\\Default" };
    PROCESS_INFORMATION process;
    if (!CreateProcess(executable, commandLine, IntPtr.Zero, IntPtr.Zero, true, 0, IntPtr.Zero,
      currentDirectory, ref startup, out process)) {
      throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
    }
    try {
      WaitForSingleObject(process.hProcess, 0xFFFFFFFF);
      uint exitCode;
      if (!GetExitCodeProcess(process.hProcess, out exitCode)) {
        throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
      }
      return unchecked((int)exitCode);
    } finally {
      CloseHandle(process.hThread);
      CloseHandle(process.hProcess);
    }
  }
}
'@

if ([GPBoot]::DesktopName() -ne "Default") {
  $childArgs = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $PSCommandPath,
    '-Action', $Action, '-X', "$X", '-Y', "$Y", '-Path', $Path, '-Text', $Text,
    '-VK', "$VK", '-Wait', "$Wait", '-Lx', "$Lx", '-Ly', "$Ly")
  if ($Marker) { $childArgs += '-Marker' }
  if ($Poke) { $childArgs += '-Poke' }
  if ($NoMove) { $childArgs += '-NoMove' }
  if ($NoFocus) { $childArgs += '-NoFocus' }
  exit [GPBoot]::RunOnDefault(
    "$env:WINDIR\System32\WindowsPowerShell\v1.0\powershell.exe", $childArgs, $PWD.Path)
}

Add-Type -AssemblyName System.Drawing
Add-Type -AssemblyName System.Windows.Forms
Add-Type -Namespace GP -Name N -MemberDefinition @'
[DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
[DllImport("user32.dll")] public static extern IntPtr OpenInputDesktop(uint flags, bool inherit, uint desiredAccess);
[DllImport("user32.dll")] public static extern bool SetThreadDesktop(IntPtr desktop);
[DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
[DllImport("user32.dll")] public static extern bool GetCursorPos(out POINT p);
[DllImport("user32.dll")] public static extern bool GetClientRect(IntPtr h, out RECT r);
[DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
[DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
[DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr h);
[DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int cmd);
[DllImport("user32.dll")] public static extern void SwitchToThisWindow(IntPtr h, bool altTab);
[DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
[DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
[DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
[DllImport("user32.dll", CharSet = CharSet.Auto)] public static extern int GetClassName(IntPtr h, System.Text.StringBuilder s, int n);
[DllImport("user32.dll", CharSet = CharSet.Auto)] public static extern int GetWindowText(IntPtr h, System.Text.StringBuilder s, int n);
[DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr l);
[DllImport("user32.dll")] public static extern bool EnumChildWindows(IntPtr h, EnumProc cb, IntPtr l);
[DllImport("user32.dll")] public static extern IntPtr WindowFromPoint(POINT p);
[DllImport("user32.dll")] public static extern IntPtr GetAncestor(IntPtr h, uint flags);
[DllImport("user32.dll")] public static extern IntPtr GetParent(IntPtr h);
[DllImport("user32.dll")] public static extern IntPtr GetWindow(IntPtr h, uint cmd);
[DllImport("user32.dll")] public static extern int GetWindowLongW(IntPtr h, int idx);
[DllImport("user32.dll")] public static extern int GetDlgCtrlID(IntPtr h);
[DllImport("user32.dll")] public static extern short GetAsyncKeyState(int vk);
[DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint msg, IntPtr wp, IntPtr lp);
[DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int cx, int cy, uint flags);
[DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr h, IntPtr hdc, uint flags);
[DllImport("user32.dll")] public static extern void mouse_event(uint flags, uint dx, uint dy, uint data, IntPtr extra);
[DllImport("user32.dll")] public static extern void keybd_event(byte vk, byte scan, uint flags, IntPtr extra);
public delegate bool EnumProc(IntPtr h, IntPtr l);
public struct POINT { public int X; public int Y; }
public struct RECT { public int L; public int T; public int R; public int B; }
'@
[GP.N]::SetProcessDPIAware() | Out-Null
$inputDesktop = [GP.N]::OpenInputDesktop(0, $false, 0x0183)
if ($inputDesktop -ne [IntPtr]::Zero) {
  [GP.N]::SetThreadDesktop($inputDesktop) | Out-Null
}

function Get-GameWindows {
  $targets = @()
  foreach ($n in 'gamemd', 'YURI') {
    foreach ($p in (Get-Process -Name $n -ErrorAction SilentlyContinue)) { $targets += $p.Id }
  }
  $script:found = @()
  $cb = [GP.N+EnumProc]{
    param($h, $l)
    $pid2 = 0
    [GP.N]::GetWindowThreadProcessId($h, [ref]$pid2) | Out-Null
    if ($targets -contains $pid2) {
      $sb = New-Object System.Text.StringBuilder 256
      [GP.N]::GetClassName($h, $sb, 256) | Out-Null
      $cls = $sb.ToString()
      $tb = New-Object System.Text.StringBuilder 256
      [GP.N]::GetWindowText($h, $tb, 256) | Out-Null
      $wr = New-Object GP.N+RECT
      [GP.N]::GetWindowRect($h, [ref]$wr) | Out-Null
      $cr = New-Object GP.N+RECT
      [GP.N]::GetClientRect($h, [ref]$cr) | Out-Null
      $script:found += [pscustomobject]@{
        PID = $pid2; Hwnd = $h; Class = $cls; Title = $tb.ToString()
        Win = "{0},{1} {2}x{3}" -f $wr.L, $wr.T, ($wr.R - $wr.L), ($wr.B - $wr.T)
        Client = "{0}x{1}" -f ($cr.R - $cr.L), ($cr.B - $cr.T)
        Visible = [GP.N]::IsWindowVisible($h)
      }
    }
    return $true
  }
  [GP.N]::EnumWindows($cb, [IntPtr]::Zero) | Out-Null
  return $script:found
}

function Get-Cur { $p = New-Object GP.N+POINT; [GP.N]::GetCursorPos([ref]$p) | Out-Null; return $p }

function Set-Cur([int]$px, [int]$py) { [GP.N]::SetCursorPos($px, $py) | Out-Null }

function Click([int]$px, [int]$py, [int]$delay) {
  Set-Cur $px $py
  Start-Sleep -Milliseconds $delay
  [GP.N]::mouse_event(0x0002, 0, 0, 0, [IntPtr]::Zero)   # LEFTDOWN
  Start-Sleep -Milliseconds 90
  [GP.N]::mouse_event(0x0004, 0, 0, 0, [IntPtr]::Zero)   # LEFTUP
}

function FocusGame {
  $w = Get-GameWindows
  $top = $w | Where-Object { $_.Client -eq "2560x1600" -or $_.Client -eq "1024x768" -or $_.Class -like "*Revenge*" } | Select-Object -First 1
  if (-not $top) { $top = $w | Select-Object -First 1 }
  if ($top) { [GP.N]::SetForegroundWindow($top.Hwnd) | Out-Null; return $top.Hwnd }
  return [IntPtr]::Zero
}

function Shot([string]$out) {
  $bounds = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
  $screenW = $bounds.Width
  $screenH = $bounds.Height
  $b = New-Object System.Drawing.Bitmap $screenW, $screenH
  $g = [System.Drawing.Graphics]::FromImage($b)
  $g.CopyFromScreen(0, 0, 0, 0, $b.Size)
  $c = Get-Cur
  if ($Marker) {
    $pen = New-Object System.Drawing.Pen ([System.Drawing.Color]::Lime), 3
    $g.DrawLine($pen, $c.X - 40, $c.Y, $c.X + 40, $c.Y)
    $g.DrawLine($pen, $c.X, $c.Y - 40, $c.X, $c.Y + 40)
    $g.DrawEllipse($pen, $c.X - 12, $c.Y - 12, 24, 24)
    $pen.Dispose()
  }
  $g.Dispose()
  $b.Save($out, [System.Drawing.Imaging.ImageFormat]::Png)
  $b.Dispose()
  Write-Host ("saved {0} cursor={1},{2}" -f $out, $c.X, $c.Y)
}

function WindowShot([string]$out) {
  $w = Get-GameWindows | Where-Object { $_.Class -eq "Yuri's Revenge" } | Select-Object -First 1
  if (-not $w) { throw "game window not found" }
  $wr = New-Object GP.N+RECT
  [GP.N]::GetWindowRect($w.Hwnd, [ref]$wr) | Out-Null
  $width = $wr.R - $wr.L; $height = $wr.B - $wr.T
  if ($width -le 0 -or $height -le 0) { throw "invalid game window size ${width}x${height}" }
  $bmp = New-Object System.Drawing.Bitmap $width, $height
  $g = [System.Drawing.Graphics]::FromImage($bmp)
  $hdc = $g.GetHdc()
  try {
    $ok = [GP.N]::PrintWindow($w.Hwnd, $hdc, 2)
  } finally {
    $g.ReleaseHdc($hdc)
    $g.Dispose()
  }
  if (-not $ok) { $bmp.Dispose(); throw "PrintWindow failed for hwnd=$($w.Hwnd)" }
  $bmp.Save($out, [System.Drawing.Imaging.ImageFormat]::Png)
  $bmp.Dispose()
  Write-Host ("saved window {0} hwnd={1} size={2}x{3}" -f $out, $w.Hwnd, $width, $height)
}

function DialogShot([string]$out) {
  $fd = Find-GameDialog
  if (-not $fd) { throw "game dialog not found" }
  $wr = New-Object GP.N+RECT
  [GP.N]::GetWindowRect($fd.Dlg, [ref]$wr) | Out-Null
  $width = $wr.R - $wr.L; $height = $wr.B - $wr.T
  $bmp = New-Object System.Drawing.Bitmap $width, $height
  $g = [System.Drawing.Graphics]::FromImage($bmp)
  $hdc = $g.GetHdc()
  try { $ok = [GP.N]::PrintWindow($fd.Dlg, $hdc, 2) }
  finally { $g.ReleaseHdc($hdc); $g.Dispose() }
  if (-not $ok) { $bmp.Dispose(); throw "PrintWindow failed for dialog=$($fd.Dlg)" }
  $bmp.Save($out, [System.Drawing.Imaging.ImageFormat]::Png)
  $bmp.Dispose()
  Write-Host ("saved dialog {0} hwnd={1} size={2}x{3}" -f $out, $fd.Dlg, $width, $height)
}

function Find-GameDialog {
  foreach ($w in (Get-GameWindows)) {
    $script:hit = [IntPtr]::Zero
    $cb = [GP.N+EnumProc]{
      param($h, $l)
      $sb = New-Object System.Text.StringBuilder 256; [GP.N]::GetClassName($h, $sb, 256) | Out-Null
      if ($sb.ToString() -eq "#32770" -and $script:hit -eq [IntPtr]::Zero) { $script:hit = $h }
      return $true
    }
    [GP.N]::EnumChildWindows($w.Hwnd, $cb, [IntPtr]::Zero) | Out-Null
    if ($script:hit -ne [IntPtr]::Zero) { return @{ Dlg = $script:hit; Owner = $w.Hwnd } }
  }
  return $null
}

function Dump-Kids([IntPtr]$root, [string]$tag) {
  $script:kk = @()
  $cb2 = [GP.N+EnumProc]{
    param($h, $l)
    $wr = New-Object GP.N+RECT; [GP.N]::GetWindowRect($h, [ref]$wr) | Out-Null
    $sb = New-Object System.Text.StringBuilder 256; [GP.N]::GetClassName($h, $sb, 256) | Out-Null
    $tb = New-Object System.Text.StringBuilder 256; [GP.N]::GetWindowText($h, $tb, 256) | Out-Null
    $script:kk += ("{0} cls='{1}' text='{2}' rect=({3},{4})-({5},{6})" -f $h, $sb.ToString(), $tb.ToString(), $wr.L, $wr.T, $wr.R, $wr.B)
    return $true
  }
  [GP.N]::EnumChildWindows($root, $cb2, [IntPtr]::Zero) | Out-Null
  foreach ($s in $script:kk) { Write-Host ("  {0} {1}" -f $tag, $s) }
}

if ($Action -ne "info" -and -not $NoFocus) {
  FocusGame | Out-Null
  Start-Sleep -Milliseconds 250
}

switch ($Action) {
  "info" {
    $c = Get-Cur
    Write-Host ("cursor={0},{1}" -f $c.X, $c.Y)
    Get-GameWindows | Format-Table -AutoSize | Out-String | Write-Host
  }
  "move" { Set-Cur $X $Y; Start-Sleep -Milliseconds $Wait; $c = Get-Cur; Write-Host ("moved to {0},{1} -> now {2},{3}" -f $X, $Y, $c.X, $c.Y) }
  "warp" { Set-Cur $X $Y; Start-Sleep -Milliseconds $Wait; $c = Get-Cur; Write-Host ("requested={0},{1} readback={2},{3}" -f $X, $Y, $c.X, $c.Y) }
  "focus" { $h = FocusGame; Start-Sleep -Milliseconds 300; Write-Host ("focused hwnd={0} foreground={1}" -f $h, [GP.N]::GetForegroundWindow()) }
  "place" {
    # Move the top-level game window to (X,Y) without resizing it, then read the
    # rectangle back. Used by the Stage F runner to pin the 800x600 window to the
    # top-left corner so the desktop centre stays usable. Prints a machine
    # readable "placed hwnd=... rect=(L,T)-(R,B) size=WxH" line.
    $w = Get-GameWindows | Where-Object { $_.Class -eq "Yuri's Revenge" } | Select-Object -First 1
    if (-not $w) { $w = Get-GameWindows | Select-Object -First 1 }
    if (-not $w) { throw "game window not found" }
    [GP.N]::SetWindowPos($w.Hwnd, [IntPtr]::Zero, $X, $Y, 0, 0, 0x0015) | Out-Null
    Start-Sleep -Milliseconds 350
    $wr = New-Object GP.N+RECT
    [GP.N]::GetWindowRect($w.Hwnd, [ref]$wr) | Out-Null
    Write-Host ("placed hwnd={0} rect=({1},{2})-({3},{4}) size={5}x{6}" -f $w.Hwnd, $wr.L, $wr.T, $wr.R, $wr.B, ($wr.R - $wr.L), ($wr.B - $wr.T))
  }
  "forcefocus" {
    $w = Get-GameWindows | Where-Object { $_.Class -eq "Yuri's Revenge" } | Select-Object -First 1
    if (-not $w) { throw "game window not found" }
    [GP.N]::ShowWindow($w.Hwnd, 9) | Out-Null
    [GP.N]::SetWindowPos($w.Hwnd, [IntPtr](-1), 0, 0, 0, 0, 0x0003) | Out-Null
    [GP.N]::keybd_event(0x12, 0, 0, [IntPtr]::Zero)
    Start-Sleep -Milliseconds 60
    [GP.N]::keybd_event(0x12, 0, 2, [IntPtr]::Zero)
    [GP.N]::BringWindowToTop($w.Hwnd) | Out-Null
    [GP.N]::SwitchToThisWindow($w.Hwnd, $true)
    [GP.N]::SetForegroundWindow($w.Hwnd) | Out-Null
    Start-Sleep -Milliseconds 500
    [GP.N]::SetWindowPos($w.Hwnd, [IntPtr](-2), 0, 0, 0, 0, 0x0003) | Out-Null
    Write-Host ("forcefocused hwnd={0} foreground={1}" -f $w.Hwnd, [GP.N]::GetForegroundWindow())
  }
  "key" { [GP.N]::keybd_event([byte]$VK, 0, 0, [IntPtr]::Zero); Start-Sleep -Milliseconds 60; [GP.N]::keybd_event([byte]$VK, 0, 2, [IntPtr]::Zero); Write-Host ("sent VK={0}" -f $VK) }
  "postkey" {
    $w = Get-GameWindows | Where-Object { $_.Class -eq "Yuri's Revenge" } | Select-Object -First 1
    if (-not $w) { throw "game window not found" }
    $repeat = if ($Wait -gt 0) { [math]::Max(1, [math]::Min(100, [int]$Wait)) } else { 1 }
    for ($i = 0; $i -lt $repeat; $i++) {
      [GP.N]::PostMessage($w.Hwnd, 0x0100, [IntPtr]$VK, [IntPtr]::Zero) | Out-Null
      Start-Sleep -Milliseconds 25
      [GP.N]::PostMessage($w.Hwnd, 0x0101, [IntPtr]$VK, [IntPtr]::Zero) | Out-Null
      Start-Sleep -Milliseconds 25
    }
    Write-Host ("posted VK={0} x{1} hwnd={2}" -f $VK, $repeat, $w.Hwnd)
  }
  "click" {
    FocusGame | Out-Null
    Start-Sleep -Milliseconds 300
    Write-Host ("foreground={0}" -f [GP.N]::GetForegroundWindow())
    if ($Poke) {
      $w = Get-GameWindows | Where-Object { $_.Class -eq "Yuri's Revenge" } | Select-Object -First 1
      $lp = (($X -band 0xFFFF)) -bor (($Y -band 0xFFFF) -shl 16)
      [GP.N]::PostMessage($w.Hwnd, 0x0202, [IntPtr]::Zero, [IntPtr]$lp) | Out-Null
      Write-Host "poke: WM_LBUTTONUP posted"
      Start-Sleep -Milliseconds 900
    }
    Click $X $Y $Wait
    $c = Get-Cur
    Write-Host ("clicked {0},{1} readback={2},{3}" -f $X, $Y, $c.X, $c.Y)
    if ($Path) {
      Start-Sleep -Seconds 2
      Shot $Path
    }
  }
  "hit" {
    foreach ($pt in @(@(2300, 1000), @(2300, 576), @(300, 300), @(600, 500), @(1500, 800))) {
      $p = New-Object GP.N+POINT; $p.X = $pt[0]; $p.Y = $pt[1]
      $h = [GP.N]::WindowFromPoint($p)
      $root = [GP.N]::GetAncestor($h, 2)
      $sb = New-Object System.Text.StringBuilder 256; [GP.N]::GetClassName($h, $sb, 256) | Out-Null
      $rb = New-Object System.Text.StringBuilder 256; [GP.N]::GetClassName($root, $rb, 256) | Out-Null
      $pid2 = 0; [GP.N]::GetWindowThreadProcessId($h, [ref]$pid2) | Out-Null
      $wr = New-Object GP.N+RECT; [GP.N]::GetWindowRect($h, [ref]$wr) | Out-Null
      Write-Host ("point ({0},{1}) -> hwnd={2} cls='{3}' rect=({4},{5})-({6},{7}) pid={8} ; root={9} cls='{10}'" -f $pt[0], $pt[1], $h, $sb.ToString(), $wr.L, $wr.T, $wr.R, $wr.B, $pid2, $root, $rb.ToString())
    }
  }
  "wins" {
    function Show-H([IntPtr]$h, [string]$indent) {
      $wr = New-Object GP.N+RECT; [GP.N]::GetWindowRect($h, [ref]$wr) | Out-Null
      $cr = New-Object GP.N+RECT; [GP.N]::GetClientRect($h, [ref]$cr) | Out-Null
      $sb = New-Object System.Text.StringBuilder 256; [GP.N]::GetClassName($h, $sb, 256) | Out-Null
      $tb = New-Object System.Text.StringBuilder 256; [GP.N]::GetWindowText($h, $tb, 256) | Out-Null
      $st = [GP.N]::GetWindowLongW($h, -16); $ex = [GP.N]::GetWindowLongW($h, -20)
      Write-Host ("{0}hwnd={1} cls='{2}' title='{3}' vis={4}" -f $indent, $h, $sb.ToString(), $tb.ToString(), [GP.N]::IsWindowVisible($h))
      Write-Host ("{0}   rect=({1},{2})-({3},{4}) client={5}x{6} style=0x{7:X8} ex=0x{8:X8}" -f $indent, $wr.L, $wr.T, $wr.R, $wr.B, ($cr.R - $cr.L), ($cr.B - $cr.T), $st, $ex)
      $c = [GP.N]::GetWindow($h, 5)
      while ($c -ne [IntPtr]::Zero) { Show-H $c ($indent + "  "); $c = [GP.N]::GetWindow($c, 2) }
    }
    $ws = Get-GameWindows
    Write-Host ("top-level game windows: {0}" -f $ws.Count)
    foreach ($w in $ws) { Show-H $w.Hwnd "" }
    $c = Get-Cur
    Write-Host ("real cursor = {0},{1}" -f $c.X, $c.Y)
  }
  "selftest" {
    Set-Cur $X $Y
    Start-Sleep -Milliseconds 300
    $before = [GP.N]::GetAsyncKeyState(0x01)
    [GP.N]::mouse_event(0x0002, 0, 0, 0, [IntPtr]::Zero)
    Start-Sleep -Milliseconds 100
    $down = [GP.N]::GetAsyncKeyState(0x01)
    [GP.N]::mouse_event(0x0004, 0, 0, 0, [IntPtr]::Zero)
    Start-Sleep -Milliseconds 100
    $up = [GP.N]::GetAsyncKeyState(0x01)
    Write-Host ("LBUTTON before=0x{0:X4} during=0x{1:X4} after=0x{2:X4}" -f [int]$before, [int]$down, [int]$up)
    $f = [GP.N]::GetForegroundWindow()
    Write-Host ("foreground={0}" -f $f)
  }
  "poke" {
    $w = Get-GameWindows | Where-Object { $_.Class -eq "Yuri's Revenge" } | Select-Object -First 1
    if ($w) {
      if (-not $NoMove) { Set-Cur $X $Y; Start-Sleep -Milliseconds 500 }
      $lx = if ($PSBoundParameters.ContainsKey('Lx')) { $Lx } else { $X }
      $ly = if ($PSBoundParameters.ContainsKey('Ly')) { $Ly } else { $Y }
      $lp = (($lx -band 0xFFFF)) -bor (($ly -band 0xFFFF) -shl 16)
      [GP.N]::PostMessage($w.Hwnd, 0x0200, [IntPtr]::Zero, [IntPtr]$lp) | Out-Null
      Start-Sleep -Milliseconds 80
      [GP.N]::PostMessage($w.Hwnd, 0x0201, [IntPtr]1, [IntPtr]$lp) | Out-Null
      Start-Sleep -Milliseconds 120
      [GP.N]::PostMessage($w.Hwnd, 0x0202, [IntPtr]::Zero, [IntPtr]$lp) | Out-Null
      Write-Host ("posted WM_LBUTTONDOWN+UP hwnd={0} lparam=({1},{2}) realcursor=({3},{4})" -f $w.Hwnd, $lx, $ly, $X, $Y)
      if ($Path) { Start-Sleep -Seconds 2; Shot $Path }
    } else { Write-Host "game window not found" }
  }
  "shot" {
    Shot $Path
  }
  "wshot" {
    WindowShot $Path
  }
  "dshot" {
    DialogShot $Path
  }
  "button" {
    $fd = Find-GameDialog
    if (-not $fd) { throw "game dialog not found" }
    $script:buttonHit = [IntPtr]::Zero
    $cb3 = [GP.N+EnumProc]{
      param($h, $l)
      $sb = New-Object System.Text.StringBuilder 256
      [GP.N]::GetClassName($h, $sb, 256) | Out-Null
      $tb = New-Object System.Text.StringBuilder 256
      [GP.N]::GetWindowText($h, $tb, 256) | Out-Null
      if ($sb.ToString() -eq 'Button' -and $tb.ToString() -eq $Text -and $script:buttonHit -eq [IntPtr]::Zero) {
        $script:buttonHit = $h
      }
      return $true
    }
    [GP.N]::EnumChildWindows($fd.Dlg, $cb3, [IntPtr]::Zero) | Out-Null
    if ($script:buttonHit -eq [IntPtr]::Zero) { throw "button not found: $Text" }
    [GP.N]::PostMessage($script:buttonHit, 0x00F5, [IntPtr]::Zero, [IntPtr]::Zero) | Out-Null
    Write-Host ("posted BM_CLICK hwnd={0} text='{1}'" -f $script:buttonHit, $Text)
  }
  "campaign" {
    $fd = Find-GameDialog
    if (-not $fd) { throw "game dialog not found" }
    $dr = New-Object GP.N+RECT
    [GP.N]::GetWindowRect($fd.Dlg, [ref]$dr) | Out-Null
    $script:campaignChoices = @()
    $cb4 = [GP.N+EnumProc]{
      param($h, $l)
      $sb = New-Object System.Text.StringBuilder 256
      [GP.N]::GetClassName($h, $sb, 256) | Out-Null
      if ($sb.ToString() -eq 'Static' -and [GP.N]::IsWindowVisible($h)) {
        $wr = New-Object GP.N+RECT
        [GP.N]::GetWindowRect($h, [ref]$wr) | Out-Null
        $ww = $wr.R - $wr.L; $hh = $wr.B - $wr.T
        if ($ww -eq 278 -and $hh -eq 136 -and $wr.L -ge $dr.L -and $wr.R -le $dr.R -and $wr.T -ge $dr.T -and $wr.B -le $dr.B) {
          $script:campaignChoices += [pscustomobject]@{ Hwnd=$h; L=$wr.L; T=$wr.T; R=$wr.R; B=$wr.B }
        }
      }
      return $true
    }
    [GP.N]::EnumChildWindows($fd.Dlg, $cb4, [IntPtr]::Zero) | Out-Null
    $target = $script:campaignChoices | Sort-Object T | Select-Object -First 1
    if (-not $target) { throw "visible campaign choice static not found" }
    $cx = [int](($target.R - $target.L) / 2)
    $cy = [int](($target.B - $target.T) / 2)
    $lp = (($cx -band 0xFFFF)) -bor (($cy -band 0xFFFF) -shl 16)
    [GP.N]::PostMessage($target.Hwnd, 0x0200, [IntPtr]::Zero, [IntPtr]$lp) | Out-Null
    Start-Sleep -Milliseconds 80
    [GP.N]::PostMessage($target.Hwnd, 0x0201, [IntPtr]1, [IntPtr]$lp) | Out-Null
    Start-Sleep -Milliseconds 120
    [GP.N]::PostMessage($target.Hwnd, 0x0202, [IntPtr]::Zero, [IntPtr]$lp) | Out-Null
    $controlId = [GP.N]::GetDlgCtrlID($target.Hwnd)
    [GP.N]::PostMessage($fd.Dlg, 0x0111, [IntPtr]$controlId, $target.Hwnd) | Out-Null
    Write-Host ("posted allied static click+WM_COMMAND hwnd={0} id={1} rect=({2},{3})-({4},{5}) client=({6},{7})" -f $target.Hwnd,$controlId,$target.L,$target.T,$target.R,$target.B,$cx,$cy)
  }
  "dlgclick" {
    $fd = Find-GameDialog
    if (-not $fd) { throw "game dialog not found" }
    $lp = (($X -band 0xFFFF)) -bor (($Y -band 0xFFFF) -shl 16)
    [GP.N]::PostMessage($fd.Dlg, 0x0200, [IntPtr]::Zero, [IntPtr]$lp) | Out-Null
    Start-Sleep -Milliseconds 80
    [GP.N]::PostMessage($fd.Dlg, 0x0201, [IntPtr]1, [IntPtr]$lp) | Out-Null
    Start-Sleep -Milliseconds 120
    [GP.N]::PostMessage($fd.Dlg, 0x0202, [IntPtr]::Zero, [IntPtr]$lp) | Out-Null
    Write-Host ("posted dialog click hwnd={0} client=({1},{2})" -f $fd.Dlg,$X,$Y)
  }
  "dlg" {
    $ws = Get-GameWindows
    Write-Host ("top-level game windows: {0}" -f $ws.Count)
    foreach ($w in $ws) {
      $st = [GP.N]::GetWindowLongW($w.Hwnd, -16); $ex = [GP.N]::GetWindowLongW($w.Hwnd, -20)
      Write-Host ("TOP hwnd={0} cls='{1}' title='{2}' vis={3} win={4} client={5} style=0x{6:X8} ex=0x{7:X8}" -f $w.Hwnd, $w.Class, $w.Title, $w.Visible, $w.Win, $w.Client, $st, $ex)
      $script:kids = @()
      $cb = [GP.N+EnumProc]{
        param($h, $l)
        $wr = New-Object GP.N+RECT; [GP.N]::GetWindowRect($h, [ref]$wr) | Out-Null
        $cr = New-Object GP.N+RECT; [GP.N]::GetClientRect($h, [ref]$cr) | Out-Null
        $sb = New-Object System.Text.StringBuilder 256; [GP.N]::GetClassName($h, $sb, 256) | Out-Null
        $tb = New-Object System.Text.StringBuilder 256; [GP.N]::GetWindowText($h, $tb, 256) | Out-Null
        $par = [GP.N]::GetParent($h)
        $st2 = [GP.N]::GetWindowLongW($h, -16); $ex2 = [GP.N]::GetWindowLongW($h, -20)
        $script:kids += [pscustomobject]@{
          Hwnd = $h; Parent = $par
          Class = $sb.ToString(); Title = $tb.ToString()
          Vis = [GP.N]::IsWindowVisible($h)
          Rect = ("({0},{1})-({2},{3})" -f $wr.L, $wr.T, $wr.R, $wr.B)
          Client = ("{0}x{1}" -f ($cr.R - $cr.L), ($cr.B - $cr.T))
          Style = ("0x{0:X8}" -f $st2); Ex = ("0x{0:X8}" -f $ex2)
        }
        return $true
      }
      [GP.N]::EnumChildWindows($w.Hwnd, $cb, [IntPtr]::Zero) | Out-Null
      foreach ($k in $script:kids) {
        Write-Host ("  KID hwnd={0} parent={1} cls='{2}' text='{3}' vis={4} rect={5} client={6} style={7} ex={8}" -f $k.Hwnd, $k.Parent, $k.Class, $k.Title, $k.Vis, $k.Rect, $k.Client, $k.Style, $k.Ex)
      }
    }
  }
  "res" {
    $b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
    Write-Host ("primary bounds = {0},{1} {2}x{3}" -f $b.X, $b.Y, $b.Width, $b.Height)
    Get-GameWindows | Format-Table -AutoSize | Out-String | Write-Host
  }
  "fixdlg" {
    $fd = Find-GameDialog
    if (-not $fd) { Write-Host "no dialog found"; break }
    $dlg = $fd.Dlg; $canvas = $fd.Owner
    $cr = New-Object GP.N+RECT; [GP.N]::GetClientRect($canvas, [ref]$cr) | Out-Null
    $tw = if ($X -gt 0) { $X } else { $cr.R - $cr.L }
    $th = if ($Y -gt 0) { $Y } else { $cr.B - $cr.T }
    Write-Host ("canvas={0} client={1}x{2} dialog={3} target={4}x{5}" -f $canvas, ($cr.R - $cr.L), ($cr.B - $cr.T), $dlg, $tw, $th)
    Dump-Kids $dlg "BEFORE"
    [GP.N]::SetWindowPos($dlg, [IntPtr]::Zero, 0, 0, $tw, $th, 0x0014) | Out-Null
    Start-Sleep -Milliseconds 900
    $dr = New-Object GP.N+RECT; [GP.N]::GetWindowRect($dlg, [ref]$dr) | Out-Null
    $dc = New-Object GP.N+RECT; [GP.N]::GetClientRect($dlg, [ref]$dc) | Out-Null
    Write-Host ("AFTER dialog rect=({0},{1})-({2},{3}) client={4}x{5}" -f $dr.L, $dr.T, $dr.R, $dr.B, ($dc.R - $dc.L), ($dc.B - $dc.T))
    Dump-Kids $dlg "AFTER"
  }
  "scalekids" {
    $fd = Find-GameDialog
    if (-not $fd) { Write-Host "no dialog found"; break }
    $dlg = $fd.Dlg
    $dc = New-Object GP.N+RECT; [GP.N]::GetClientRect($dlg, [ref]$dc) | Out-Null
    $W = $dc.R - $dc.L; $H = $dc.B - $dc.T
    $sx = $W / 800.0; $sy = $H / 600.0
    Write-Host ("dialog={0} client={1}x{2} scale=({3:F4},{4:F4})" -f $dlg, $W, $H, $sx, $sy)
    $script:kk = @()
    $cb = [GP.N+EnumProc]{
      param($h, $l)
      $wr = New-Object GP.N+RECT; [GP.N]::GetWindowRect($h, [ref]$wr) | Out-Null
      $script:kk += , @($h, $wr.L, $wr.T, ($wr.R - $wr.L), ($wr.B - $wr.T))
      return $true
    }
    [GP.N]::EnumChildWindows($dlg, $cb, [IntPtr]::Zero) | Out-Null
    foreach ($k in $script:kk) {
      $h = $k[0]
      $x = [int][math]::Round($k[1] * $sx); $y = [int][math]::Round($k[2] * $sy)
      $w = [int][math]::Round($k[3] * $sx); $hh = [int][math]::Round($k[4] * $sy)
      [GP.N]::SetWindowPos($h, [IntPtr]::Zero, $x, $y, $w, $hh, 0x0014) | Out-Null
      Write-Host ("  moved {0} -> ({1},{2}) {3}x{4}" -f $h, $x, $y, $w, $hh)
    }
    Start-Sleep -Milliseconds 700
    Dump-Kids $dlg "SCALED"
  }
  "proxy" {
    $fd = Find-GameDialog
    if (-not $fd) { Write-Host "no dialog found"; break }
    $dlg = $fd.Dlg; $canvas = $fd.Owner
    $wr = New-Object GP.N+RECT; [GP.N]::GetWindowRect($canvas, [ref]$wr) | Out-Null
    $dc = New-Object GP.N+RECT; [GP.N]::GetClientRect($dlg, [ref]$dc) | Out-Null
    $cw = $wr.R - $wr.L; $ch = $wr.B - $wr.T
    $gw = $dc.R - $dc.L; $gh = $dc.B - $dc.T
    $sx = $gw / $cw; $sy = $gh / $ch
    Write-Host ("proxy: canvas=({0},{1}) {2}x{3} dlgclient={4}x{5} scale=({6:F4},{7:F4}) for {8}ms" -f $wr.L, $wr.T, $cw, $ch, $gw, $gh, $sx, $sy, $Wait)
    $end = (Get-Date).AddMilliseconds($Wait)
    $last = ""; $wasDown = $false
    while ((Get-Date) -lt $end) {
      $c = Get-Cur
      $gx = [int](($c.X - $wr.L) * $sx); $gy = [int](($c.Y - $wr.T) * $sy)
      $lp = (($gx -band 0xFFFF)) -bor (($gy -band 0xFFFF) -shl 16)
      $key = "{0},{1}" -f $gx, $gy
      if ($key -ne $last) {
        [GP.N]::PostMessage($dlg, 0x0200, [IntPtr]::Zero, [IntPtr]$lp) | Out-Null
        $last = $key
      }
      $isDown = (([GP.N]::GetAsyncKeyState(0x01)) -band 0x8000) -ne 0
      if ($isDown -and -not $wasDown) {
        [GP.N]::PostMessage($dlg, 0x0201, [IntPtr]1, [IntPtr]$lp) | Out-Null
        Write-Host ("  post DOWN at {0},{1}" -f $gx, $gy)
      } elseif (-not $isDown -and $wasDown) {
        [GP.N]::PostMessage($dlg, 0x0202, [IntPtr]::Zero, [IntPtr]$lp) | Out-Null
        Write-Host ("  post UP   at {0},{1}" -f $gx, $gy)
      }
      $wasDown = $isDown
      Start-Sleep -Milliseconds 15
    }
    Write-Host "proxy done"
  }
  "hold" {
    # Press and hold the left button at (X,Y) for -Wait ms. A short tap can be
    # missed by the 500ms InputDiag sampler, so the channel self-proof holds long
    # enough for the game process to observe GetAsyncKeyState(VK_LBUTTON) as down.
    FocusGame | Out-Null
    Start-Sleep -Milliseconds 200
    Set-Cur $X $Y
    Start-Sleep -Milliseconds 200
    [GP.N]::mouse_event(0x0002, 0, 0, 0, [IntPtr]::Zero)
    Start-Sleep -Milliseconds $Wait
    [GP.N]::mouse_event(0x0004, 0, 0, 0, [IntPtr]::Zero)
    Write-Host ("held left at {0},{1} for {2}ms" -f $X, $Y, $Wait)
  }
  default { Write-Host "unknown action" }
}
