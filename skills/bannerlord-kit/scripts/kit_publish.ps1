# Publish one module from the Kit to an EXTERNAL folder (File > Publish Module > Client), then wait for the result.
# Kit must be open in the editor (kit_launch.ps1). Nobody may use the PC while it runs (real mouse clicks).
# Usage: kit_publish.ps1 -Module MyModule -OutDir <folder outside the game> [-TimeoutMin 60]
# Prints RESULT=CRASH (with the Windows fault offset), RESULT=DONE or RESULT=TIMEOUT.
param([Parameter(Mandatory=$true)][string]$Module, [Parameter(Mandatory=$true)][string]$OutDir, [int]$TimeoutMin = 60, [switch]$FromPicker)
# -FromPicker: the folder picker is already open (resume after a failed run)
$ErrorActionPreference = "Stop"
$S = $PSScriptRoot
$game = if ($env:BANNERLORD_DIR) { $env:BANNERLORD_DIR } else { "C:\Program Files (x86)\Steam\steamapps\common\Mount & Blade II Bannerlord" }
if ($OutDir.TrimEnd('\') -like "$game*") { "OutDir is inside the game folder: refused"; exit 1 }
New-Item -ItemType Directory -Force $OutDir | Out-Null
Add-Type -AssemblyName UIAutomationClient; Add-Type -AssemblyName UIAutomationTypes
Add-Type @"
using System; using System.Runtime.InteropServices;
public static class PM { [DllImport("user32.dll")] public static extern bool SetCursorPos(int x,int y); }
"@
$A = [System.Windows.Automation.AutomationElement]; $TS = [System.Windows.Automation.TreeScope]
$proc = Get-Process Bannerlord -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "*Win64_Shipping_wEditor*" } | Select-Object -First 1
if (-not $proc) { "Kit is not open"; exit 1 }
$pidK = $proc.Id
function Find-Win([string]$rx, [int]$sec = 20) {
  $t0 = Get-Date
  while (((Get-Date) - $t0).TotalSeconds -lt $sec) {
    $w = @($A::RootElement.FindAll($TS::Children, [System.Windows.Automation.Condition]::TrueCondition)) |
      Where-Object { $_.Current.ProcessId -eq $pidK -and $_.Current.Name -match $rx } | Select-Object -First 1
    if ($w) { return $w }
    # the native folder picker (#32770) is a CHILD of the Edit Mode window, not a top-level one
    $m = @($A::RootElement.FindAll($TS::Children, [System.Windows.Automation.Condition]::TrueCondition)) |
      Where-Object { $_.Current.ProcessId -eq $pidK -and $_.Current.ClassName -eq "QEditWindow" } | Select-Object -First 1
    if ($m) { $w = @($m.FindAll($TS::Children, [System.Windows.Automation.Condition]::TrueCondition)) | Where-Object { $_.Current.Name -match $rx } | Select-Object -First 1; if ($w) { return $w } }
    Start-Sleep -Milliseconds 500
  }
  return $null
}
function Find-In($root, [string]$name, [string]$cls = "") {
  @($root.FindAll($TS::Descendants, [System.Windows.Automation.Condition]::TrueCondition)) |
    Where-Object { $_.Current.Name -eq $name -and ($cls -eq "" -or $_.Current.ClassName -eq $cls) } | Select-Object -First 1
}
function Click-El($el) {
  $r = $el.Current.BoundingRectangle; $x = [int]($r.X + $r.Width / 2); $y = [int]($r.Y + $r.Height / 2)
  & powershell -NoProfile -File "$S\kit_click.ps1" -X $x -Y $y | Out-Null
}
function Invoke-El($el) { $el.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke() }

if (-not $FromPicker) {
# 1) File > Publish Module (QMenuBar ignores UIA Expand: real clicks, with hover on the item first)
$main = Find-Win "^Edit Mode$" 5; if (-not $main) { "Edit Mode window not found"; exit 1 }
& powershell -NoProfile -File "$S\kit_front.ps1" -Window "Edit Mode" | Out-Null
$file = Find-In $main "File" "QAction"
$dlg = $null
for ($try = 1; $try -le 3 -and -not $dlg; $try++) {
  Click-El $file; Start-Sleep -Milliseconds 1500
  $menu = @($A::RootElement.FindAll($TS::Children, [System.Windows.Automation.Condition]::TrueCondition)) |
    Where-Object { $_.Current.ProcessId -eq $pidK -and $_.Current.ClassName -eq "QMenu" } | Select-Object -First 1
  $fr = $file.Current.BoundingRectangle
  # Publish Module sits 300 px below the File item in the 1.5.7 Kit menu (no UIA children on that QMenu)
  $px = [int]($fr.X + 70); $py = [int]($fr.Y + $fr.Height + 291)
  [PM]::SetCursorPos($px - 10, $py - 6) | Out-Null; Start-Sleep -Milliseconds 400
  [PM]::SetCursorPos($px, $py) | Out-Null; Start-Sleep -Milliseconds 600
  & powershell -NoProfile -File "$S\kit_click.ps1" -X $px -Y $py | Out-Null
  $dlg = Find-Win "^Publish Module$" 6
}
if (-not $dlg) { "Publish Module dialog did not open"; exit 1 }

# 2) module, Client on, shaders off
$combo = @($dlg.FindAll($TS::Descendants, [System.Windows.Automation.Condition]::TrueCondition)) | Where-Object { $_.Current.ClassName -eq "MyQComboBox" } | Select-Object -First 1
$cur = $combo.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).Current.Value
if ($cur -ne $Module) { "module in combo = '$cur', expected '$Module' (choosing it automatically is not implemented)"; exit 1 }
$boxes = @($dlg.FindAll($TS::Descendants, [System.Windows.Automation.Condition]::TrueCondition)) | Where-Object { $_.Current.ClassName -eq "QCheckBox" }
# order on screen: Compile Shaders, Client, Dedicated Server, Editor
$boxes = $boxes | Sort-Object { $_.Current.BoundingRectangle.Y }
function Toggle-State($b) { $b.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern).Current.ToggleState }
if ((Toggle-State $boxes[0]) -ne 'Off') { Click-El $boxes[0]; Start-Sleep -Milliseconds 500 }
if ((Toggle-State $boxes[1]) -ne 'On')  { Click-El $boxes[1]; Start-Sleep -Milliseconds 500 }
for ($i = 2; $i -lt $boxes.Count; $i++) { if ((Toggle-State $boxes[$i]) -ne 'Off') { Click-El $boxes[$i]; Start-Sleep -Milliseconds 500 } }
"shaders=$(Toggle-State $boxes[0]) client=$(Toggle-State $boxes[1])"
if ((Toggle-State $boxes[1]) -ne 'On') { "Client checkbox did not get checked"; exit 1 }
Click-El (Find-In $dlg "Publish" "QPushButton")

