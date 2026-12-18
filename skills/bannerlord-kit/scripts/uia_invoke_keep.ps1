# Invoke one named button in a Kit window (UIA, no mouse) and dump every NEW top-level window it opens, leaving them open.
# Usage: uia_invoke_keep.ps1 -Button "None" [-Index 0] [-Window "Resource Browser"] [-Depth 8]
param([Parameter(Mandatory=$true)][string]$Button, [int]$Index = 0, [string]$Window = "Resource Browser", [int]$Depth = 8)
Add-Type -AssemblyName UIAutomationClient; Add-Type -AssemblyName UIAutomationTypes
$A=[System.Windows.Automation.AutomationElement]; $CT=[System.Windows.Automation.ControlType]; $TS=[System.Windows.Automation.TreeScope]
$proc = Get-Process -Name "Bannerlord","TaleWorlds.MountAndBlade.Launcher" -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "*Win64_Shipping_wEditor*" } | Select-Object -First 1
if (-not $proc) { "Kit not running"; exit 1 }
$pc = New-Object System.Windows.Automation.PropertyCondition($A::ProcessIdProperty, $proc.Id)
function Tops { @($A::RootElement.FindAll($TS::Children, $pc)) }
$win = Tops | Where-Object { $_.Current.Name -match $Window } | Select-Object -First 1
$bs = @($win.FindAll($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::NameProperty, $Button))))
if ($bs.Count -le $Index) { "button '$Button' #$Index not found (found $($bs.Count))"; exit 1 }
$before = @(Tops | ForEach-Object { $_.Current.NativeWindowHandle })
$bs[$Index].GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
Start-Sleep -Milliseconds 1200
$walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
function Walk($el, $d) {
  if ($d -gt $Depth) { return }
  $c = $el.Current; $v = ""; try { $v = $el.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).Current.Value } catch {}
  $r = $c.BoundingRectangle; $rs = ""; try { $rs = " @" + [int]$r.X + "," + [int]$r.Y + " " + [int]$r.Width + "x" + [int]$r.Height } catch {}
  ("  " * $d) + "[" + $c.ControlType.ProgrammaticName.Replace("ControlType.","") + "] '" + $c.Name + "' class=" + $c.ClassName + $(if ($v) { " value='$v'" } else { "" }) + $rs
  $ch = $walker.GetFirstChild($el); while ($ch -ne $null) { Walk $ch ($d + 1); $ch = $walker.GetNextSibling($ch) }
}
foreach ($w in Tops) { if ($before -notcontains $w.Current.NativeWindowHandle) { "NEW hwnd=" + $w.Current.NativeWindowHandle; Walk $w 0 } }
