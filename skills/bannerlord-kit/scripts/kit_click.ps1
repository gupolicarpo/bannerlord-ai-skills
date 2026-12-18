# Left-click (or double/right-click) a screen point, ONLY if the window under that point belongs to the Kit process.
# Usage: kit_click.ps1 -X 1740 -Y 283 [-Double] [-Right]
param([Parameter(Mandatory=$true)][int]$X, [Parameter(Mandatory=$true)][int]$Y, [switch]$Double, [switch]$Right)
Add-Type @"
using System; using System.Runtime.InteropServices;
public static class C {
  [StructLayout(LayoutKind.Sequential)] public struct PT { public int x; public int y; }
  [DllImport("user32.dll")] public static extern IntPtr WindowFromPoint(PT p);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint p);
  [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
  [DllImport("user32.dll")] public static extern void mouse_event(uint f, uint x, uint y, uint d, UIntPtr e);
}
"@
$proc = Get-Process -Name "Bannerlord","TaleWorlds.MountAndBlade.Launcher" -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "*Win64_Shipping_wEditor*" } | Select-Object -First 1
if (-not $proc) { "Kit not running"; exit 1 }
$p = New-Object C+PT; $p.x = $X; $p.y = $Y
$wpid = 0; [C]::GetWindowThreadProcessId([C]::WindowFromPoint($p), [ref]$wpid) | Out-Null
if ($wpid -ne $proc.Id) { "ABORT: point $X,$Y is not over a Kit window (pid $wpid); nothing clicked"; exit 2 }
[C]::SetCursorPos($X, $Y) | Out-Null
$dn = 2; $up = 4; if ($Right) { $dn = 8; $up = 16 }
[C]::mouse_event($dn,0,0,0,[UIntPtr]::Zero); [C]::mouse_event($up,0,0,0,[UIntPtr]::Zero)
if ($Double) { Start-Sleep -Milliseconds 60; [C]::mouse_event($dn,0,0,0,[UIntPtr]::Zero); [C]::mouse_event($up,0,0,0,[UIntPtr]::Zero) }
"clicked $X,$Y"
