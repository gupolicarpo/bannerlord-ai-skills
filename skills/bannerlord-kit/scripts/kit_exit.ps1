# Close the Kit through its own File menu (UIA expand + Invoke, no mouse). Lists the File menu items; with -Do it invokes
# the exit item and dumps any confirmation window. Usage: kit_exit.ps1 [-Do] [-Item "Exit"]
param([switch]$Do, [string]$Item = "Exit")
Add-Type -AssemblyName UIAutomationClient; Add-Type -AssemblyName UIAutomationTypes
$A=[System.Windows.Automation.AutomationElement]; $CT=[System.Windows.Automation.ControlType]; $TS=[System.Windows.Automation.TreeScope]
$proc = Get-Process -Name "Bannerlord","TaleWorlds.MountAndBlade.Launcher" -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "*Win64_Shipping_wEditor*" } | Select-Object -First 1
if (-not $proc) { "Kit not running"; exit 0 }
$pc = New-Object System.Windows.Automation.PropertyCondition($A::ProcessIdProperty, $proc.Id)
function Tops { @($A::RootElement.FindAll($TS::Children, $pc)) }
$ed = Tops | Where-Object { $_.Current.ClassName -eq "QEditWindow" } | Select-Object -First 1
$bar = $ed.FindFirst($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ClassNameProperty, "QMenuBar")))
"menubar: " + (($bar.FindAll($TS::Children, [System.Windows.Automation.Condition]::TrueCondition) | ForEach-Object { $_.Current.Name }) -join " | ")
$file = $bar.FindFirst($TS::Children, (New-Object System.Windows.Automation.PropertyCondition($A::NameProperty, "File")))
try { $file.GetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern).Expand() } catch { $file.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke() }
Start-Sleep -Milliseconds 800
$menu = Tops | Where-Object { $_.Current.ClassName -eq "QMenu" } | Select-Object -First 1
if (-not $menu) { "tops: " + ((Tops | ForEach-Object { $_.Current.ClassName + ":" + $_.Current.Name }) -join ", "); $menu = $file }
$items = @($menu.FindAll($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::MenuItem))))
"File menu: " + (($items | ForEach-Object { $_.Current.Name }) -join " | ")
$ex = $items | Where-Object { $_.Current.Name -match "^$Item" } | Select-Object -First 1
if (-not $Do -or -not $ex) { Add-Type '[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern bool PostMessage(System.IntPtr h, uint m, System.IntPtr w, System.IntPtr l);' -Name P -Namespace W; [W.P]::PostMessage([IntPtr]$menu.Current.NativeWindowHandle, 0x100, [IntPtr]0x1B, [IntPtr]0) | Out-Null; "closed menu"; exit 0 }
$before = @(Tops | ForEach-Object { $_.Current.NativeWindowHandle })
$ex.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); "invoked '$($ex.Current.Name)'"
Start-Sleep -Milliseconds 2500
foreach ($w in Tops) { if ($before -notcontains $w.Current.NativeWindowHandle) { "NEW '" + $w.Current.Name + "' class=" + $w.Current.ClassName
  foreach ($e in $w.FindAll($TS::Descendants, [System.Windows.Automation.Condition]::TrueCondition)) { if ($e.Current.Name) { "  [" + $e.Current.ControlType.ProgrammaticName.Replace("ControlType.","") + "] '" + $e.Current.Name + "'" } } } }
