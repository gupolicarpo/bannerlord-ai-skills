# Screenshot a screen region (default: the Resource Browser window) to a PNG. Read-only.
# Usage: kit_shot.ps1 -Out shot.png [-Window "Resource Browser"] [-X 0 -Y 0 -W 800 -H 600]
param([Parameter(Mandatory=$true)][string]$Out, [string]$Window = "Resource Browser", [int]$X = -1, [int]$Y = 0, [int]$W = 0, [int]$H = 0)
Add-Type -AssemblyName System.Drawing; Add-Type -AssemblyName UIAutomationClient; Add-Type -AssemblyName UIAutomationTypes
if ($X -lt 0) {
  $A=[System.Windows.Automation.AutomationElement]; $TS=[System.Windows.Automation.TreeScope]
  $proc = Get-Process -Name "Bannerlord","TaleWorlds.MountAndBlade.Launcher" -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "*Win64_Shipping_wEditor*" } | Select-Object -First 1
  $pc = New-Object System.Windows.Automation.PropertyCondition($A::ProcessIdProperty, $proc.Id)
  $win = @($A::RootElement.FindAll($TS::Children, $pc)) | Where-Object { $_.Current.Name -match $Window } | Select-Object -First 1
  $r = $win.Current.BoundingRectangle; $X = [int]$r.X; $Y = [int]$r.Y; $W = [int]$r.Width; $H = [int]$r.Height
}
$bmp = New-Object System.Drawing.Bitmap($W, $H)
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.CopyFromScreen($X, $Y, 0, 0, $bmp.Size)
$bmp.Save($Out, [System.Drawing.Imaging.ImageFormat]::Png); $g.Dispose(); $bmp.Dispose()
"saved $Out ($X,$Y ${W}x$H)"
