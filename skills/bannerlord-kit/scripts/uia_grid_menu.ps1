# Open the Resource Browser asset-grid context menu WITHOUT the mouse: UIA SetFocus on the ThumbnailListView, then post
# the Menu key (VK_APPS) to the window. Lists the menu (and one submenu level if -Expand), then posts Esc. Chooses nothing.
# Usage: powershell -NoProfile -File uia_grid_menu.ps1
Add-Type -AssemblyName UIAutomationClient; Add-Type -AssemblyName UIAutomationTypes
Add-Type @"
using System; using System.Runtime.InteropServices;
public static class P { [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint m, IntPtr w, IntPtr l); }
"@
$A=[System.Windows.Automation.AutomationElement]; $CT=[System.Windows.Automation.ControlType]; $TS=[System.Windows.Automation.TreeScope]
$proc = Get-Process -Name "Bannerlord","TaleWorlds.MountAndBlade.Launcher" -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "*Win64_Shipping_wEditor*" } | Select-Object -First 1
if (-not $proc) { "Kit not running"; exit 1 }
$pc = New-Object System.Windows.Automation.PropertyCondition($A::ProcessIdProperty, $proc.Id)
$rb = $null; foreach ($w in $A::RootElement.FindAll($TS::Children, $pc)) { if ($w.Current.Name -eq "Resource Browser") { $rb = $w } }
if (-not $rb) { "Resource Browser not open"; exit 1 }
$grid = $rb.FindFirst($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ClassNameProperty, "ThumbnailListView")))
if (-not $grid) { "grid not found"; exit 1 }
try { $grid.SetFocus(); "focus set on grid" } catch { "SetFocus failed: $_" }
Start-Sleep -Milliseconds 400
$before = @($A::RootElement.FindAll($TS::Children, $pc) | ForEach-Object { $_.Current.NativeWindowHandle })
$h = [IntPtr]$rb.Current.NativeWindowHandle
[P]::PostMessage($h, 0x0100, [IntPtr]0x5D, [IntPtr]0) | Out-Null   # WM_KEYDOWN VK_APPS
[P]::PostMessage($h, 0x0101, [IntPtr]0x5D, [IntPtr]0) | Out-Null   # WM_KEYUP
Start-Sleep -Milliseconds 1200
$found = $false
foreach ($w in $A::RootElement.FindAll($TS::Children, $pc)) {
  if ($before -contains $w.Current.NativeWindowHandle) { continue }
  $found = $true
  "POPUP class=" + $w.Current.ClassName
  foreach ($it in $w.FindAll($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::MenuItem)))) {
    "  [MenuItem] '" + $it.Current.Name + "' enabled=" + $it.Current.IsEnabled
  }
  [P]::PostMessage([IntPtr]$w.Current.NativeWindowHandle, 0x0100, [IntPtr]0x1B, [IntPtr]0) | Out-Null
  [P]::PostMessage([IntPtr]$w.Current.NativeWindowHandle, 0x0101, [IntPtr]0x1B, [IntPtr]0) | Out-Null
  "  (Esc posted)"
}
if (-not $found) { "no popup after Menu key" }
