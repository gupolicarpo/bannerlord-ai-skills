# Find the Edit (search box) inside an open Kit QMenu popup via the RAW UIA view; optionally set its text with ValuePattern.
# Usage: uia_popup_edit.ps1 [-Set "my_test_d"]
param([string]$Set = "")
Add-Type -AssemblyName UIAutomationClient; Add-Type -AssemblyName UIAutomationTypes
$A=[System.Windows.Automation.AutomationElement]; $TS=[System.Windows.Automation.TreeScope]
$proc = Get-Process -Name "Bannerlord","TaleWorlds.MountAndBlade.Launcher" -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "*Win64_Shipping_wEditor*" } | Select-Object -First 1
$pc = New-Object System.Windows.Automation.PropertyCondition($A::ProcessIdProperty, $proc.Id)
$menu = @($A::RootElement.FindAll($TS::Children, $pc)) | Where-Object { $_.Current.ClassName -eq "QMenu" } | Select-Object -First 1
if (-not $menu) { "no QMenu open"; exit 1 }
$rw = [System.Windows.Automation.TreeWalker]::RawViewWalker
function Walk($el, $d) { if ($d -gt 8) { return }; $c = $el.Current
  $v = ""; try { $v = $el.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).Current.Value } catch {}
  ("  " * $d) + "[" + $c.ControlType.ProgrammaticName.Replace("ControlType.","") + "] '" + $c.Name + "' class=" + $c.ClassName + " value='" + $v + "'"
  if ($Set -and $c.ClassName -eq "QLineEdit") { $el.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).SetValue($Set); "  -> set '$Set'" }
  $ch = $rw.GetFirstChild($el); while ($ch -ne $null) { Walk $ch ($d + 1); $ch = $rw.GetNextSibling($ch) } }
Walk $menu 0
