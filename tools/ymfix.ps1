# ymfix.ps1 - YR (Yuri's Revenge) mouse-click fixer for cnc-ddraw upscaling.
#
# WHY THIS IS NEEDED
#   cnc-ddraw stretches the 800x600 game surface to the whole window (e.g. 2560x1600),
#   but the game's menu UI is made of real Win32 child windows (#32770 dialog + controls)
#   that stay in 800x600 "layout space" in the top-left corner. Windows therefore only
#   delivers a mouse click to a control when the physical cursor is inside that control's
#   *unscaled* window rect, while the user sees the (3.2x / 2.67x) stretched artwork.
#   Result: visible buttons/checkboxes/sliders cannot be clicked.
#
# WHAT THIS DOES
#   Watches the real mouse. When a left/right click happens over the *visible* (stretched)
#   position of a game UI control, it finds the control in layout space, converts the point
#   to that control's client coordinates and delivers WM_MOUSEMOVE/WM_LBUTTONDOWN/UP to the
#   control directly. Nothing is moved, resized or hooked inside the game -> no visual change,
#   no crash risk, works while the engine rebuilds its dialogs on every screen switch.
#
# USAGE
#   powershell -ExecutionPolicy Bypass -File tools\ymfix.ps1 -Action watch
#   powershell -ExecutionPolicy Bypass -File tools\ymfix.ps1 -Action probe
#   powershell -ExecutionPolicy Bypass -File tools\ymfix.ps1 -Action click -X 2310 -Y 1035
#   powershell -ExecutionPolicy Bypass -File tools\ymfix.ps1 -Action watch -Diag
#
# DROPDOWNS (why v5 exists - see docs\15)
#   A synthesised mouse click cannot open an engine combo: neither a posted
#   WM_LBUTTONDOWN nor a real SendInput click makes the list appear, which is the
#   "dropdown works once then never again" bug. The engine DOES honour the combo's
#   own control messages, so v5 drives dropdowns through CB_SHOWDROPDOWN instead:
#     * clicking a closed combo      -> OpenCombo() opens the list deterministically
#     * clicking an item in the list -> ReopenSelect() re-opens the list (the raw
#       physical click already made the engine dismiss it) and clicks the row that
#       matches the visible position the user actually hit.
#   The list window is recreated by the engine on every open/close, so it is always
#   resolved fresh, and it is matched by LEFT EDGE because it can be narrower than
#   its combo.
#
# STUCK PANEL (why v6 exists - see docs\17)
#   The engine draws its OWN dropdown panel into the emulated surface; no window
#   message can erase it. v6 erases it after every selection/dismiss with the
#   verified recipe: forged CBN_CLOSEUP + hide stale ScrollBars at the list rect
#   + a 2px canvas size nudge (forces the engine's full redraw, screen comes
#   back clean). See EraseStuckPanel().
#
# FACTION ROWS + CREDITS SLIDER (why v7 exists)
#   The 161px faction list contains seven 23px rows, not six. Treating it as six
#   made the Germany row resolve to France. v7 derives row count from the combo
#   height. Since the engine cannot visually scroll the list, scrollbar clicks now
#   step the real selection and close/redraw the panel, making all 11 countries
#   reachable. The credits trackbar also includes a 50px numeric readout inside its
#   128px window; v7 gives it a wider logical range so the 10000 thumb stays on the
#   78px artwork track instead of being painted beyond the value box.
#
# LONG FACTION MENU (why v8 exists)
#   Stepping the selection made hidden countries reachable but was cumbersome.
#   v8 grows the 118px-wide faction ComboDropWin to min(item count, 13) rows before
#   forcing the panel redraw. The engine then paints every country in one menu and
#   removes its scrollbar. Current 11 countries use 253px; a future 13 use 299px.
#
# WINDOWED LIST SCROLLBAR (why v9 exists - see docs\104)
#   The skirmish map list is a real owner-draw ListBox (91 maps here) with its own
#   ScrollBar child window. v8 treated EVERY scrollbar click as a dropdown scroll
#   and did nothing when no dropdown list was cached, so the thumb never moved.
#   v9 recognises a scrollbar that belongs to a ListBox and drives that listbox
#   instead (LB_SETTOPINDEX): arrows step one row and repeat while held, a trough
#   press jumps, and holding the thumb scrolls with the drag. The engine repaints
#   its thumb from the same index, so nothing goes out of sync.
#
# ASCII only on purpose (PS 5.1 without BOM parses non-ASCII incorrectly).
param(
  [string]$Action = "watch",
  [int]$X = 0,
  [int]$Y = 0,
  [string]$Button = "L",
  [int]$Poll = 8,
  [int]$RefreshMs = 250,
  [int]$RunMs = 0,
  [string]$Maintas = "auto",
  [string]$GameDir = "",
  [switch]$NoBlank,
  [switch]$UseHook,
  [switch]$NoSwallow,
  [switch]$ForwardMove,
  [switch]$Quiet,
  [switch]$Diag
)

function Get-DdrawMaintas([string]$dir) {
  if ([string]::IsNullOrEmpty($dir)) { return $false }
  $ini = Join-Path $dir 'ddraw.ini'
  if (-not (Test-Path $ini)) { return $false }
  $section = ''
  $global = $null
  $specific = $null
  foreach ($line in [System.IO.File]::ReadAllLines($ini)) {
    $t = $line.Trim()
    if ($t.Length -eq 0) { continue }
    if ($t.StartsWith(';') -or $t.StartsWith('#')) { continue }
    if ($t -match '^\[(.+)\]$') { $section = $matches[1]; continue }
    if ($t -match '^maintas\s*=\s*([^;]+)') {
      $v = $matches[1].Trim().ToLower()
      if ($section -eq 'ddraw') { $global = $v }
      elseif ($section -in @('gamemd', 'ra2md', 'ra2', 'Yuri''s Revenge', 'game')) { $specific = $v }
    }
  }
  $val = if ($specific) { $specific } elseif ($global) { $global } else { 'false' }
  return ($val -eq 'true' -or $val -eq '1' -or $val -eq 'yes' -or $val -eq 'on')
}

if ([string]::IsNullOrEmpty($GameDir)) { $GameDir = Join-Path (Split-Path -Parent $PSScriptRoot) 'rad2' }
$uniform = $false
switch ($Maintas) {
  "on"   { $uniform = $true }
  "off"  { $uniform = $false }
  default { $uniform = Get-DdrawMaintas $GameDir }
}

$src = @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

namespace YMF {

public struct POINT { public int X; public int Y; }
public struct RECT { public int L; public int T; public int R; public int B; }
public struct MSLLHOOKSTRUCT { public POINT pt; public uint mouseData; public uint flags; public uint time; public IntPtr dwExtraInfo; }
public delegate bool EnumProc(IntPtr h, IntPtr l);
public delegate IntPtr HookProc(int code, IntPtr wp, IntPtr lp);

public static class Nat {
  [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr l);
  [DllImport("user32.dll")] public static extern bool EnumChildWindows(IntPtr h, EnumProc cb, IntPtr l);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll", CharSet = CharSet.Auto)] public static extern int GetClassName(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll", CharSet = CharSet.Auto)] public static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool GetClientRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool ClientToScreen(IntPtr h, ref POINT p);
  [DllImport("user32.dll")] public static extern bool IsWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] public static extern bool IsWindowEnabled(IntPtr h);
  [DllImport("user32.dll")] public static extern IntPtr WindowFromPoint(POINT p);
  [DllImport("user32.dll")] public static extern IntPtr ChildWindowFromPointEx(IntPtr h, POINT p, uint flags);
  [DllImport("user32.dll")] public static extern IntPtr GetParent(IntPtr h);
  [DllImport("user32.dll")] public static extern IntPtr GetWindow(IntPtr h, uint cmd);
  [DllImport("user32.dll")] public static extern int GetWindowLongW(IntPtr h, int idx);
  [DllImport("user32.dll")] public static extern int SetWindowRgn(IntPtr h, IntPtr hrgn, bool redraw);
  [DllImport("gdi32.dll")] public static extern IntPtr CreateRectRgn(int l, int t, int r, int b);
  [DllImport("user32.dll")] public static extern bool GetCursorPos(out POINT p);
  [DllImport("user32.dll")] public static extern short GetAsyncKeyState(int vk);
  [DllImport("user32.dll")] public static extern IntPtr SendMessageTimeout(IntPtr h, uint msg, IntPtr wp, IntPtr lp, uint flags, uint tmo, out IntPtr res);
  [DllImport("user32.dll")] public static extern IntPtr SetWindowsHookExW(int idHook, HookProc cb, IntPtr hMod, uint tid);
  [DllImport("user32.dll")] public static extern bool UnhookWindowsHookEx(IntPtr h);
  [DllImport("user32.dll")] public static extern IntPtr CallNextHookEx(IntPtr h, int code, IntPtr wp, IntPtr lp);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int cmd);
  [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int cx, int cy, uint flags);
  [DllImport("kernel32.dll")] public static extern IntPtr GetModuleHandleW(string name);
}

public class Target {
  public IntPtr Canvas; public IntPtr Dlg; public IntPtr Ctl;
  public int CcX, CcY;        // canvas client origin, screen coords
  public int DlgX, DlgY;      // dialog window origin, screen coords
  public int Lw, Lh;          // layout space (dialog client size, e.g. 800x600)
  public int Cw, Ch;          // canvas client size
  public double Sx, Sy;       // layout -> visible scale
  public int OffX, OffY;      // letterbox offset when the aspect ratio is kept
  public bool Uniform;        // true when ddraw.ini has maintas=1
  public bool Active;
}

