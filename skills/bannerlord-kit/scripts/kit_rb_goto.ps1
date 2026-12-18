# Navigate the Resource Browser to Modules/<Module>[/<Sub>...]: Invoke the "Modules/" breadcrumb (no mouse), then
# double-click each folder item in the asset grid by its UIA rectangle. Prints the grid items at the end.
# Usage: powershell -NoProfile -File kit_rb_goto.ps1 -Path "MyModule"   (or "MyModule/Assets/my_folder")
param([Parameter(Mandatory=$true)][string]$Path)
Add-Type -AssemblyName UIAutomationClient; Add-Type -AssemblyName UIAutomationTypes
Add-Type @"
using System; using System.Runtime.InteropServices;
public static class M {
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
  [DllImport("user32.dll")] public static extern void mouse_event(uint f, uint x, uint y, uint d, UIntPtr e);
}
"@
$A=[System.Windows.Automation.AutomationElement]; $CT=[System.Windows.Automation.ControlType]; $TS=[System.Windows.Automation.TreeScope]
$proc = Get-Process -Name "Bannerlord","TaleWorlds.MountAndBlade.Launcher" -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "*Win64_Shipping_wEditor*" } | Select-Object -First 1
if (-not $proc) { "Kit not running"; exit 1 }
$pc = New-Object System.Windows.Automation.PropertyCondition($A::ProcessIdProperty, $proc.Id)
function RB { foreach ($w in $A::RootElement.FindAll($TS::Children, $pc)) { if ($w.Current.Name -eq "Resource Browser") { return $w } }; return $null }
$rb = RB; if (-not $rb) { "Resource Browser not open"; exit 1 }
$bc = New-Object System.Windows.Automation.AndCondition((New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::Button)), (New-Object System.Windows.Automation.PropertyCondition($A::NameProperty, "Modules/")))
$b = $rb.FindFirst($TS::Descendants, $bc); if (-not $b) { "breadcrumb Modules/ not found"; exit 1 }
$b.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); "invoked Modules/"
Start-Sleep -Milliseconds 800
foreach ($part in $Path.Split("/")) {
  $ic = New-Object System.Windows.Automation.AndCondition((New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::ListItem)), (New-Object System.Windows.Automation.PropertyCondition($A::NameProperty, $part)))
  # the grid refreshes slowly on big modules: poll up to ~15 s
  for ($w = 0; $w -lt 30; $w++) {
    $rb = RB
    $grid = $rb.FindFirst($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ClassNameProperty, "ThumbnailListView")))
    $it = $grid.FindFirst($TS::Descendants, $ic)
    if ($it) { break }
    Start-Sleep -Milliseconds 500
  }
  if (-not $it) { "folder '$part' not visible in grid; items: " + (($grid.FindAll($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::ListItem))) | Select-Object -First 40 | ForEach-Object { $_.Current.Name }) -join ", "); exit 1 }
  try { $it.GetCurrentPattern([System.Windows.Automation.ScrollItemPattern]::Pattern).ScrollIntoView() } catch {}
  $r = $it.Current.BoundingRectangle; $x = [int]($r.X + $r.Width/2); $y = [int]($r.Y + $r.Height/2)
  [M]::SetForegroundWindow([IntPtr]$rb.Current.NativeWindowHandle) | Out-Null
  [M]::SetCursorPos($x, $y) | Out-Null
  [M]::mouse_event(2,0,0,0,[UIntPtr]::Zero); [M]::mouse_event(4,0,0,0,[UIntPtr]::Zero)
  Start-Sleep -Milliseconds 90
  [M]::mouse_event(2,0,0,0,[UIntPtr]::Zero); [M]::mouse_event(4,0,0,0,[UIntPtr]::Zero)
  "double-clicked '$part' at $x,$y"
  Start-Sleep -Milliseconds 1200
}
$rb = RB
$grid = $rb.FindFirst($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ClassNameProperty, "ThumbnailListView")))
"grid now: " + (($grid.FindAll($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::ListItem))) | Select-Object -First 40 | ForEach-Object { $_.Current.Name }) -join ", ")