# 3) backup warning -> OK
$warn = Find-Win "IMPORTANT NOTE" 15; if (-not $warn) { "backup warning did not appear"; exit 1 }
Click-El (Find-In $warn "OK" "QPushButton")
}

# 4) native folder picker: set the Folder edit by ValuePattern, then Invoke "Select Folder"
$pick = Find-Win "Select Destination Folder" 30; if (-not $pick) { "folder picker did not appear"; exit 1 }
# Its controls show up as plain Panes in UIA (no patterns), so use Win32: Edit id 1152, "Select Folder" button id 1.
Add-Type @"
using System; using System.Runtime.InteropServices;
public static class W32 {
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern IntPtr SendMessage(IntPtr h, uint m, IntPtr w, string l);
  [DllImport("user32.dll")] public static extern IntPtr SendMessage(IntPtr h, uint m, IntPtr w, IntPtr l);
  [DllImport("user32.dll")] public static extern IntPtr GetDlgItem(IntPtr h, int id);
  [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint m, IntPtr w, IntPtr l);
}
"@
$hDlg = [IntPtr]$pick.Current.NativeWindowHandle
$hEdit = [W32]::GetDlgItem($hDlg, 1152); $hOk = [W32]::GetDlgItem($hDlg, 1)
if ($hEdit -eq [IntPtr]::Zero -or $hOk -eq [IntPtr]::Zero) { "Folder field/button not found"; exit 1 }
[W32]::SendMessage($hEdit, 0x000C, [IntPtr]::Zero, $OutDir) | Out-Null   # WM_SETTEXT
Start-Sleep -Milliseconds 500
[W32]::PostMessage($hOk, 0x00F5, [IntPtr]::Zero, [IntPtr]::Zero) | Out-Null  # BM_CLICK, posted so we do not block on the Kit
$t0 = Get-Date; "publish iniciado $t0 -> $OutDir"

# 5) wait: crash (process gone + WER event) or done (responsive again after Building package)
$log = "$env:ProgramData\Mount and Blade II Bannerlord\logs\rgl_log_$pidK.txt"
while (((Get-Date) - $t0).TotalMinutes -lt $TimeoutMin) {
  Start-Sleep 10
  $p = Get-Process -Id $pidK -ErrorAction SilentlyContinue
  if (-not $p) {
    $ev = Get-WinEvent -FilterHashtable @{LogName='Application'; Id=1000; StartTime=$t0} -ErrorAction SilentlyContinue | Where-Object { $_.Message -match 'Bannerlord' } | Select-Object -First 1
    $off = if ($ev) { [regex]::Match($ev.Message, 'Fault offset: (\S+)').Groups[1].Value; [regex]::Match($ev.Message, 'Faulting module name: ([^,]+)').Groups[1].Value } else { "sem evento" }
    "RESULT=CRASH apos $([int]((Get-Date)-$t0).TotalSeconds) s; $off"
    Get-Content $log -Tail 4; exit 0
  }
  if ($p.Responding -and ((Get-Date) - $t0).TotalSeconds -gt 60 -and (Get-ChildItem $OutDir -Recurse -File -ErrorAction SilentlyContinue | Select-Object -First 1)) {
    Start-Sleep 20; $p.Refresh()
    if ($p.Responding) { "RESULT=DONE apos $([int]((Get-Date)-$t0).TotalSeconds) s"; Get-Content $log -Tail 6; exit 0 }
  }
}
"RESULT=TIMEOUT"
