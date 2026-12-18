# Dump the Windows UI Automation tree of the Bannerlord Modding Kit (read-only, no clicks).
# Usage: powershell -NoProfile -File uia_dump.ps1 [-Depth 6] [-Filter "Resource"] [-Out path.txt]
param([int]$Depth = 6, [string]$Filter = "", [string]$Out = "", [string]$Window = "")
# Keep Depth small (3-4) on the whole editor: a deep walk of every Qt window is slow and drags the Kit.
# -Window "Resource Browser" restricts the walk to top-level windows whose title matches.
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$procs = Get-Process -Name "Bannerlord","TaleWorlds.MountAndBlade.Launcher" -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "*Win64_Shipping_wEditor*" }
if (-not $procs) { Write-Output "Kit not running"; exit 1 }
$root = [System.Windows.Automation.AutomationElement]::RootElement
$lines = New-Object System.Collections.Generic.List[string]
$walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
function Walk($el, $d) {
    if ($d -gt $Depth) { return }
    $c = $el.Current
    $name = $c.Name; if ($name.Length -gt 60) { $name = $name.Substring(0,60) }
    $line = ("  " * $d) + "[" + $c.ControlType.ProgrammaticName.Replace("ControlType.","") + "] '" + $name + "' class=" + $c.ClassName + " id=" + $c.AutomationId
    if ($Filter -eq "" -or $line -match $Filter) { $lines.Add($line) }
    $child = $walker.GetFirstChild($el)
    while ($child -ne $null) { Walk $child ($d + 1); $child = $walker.GetNextSibling($child) }
}
foreach ($p in $procs) {
    $cond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ProcessIdProperty, $p.Id)
    $wins = $root.FindAll([System.Windows.Automation.TreeScope]::Children, $cond)
    foreach ($w in $wins) { if ($Window -eq "" -or $w.Current.Name -match $Window) { Walk $w 0 } }
}
if ($Out) { $lines | Set-Content -Encoding utf8 $Out; Write-Output "$($lines.Count) lines -> $Out" } else { $lines }
