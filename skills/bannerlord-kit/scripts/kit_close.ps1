# Ask the Kit to close (WM_CLOSE to the main 'Edit Mode' window) and list the windows that appear (confirmation dialogs).
# The "Closing / Do you want to save your changes?" box is about the open SCENE. -Answer No (default) closes without
# saving the scene; -Answer Save saves it; -Answer "" only lists the box. The process exits ~30 s later.
# Usage: kit_close.ps1 [-Answer No] [-Screenshot out.png]
param([string]$Answer = "No", [string]$Screenshot = "")
Add-Type -AssemblyName UIAutomationClient; Add-Type -AssemblyName UIAutomationTypes
Add-Type '[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern bool PostMessage(System.IntPtr h, uint m, System.IntPtr w, System.IntPtr l);' -Name P -Namespace W
$A=[System.Windows.Automation.AutomationElement]; $TS=[System.Windows.Automation.TreeScope]
$proc = Get-Process -Name "Bannerlord","TaleWorlds.MountAndBlade.Launcher" -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "*Win64_Shipping_wEditor*" } | Select-Object -First 1
if (-not $proc) { "Kit not running"; exit 0 }
$pc = New-Object System.Windows.Automation.PropertyCondition($A::ProcessIdProperty, $proc.Id)
function Tops { @($A::RootElement.FindAll($TS::Children, $pc)) }
$ed = Tops | Where-Object { $_.Current.ClassName -eq "QEditWindow" } | Select-Object -First 1
$before = @(Tops | ForEach-Object { $_.Current.NativeWindowHandle })
[W.P]::PostMessage([IntPtr]$ed.Current.NativeWindowHandle, 0x0010, [IntPtr]0, [IntPtr]0) | Out-Null; "WM_CLOSE sent"
Start-Sleep -Seconds 3
if ($proc.HasExited) { "Kit exited"; exit 0 }
foreach ($w in Tops) { if ($before -notcontains $w.Current.NativeWindowHandle) { $r = $w.Current.BoundingRectangle
  "NEW '" + $w.Current.Name + "' class=" + $w.Current.ClassName + " @" + [int]$r.X + "," + [int]$r.Y + " " + [int]$r.Width + "x" + [int]$r.Height
  foreach ($e in $w.FindAll($TS::Descendants, [System.Windows.Automation.Condition]::TrueCondition)) { "  [" + $e.Current.ControlType.ProgrammaticName.Replace("ControlType.","") + "] '" + $e.Current.Name + "' class=" + $e.Current.ClassName }
  if ($Screenshot) { & powershell -NoProfile -File "$PSScriptRoot\kit_shot.ps1" -Out $Screenshot -X ([int]$r.X) -Y ([int]$r.Y) -W ([int]$r.Width) -H ([int]$r.Height) } } }
$box = Tops | Where-Object { $_.Current.Name -eq "Closing" } | Select-Object -First 1
if ($box -and $Answer) { $b = $box.FindFirst($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::NameProperty, $Answer)))
  $b.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); "answered '$Answer'"
  for ($i = 0; $i -lt 40 -and -not $proc.HasExited; $i++) { Start-Sleep -Seconds 2; $proc.Refresh() }
  if ($proc.HasExited) { "Kit exited" } else { "Kit still running after 80 s" } }
