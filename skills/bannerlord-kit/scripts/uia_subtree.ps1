# Dump one subtree of the Kit's UIA tree (read-only), with value, enabled state, rectangle and supported patterns.
# Usage: uia_subtree.ps1 [-Window "Resource Browser"] [-Class rqWidgetBrowser] [-Depth 12]
# -Class picks the first descendant with that Qt class name as the root (default: the whole window).
param([string]$Window = "Resource Browser", [string]$Class = "", [int]$Depth = 12, [switch]$Rect)
Add-Type -AssemblyName UIAutomationClient; Add-Type -AssemblyName UIAutomationTypes
$A=[System.Windows.Automation.AutomationElement]; $TS=[System.Windows.Automation.TreeScope]
$proc = Get-Process -Name "Bannerlord","TaleWorlds.MountAndBlade.Launcher" -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "*Win64_Shipping_wEditor*" } | Select-Object -First 1
if (-not $proc) { "Kit not running"; exit 1 }
$pc = New-Object System.Windows.Automation.PropertyCondition($A::ProcessIdProperty, $proc.Id)
$win = @($A::RootElement.FindAll($TS::Children, $pc)) | Where-Object { $_.Current.Name -match $Window } | Select-Object -First 1
if (-not $win) { "window '$Window' not found"; exit 1 }
$root = $win
if ($Class) { $root = $win.FindFirst($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ClassNameProperty, $Class))); if (-not $root) { "class '$Class' not found"; exit 1 } }
$walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
function Walk($el, $d) {
  if ($d -gt $Depth) { return }
  $c = $el.Current
  $v = ""; try { $v = $el.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).Current.Value } catch {}
  $pats = ($el.GetSupportedPatterns() | ForEach-Object { $_.ProgrammaticName.Replace("PatternIdentifiers.Pattern","") }) -join ","
  $line = ("  " * $d) + "[" + $c.ControlType.ProgrammaticName.Replace("ControlType.","") + "] '" + $c.Name + "' class=" + $c.ClassName
  if ($v) { $line += " value='" + $v + "'" }
  if (-not $c.IsEnabled) { $line += " DISABLED" }
  if ($pats) { $line += " {" + $pats + "}" }
  if ($Rect) { $r = $c.BoundingRectangle; $line += " @" + [int]$r.X + "," + [int]$r.Y + " " + [int]$r.Width + "x" + [int]$r.Height }
  $line
  $ch = $walker.GetFirstChild($el)
  while ($ch -ne $null) { Walk $ch ($d + 1); $ch = $walker.GetNextSibling($ch) }
}
Walk $root 0
