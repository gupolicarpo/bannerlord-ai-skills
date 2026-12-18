# Probe: open the Resource Browser context menu on a folder, list its items, close it with Esc. Chooses NOTHING.
# Moves the mouse and right-clicks on the Kit window (it comes to the front). Kit must be open with the Resource Browser.
# Usage: powershell -NoProfile -File uia_probe_menu.ps1 [-Parent Modules] [-Folder MyModule] [-Out file]
param([string]$Parent = "Modules", [string]$Folder = "MyModule", [string]$Out = "")
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type @"
using System; using System.Runtime.InteropServices;
public static class W {
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
  [DllImport("user32.dll")] public static extern void mouse_event(uint f, uint x, uint y, uint d, UIntPtr e);
  [DllImport("user32.dll")] public static extern void keybd_event(byte vk, byte sc, uint f, UIntPtr e);
}
"@
$A = [System.Windows.Automation.AutomationElement]
$CT = [System.Windows.Automation.ControlType]
$log = New-Object System.Collections.Generic.List[string]
$proc = Get-Process -Name "Bannerlord","TaleWorlds.MountAndBlade.Launcher" -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "*Win64_Shipping_wEditor*" } | Select-Object -First 1
if (-not $proc) { "Kit not running"; exit 1 }
$pidCond = New-Object System.Windows.Automation.PropertyCondition($A::ProcessIdProperty, $proc.Id)
$rb = $null
foreach ($w in $A::RootElement.FindAll([System.Windows.Automation.TreeScope]::Children, $pidCond)) { if ($w.Current.Name -eq "Resource Browser") { $rb = $w } }
if (-not $rb) { "Resource Browser window not found"; exit 1 }
$tree = $rb.FindFirst([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ClassNameProperty, "QTreeView")))
if (-not $tree) { "folder tree not found"; exit 1 }
function FindItem($root, $name) {
  $c = New-Object System.Windows.Automation.AndCondition(
    (New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::TreeItem)),
    (New-Object System.Windows.Automation.PropertyCondition($A::NameProperty, $name)))
  return $root.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $c)
}
if ($Folder -eq "__grid__") {
  # right-click an empty spot near the bottom-right of the asset grid (ThumbnailListView)
  $grid = $rb.FindFirst([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ClassNameProperty, "ThumbnailListView")))
  if (-not $grid) { "asset grid not found"; exit 1 }
  $f = $grid
} else {
$p = FindItem $tree $Parent
if (-not $p) { "parent '$Parent' not found"; exit 1 }
try { $p.GetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern).Expand(); $log.Add("expanded $Parent") } catch { $log.Add("expand $Parent failed: $_") }
Start-Sleep -Milliseconds 400
$f = FindItem $tree $Folder
if (-not $f) {
  $kids = $tree.FindAll([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::TreeItem)))
  $log.Add("folder '$Folder' not found; first items: " + (($kids | Select-Object -First 25 | ForEach-Object { $_.Current.Name }) -join ", "))
  $log; exit 1
}
try { $f.GetCurrentPattern([System.Windows.Automation.ScrollItemPattern]::Pattern).ScrollIntoView() } catch {}
try { $f.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Select(); $log.Add("selected $Folder") } catch { $log.Add("select failed: $_") }
}
Start-Sleep -Milliseconds 300
[W]::SetForegroundWindow([IntPtr]$rb.Current.NativeWindowHandle) | Out-Null
$r = $f.Current.BoundingRectangle
if ($Folder -eq "__grid__") { $x = [int]($r.Right - 25); $y = [int]($r.Bottom - 25) }
else { $x = [int]($r.X + [Math]::Min(40, $r.Width / 2)); $y = [int]($r.Y + $r.Height / 2) }
$log.Add("right-click at $x,$y")
[W]::SetCursorPos($x, $y) | Out-Null
[W]::mouse_event(0x0008, 0, 0, 0, [UIntPtr]::Zero); [W]::mouse_event(0x0010, 0, 0, 0, [UIntPtr]::Zero)
Start-Sleep -Milliseconds 900
$menus = $A::RootElement.FindAll([System.Windows.Automation.TreeScope]::Children, $pidCond) | Where-Object { $_.Current.ControlType -eq $CT::Menu -or $_.Current.ClassName -eq "QMenu" }
if (-not $menus) { $menus = $A::RootElement.FindAll([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.AndCondition($pidCond, (New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::Menu))))) }
foreach ($m in $menus) {
  $log.Add("MENU class=" + $m.Current.ClassName)
  foreach ($it in $m.FindAll([System.Windows.Automation.TreeScope]::Children, [System.Windows.Automation.Condition]::TrueCondition)) {
    $log.Add("  [" + $it.Current.ControlType.ProgrammaticName.Replace("ControlType.","") + "] '" + $it.Current.Name + "' enabled=" + $it.Current.IsEnabled)
  }
}
if (-not $menus) { $log.Add("no menu found after right-click") }
[W]::keybd_event(0x1B, 0, 0, [UIntPtr]::Zero); [W]::keybd_event(0x1B, 0, 2, [UIntPtr]::Zero)
$log.Add("sent Esc")
if ($Out) { $log | Set-Content -Encoding utf8 $Out }
$log
