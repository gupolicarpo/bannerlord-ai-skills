# Type text into the focused Kit widget with SendInput (unicode chars), optionally Ctrl+A first and Enter after.
# Brings the given top-level Kit window to the foreground first (default: Resource Browser).
# -NoActivate: type into whatever Kit window has focus (e.g. a popup); still aborts if the foreground is not the Kit.
# -ClickX/-ClickY: left-click that point first (only if it is over a Kit window), in the same process, to beat focus thieves.
# Every key is sent only while the foreground belongs to the Kit; it stops mid-text otherwise.
# Usage: kit_type.ps1 -Text "my_test_mat" [-SelectAll] [-Enter] [-Window "Resource Browser"]
param([string]$Text = "", [switch]$SelectAll, [switch]$Enter, [switch]$Escape, [switch]$NoActivate, [int]$DelayMs = 20, [int]$ClickX = -1, [int]$ClickY = -1, [string]$Window = "Resource Browser")
Add-Type -AssemblyName UIAutomationClient; Add-Type -AssemblyName UIAutomationTypes
Add-Type @"
using System; using System.Runtime.InteropServices;
public static class K {
  [StructLayout(LayoutKind.Sequential)] public struct KI { public ushort vk; public ushort sc; public uint fl; public uint t; public IntPtr ex; }
  [StructLayout(LayoutKind.Explicit, Size=40)] public struct IN { [FieldOffset(0)] public uint type; [FieldOffset(8)] public KI ki; }
  [DllImport("user32.dll", SetLastError=true)] public static extern uint SendInput(uint n, IN[] i, int cb);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  public static void Key(ushort vk, ushort sc, bool up, bool uni) {
    IN[] a = new IN[1]; a[0].type = 1; a[0].ki.vk = vk; a[0].ki.sc = sc;
    a[0].ki.fl = (uint)((uni ? 4 : 8) | (up ? 2 : 0)); if (uni) a[0].ki.vk = 0;
    SendInput(1, a, Marshal.SizeOf(typeof(IN)));
  }
}
"@
$A=[System.Windows.Automation.AutomationElement]; $TS=[System.Windows.Automation.TreeScope]
$proc = Get-Process -Name "Bannerlord","TaleWorlds.MountAndBlade.Launcher" -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "*Win64_Shipping_wEditor*" } | Select-Object -First 1
if (-not $proc) { "Kit not running"; exit 1 }
$pc = New-Object System.Windows.Automation.PropertyCondition($A::ProcessIdProperty, $proc.Id)
$win = @($A::RootElement.FindAll($TS::Children, $pc)) | Where-Object { $_.Current.Name -match $Window } | Select-Object -First 1
if (-not $NoActivate -and -not $win) { "window '$Window' not found; nothing typed"; exit 1 }
if (-not $NoActivate) { [K]::SetForegroundWindow([IntPtr]$win.Current.NativeWindowHandle) | Out-Null; Start-Sleep -Milliseconds 300 }
# Safety: never type unless the foreground window belongs to the Kit process (synthetic input goes to whatever window is in front).
Add-Type @"
using System; using System.Runtime.InteropServices;
public static class FG { [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow(); [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint p);
  [StructLayout(LayoutKind.Sequential)] public struct PT { public int x; public int y; }
  [DllImport("user32.dll")] public static extern IntPtr WindowFromPoint(PT p); [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
  [DllImport("user32.dll")] public static extern void mouse_event(uint f, uint x, uint y, uint d, UIntPtr e); }
"@
if ($ClickX -ge 0) {
  $pt = New-Object FG+PT; $pt.x = $ClickX; $pt.y = $ClickY; $wp = 0; [FG]::GetWindowThreadProcessId([FG]::WindowFromPoint($pt), [ref]$wp) | Out-Null
  if ($wp -ne $proc.Id) { "ABORT: click point not over the Kit (pid $wp); nothing done"; exit 2 }
  [FG]::SetCursorPos($ClickX, $ClickY) | Out-Null; [FG]::mouse_event(2,0,0,0,[UIntPtr]::Zero); [FG]::mouse_event(4,0,0,0,[UIntPtr]::Zero); Start-Sleep -Milliseconds 150
}
function KitFront { $q = 0; [FG]::GetWindowThreadProcessId([FG]::GetForegroundWindow(), [ref]$q) | Out-Null; return ($q -eq $proc.Id) }
$fpid = 0; [FG]::GetWindowThreadProcessId([FG]::GetForegroundWindow(), [ref]$fpid) | Out-Null
if ($fpid -ne $proc.Id) { "ABORT: foreground window is not the Kit (pid $fpid); nothing typed"; exit 2 }
if ($SelectAll) { [K]::Key(0x11,0x1D,$false,$false); [K]::Key(0x41,0x1E,$false,$false); [K]::Key(0x41,0x1E,$true,$false); [K]::Key(0x11,0x1D,$true,$false); Start-Sleep -Milliseconds 100 }
$n = 0
foreach ($ch in $Text.ToCharArray()) { if (-not (KitFront)) { "ABORT: Kit lost the foreground after $n chars"; exit 3 }; $n++; [K]::Key(0, [uint16][char]$ch, $false, $true); [K]::Key(0, [uint16][char]$ch, $true, $true); Start-Sleep -Milliseconds $DelayMs }
if ($Enter) { Start-Sleep -Milliseconds 150; if (-not (KitFront)) { "ABORT before Enter: Kit lost the foreground"; exit 3 }; [K]::Key(0x0D,0x1C,$false,$false); [K]::Key(0x0D,0x1C,$true,$false) }
if ($Escape) { Start-Sleep -Milliseconds 150; [K]::Key(0x1B,0x01,$false,$false); [K]::Key(0x1B,0x01,$true,$false) }
"typed '$Text'" + $(if ($Enter) { " + Enter" } else { "" })
