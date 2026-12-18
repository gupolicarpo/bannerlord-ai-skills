# Bring a Kit top-level window to the front without sending any input: UIA SetFocus, then restore/SetForegroundWindow.
# Reports which process owns the foreground afterwards. Usage: kit_front.ps1 [-Window "Resource Browser"]
param([string]$Window = "Resource Browser")
Add-Type -AssemblyName UIAutomationClient; Add-Type -AssemblyName UIAutomationTypes
Add-Type @"
using System; using System.Runtime.InteropServices;
public static class W {
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);
  [DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr h);
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint p);
}
"@
$A=[System.Windows.Automation.AutomationElement]; $TS=[System.Windows.Automation.TreeScope]
$proc = Get-Process -Name "Bannerlord","TaleWorlds.MountAndBlade.Launcher" -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "*Win64_Shipping_wEditor*" } | Select-Object -First 1
if (-not $proc) { "Kit not running"; exit 1 }
$pc = New-Object System.Windows.Automation.PropertyCondition($A::ProcessIdProperty, $proc.Id)
$win = @($A::RootElement.FindAll($TS::Children, $pc)) | Where-Object { $_.Current.Name -match $Window } | Select-Object -First 1
if (-not $win) { "window '$Window' not found"; exit 1 }
$h = [IntPtr]$win.Current.NativeWindowHandle
try { $win.SetFocus() } catch { "SetFocus failed: $($_.Exception.Message)" }
[W]::BringWindowToTop($h) | Out-Null; [W]::SetForegroundWindow($h) | Out-Null
Start-Sleep -Milliseconds 400
$fp = 0; [W]::GetWindowThreadProcessId([W]::GetForegroundWindow(), [ref]$fp) | Out-Null
if ($fp -eq $proc.Id) { "Kit in front" } else { "Kit NOT in front (foreground pid $fp)"; exit 2 }
