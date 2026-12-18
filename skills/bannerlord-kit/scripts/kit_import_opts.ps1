# Import files into the CURRENT Resource Browser folder: grid right-click > "Import new asset" > Windows file dialog
# (opens in the matching AssetSources folder) > type the file names > Open > read the import options window.
# Default = dry run: read the options window and press Cancel. -Commit presses Import/Update.
# Usage: kit_import.ps1 -Files "my_test_d.png" [-Files "a.fbx","a_d.png"] [-Commit]
param([Parameter(Mandatory=$true)][string[]]$Files, [switch]$Commit, [string[]]$CheckOn = @(), [string[]]$CheckOff = @(), [int[]]$IdxOn = @(), [int[]]$IdxOff = @())
$DryRun = -not $Commit
Add-Type -AssemblyName UIAutomationClient; Add-Type -AssemblyName UIAutomationTypes
Add-Type @"
using System; using System.Runtime.InteropServices;
public static class M {
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
  [DllImport("user32.dll")] public static extern void mouse_event(uint f, uint x, uint y, uint d, UIntPtr e);
  [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint m, IntPtr w, IntPtr l);
}
public static class W32 {
  [DllImport("user32.dll")] public static extern IntPtr GetDlgItem(IntPtr h, int id);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern IntPtr FindWindowEx(IntPtr p, IntPtr a, string c, string w);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern IntPtr SendMessage(IntPtr h, uint m, IntPtr w, string l);
  [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint m, IntPtr w, IntPtr l);
}
"@
$A=[System.Windows.Automation.AutomationElement]; $CT=[System.Windows.Automation.ControlType]; $TS=[System.Windows.Automation.TreeScope]
$proc = Get-Process -Name "Bannerlord","TaleWorlds.MountAndBlade.Launcher" -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "*Win64_Shipping_wEditor*" } | Select-Object -First 1
if (-not $proc) { "Kit not running"; exit 1 }
$pc = New-Object System.Windows.Automation.PropertyCondition($A::ProcessIdProperty, $proc.Id)
function Tops { @($A::RootElement.FindAll($TS::Children, $pc)) }
function ClickEl($el) {
  $q = $el.Current.BoundingRectangle; $x = [int]($q.X + $q.Width/2); $y = [int]($q.Y + $q.Height/2)
  [M]::SetCursorPos($x - 3, $y) | Out-Null; Start-Sleep -Milliseconds 150   # hover first: QMenu highlights on move
  [M]::SetCursorPos($x, $y) | Out-Null; Start-Sleep -Milliseconds 250
  [M]::mouse_event(2,0,0,0,[UIntPtr]::Zero); Start-Sleep -Milliseconds 60; [M]::mouse_event(4,0,0,0,[UIntPtr]::Zero)
}
function Dump($w) {
  "WINDOW '" + $w.Current.Name + "' class=" + $w.Current.ClassName
  foreach ($e in $w.FindAll($TS::Descendants, [System.Windows.Automation.Condition]::TrueCondition)) {
    $c = $e.Current
    if ($c.Name -or $c.ControlType -eq $CT::Edit -or $c.ControlType -eq $CT::ComboBox -or $c.ControlType -eq $CT::CheckBox) {
      $v = ""; try { $v = $e.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).Current.Value } catch {}
      $t = ""; try { $t = $e.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern).Current.ToggleState } catch {}
      "  [" + $c.ControlType.ProgrammaticName.Replace("ControlType.","") + "] '" + $c.Name + "' class=" + $c.ClassName + " id=" + $c.AutomationId + $(if ($v) { " value='" + $v + "'" }) + $(if ($t -ne "") { " toggle=" + $t })
    }
  }
}
$dlg = Tops | Where-Object { $_.Current.ClassName -eq "#32770" } | Select-Object -First 1
$before = @(Tops | ForEach-Object { $_.Current.NativeWindowHandle } | Where-Object { -not $dlg -or $_ -ne $dlg.Current.NativeWindowHandle })
if (-not $dlg) {
$rb = Tops | Where-Object { $_.Current.Name -eq "Resource Browser" } | Select-Object -First 1
if (-not $rb) { "Resource Browser not open"; exit 1 }
$grid = $rb.FindFirst($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ClassNameProperty, "ThumbnailListView")))
$r = $grid.Current.BoundingRectangle
$before = @(Tops | ForEach-Object { $_.Current.NativeWindowHandle })
[M]::SetForegroundWindow([IntPtr]$rb.Current.NativeWindowHandle) | Out-Null
[M]::SetCursorPos([int]($r.Right - 25), [int]($r.Bottom - 25)) | Out-Null
[M]::mouse_event(8,0,0,0,[UIntPtr]::Zero); [M]::mouse_event(16,0,0,0,[UIntPtr]::Zero)
Start-Sleep -Milliseconds 900
$mc = New-Object System.Windows.Automation.AndCondition((New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::MenuItem)), (New-Object System.Windows.Automation.PropertyCondition($A::NameProperty, "Import new asset")))
$mi = $null; foreach ($w in Tops) { $x = $w.FindFirst($TS::Descendants, $mc); if ($x) { $mi = $x } }
if (-not $mi) { "menu item 'Import new asset' not found"; exit 1 }
"menu item at " + $mi.Current.BoundingRectangle
ClickEl $mi
# wait for the Windows file dialog (#32770)
$dlg = $null; for ($i = 0; $i -lt 20 -and -not $dlg; $i++) { Start-Sleep -Milliseconds 300; $dlg = Tops | Where-Object { $_.Current.ClassName -eq "#32770" } | Select-Object -First 1 }
if (-not $dlg) { "file dialog did not open"; exit 1 }
} else { "reusing the file dialog already open" }
"file dialog: " + ($dlg.FindFirst($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::AutomationIdProperty, "1001"))).Current.Name)
# The file-name box is a Win32 ComboBoxEx (id 1148) that UIA does not expose here: use WM_SETTEXT + BM_CLICK.
$h = [IntPtr]$dlg.Current.NativeWindowHandle
$combo = [W32]::GetDlgItem($h, 1148)
$edit = [W32]::FindWindowEx($combo, [IntPtr]::Zero, "ComboBox", $null); if ($edit -ne [IntPtr]::Zero) { $edit = [W32]::FindWindowEx($edit, [IntPtr]::Zero, "Edit", $null) } else { $edit = [W32]::FindWindowEx($combo, [IntPtr]::Zero, "Edit", $null) }
if ($edit -eq [IntPtr]::Zero) { "file name edit not found (combo=$combo)"; exit 1 }
$text = if ($Files.Count -eq 1) { $Files[0] } else { ($Files | ForEach-Object { '"' + $_ + '"' }) -join " " }
[W32]::SendMessage($edit, 0x000C, [IntPtr]::Zero, $text) | Out-Null   # WM_SETTEXT
"file name set: $text"
$ok = [W32]::GetDlgItem($h, 1)
[W32]::PostMessage($ok, 0x00F5, [IntPtr]::Zero, [IntPtr]::Zero) | Out-Null   # BM_CLICK on Open
"Open clicked"
Start-Sleep -Milliseconds 2500
$after = @(Tops)
foreach ($w in $after) {
  if ($before -contains $w.Current.NativeWindowHandle) { continue }
  Dump $w
  foreach ($pair in @(@($CheckOn, 1), @($CheckOff, 0))) {
    foreach ($nm in $pair[0]) {
      $cbx = $w.FindFirst($TS::Descendants, (New-Object System.Windows.Automation.AndCondition((New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::CheckBox)), (New-Object System.Windows.Automation.PropertyCondition($A::NameProperty, $nm)))))
      if (-not $cbx) { "  checkbox '$nm' NOT FOUND"; continue }
      $tp = $cbx.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern)
      if ([int]$tp.Current.ToggleState -ne $pair[1]) { $tp.Toggle(); Start-Sleep -Milliseconds 300 }
      "  checkbox '$nm' -> " + $tp.Current.ToggleState
    }
  }
  $boxes = @($w.FindAll($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::CheckBox))))
  foreach ($pair in @(@($IdxOn, 1), @($IdxOff, 0))) {
    foreach ($i in $pair[0]) {
      if ($i -ge $boxes.Count) { "  checkbox #$i NOT FOUND"; continue }
      $tp = $boxes[$i].GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern)
      if ([int]$tp.Current.ToggleState -ne $pair[1]) { $tp.Toggle(); Start-Sleep -Milliseconds 300 }
      "  checkbox #$i -> " + $tp.Current.ToggleState
    }
  }
  if (-not $DryRun) {
    $go = $w.FindFirst($TS::Descendants, (New-Object System.Windows.Automation.AndCondition((New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::Button)), (New-Object System.Windows.Automation.OrCondition((New-Object System.Windows.Automation.PropertyCondition($A::NameProperty, "Import")), (New-Object System.Windows.Automation.PropertyCondition($A::NameProperty, "Update")))))))
    if ($go) { $go.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); "  pressed '" + $go.Current.Name + "'"; Start-Sleep -Seconds 3 }
  }
  if ($DryRun) {
    # Qt dialogs ignore WM_CLOSE: press their Cancel button through UIA Invoke
    $cb = $w.FindFirst($TS::Descendants, (New-Object System.Windows.Automation.AndCondition((New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::Button)), (New-Object System.Windows.Automation.PropertyCondition($A::NameProperty, "Cancel")))))
    if ($cb) { $cb.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); "  (DryRun: Cancel pressed)" }
    else { [M]::PostMessage([IntPtr]$w.Current.NativeWindowHandle, 0x0010, [IntPtr]0, [IntPtr]0) | Out-Null; "  (DryRun: no Cancel button, WM_CLOSE sent)" }
    Start-Sleep -Milliseconds 800
  }
}