public static class Fix {

public static string Cls(IntPtr h) { StringBuilder s = new StringBuilder(256); Nat.GetClassName(h, s, 256); return s.ToString(); }
public static string Txt(IntPtr h) { StringBuilder s = new StringBuilder(256); Nat.GetWindowText(h, s, 256); return s.ToString(); }

public static uint[] GamePids() {
  List<uint> l = new List<uint>();
  string[] names = new string[] { "gamemd", "YURI" };
  foreach (string n in names) {
    try { foreach (System.Diagnostics.Process p in System.Diagnostics.Process.GetProcessesByName(n)) l.Add((uint)p.Id); } catch { }
  }
  return l.ToArray();
}

public static List<IntPtr> TopLevel() {
  List<IntPtr> res = new List<IntPtr>();
  uint[] pids = GamePids();
  EnumProc cb = delegate(IntPtr h, IntPtr l) {
    uint pid = 0; Nat.GetWindowThreadProcessId(h, out pid);
    foreach (uint p in pids) if (p == pid) { res.Add(h); break; }
    return true;
  };
  Nat.EnumWindows(cb, IntPtr.Zero);
  GC.KeepAlive(cb);
  return res;
}

public static IntPtr FindCanvas() {
  foreach (IntPtr h in TopLevel()) if (Cls(h) == "Yuri's Revenge") return h;
  return IntPtr.Zero;
}

public static bool HasGuiChild(IntPtr dlg) {
  bool found = false;
  EnumProc cb = delegate(IntPtr h, IntPtr l) {
    string t = Txt(h);
    if (t.StartsWith("GUI:")) found = true;
    return !found;
  };
  Nat.EnumChildWindows(dlg, cb, IntPtr.Zero);
  GC.KeepAlive(cb);
  return found;
}

public static bool KnownLayout(int w, int h) {
  return (w == 640 && h == 480) || (w == 800 && h == 600) || (w == 1024 && h == 600) || (w == 1024 && h == 768);
}

public static bool gUniform = false;

// The engine's UI coordinate space (normally 800x600). It is learned from the
// first full-size engine dialog we see; every dialog - including small modal
// ones such as the in-game save confirmation - is laid out in this same space,
// so the visible<->layout mapping must NOT be derived from a dialog's own size.
public static int gUiW = 800, gUiH = 600;
public static List<IntPtr> gDlgs = new List<IntPtr>();
public static IntPtr gCreditsSlider = IntPtr.Zero, gCreditsDlg = IntPtr.Zero;

public static int WndArea(IntPtr h) {
  RECT r; Nat.GetWindowRect(h, out r);
  return (r.R - r.L) * (r.B - r.T);
}

// every visible #32770 under the canvas that is smaller than the canvas,
// smallest first (a modal is smaller and sits on top of its base screen)
public static List<IntPtr> EngineDialogs(IntPtr canvas, int cw, int ch) {
  List<IntPtr> res = new List<IntPtr>();
  EnumProc cb = delegate(IntPtr h, IntPtr l) {
    if (Cls(h) != "#32770") return true;
    if (!Nat.IsWindowVisible(h)) return true;
    RECT dc; Nat.GetClientRect(h, out dc);
    int w = dc.R - dc.L, hh = dc.B - dc.T;
    if (w <= 0 || hh <= 0) return true;
    if (w >= cw && hh >= ch) return true;
    res.Add(h);
    return true;
  };
  Nat.EnumChildWindows(canvas, cb, IntPtr.Zero);
  GC.KeepAlive(cb);
  res.Sort(delegate(IntPtr a, IntPtr b) { return WndArea(a).CompareTo(WndArea(b)); });
  return res;
}

public static Target Refresh() {
  Target t = new Target();
  t.Active = false;
  t.Uniform = gUniform;
  IntPtr canvas = FindCanvas();
  if (canvas == IntPtr.Zero) { gDlgs = new List<IntPtr>(); return t; }
  t.Canvas = canvas;
  RECT cr; Nat.GetClientRect(canvas, out cr);
  t.Cw = cr.R - cr.L; t.Ch = cr.B - cr.T;
  POINT o; o.X = 0; o.Y = 0;
  Nat.ClientToScreen(canvas, ref o);
  t.CcX = o.X; t.CcY = o.Y;

  List<IntPtr> dlgs = EngineDialogs(canvas, t.Cw, t.Ch);
  gDlgs = dlgs;
  if (dlgs.Count == 0) return t;
  foreach (IntPtr d in dlgs) BlankDialog(d, true);      // clip every engine dialog's own 1:1 painting
  // learn the engine UI space ("mode") from the LARGEST visible engine dialog.
  // Menus are laid out in 800x600, in-game screens in the match resolution
  // (e.g. 1024x768); small modal dialogs are laid out in their parent screen's
  // space, so a small modal must keep the previously learned mode.
  List<IntPtr> byArea = new List<IntPtr>(dlgs);
  byArea.Sort(delegate(IntPtr a, IntPtr b) { return WndArea(b).CompareTo(WndArea(a)); });
  foreach (IntPtr d in byArea) {
    RECT dc; Nat.GetClientRect(d, out dc);
    int w = dc.R - dc.L, hh = dc.B - dc.T;
    if (KnownLayout(w, hh)) { gUiW = w; gUiH = hh; break; }
  }
  IntPtr dlg = dlgs[0];
  RECT dr; Nat.GetWindowRect(dlg, out dr);
  t.Dlg = dlg; t.DlgX = dr.L; t.DlgY = dr.T;
  t.Lw = gUiW; t.Lh = gUiH;
  t.Sx = (double)t.Cw / gUiW; t.Sy = (double)t.Ch / gUiH;
  t.OffX = 0; t.OffY = 0;
  if (gUniform) {
    double s = Math.Min(t.Sx, t.Sy);
    t.Sx = s; t.Sy = s;
    t.OffX = (int)Math.Round((t.Cw - gUiW * s) / 2.0);
    t.OffY = (int)Math.Round((t.Ch - gUiH * s) / 2.0);
  }
  t.Active = true;
  NormalizeCreditsSlider(t);
  return t;
}

// Slider3 on the skirmish dialog is the credits slider. Its native window is
// 128px wide, but the rightmost 50px are the numeric value box, leaving only a
// 78px artwork track. The engine nevertheless positions the thumb over all 128px,
// which paints 10000 beyond the box. Empirically, a logical max of 18000 maps the
// unchanged gameplay cap (10000) to the artwork's right edge. Re-sending the
// current position makes the common control recalculate the thumb geometry.
public const uint TBM_GETPOS = 0x0400;
public const uint TBM_SETPOS = 0x0405;
public const uint TBM_SETRANGEMAX = 0x0408;
public static bool IsCreditsDialog(IntPtr dlg) {
  if (dlg == IntPtr.Zero) return false;
  foreach (ChildInfo n in Children(dlg)) {
    if (n.Vis && n.Cls == "Static" && n.Txt == "GUI:Credits") return true;
  }
  return false;
}

public static void NormalizeCreditsSlider(Target t) {
  if (t == null || !t.Active || t.Dlg == IntPtr.Zero || !IsCreditsDialog(t.Dlg)) return;
  IntPtr slider = IntPtr.Zero;
  foreach (ChildInfo n in Children(t.Dlg)) {
    if (n.Vis && n.Cls == "msctls_trackbar32" && n.Txt == "Slider3") { slider = n.H; break; }
  }
  if (slider == IntPtr.Zero) return;
  if (slider == gCreditsSlider && t.Dlg == gCreditsDlg) return;
  IntPtr pos = Send(slider, TBM_GETPOS, IntPtr.Zero, IntPtr.Zero);
  Send(slider, TBM_SETRANGEMAX, (IntPtr)1, (IntPtr)18000);
  Send(slider, TBM_SETPOS, (IntPtr)1, pos);
  gCreditsSlider = slider;
  gCreditsDlg = t.Dlg;
  // cnc-ddraw does not copy the recalculated thumb into its surface until a
  // full redraw. The same 2px nudge used by the v6 panel eraser is safe here.
  RECT wr; Nat.GetWindowRect(t.Canvas, out wr);
  int w = wr.R - wr.L, h = wr.B - wr.T;
  Nat.SetWindowPos(t.Canvas, IntPtr.Zero, wr.L, wr.T, w + 2, h, 0x0014);
  Thread.Sleep(250);
  Nat.SetWindowPos(t.Canvas, IntPtr.Zero, wr.L, wr.T, w, h, 0x0014);
}

// visible (screen) point -> layout point
public static POINT ToLayout(Target t, int x, int y) {
  POINT p;
  p.X = (int)Math.Round((x - t.CcX - t.OffX) / t.Sx);
  p.Y = (int)Math.Round((y - t.CcY - t.OffY) / t.Sy);
  return p;
}

public class ChildInfo {
  public IntPtr H; public string Cls; public string Txt;
  public int L, T, R, B, Z; public bool Vis, En;
}

public static List<ChildInfo> Children(IntPtr dlg) {
  List<ChildInfo> res = new List<ChildInfo>();
  IntPtr c = Nat.GetWindow(dlg, 5);            // GW_CHILD = topmost child
  int z = 0;
  while (c != IntPtr.Zero && z < 400) {
    ChildInfo n = new ChildInfo();
    n.H = c; n.Cls = Cls(c); n.Txt = Txt(c); n.Z = z;
    RECT r; Nat.GetWindowRect(c, out r);
    n.L = r.L; n.T = r.T; n.R = r.R; n.B = r.B;
    n.Vis = Nat.IsWindowVisible(c); n.En = Nat.IsWindowEnabled(c);
    res.Add(n);
    c = Nat.GetWindow(c, 2);                   // GW_HWNDNEXT = next in z order
    z++;
  }
  return res;
}

// geometric hit test over the dialog's direct children.
// Does not use ChildWindowFromPointEx because that one honours the parent's window
// region - and ymfix blanks that region on purpose (see BlankDialog).
//
// The engine keeps STALE duplicate controls alive at identical rects (notably
// dropdown scrollbars: several stacked at one spot, all vis=TRUE). Returning the
// first geometric match therefore hands back a dead window whose clicks do nothing.
// Among overlapping candidates we take the HIGHEST hwnd, i.e. the most recently
// created control, which is the live one.
public static IntPtr HitChild(Target t, POINT g, out ChildInfo hit) {
  hit = null;
  ChildInfo fallback = null;
  ChildInfo best = null;
  foreach (ChildInfo n in Children(t.Dlg)) {
    if (!n.Vis || !n.En) continue;
    if (g.X < n.L || g.X >= n.R || g.Y < n.T || g.Y >= n.B) continue;
    if (n.Cls == "Static") { if (fallback == null) fallback = n; continue; }
    if (best == null || n.H.ToInt64() > best.H.ToInt64()) best = n;   // newest wins
  }
  if (best != null) { hit = best; return best.H; }
  if (fallback != null) { hit = fallback; return fallback.H; }
  return IntPtr.Zero;
}

// The engine's dialog paints an unscaled 800x600 copy of its backdrop at its own
// client origin, which covers the top-left corner of the upscaled picture. It is
// clipped away completely by giving the dialog an empty window region; the dialog
// stays visible and functional, and clicks keep arriving through this proxy.
public static bool gBlank = true;
public static IntPtr gBlanked = IntPtr.Zero;
public static int gBlankCount = 0;

public static void BlankDialog(IntPtr dlg, bool quiet) {
  if (!gBlank || dlg == IntPtr.Zero) return;
  if (dlg == gBlanked) return;
  IntPtr rgn = Nat.CreateRectRgn(0, 0, 0, 0);
  Nat.SetWindowRgn(dlg, rgn, true);
  gBlanked = dlg; gBlankCount++;
  if (!quiet) { Console.WriteLine("ymfix: clipped dialog " + dlg + " (top-left artifact removed)"); Console.Out.Flush(); }
}

public static string Unblank() {
  IntPtr canvas = FindCanvas();
  if (canvas == IntPtr.Zero) return "no game window";
  StringBuilder sb = new StringBuilder();
  foreach (IntPtr d in DialogsOf(canvas)) { Nat.SetWindowRgn(d, IntPtr.Zero, true); sb.AppendLine("restored region of " + d); }
  gBlanked = IntPtr.Zero;
  if (sb.Length == 0) sb.AppendLine("no dialog");
  return sb.ToString();
}

// called on graceful exit: leave the game exactly as we found it
public static void Cleanup() {
  RestoreLongUnderlay();
  IntPtr canvas = FindCanvas();
  if (canvas == IntPtr.Zero) return;
  int n = 0;
  foreach (IntPtr d in DialogsOf(canvas)) { Nat.SetWindowRgn(d, IntPtr.Zero, true); n++; }
  gBlanked = IntPtr.Zero;
  if (n > 0) { Console.WriteLine("ymfix: restored dialog region on exit (" + n + " dialog(s))"); Console.Out.Flush(); }
}

public static List<IntPtr> DialogsOf(IntPtr canvas) {
  List<IntPtr> res = new List<IntPtr>();
  EnumProc cb = delegate(IntPtr h, IntPtr l) { if (Cls(h) == "#32770") res.Add(h); return true; };
  Nat.EnumChildWindows(canvas, cb, IntPtr.Zero);
  GC.KeepAlive(cb);
  return res;
}

// find the engine control that owns a visible screen point
public static IntPtr HitControl(Target t, int x, int y, out POINT client) {
  client.X = 0; client.Y = 0;
  if (!t.Active || t.Dlg == IntPtr.Zero) return IntPtr.Zero;
  POINT g = ToLayout(t, x, y);
  if (g.X < 0 || g.Y < 0 || g.X >= t.Lw || g.Y >= t.Lh) return IntPtr.Zero;
  List<IntPtr> dlgs = (gDlgs != null && gDlgs.Count > 0) ? gDlgs : new List<IntPtr>(new IntPtr[] { t.Dlg });
  foreach (IntPtr d in dlgs) {                          // smallest (= topmost modal) first
    Target dt = t; dt.Dlg = d;
    ChildInfo hit;
    IntPtr c = HitChild(dt, g, out hit);
    if (c == IntPtr.Zero || hit == null) continue;
    client.X = g.X - hit.L;
    client.Y = g.Y - hit.T;
    return c;
  }
  return IntPtr.Zero;
}

public static string LP(int x, int y) { return "(" + x + "," + y + ")"; }
public static IntPtr MakeLp(int x, int y) { return (IntPtr)((long)(uint)((x & 0xFFFF) | ((y & 0xFFFF) << 16))); }

public static IntPtr Send(IntPtr h, uint msg, IntPtr wp, IntPtr lp) {
  IntPtr res = IntPtr.Zero;
  Nat.SendMessageTimeout(h, msg, wp, lp, 2, 150, out res);
  return res;
}

public static string Deliver(Target t, string button, bool down, int x, int y, bool quiet) {
  POINT c;
  IntPtr ctl = HitControl(t, x, y, out c);
  if (ctl == IntPtr.Zero) {
    // the control may have disappeared between DOWN and UP (e.g. a dropdown closing):
    // finish the click on the window that received the DOWN so nothing stays pressed
    if (!down && gLastCtl != IntPtr.Zero && Nat.IsWindow(gLastCtl)) {
      ctl = gLastCtl; c.X = gLastCx; c.Y = gLastCy;
      IntPtr lpo = MakeLp(c.X, c.Y);
      Send(ctl, button == "R" ? 0x0205u : 0x0202u, IntPtr.Zero, lpo);
      gLastCtl = IntPtr.Zero;
      if (quiet) return "";
      return "  UP    btn=" + button + " (late target) -> ctl " + ctl + " " + Cls(ctl) + " '" + Txt(ctl) + "' client" + LP(c.X, c.Y);
    }
    gLastCtl = IntPtr.Zero;
    POINT g = ToLayout(t, x, y);
    return quiet ? "" : ("  no control at visible (" + x + "," + y + ") -> layout " + LP(g.X, g.Y));
  }
  string cls = Cls(ctl), txt = Txt(ctl);
  // The credits value box is physically part of Slider3's 128px window even
  // though only its left 78px are a track. Clamp translated clicks to that track;
  // this also prevents the widened logical range from ever producing >10000.
  if (cls == "msctls_trackbar32" && txt == "Slider3" && IsCreditsDialog(t.Dlg)) {
    RECT rc; Nat.GetClientRect(ctl, out rc);
    int trackRight = Math.Max(1, (rc.R - rc.L) - 50);
    if (c.X >= trackRight) c.X = trackRight - 1;
    if (c.X < 0) c.X = 0;
  }
  IntPtr lp = MakeLp(c.X, c.Y);
  Send(ctl, 0x0200, IntPtr.Zero, lp);                       // WM_MOUSEMOVE
  if (button == "R") {
    Send(ctl, down ? 0x0204u : 0x0205u, down ? (IntPtr)2 : IntPtr.Zero, lp);
  } else {
    Send(ctl, down ? 0x0201u : 0x0202u, down ? (IntPtr)1 : IntPtr.Zero, lp);
  }
  if (down) { gLastCtl = ctl; gLastCx = c.X; gLastCy = c.Y; } else { gLastCtl = IntPtr.Zero; }
  if (quiet) return "";
  return "  " + (down ? "DOWN" : "UP  ") + " btn=" + button + " visible(" + x + "," + y + ") -> ctl " + ctl + " " + cls + " '" + txt + "' client" + LP(c.X, c.Y);
}

public static string Probe() {
  Target t = Refresh();
  StringBuilder sb = new StringBuilder();
  uint[] pids = GamePids();
  sb.AppendLine("game pids: " + (pids.Length == 0 ? "NONE" : pids[0].ToString()));
  if (t.Canvas == IntPtr.Zero) { sb.AppendLine("canvas: not found"); return sb.ToString(); }
  sb.AppendLine("canvas hwnd=" + t.Canvas + " client=" + t.Cw + "x" + t.Ch + " clientOrigin=(" + t.CcX + "," + t.CcY + ")");
  if (t.Dlg == IntPtr.Zero) { sb.AppendLine("no GUI dialog (menus not open)"); return sb.ToString(); }
  sb.AppendLine("dialog hwnd=" + t.Dlg + " layout=" + t.Lw + "x" + t.Lh + " mapping=" + (gUniform ? "uniform(maintas)" : "stretch") +
    " scale=(" + t.Sx.ToString("F4") + "," + t.Sy.ToString("F4") + ") offset=(" + t.OffX + "," + t.OffY + ") active=" + t.Active);
  POINT o; Nat.GetCursorPos(out o);
  POINT c;
  IntPtr ctl = HitControl(t, o.X, o.Y, out c);
  POINT g = ToLayout(t, o.X, o.Y);
  sb.AppendLine("cursor=(" + o.X + "," + o.Y + ") layout=(" + g.X + "," + g.Y + ") -> ctl=" + ctl +
    (ctl != IntPtr.Zero ? (" " + Cls(ctl) + " '" + Txt(ctl) + "' client(" + c.X + "," + c.Y + ")") : ""));
  return sb.ToString();
}

// ---- open dropdown list tracking -----------------------------------------
// The engine's dropdown "clicked outside -> close" test uses RAW screen
// coordinates, so when the physical click is NOT swallowed (no mouse hook
// available) it dismisses the list before our translated click arrives.
// Fallback: remember the open list, let the click dismiss it, then re-open the
// combo and deliver the item click to the fresh list window.
public static IntPtr gList = IntPtr.Zero, gListCombo = IntPtr.Zero;
public static int gListL, gListT, gListR, gListB;
public static int gReopenCount = 0;

// ---- stuck-panel erase state (v6) ------------------------------------------
// The engine draws its OWN dropdown panel into the emulated surface and never
// erases it (docs/17). The only working erase recipe (experiments E-H):
//   CB_SHOWDROPDOWN FALSE + forged CBN_CLOSEUP + hide stale ScrollBars at the
//   list rect + nudge the canvas size by 2px (forces a full engine redraw).
// gPanelStuck is set whenever we open a list (panel drawn) and cleared by
// EraseStuckPanel(). The combo/rect are tracked SEPARATELY from gList* because
// TrackList() clears gList* as soon as the list window vanishes, while the
// erase still needs to know where the panel was and which combo owned it.
public static bool gPanelStuck = false;
public static IntPtr gStuckCombo = IntPtr.Zero, gStuckDlg = IntPtr.Zero;
public static int gStuckL, gStuckT, gStuckR, gStuckB;
public static List<IntPtr> gLongHidden = new List<IntPtr>();

// Locate the open drop list and its owning combo.
//
// The engine can have SEVERAL "ComboDropWin" children alive at once (it destroys
// and recreates them on every open/close, and stale ones linger with vis=1).
// Picking the first one found is therefore unreliable: it may be a stale list from
// a different combo, in which case the click is judged against the wrong rectangle
// and the item click is lost. We instead prefer the list that actually CONTAINS
// the given layout point, falling back to the first visible one.
public static void TrackList() { TrackListAt(-1, -1); }

public static void TrackListAt(int lx, int ly) {
  gList = IntPtr.Zero; gListCombo = IntPtr.Zero;
  if (gT == null || !gT.Active || gT.Dlg == IntPtr.Zero) return;
  List<ChildInfo> kids = Children(gT.Dlg);
  ChildInfo best = null;
  foreach (ChildInfo n in kids) {
    if (!n.Vis || n.Cls != "ComboDropWin") continue;
    if (best == null) best = n;
    if (lx >= 0 && lx >= n.L && lx < n.R && ly >= n.T && ly < n.B) { best = n; break; }   // exact hit wins
  }
  if (best == null) return;
  gList = best.H; gListL = best.L; gListT = best.T; gListR = best.R; gListB = best.B;
  // the owning combo is the visible combo directly above the list. Prefer a combo
  // whose LEFT edge lines up with the list (the engine left-aligns them), and only
  // fall back to an overlap test, because a list can be narrower than its combo.
  foreach (ChildInfo c in kids) {
    if (c.Cls != "ComboBox" || !c.Vis) continue;
    if (c.B >= best.T - 12 && c.B <= best.T + 12 && Math.Abs(c.L - best.L) <= 4) { gListCombo = c.H; break; }
  }
  if (gListCombo == IntPtr.Zero) {
    foreach (ChildInfo c in kids) {
      if (c.Cls != "ComboBox" || !c.Vis) continue;
      if (c.B >= best.T - 12 && c.B <= best.T + 12 && c.L <= best.R && c.R >= best.L) { gListCombo = c.H; break; }
    }
  }
  if (gDiag && lx >= 0) {                    // only report calls that carry a real point
    Console.WriteLine("  [track] at(" + lx + "," + ly + ") list=" + gList + " [" + gListL + "," + gListT + "-" + gListR + "," + gListB +
      "] combo=" + gListCombo + " inList=" + InList(lx, ly));
    Console.Out.Flush();
  }
}

public static bool InList(int lx, int ly) {
  return gList != IntPtr.Zero && lx >= gListL && lx < gListR && ly >= gListT && ly < gListB;
}

// ---- dropdown list scrollbar ----------------------------------------------
// A dropdown with more items than fit (the faction list: 11 items, 7 rows) gets a
// vertical scrollbar beside it. The user reported that using it does not scroll the
// list. The cause is NOT the click itself but WHICH window we click: the engine
// leaves STALE scrollbar windows alive, and after a few list opens there can be half
// a dozen of them stacked at the SAME rect, all reporting vis=TRUE. Clicking an old
// one does nothing and the list just closes - exactly the reported symptom.
// The scrollbar belonging to the current list is the most recently created one, i.e.
// the one with the HIGHEST hwnd value.
public static IntPtr ScrollbarOf(IntPtr list) {
  if (gT == null || !gT.Active || gT.Dlg == IntPtr.Zero) return IntPtr.Zero;
  IntPtr target = (list != IntPtr.Zero) ? list : gList;
  if (target == IntPtr.Zero) return IntPtr.Zero;
  RECT lr; Nat.GetWindowRect(target, out lr);
  IntPtr best = IntPtr.Zero;
  foreach (ChildInfo n in Children(gT.Dlg)) {
    if (!n.Vis || n.Cls != "ScrollBar") continue;
    if (n.H == target) continue;
    // must sit beside the list (to its right, or overlapping its column)
    if (n.L > lr.R + 8 || n.R < lr.L || n.T > lr.B + 8 || n.B < lr.T) continue;
    if (n.H.ToInt64() > best.ToInt64()) best = n.H;      // newest wins
  }
  return best;
}

// ---- dropdown list scrolling ----------------------------------------------
// IMPORTANT, verified against the live game: this engine's dropdown list does NOT
// really scroll. The list window is a fixed 161px tall, showing 7 rows, and those 7
// rows map to items 0..6 of 11 - the remaining items are not reachable by
// clicking anywhere (clicking below the list does nothing). Every conventional
// scroll mechanism was tested and has NO effect on what the visible rows select:
//   * clicking the scrollbar's arrows / trough   -> nothing
//   * WM_VSCROLL / SB_LINEDOWN                   -> nothing
//   * the mouse wheel over the list              -> nothing
//   * VK_DOWN / VK_UP sent to the list           -> nothing
//   * CB_SETTOPINDEX (0x015C)                    -> the value reads back, but it
//     does not change which item a row click selects
// The scrollbar is decorative; the engine renders it because the item count exceeds
// the rows, but it is not wired to the list.
//
// So a scrollbar click is translated into the action the user actually wants and
// that the engine does honour: stepping the SELECTION. We then close and erase the
// unscrollable panel. The combo itself immediately shows the new country, including
// items 7..10 below Libya; repeated arrow clicks can reach every item without ever
// pretending that the unchanged first-page labels have scrolled.
public static string ScrollList(IntPtr sb, int dir, bool quiet) {
  IntPtr combo = gListCombo;
  if (combo == IntPtr.Zero) return "scroll: no combo cached";
  int count = ComboCount(combo);
  if (count <= 0) return "scroll: no items";
  int cur = ComboCurSel(combo);
  if (cur < 0) cur = 0;
  int next = cur + (dir > 0 ? 1 : -1);
  if (next < 0) next = 0;
  if (next > count - 1) next = count - 1;
  IntPtr r = IntPtr.Zero;
  Nat.SendMessageTimeout(combo, CB_SETCURSEL, (IntPtr)next, IntPtr.Zero, 2, 150, out r);
  ComboShow(combo, false);
  WaitListGone(combo, 400);
  EraseStuckPanel(quiet);
  if (!quiet) {
    Console.WriteLine("  scrollbar click -> stepped selection " + cur + " -> " + ComboCurSel(combo) +
      " of " + count + " items; closed unscrollable panel");
    Console.Out.Flush();
  }
  return "stepped";
}

// ---- windowed list scrollbar proxy (why v9 exists - see docs\104) -----------
// The skirmish map list (the "choose battlefield" dialog) is NOT the decorative
// dropdown scrollbar above. It is a real owner-draw ListBox - 91 maps installed here,
// 11 visible rows - with a separate "ScrollBar" child window of the same dialog.
// Two independent faults made its thumb dead under cnc-ddraw:
//   1. the raw physical click never reaches the control (it lives in the unscaled
//      800x600 layout space), so only a translated click can ever arrive - and v8
//      swallowed EVERY ScrollBar click as "dropdown scroll", which does nothing
//      when no dropdown list is cached (the reported "the slider will not slide");
//   2. even when a synthetic DOWN does arrive, the engine resolves a THUMB drag from
//      GetCursorPos() in screen coordinates, so a press on the thumb jumps the list
//      straight to the last row and the drag then cannot leave it (measured live).
// Driving the listbox itself is fully equivalent and keeps the engine's model
// intact: LB_SETTOPINDEX scrolls the view, repaints the engine's thumb in the right
// place, and the engine's own arrow handling continues from that index (all three
// verified live). So for a scrollbar that belongs to a ListBox we take the click
// over instead of forwarding it:
//   * arrow zones  -> one row per click, repeating while the button is held
//   * thumb/trough -> jump to the pressed position, then scroll while dragging
// Every other ScrollBar (dropdown, or one with no list beside it) keeps the old
// behaviour.
public static IntPtr gDList = IntPtr.Zero, gDScroll = IntPtr.Zero;
public static int gDBaseTop, gDMaxTop, gDTrack, gDY0, gDCur, gDHoldDir, gDHoldTop;
public static long gDHoldAt = 0;
public static bool gDDrag = false, gDHold = false;

public static int LbMsg(IntPtr h, uint msg) {
  IntPtr r = IntPtr.Zero;
  Nat.SendMessageTimeout(h, msg, IntPtr.Zero, IntPtr.Zero, 2, 150, out r);
  return (int)r;
}
public static void ListSetTop(IntPtr lb, int v) {
  IntPtr r = IntPtr.Zero;
  Nat.SendMessageTimeout(lb, 0x0197, (IntPtr)v, IntPtr.Zero, 2, 150, out r);   // LB_SETTOPINDEX
}
public static int ItemHeightAt(IntPtr lb, int index) {
  IntPtr mem = Marshal.AllocHGlobal(16);
  try {
    RECT z; z.L = 0; z.T = 0; z.R = 0; z.B = 0;
    Marshal.StructureToPtr(z, mem, false);
    Send(lb, 0x0198, (IntPtr)index, mem);                  // LB_GETITEMRECT
    RECT r = (RECT)Marshal.PtrToStructure(mem, typeof(RECT));
    return r.B - r.T;
  } finally { Marshal.FreeHGlobal(mem); }
}
// LB_GETITEMRECT fails (returns 0 rows) whenever the asked-for item is not in the
// visible page - asking for item 0 after one arrow scroll really does come back
// empty - so remember the first good height per listbox instead of re-asking.
public static System.Collections.Generic.Dictionary<IntPtr, int> gItemHs =
  new System.Collections.Generic.Dictionary<IntPtr, int>();
public static int ItemHeight(IntPtr lb) {
  int v;
  if (gItemHs.TryGetValue(lb, out v) && v > 1) return v;
  int top = LbMsg(lb, 0x018E);                              // LB_GETTOPINDEX
  if (top < 0) top = 0;
  int hh = ItemHeightAt(lb, top);
  if (hh <= 1) hh = ItemHeightAt(lb, 0);
  if (hh > 1) { gItemHs[lb] = hh; return hh; }
  return 19;                                                // measured on the map list
}
// the ListBox that shares this scrollbar's column (same parent dialog)
public static IntPtr SiblingList(IntPtr sb) {
  IntPtr parent = Nat.GetParent(sb);
  if (parent == IntPtr.Zero) return IntPtr.Zero;
  RECT sr; Nat.GetWindowRect(sb, out sr);
  IntPtr best = IntPtr.Zero; long area = 0;
  foreach (ChildInfo n in Children(parent)) {
    if (!n.Vis || n.Cls != "ListBox") continue;
    if (n.B <= sr.T || n.T >= sr.B) continue;              // must overlap vertically
    if (n.R < sr.L - 6 || n.L > sr.R + 6) continue;        // must sit beside it
    long a = (long)(n.R - n.L) * (n.B - n.T);
    if (a > area) { area = a; best = n.H; }
  }
  return best;
}
// returns true when the click was consumed by the list-scroll proxy
public static bool ProxyScrollbar(IntPtr sb, POINT g, bool quiet) {
  IntPtr lb = SiblingList(sb);
  if (lb == IntPtr.Zero) return false;                     // not a list scrollbar
  int count = LbMsg(lb, 0x018B);                           // LB_GETCOUNT
  if (count <= 0) return false;
  RECT sr, lr;
  Nat.GetWindowRect(sb, out sr); Nat.GetWindowRect(lb, out lr);
  int h = sr.B - sr.T, listH = lr.B - lr.T;
  int visible = Math.Max(1, listH / ItemHeight(lb));
  int maxTop = Math.Max(0, count - visible);
  int top = LbMsg(lb, 0x018E);                             // LB_GETTOPINDEX
  if (top < 0) top = 0;
  int arrow = Math.Max(8, h * 24 / 224);                   // measured on the 20x224 bar
  int y = g.Y - sr.T;
  gDScroll = sb; gDList = lb; gDMaxTop = maxTop; gDTrack = Math.Max(1, h - 2 * arrow);
  if (y < arrow) {
    int nt = Math.Max(0, top - 1);
    ListSetTop(lb, nt); gDCur = nt;
    gDHold = true; gDHoldDir = -1; gDHoldTop = top; gDHoldAt = DateTime.Now.Ticks;
    if (!quiet) { Console.WriteLine("  list scrollbar: arrow up -> row " + top + " -> " + nt + " (" + count + " maps, " + visible + " rows)"); Console.Out.Flush(); }
    return true;
  }
  if (y >= h - arrow) {
    int nt = Math.Min(maxTop, top + 1);
    ListSetTop(lb, nt); gDCur = nt;
    gDHold = true; gDHoldDir = 1; gDHoldTop = top; gDHoldAt = DateTime.Now.Ticks;
    if (!quiet) { Console.WriteLine("  list scrollbar: arrow down -> row " + top + " -> " + nt + " (" + count + " maps, " + visible + " rows)"); Console.Out.Flush(); }
    return true;
  }
  // track (between the arrows): a thumb grab must not jump, a trough press jumps
  int track = Math.Max(1, h - 2 * arrow);
  int thumbH = (int)Math.Round((double)track * visible / Math.Max(1, count));
  if (thumbH < 6) thumbH = 6;
  if (thumbH > track) thumbH = track;
  int travel = Math.Max(1, track - thumbH);
  int thumbTop = arrow + (maxTop > 0 ? (int)Math.Round((double)top * travel / maxTop) : 0);
  gDDrag = true; gDHold = false; gDY0 = g.Y; gDTrack = travel;
  if (y >= thumbTop && y <= thumbTop + thumbH) {
    gDBaseTop = top; gDCur = top;                            // grabbed the thumb itself
    if (!quiet) { Console.WriteLine("  list scrollbar: grab thumb at y=" + y + " (thumb " + thumbTop + ".." + (thumbTop + thumbH) + "), row " + top + " of " + maxTop + ", " + count + " maps"); Console.Out.Flush(); }
  } else {
    int rel = y - arrow - thumbH / 2;                        // centre the thumb on the cursor
    int jt = Math.Max(0, Math.Min(maxTop, (int)Math.Round((double)rel * maxTop / travel)));
    ListSetTop(lb, jt);
    gDBaseTop = jt; gDCur = jt;
    if (!quiet) {
      Console.WriteLine("  list scrollbar: trough y=" + y + " of " + h + " -> row " + top + " -> " + jt +
        " (" + count + " maps, " + visible + " rows, last row " + maxTop + ")");
      Console.Out.Flush();
    }
  }
  return true;
}
// per-poll: follow the held button with the list (both the thumb grab and the
// arrow auto-repeat live here, so nothing runs while the button is released)
public static void DragTick(bool quiet) {
  POINT p;
  bool held = (Nat.GetAsyncKeyState(0x01) & 0x8000) != 0;
  if (!held) { gDDrag = false; gDHold = false; return; }
  if (!Nat.GetCursorPos(out p)) { gDDrag = false; gDHold = false; return; }
  if (gDDrag && gDList != IntPtr.Zero && Nat.IsWindow(gDList)) {
    POINT g = ToLayout(gT, p.X, p.Y);
    int target = gDBaseTop + (int)Math.Round((double)(g.Y - gDY0) * gDMaxTop / Math.Max(1, gDTrack));
    if (target < 0) target = 0;
    if (target > gDMaxTop) target = gDMaxTop;
    if (target != gDCur) {
      ListSetTop(gDList, target); gDCur = target;
      if (gDiag) { Console.WriteLine("  [drag] layoutY=" + g.Y + " base=" + gDBaseTop + " dy=" + (g.Y - gDY0) + " track=" + gDTrack + " max=" + gDMaxTop + " -> " + target); Console.Out.Flush(); }
    }
  } else if (gDHold && gDList != IntPtr.Zero && Nat.IsWindow(gDList)) {
    long ms = (DateTime.Now.Ticks - gDHoldAt) / 10000;
    if (ms > 350) {                                        // initial delay, then repeat
      int nt = gDCur + gDHoldDir;
      if (nt < 0) nt = 0;
      if (nt > gDMaxTop) nt = gDMaxTop;
      if (nt != gDCur) {
        ListSetTop(gDList, nt); gDCur = nt;
        gDHoldTop = nt; gDHoldAt = DateTime.Now.Ticks - 3000000;   // ~70ms between repeats
      }
    }
  }
}

// A click on a CLOSED combo must open its list. A synthesised mouse click cannot
// do that (window message or SendInput alike - the engine ignores synthetic mouse
// input for this decision), so we open it through the control protocol instead:
// the combo's own control messages are honoured, and CB_SHOWDROPDOWN reliably
// creates the real ComboDropWin list window.
public static string OpenCombo(IntPtr combo, bool quiet) {
  if (combo == IntPtr.Zero) return "open: no combo";
  int count = ComboCount(combo);
  if (count <= 0) return "open: no items";
  ComboShow(combo, false);
  WaitListGone(combo, 300);
  ComboShow(combo, true);
  IntPtr lw = WaitList(combo, 600);
  if (lw == IntPtr.Zero) {
    // do NOT leave a stale list cache behind: a half-cleared cache makes the next
    // click look like "inside the old list" and re-opens a panel the user dismissed
    ClearListCache();
    return "open: list did not appear";
  }
  RECT lr; Nat.GetWindowRect(lw, out lr);
  lr = GrowFactionList(combo, lw, count, lr, quiet);
  gList = lw;                                   // let the next click be judged against the real list
  gListCombo = combo;
  gListL = lr.L; gListT = lr.T; gListR = lr.R; gListB = lr.B;
  MarkPanelStuck(combo, lr);                    // the engine just drew its panel
  if (!quiet) { Console.WriteLine("  opened list " + lw + " (" + lr.L + "," + lr.T + ")-(" + lr.R + "," + lr.B + ") for combo " + combo); Console.Out.Flush(); }
  return "opened";
}

// Expand faction menus to at most 13 rows. Faction combos are 118x25 in this UI;
// other combos (color/team/etc.) have different widths and must keep their native
// dropdown geometry. Resizing the list from 7 rows to itemCount rows makes the
// engine remove its scrollbar and expose every entry. A full canvas redraw is
// required before the extra rows appear in cnc-ddraw's surface.
public static RECT GrowFactionList(IntPtr combo, IntPtr list, int count, RECT lr, bool quiet) {
  RECT cr; Nat.GetWindowRect(combo, out cr);
  int comboW = cr.R - cr.L, comboH = cr.B - cr.T;
  if (comboW != 118 || comboH != 25 || count <= 7) return lr;
  int rows = Math.Min(count, 13);
  int itemH = Math.Max(1, comboH - 2);
  int targetH = rows * itemH;
  RestoreLongUnderlay();
  int originalBottom = lr.B;
  // The long panel is translucent. Hide only the visible controls underneath its
  // extension (game-speed/credits/unit-count labels and sliders, plus BuildOffAlly)
  // so their yellow text does not bleed through rows 8..13. They are restored just
  // before EraseStuckPanel's final redraw.
  foreach (ChildInfo n in Children(gT.Dlg)) {
    if (!n.Vis || n.H == list || n.H == combo || n.Cls == "ComboDropWin" || n.Cls == "ScrollBar") continue;
    if (n.R <= lr.L || n.L >= cr.R || n.B <= originalBottom || n.T >= lr.T + targetH) continue;
    gLongHidden.Add(n.H);
    Nat.ShowWindow(n.H, 0);
  }
  RECT dr; Nat.GetWindowRect(gT.Dlg, out dr);
  int x = lr.L - dr.L, y = lr.T - dr.T;
  int oldW = lr.R - lr.L;
  Nat.SetWindowPos(list, IntPtr.Zero, x, y, oldW, targetH, 0x0014);
  Thread.Sleep(80);

  // The resize normally makes the engine hide its scrollbar and widen the list to
  // the full 118px combo width. Hide any stale scrollbar that remains, otherwise
  // cnc-ddraw may blit it over the long panel during the forced redraw.
  int hid = 0;
  foreach (ChildInfo n in Children(gT.Dlg)) {
    if (!n.Vis || n.Cls != "ScrollBar") continue;
    if (n.R < cr.L || n.L > cr.R + 4 || n.B < lr.T || n.T > lr.T + targetH) continue;
    Nat.ShowWindow(n.H, 0); hid++;
  }

  RECT wr; Nat.GetWindowRect(gT.Canvas, out wr);
  int w = wr.R - wr.L, h = wr.B - wr.T;
  Nat.SetWindowPos(gT.Canvas, IntPtr.Zero, wr.L, wr.T, w + 2, h, 0x0014);
  Thread.Sleep(250);
  Nat.SetWindowPos(gT.Canvas, IntPtr.Zero, wr.L, wr.T, w, h, 0x0014);
  Thread.Sleep(80);
  Nat.GetWindowRect(list, out lr);
  if (!quiet) {
    Console.WriteLine("  grew faction list to " + rows + " row(s), rect=(" + lr.L + "," + lr.T + ")-(" + lr.R + "," + lr.B + "), hid " + hid + " scrollbar(s)");
    Console.Out.Flush();
  }
  return lr;
}

public static void RestoreLongUnderlay() {
  foreach (IntPtr h in gLongHidden) if (Nat.IsWindow(h)) Nat.ShowWindow(h, 5); // SW_SHOW
  gLongHidden.Clear();
}

// Drop every trace of the drop-list cache. gList / gListCombo / the rectangle are
// read as a SET by InList(), so clearing some but not all of them leaves a stale
// rectangle that misclassifies later clicks.
public static void ClearListCache() {
  gList = IntPtr.Zero;
  gListCombo = IntPtr.Zero;
  gListL = gListT = gListR = gListB = 0;
}

// Mark that a list was opened for `combo`: the engine has drawn its panel, so a
// stuck-panel erase will be needed once the list closes.
public static void MarkPanelStuck(IntPtr combo, RECT lr) {
  gPanelStuck = true;
  gStuckCombo = combo;
  gStuckDlg = (gT != null) ? gT.Dlg : IntPtr.Zero;
  gStuckL = lr.L; gStuckT = lr.T; gStuckR = lr.R; gStuckB = lr.B;
}

// Erase the engine-drawn dropdown panel. Verified recipe (docs/evidence/erase_*):
//  1. close the windows-level list (idempotent)
//  2. forge WM_COMMAND(CBN_CLOSEUP) to the dialog: clears the engine's internal
//     dropdown state, so the forced redraw does not re-render the first row
//  3. hide every stale ScrollBar window overlapping the list rect: without this
//     cnc-ddraw re-blits the still-visible scrollbar into the surface on redraw
//  4. nudge the canvas size by 2px and back: cnc-ddraw reports a surface/size
//     change and the engine repaints the whole screen clean
// Steps 1-3 produce NO visible change by themselves; step 4 is what repaints.
public const uint CBN_CLOSEUP = 8;
public static string EraseStuckPanel(bool quiet) {
  if (!gPanelStuck) return "";
  gPanelStuck = false;
  IntPtr combo = gStuckCombo;
  if (combo == IntPtr.Zero || gT == null || gT.Canvas == IntPtr.Zero) { RestoreLongUnderlay(); ClearListCache(); return "erase: nothing tracked"; }
  if (!Nat.IsWindow(combo)) { RestoreLongUnderlay(); ClearListCache(); return "erase: combo gone"; }
  ComboShow(combo, false);
  WaitListGone(combo, 300);
  IntPtr dlg = Nat.GetParent(combo);
  if (dlg != IntPtr.Zero) {
    int cid = Nat.GetWindowLongW(combo, -12);                     // GWL_ID
    Send(dlg, 0x0111, (IntPtr)((cid & 0xFFFF) | ((int)CBN_CLOSEUP << 16)), combo);   // WM_COMMAND
  }
  int hid = 0;
  if (gT.Dlg != IntPtr.Zero) {
    foreach (ChildInfo n in Children(gT.Dlg)) {
      if (!n.Vis || n.Cls != "ScrollBar") continue;
      if (n.R < gStuckL - 8 || n.L > gStuckR + 24 || n.B < gStuckT || n.T > gStuckB) continue;
      Nat.ShowWindow(n.H, 0); hid++;
    }
  }
  RestoreLongUnderlay();
  RECT wr; Nat.GetWindowRect(gT.Canvas, out wr);
  int w = wr.R - wr.L, h = wr.B - wr.T;
  Nat.SetWindowPos(gT.Canvas, IntPtr.Zero, wr.L, wr.T, w + 2, h, 0x0014);   // NOZORDER|NOACTIVATE
  Thread.Sleep(250);
  Nat.SetWindowPos(gT.Canvas, IntPtr.Zero, wr.L, wr.T, w, h, 0x0014);
  ClearListCache();
  string s = "erased stuck panel (hid " + hid + " scrollbar(s), canvas nudge)";
  if (!quiet) { Console.WriteLine("  " + s); Console.Out.Flush(); }
  return s;
}

// ---- dropdown control messages --------------------------------------------
// The engine's combo DOES create a real, visible "ComboDropWin" list window, but
// ONLY when the dropdown is opened through the control protocol. A synthesised
// mouse click on the arrow (window message OR real SendInput) never opens it -
// that is the "second click does nothing" bug: the engine ignores synthetic
// mouse input for the open/close decision, yet still honours the control messages.
// CB_SHOWDROPDOWN is therefore the deterministic way to open AND close the list.
public const uint CB_GETCOUNT      = 0x0146;
public const uint CB_GETCURSEL     = 0x0147;
public const uint CB_SETCURSEL     = 0x014E;
public const uint CB_SHOWDROPDOWN  = 0x014F;
public const uint CB_GETDROPPEDSTATE = 0x0157;
public const uint CB_GETTOPINDEX   = 0x015B;
public const uint CB_SETTOPINDEX   = 0x015C;

public static int ComboCount(IntPtr h) { IntPtr r = IntPtr.Zero; Nat.SendMessageTimeout(h, CB_GETCOUNT, IntPtr.Zero, IntPtr.Zero, 2, 150, out r); return (int)r; }
public static int ComboCurSel(IntPtr h) { IntPtr r = IntPtr.Zero; Nat.SendMessageTimeout(h, CB_GETCURSEL, IntPtr.Zero, IntPtr.Zero, 2, 150, out r); return (int)r; }
public static void ComboShow(IntPtr h, bool on) { IntPtr r = IntPtr.Zero; Nat.SendMessageTimeout(h, CB_SHOWDROPDOWN, on ? (IntPtr)1 : IntPtr.Zero, IntPtr.Zero, 2, 150, out r); }
// The engine's combo exposes the standard list top-index API, and it is the ONLY
// thing that actually moves the visible window over the items. Clicking the
// scrollbar control does nothing on this engine (verified: WM_VSCROLL, arrow
// clicks, wheel and keys all leave the visible rows unchanged), so scrolling is
// driven through CB_SETTOPINDEX / CB_GETTOPINDEX instead.
public static int ComboTop(IntPtr h) { IntPtr r = IntPtr.Zero; Nat.SendMessageTimeout(h, CB_GETTOPINDEX, IntPtr.Zero, IntPtr.Zero, 2, 150, out r); return (int)r; }
public static void ComboSetTop(IntPtr h, int idx) { IntPtr r = IntPtr.Zero; Nat.SendMessageTimeout(h, CB_SETTOPINDEX, (IntPtr)idx, IntPtr.Zero, 2, 150, out r); }

// the visible ComboDropWin that belongs to `combo`: starts at the combo's left edge
// and opens below it. Matched by LEFT EDGE + position, never by width, because the
// engine's list can be NARROWER than its combo (the faction list is 286..384 under a
// 286..404 combo), and a width-based test finds nothing at all.
// The engine destroys and recreates this window on every open/close, so it must be
// resolved fresh each time and never cached across a state change.
public static IntPtr ListOf(IntPtr combo) {
  if (gT == null || !gT.Active || gT.Dlg == IntPtr.Zero || combo == IntPtr.Zero) return IntPtr.Zero;
  RECT cr; Nat.GetWindowRect(combo, out cr);
  IntPtr found = IntPtr.Zero;
  foreach (ChildInfo n in Children(gT.Dlg)) {
    if (!n.Vis || n.Cls != "ComboDropWin") continue;
    if (Math.Abs(n.L - cr.L) <= 4 && n.T >= cr.T) found = n.H;   // left-aligned, below
  }
  return found;
}

public static IntPtr WaitList(IntPtr combo, int ms) {
  for (int i = 0; i < ms / 20; i++) {
    IntPtr l = ListOf(combo);
    if (l != IntPtr.Zero) return l;
    Thread.Sleep(20);
  }
  return IntPtr.Zero;
}

public static IntPtr WaitListGone(IntPtr combo, int ms) {
  for (int i = 0; i < ms / 20; i++) {
    if (ListOf(combo) == IntPtr.Zero) return IntPtr.Zero;
    Thread.Sleep(20);
  }
  return ListOf(combo);
}

// The engine dismisses a drop list ASYNCHRONOUSLY. If we re-open too early, the
// engine's own teardown lands afterwards and removes the list we just created, so
// the panel appears to vanish. Wait until the list stays gone for a short period.
public static void WaitListSettled(IntPtr combo) {
  for (int i = 0; i < 40; i++) {                       // up to ~800ms
    if (ListOf(combo) == IntPtr.Zero) {
      Thread.Sleep(120);
      if (ListOf(combo) == IntPtr.Zero) return;        // stays gone -> safe to re-open
    }
    Thread.Sleep(20);
  }
}

// Deterministic item pick.
//
// WHY THIS SETS THE SELECTION DIRECTLY INSTEAD OF CLICKING A ROW
// ------------------------------------------------------------
// A row click has to be delivered with SendInput, and SendInput events carry
// LLMHF_INJECTED (verified with tools/check_injected.py: flags=0x00000001). The
// engine treats injected input differently: it applies the selection to its data
// model but does NOT repaint. The practical consequence, reported by the user, is
// that the dropdown panel they opened with a REAL click stays drawn on screen even
// though we then "closed" the list - because the engine's own drawn panel is never
// erased by CB_SHOWDROPDOWN, and we cannot make it repaint with injected input.
//
// So we do not click a row at all. We map the visible point the user clicked onto
// the item index and set it with CB_SETCURSEL, then make sure the list is closed.
// That is exactly what a row click would achieve, without ever asking the engine to
// repaint a list we cannot repaint reliably.
public static string ReopenSelect(int visX, int visY, bool quiet) {
  if (gListCombo == IntPtr.Zero) return "reopen: no combo cached";
  IntPtr combo = gListCombo;
  Thread.Sleep(120);                                    // let the engine settle the physical click
  int count = ComboCount(combo);
  if (count <= 0) return "reopen: combo has no items";

  // The physical click at visX/visY landed somewhere in the visible (stretched) list.
  POINT lp = ToLayout(gT, visX, visY);

  // Work out which item index that visible row corresponds to. The faction combo
  // is 25px high and its list rows are 23px high (combo height minus the borders):
  // 161 / 23 = SEVEN rows. The old hard-coded six-row division put the visual
  // Germany center into row 3, selecting France.
  int lh = 0, listTop = gListT;
  IntPtr lw = ListOf(combo);
  if (lw != IntPtr.Zero) {
    RECT lr; Nat.GetWindowRect(lw, out lr);
    lh = lr.B - lr.T; listTop = lr.T;
  } else if (gListB > gListT) {
    lh = gListB - gListT; listTop = gListT;
  }
  RECT cr; Nat.GetWindowRect(combo, out cr);
  int itemH = Math.Max(1, (cr.B - cr.T) - 2);
  int visible = (lh > 0) ? Math.Max(1, (lh + itemH / 2) / itemH) : Math.Min(count, 7);
  if (visible > count) visible = count;
  int rowH = (lh > 0) ? Math.Max(1, lh / visible) : itemH;
  int row = (lp.Y - listTop) / rowH;
  if (row < 0) row = 0;
  if (row > visible - 1) row = visible - 1;

  // The visible rows are a straight first-page mapping. The former "skip index 4"
  // table was an artefact of sampling seven real rows at six artificial centers.
  int index = RowToItem(combo, row, count, visible);
  if (index < 0) index = 0;
  if (index > count - 1) index = count - 1;

  IntPtr r = IntPtr.Zero;
  Nat.SendMessageTimeout(combo, CB_SETCURSEL, (IntPtr)index, IntPtr.Zero, 2, 150, out r);

  // Make sure the list is closed, so the engine has no reason to keep a panel up.
  ComboShow(combo, false);
  WaitListGone(combo, 400);
  for (int retry = 0; retry < 3 && ListOf(combo) != IntPtr.Zero; retry++) {
    ComboShow(combo, false);
    WaitListGone(combo, 300);
  }
  bool closed = (ListOf(combo) == IntPtr.Zero);
  EraseStuckPanel(quiet);                       // v6: also wipe the engine's drawn panel
  gReopenCount++;
  string s = "select item " + index + " (visible row " + row + " of " + visible + ", " +
             count + " items) via CB_SETCURSEL" + (closed ? " + closed list" : " (list still open)");
  if (!quiet) { Console.WriteLine("  " + s); Console.Out.Flush(); }
  return s;
}

// Map a visible row (0-based, top of the list) to the combo's item index.
//
// The engine shows the first page in item order. Scrolling itself is handled by
// ScrollList as a deterministic selection step because the drawn page never moves.
public static int RowToItem(IntPtr combo, int row, int count, int visible) {
  return row;
}


public static bool gLastL = false, gLastR = false;
public static bool gDiag = false;                 // -Diag: log every click edge and what it resolved to
public static bool gLastDiagL = false;
public static DateTime gLastDiagAt = DateTime.MinValue;
public static DateTime gLastTrackLog = DateTime.MinValue;
public static int gClicks = 0;
public static Target gT = null;
public static IntPtr gLastCtl = IntPtr.Zero;
public static int gLastCx = 0, gLastCy = 0;

// ---- low level mouse hook -------------------------------------------------
// We must SWALLOW the physical click: the engine also inspects the real cursor
// position for its own "clicked outside the list" test, and that test uses RAW
// screen coordinates, so an un-swallowed click at the visible item position
// dismisses an open dropdown instead of selecting from it.
public static bool gSwallow = false;   // default OFF: a global WH_MOUSE_LL hook delays ALL mouse input while our thread is busy
public static IntPtr gHook = IntPtr.Zero;
public static HookProc gHookProc = null;
public static int gSwallowed = 0, gPassed = 0;

public class PendItem { public IntPtr Ctl; public POINT Pt; public uint Msg; }
public static PendItem[] gQueue = new PendItem[64];
public static int gQHead = 0, gQTail = 0, gQCount = 0, gQDropped = 0;
public static void Enqueue(IntPtr ctl, POINT c, uint msg) {
  if (gQCount >= gQueue.Length) { gQDropped++; return; }
  PendItem it = gQueue[gQTail];
  if (it == null) { it = new PendItem(); gQueue[gQTail] = it; }
  it.Ctl = ctl; it.Pt = c; it.Msg = msg;
  gQTail = (gQTail + 1) % gQueue.Length; gQCount++;
}
public static bool Dequeue(out PendItem it) {
  it = null;
  if (gQCount == 0) return false;
  it = gQueue[gQHead]; gQHead = (gQHead + 1) % gQueue.Length; gQCount--;
  return true;
}

public static void SendClick(IntPtr ctl, int cx, int cy, uint msg, bool quiet) {
  IntPtr lp = MakeLp(cx, cy);
  string cls = Cls(ctl), txt = Txt(ctl);
  Send(ctl, 0x0200, IntPtr.Zero, lp);                       // WM_MOUSEMOVE first
  if (msg == 0x0201) Send(ctl, 0x0201, (IntPtr)1, lp);
  else if (msg == 0x0202) Send(ctl, 0x0202, IntPtr.Zero, lp);
  else if (msg == 0x0204) Send(ctl, 0x0204, (IntPtr)2, lp);
  else if (msg == 0x0205) Send(ctl, 0x0205, IntPtr.Zero, lp);
  if (!quiet) {
    Console.WriteLine("  " + (msg == 0x0201 || msg == 0x0204 ? "DOWN" : "UP  ") + " -> ctl " + ctl + " " + cls + " '" + txt + "' client(" + cx + "," + cy + ")");
    Console.Out.Flush();
  }
}

public static long gHookCalls = 0, gHookBtn = 0, gHookErr = 0;
public static string gLastErr = "";

public static IntPtr OnMouse(int code, IntPtr wp, IntPtr lp) {
  gHookCalls++;
  try {
    if (code < 0 || !gSwallow || gT == null || !gT.Active) return Nat.CallNextHookEx(IntPtr.Zero, code, wp, lp);
    int msg = (int)wp;
    if (msg != 0x0201 && msg != 0x0202 && msg != 0x0204 && msg != 0x0205) return Nat.CallNextHookEx(IntPtr.Zero, code, wp, lp);
    gHookBtn++;
    MSLLHOOKSTRUCT ms = (MSLLHOOKSTRUCT)Marshal.PtrToStructure(lp, typeof(MSLLHOOKSTRUCT));
    POINT c; IntPtr ctl = HitControl(gT, ms.pt.X, ms.pt.Y, out c);
    if (ctl == IntPtr.Zero) { gPassed++; return Nat.CallNextHookEx(IntPtr.Zero, code, wp, lp); }
    if (Cls(ctl) == "Static") { gPassed++; return Nat.CallNextHookEx(IntPtr.Zero, code, wp, lp); }   // non-interactive: leave it alone
    Enqueue(ctl, c, (uint)msg); gSwallowed++;
    return (IntPtr)1;                                        // swallow the physical click
  } catch (Exception ex) {
    gHookErr++; gLastErr = ex.GetType().Name + ": " + ex.Message;
    return Nat.CallNextHookEx(IntPtr.Zero, code, wp, lp);
  }
}

public static void InstallHook(bool quiet) {
  gHookProc = new HookProc(OnMouse);
  gHook = Nat.SetWindowsHookExW(14, gHookProc, Nat.GetModuleHandleW(null), 0);   // WH_MOUSE_LL
  if (!quiet) { Console.WriteLine("ymfix: mouse hook=" + gHook + (gHook == IntPtr.Zero ? " (FAILED - falling back to polling)" : "")); Console.Out.Flush(); }
}

public static void RemoveHook() {
  if (gHook != IntPtr.Zero) { Nat.UnhookWindowsHookEx(gHook); gHook = IntPtr.Zero; }
}

public static string Watch(int poll, int refreshMs, int runMs, bool forwardMove, bool quiet) {
  Console.WriteLine("ymfix: watching (poll=" + poll + "ms refresh=" + refreshMs + "ms uniform=" + gUniform + "). Ctrl+C or game exit to stop.");
  Console.Out.Flush();
  DateTime end = (runMs > 0) ? DateTime.Now.AddMilliseconds(runMs) : DateTime.MaxValue;
  DateTime nextRefresh = DateTime.Now;
  gT = Refresh();
  int waited = 0;
  while (gT.Canvas == IntPtr.Zero && DateTime.Now < end) {          // wait for the game to show up
    Thread.Sleep(500);
    gT = Refresh();
    if ((++waited % 20) == 1) { Console.WriteLine("ymfix: waiting for the game window (start YURI.exe)..."); Console.Out.Flush(); }
  }
  if (gT.Canvas == IntPtr.Zero) { Console.WriteLine("ymfix: no game window, exit"); Console.Out.Flush(); return "nogame"; }
  Console.WriteLine("ymfix: game canvas=" + gT.Canvas + " client=" + gT.Cw + "x" + gT.Ch + " menu=" + (gT.Active ? "open" : "not open"));
  Console.Out.Flush();
  if (gSwallow) InstallHook(quiet);
  bool wasActive = gT.Active;
  DateTime nextDiag = DateTime.Now.AddSeconds(2);
  long gTrackTick = 0;
  long lastCalls = -1;
  while (DateTime.Now < end) {
    if (DateTime.Now >= nextRefresh) {
      gT = Refresh();
      nextRefresh = DateTime.Now.AddMilliseconds(refreshMs);
      if (gT.Active != wasActive) {
        Console.WriteLine("ymfix: " + (gT.Active ? ("menu detected layout=" + gT.Lw + "x" + gT.Lh + " scale=(" + gT.Sx.ToString("F3") + "," + gT.Sy.ToString("F3") + ") offset=(" + gT.OffX + "," + gT.OffY + ")") : "menu gone / unknown dialog"));
        Console.Out.Flush();
        wasActive = gT.Active;
      }
      if (gDiag && (DateTime.Now - gLastDiagAt).TotalSeconds > 3) {
        gLastDiagAt = DateTime.Now;
        Console.WriteLine("  [diag] poll active=" + gT.Active + " client=" + gT.Cw + "x" + gT.Ch +
          " dlg=" + gT.Dlg + " dlgs=" + (gDlgs == null ? 0 : gDlgs.Count) + " canvas=" + gT.Canvas);
        Console.Out.Flush();
      }
      if (GamePids().Length == 0) { Console.WriteLine("ymfix: game process gone, exit"); Console.Out.Flush(); Cleanup(); return "exit"; }
      if (gT.Canvas != IntPtr.Zero && !Nat.IsWindow(gT.Canvas)) { Console.WriteLine("ymfix: game window closed, exit"); Console.Out.Flush(); Cleanup(); return "exit"; }
    }
    PendItem qit;
    while (Dequeue(out qit)) {                     // swallowed clicks: deliver every one, in order
      IntPtr ctl = qit.Ctl; POINT c = qit.Pt; uint msg = qit.Msg;
      if (msg == 0x0202 || msg == 0x0205) {         // release: re-resolve, else finish on the DOWN target
        POINT cp; Nat.GetCursorPos(out cp);
        POINT c2;
        IntPtr again = HitControl(gT, cp.X, cp.Y, out c2);
        if (again != IntPtr.Zero) { ctl = again; c = c2; }
        else if (gLastCtl != IntPtr.Zero && Nat.IsWindow(gLastCtl)) { ctl = gLastCtl; c.X = gLastCx; c.Y = gLastCy; }
      }
      gClicks++;
      SendClick(ctl, c.X, c.Y, msg, quiet);
      if (msg == 0x0201 || msg == 0x0204) { gLastCtl = ctl; gLastCx = c.X; gLastCy = c.Y; }
      else { gLastCtl = IntPtr.Zero; }
    }
    bool hookLive = (gHook != IntPtr.Zero && gHookCalls > 0);
    if (gDiag) {
      POINT dp; Nat.GetCursorPos(out dp);
      bool dl = (Nat.GetAsyncKeyState(0x01) & 0x8000) != 0;
      if (dl != gLastDiagL) {
        gLastDiagL = dl;
        POINT dc; IntPtr dctl = HitControl(gT, dp.X, dp.Y, out dc);
        Console.WriteLine("  [diag] edge=" + dl + " cursor=(" + dp.X + "," + dp.Y + ") active=" + gT.Active +
          " ctl=" + dctl + (dctl != IntPtr.Zero ? (" " + Cls(dctl) + " client(" + dc.X + "," + dc.Y + ")") : "") +
          " native=" + Nat.WindowFromPoint(dp));
        Console.Out.Flush();
      }
    }
    if (gT.Active && !hookLive) {                  // hook not delivering -> poll + reopen fallback
      POINT p;
      if (Nat.GetCursorPos(out p)) {
        bool l = (Nat.GetAsyncKeyState(0x01) & 0x8000) != 0;
        bool r = (Nat.GetAsyncKeyState(0x02) & 0x8000) != 0;
        if (l != gLastL) {
          if (l) {
            POINT g2 = ToLayout(gT, p.X, p.Y);
            // Remember which list WOULD have contained this click. The engine
            // closes the drop list as soon as it sees the raw physical click (the
            // click lands outside its 800x600 layout space, so it reads as "clicked
            // outside"), which means by the time we look, the list is already gone.
            // So we consult the CACHED list geometry from the previous poll, and
            // re-open the list through the control protocol before clicking a row.
            bool inCachedList = InList(g2.X, g2.Y) && gListCombo != IntPtr.Zero;
            // A click on the list's SCROLLBAR is not a row choice: it must scroll the
            // list instead. The scrollbar sits OUTSIDE the list rect (just to its
            // right), so this must be decided before the in-list test rejects it.
            IntPtr sb = IntPtr.Zero;
            bool inCachedScrollbar = gListCombo != IntPtr.Zero && gListB > gListT &&
              g2.X >= gListR && g2.X < gListR + 24 && g2.Y >= gListT && g2.Y < gListB;
            int scrollDir = (g2.Y >= gListT + (gListB - gListT) / 2) ? 1 : -1;
            {
              POINT c;
              IntPtr hitCtl = HitControl(gT, p.X, p.Y, out c);
              if (hitCtl != IntPtr.Zero && Cls(hitCtl) == "ScrollBar") sb = hitCtl;
            }
            // In poll mode the engine sees the raw physical click first and often
            // destroys the ScrollBar before HitControl runs. Its cached geometry is
            // still authoritative: the bar is the 20px column immediately right of
            // the cached list. Use a nonzero sentinel so the scroll path still runs.
            if (sb == IntPtr.Zero && inCachedScrollbar) sb = (IntPtr)(-1);
            // Only a DROPDOWN list's scrollbar is decorative (see ScrollList) and may
            // be translated into a selection step. Every other scrollbar belongs to a
            // real dialog list (map list, save list, campaign list) and is driven
            // through its listbox instead - see ProxyScrollbar.
            bool sbIsDropdown = inCachedScrollbar;
            bool sbIsWindowed = sb.ToInt64() > 0 && !sbIsDropdown;
            // A scrollbar click also belongs to the open list, so it counts as being
            // "in the list" for the purpose of remembering the owning combo.
            if (sbIsDropdown) inCachedList = true;
            IntPtr cachedCombo = gListCombo;                  // preserve: TrackListAt may clear it
            if (gDiag) { Console.WriteLine("  [click] cursor=(" + p.X + "," + p.Y + ") layout=(" + g2.X + "," + g2.Y +
              ") cachedList=[" + gListL + "," + gListT + "-" + gListR + "," + gListB + "] combo=" + cachedCombo +
              " inCached=" + inCachedList + " scrollbar=" + sb); Console.Out.Flush(); }
            TrackListAt(g2.X, g2.Y);
            // TrackListAt clears the cache when the list has already been dismissed
            // by the engine, so restore the combo we identified a moment ago and use
            // the remembered geometry to drive the deterministic re-open + row pick.
            if (gListCombo == IntPtr.Zero && inCachedList) gListCombo = cachedCombo;
            if (sbIsDropdown) {
              Console.WriteLine("  scrollbar click -> " + ScrollList(sb, scrollDir, quiet));
              Console.Out.Flush();
              gClicks++;
            } else if (sbIsWindowed && ProxyScrollbar(sb, g2, quiet)) {
              gClicks++;
            } else if ((InList(g2.X, g2.Y) || inCachedList) && gListCombo != IntPtr.Zero) {
              Console.WriteLine("  item click in list -> " + ReopenSelect(p.X, p.Y, quiet));
              Console.Out.Flush();
              gClicks++;
            } else {
              POINT c;
              IntPtr ctl = HitControl(gT, p.X, p.Y, out c);
              IntPtr native = Nat.WindowFromPoint(p);
              if (ctl != IntPtr.Zero && ctl != native) {
                gClicks++;
                // A click on a ComboBox must OPEN its list. Delivering a synthetic
                // WM_LBUTTONDOWN to the closed combo does nothing, which is exactly
                // the reported "dropdown never opens again" failure - so route it
                // through the control protocol instead of a pretend mouse click.
                if (Cls(ctl) == "ComboBox") {
                  Console.WriteLine("  combo click -> " + OpenCombo(ctl, quiet));
                  Console.Out.Flush();
                } else {
                  Console.WriteLine(Deliver(gT, "L", l, p.X, p.Y, quiet));
                  Console.Out.Flush();
                }
              }
            }
          } else if (gLastCtl != IntPtr.Zero && Nat.IsWindow(gLastCtl)) {
            // Poll mode used to forward only WM_LBUTTONDOWN. Trackbars keep capture
            // until WM_LBUTTONUP, so credits could look pressed yet never commit a
            // new value. Deliver() remembers the DOWN target and finishes the click
            // even if the cursor/control geometry changed in the meantime.
            Console.WriteLine(Deliver(gT, "L", false, p.X, p.Y, quiet));
            Console.Out.Flush();
          }
          gLastL = l;
        }
        if (r != gLastR) {
          POINT c;
          IntPtr ctl = HitControl(gT, p.X, p.Y, out c);
          IntPtr native = Nat.WindowFromPoint(p);
          if (ctl != IntPtr.Zero && ctl != native) {
            gClicks++;
            Console.WriteLine(Deliver(gT, "R", r, p.X, p.Y, quiet));
            Console.Out.Flush();
          }
          gLastR = r;
        }
      }
    } else {
      gLastL = (Nat.GetAsyncKeyState(0x01) & 0x8000) != 0;
      gLastR = (Nat.GetAsyncKeyState(0x02) & 0x8000) != 0;
    }
    // v9: keep a grabbed dialog list following the mouse (thumb drag + arrow repeat)
    DragTick(quiet);
    if ((++gTrackTick % 25) == 0) {
      TrackList();
      // v6: the engine may dismiss the list by itself (its raw-coord "clicked
      // outside" test fires on any unswallowed physical click). The list window
      // is then gone but the engine's DRAWN panel stays stuck - erase it.
      if (gPanelStuck && gStuckCombo != IntPtr.Zero) {
        if (!gT.Active || gT.Dlg != gStuckDlg || !Nat.IsWindow(gStuckCombo)) {
          RestoreLongUnderlay();
          gPanelStuck = false;                       // screen rebuilt: panel gone naturally
        } else if (ListOf(gStuckCombo) == IntPtr.Zero) {
          Thread.Sleep(150);                          // debounce: engine dismiss is async
          if (ListOf(gStuckCombo) == IntPtr.Zero) {
            Console.WriteLine("  list dismissed -> " + EraseStuckPanel(quiet));
            Console.Out.Flush();
          }
        }
      }
    }
    if ((DateTime.Now - nextDiag).TotalMilliseconds > 0) {
      nextDiag = DateTime.Now.AddSeconds(2);
      if (gHookCalls != lastCalls || gHookErr != 0) {
        Console.WriteLine("ymfix: hook calls=" + gHookCalls + " buttons=" + gHookBtn + " swallowed=" + gSwallowed + " passed=" + gPassed + " errors=" + gHookErr + (gLastErr.Length > 0 ? (" lastErr=" + gLastErr) : ""));
        Console.Out.Flush();
        lastCalls = gHookCalls;
      }
    }
    Thread.Sleep(poll);
  }
  RemoveHook();
  Console.WriteLine("ymfix: done, translated clicks=" + gClicks + " swallowed=" + gSwallowed + " passedThrough=" + gPassed);
  Cleanup();
  return "done";
}



public static string ClickOnce(int x, int y, string button) {
  Target t = Refresh();
  if (!t.Active) return "ymfix click: no active menu dialog (canvas=" + t.Canvas + " dlg=" + t.Dlg + ")";
  StringBuilder sb = new StringBuilder();
  sb.AppendLine(Deliver(t, button, true, x, y, false));
  Thread.Sleep(80);
  sb.AppendLine(Deliver(t, button, false, x, y, false));
  return sb.ToString();
}

}
}
'@

