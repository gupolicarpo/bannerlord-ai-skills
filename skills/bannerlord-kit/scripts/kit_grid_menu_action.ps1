# Right-click an empty spot of the Resource Browser asset grid, Invoke one menu item (optionally a submenu item), then
# dump the windows that appear. With -Cancel (default) it closes them with Esc/WM_CLOSE afterwards, choosing nothing else.
# Usage: kit_grid_menu_action.ps1 -Item "Import new asset" [-SubItem "Material"] [-Keep]
# -OnItem <asset name>: right-click that grid item instead of the empty area.
param([Parameter(Mandatory=$true)][string]$Item, [string]$SubItem = "", [switch]$Keep, [string]$OnItem = "")
$Cancel = -not $Keep
Add-Type -AssemblyName UIAutomationClient; Add-Type -AssemblyName UIAutomationTypes
Add-Type @"
using System; using System.Runtime.InteropServices;
public static class M {
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
  [DllImport("user32.dll")] public static extern void mouse_event(uint f, uint x, uint y, uint d, UIntPtr e);
  [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint m, IntPtr w, IntPtr l);
}
"@
$A=[System.Windows.Automation.AutomationElement]; $CT=[System.Windows.Automation.ControlType]; $TS=[System.Windows.Automation.TreeScope]
$proc = Get-Process -Name "Bannerlord","TaleWorlds.MountAndBlade.Launcher" -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "*Win64_Shipping_wEditor*" } | Select-Object -First 1
if (-not $proc) { "Kit not running"; exit 1 }
$pc = New-Object System.Windows.Automation.PropertyCondition($A::ProcessIdProperty, $proc.Id)
function Tops { @($A::RootElement.FindAll($TS::Children, $pc)) }
$rb = Tops | Where-Object { $_.Current.Name -eq "Resource Browser" } | Select-Object -First 1
if (-not $rb) { "Resource Browser not open"; exit 1 }
$grid = $rb.FindFirst($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ClassNameProperty, "ThumbnailListView")))
$r = $grid.Current.BoundingRectangle
$before = @(Tops | ForEach-Object { $_.Current.NativeWindowHandle })
[M]::SetForegroundWindow([IntPtr]$rb.Current.NativeWindowHandle) | Out-Null
$px = [int]($r.Right - 25); $py = [int]($r.Bottom - 25)
if ($OnItem) {
  $it = $grid.FindFirst($TS::Descendants, (New-Object System.Windows.Automation.AndCondition((New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::ListItem)), (New-Object System.Windows.Automation.PropertyCondition($A::NameProperty, $OnItem)))))
  if (-not $it) { "item '$OnItem' not in grid"; exit 1 }
  $q = $it.Current.BoundingRectangle; $px = [int]($q.X + $q.Width/2); $py = [int]($q.Y + $q.Height/2)
}
[M]::SetCursorPos($px, $py) | Out-Null
[M]::mouse_event(8,0,0,0,[UIntPtr]::Zero); [M]::mouse_event(16,0,0,0,[UIntPtr]::Zero)
Start-Sleep -Milliseconds 900
function FindMenuItem($name) {
  foreach ($w in Tops) { $mi = $w.FindFirst($TS::Descendants, (New-Object System.Windows.Automation.AndCondition((New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::MenuItem)), (New-Object System.Windows.Automation.PropertyCondition($A::NameProperty, $name))))); if ($mi) { return $mi } }
  return $null
}
function ClickEl($el) { $q = $el.Current.BoundingRectangle; [M]::SetCursorPos([int]($q.X + $q.Width/2), [int]($q.Y + $q.Height/2)) | Out-Null; [M]::mouse_event(2,0,0,0,[UIntPtr]::Zero); [M]::mouse_event(4,0,0,0,[UIntPtr]::Zero) }
$mi = FindMenuItem $Item
if (-not $mi) {
  "menu item '$Item' not found; menu: " + ((Tops | Where-Object { $_.Current.ClassName -eq "QMenu" } | ForEach-Object { $_.FindAll($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::MenuItem))) } | ForEach-Object { $_.Current.Name }) -join ", ")
  for ($k = 0; $k -lt 3; $k++) { foreach ($w in Tops) { if ($w.Current.ClassName -eq "QMenu") { $hm = [IntPtr]$w.Current.NativeWindowHandle; [M]::PostMessage($hm, 0x100, [IntPtr]0x1B, [IntPtr]0) | Out-Null; [M]::PostMessage($hm, 0x101, [IntPtr]0x1B, [IntPtr]0) | Out-Null } }; Start-Sleep -Milliseconds 400 }
  exit 1
}
if ($SubItem) {
  ClickEl $mi; Start-Sleep -Milliseconds 700
  $sub = FindMenuItem $SubItem
  if (-not $sub) {
    "submenu items: " + ((Tops | ForEach-Object { $_.FindAll($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::MenuItem))) } | ForEach-Object { $_.Current.Name }) -join ", ")
    for ($k = 0; $k -lt 3; $k++) { foreach ($w in Tops) { if ($w.Current.ClassName -eq "QMenu") { $hm = [IntPtr]$w.Current.NativeWindowHandle; [M]::PostMessage($hm, 0x100, [IntPtr]0x1B, [IntPtr]0) | Out-Null; [M]::PostMessage($hm, 0x101, [IntPtr]0x1B, [IntPtr]0) | Out-Null } }; Start-Sleep -Milliseconds 400 }
    exit 1
  }
  ClickEl $sub; "clicked $Item > $SubItem"
} else { ClickEl $mi; "clicked $Item" }
Start-Sleep -Milliseconds 2000
foreach ($w in Tops) {
  if ($before -contains $w.Current.NativeWindowHandle) { continue }
  "NEW WINDOW '" + $w.Current.Name + "' class=" + $w.Current.ClassName
  foreach ($e in $w.FindAll($TS::Descendants, [System.Windows.Automation.Condition]::TrueCondition)) {
    $c = $e.Current
    if ($c.Name -or $c.ControlType -eq $CT::Edit -or $c.ControlType -eq $CT::ComboBox -or $c.ControlType -eq $CT::CheckBox) {
      $v = ""; try { $v = $e.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).Current.Value } catch {}
      "  [" + $c.ControlType.ProgrammaticName.Replace("ControlType.","") + "] '" + $c.Name + "' class=" + $c.ClassName + " id=" + $c.AutomationId + $(if ($v) { " value='" + $v + "'" } else { "" })
    }
  }
  if ($Cancel) { [M]::PostMessage([IntPtr]$w.Current.NativeWindowHandle, 0x0010, [IntPtr]0, [IntPtr]0) | Out-Null; "  (WM_CLOSE sent)" }
}
