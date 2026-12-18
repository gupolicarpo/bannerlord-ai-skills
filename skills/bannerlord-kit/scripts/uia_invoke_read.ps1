# Invoke ONE named button of a Kit window through UI Automation (no mouse, no focus steal), list any popup menu
# that opens, then close it with Esc posted to the menu window. Chooses nothing.
# Usage: powershell -NoProfile -File uia_invoke_read.ps1 -Button "Extras" [-Window "Resource Browser"]
param([Parameter(Mandatory=$true)][string]$Button, [string]$Window = "Resource Browser")
Add-Type -AssemblyName UIAutomationClient; Add-Type -AssemblyName UIAutomationTypes
Add-Type @"
using System; using System.Runtime.InteropServices;
public static class P { [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint m, IntPtr w, IntPtr l); }
"@
$A=[System.Windows.Automation.AutomationElement]; $CT=[System.Windows.Automation.ControlType]; $TS=[System.Windows.Automation.TreeScope]
$proc = Get-Process -Name "Bannerlord","TaleWorlds.MountAndBlade.Launcher" -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "*Win64_Shipping_wEditor*" } | Select-Object -First 1
if (-not $proc) { "Kit not running"; exit 1 }
$pc = New-Object System.Windows.Automation.PropertyCondition($A::ProcessIdProperty, $proc.Id)
$win = $null; foreach ($w in $A::RootElement.FindAll($TS::Children, $pc)) { if ($w.Current.Name -eq $Window) { $win = $w } }
if (-not $win) { "window '$Window' not found"; exit 1 }
$bc = New-Object System.Windows.Automation.AndCondition((New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::Button)), (New-Object System.Windows.Automation.PropertyCondition($A::NameProperty, $Button)))
$b = $win.FindFirst($TS::Descendants, $bc)
if (-not $b) { "button '$Button' not found"; exit 1 }
$before = @($A::RootElement.FindAll($TS::Children, $pc) | ForEach-Object { $_.Current.NativeWindowHandle })
# Invoke on a button that opens a QMenu blocks until the menu closes, so run it on a background runspace.
$rs = [runspacefactory]::CreateRunspace(); $rs.Open(); $ps = [powershell]::Create(); $ps.Runspace = $rs
$null = $ps.AddScript({ param($e) $e.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke() }).AddArgument($b)
$h = $ps.BeginInvoke()
Start-Sleep -Milliseconds 1200
$found = $false
foreach ($w in $A::RootElement.FindAll($TS::Children, $pc)) {
  if ($before -contains $w.Current.NativeWindowHandle) { continue }
  $found = $true
  "POPUP '" + $w.Current.Name + "' class=" + $w.Current.ClassName
  foreach ($it in $w.FindAll($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::MenuItem)))) {
    "  [MenuItem] '" + $it.Current.Name + "' enabled=" + $it.Current.IsEnabled
  }
  [P]::PostMessage([IntPtr]$w.Current.NativeWindowHandle, 0x0100, [IntPtr]0x1B, [IntPtr]0) | Out-Null   # WM_KEYDOWN Esc
  [P]::PostMessage([IntPtr]$w.Current.NativeWindowHandle, 0x0101, [IntPtr]0x1B, [IntPtr]0) | Out-Null   # WM_KEYUP Esc
  "  (Esc posted)"
}
if (-not $found) { "no new popup window after Invoke" }
$null = $h.AsyncWaitHandle.WaitOne(5000); $ps.Dispose(); $rs.Close()