Add-Type -TypeDefinition $src -ReferencedAssemblies System.Drawing, System.Windows.Forms
[YMF.Nat]::SetProcessDPIAware() | Out-Null
[YMF.Fix]::gUniform = $uniform
[YMF.Fix]::gBlank = -not [bool]$NoBlank
[YMF.Fix]::gSwallow = [bool]$UseHook
[YMF.Fix]::gDiag = [bool]$Diag

# single instance: two fixers would both translate/deliver the same clicks and wreck each other
$ymfixMutex = New-Object System.Threading.Mutex($false, 'ymfix_click_fixer_mutex')
if (-not $ymfixMutex.WaitOne(0)) {
  Write-Host "ymfix: another instance is ALREADY running - this copy exits to avoid double-handling clicks."
  exit 1
}
$host.UI.RawUI.WindowTitle = 'ymfix v9 (click fixer) - keep open'
if ($Action -eq "watch") { Write-Host ("ymfix v9: game dir = " + $GameDir + " ; maintas = " + $uniform + " ; blankDialog = " + (-not [bool]$NoBlank) + " ; mouseHook = " + [bool]$UseHook) }
if ($Action -eq "watch") { Write-Host "ymfix v9: map/save list scrollbar works (drag, arrows with repeat, trough jump) + 13-row faction menu + credits slider" }

switch ($Action) {
  "watch"   { [YMF.Fix]::Watch($Poll, $RefreshMs, $RunMs, [bool]$ForwardMove, [bool]$Quiet) | Out-Null }
  "probe"   { Write-Host ([YMF.Fix]::Probe()) }
  "click"   { Write-Host ([YMF.Fix]::ClickOnce($X, $Y, $Button)) }
  "unblank" { Write-Host ([YMF.Fix]::Unblank()) }
  default   { Write-Host "unknown action" }
}
