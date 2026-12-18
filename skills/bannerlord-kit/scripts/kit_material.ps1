# Set texture slots of a material in the Resource Browser's Material Inspector, then Save. Needs the Kit open with the
# Resource Browser showing the material's folder (kit_rb_goto.ps1). Uses UIA where Qt allows it and real mouse/keyboard
# only for the texture picker popup (its contents are not exposed to UIA). NOBODY may use the PC while it runs:
# every click/key is guarded (only over/into the Kit), and it aborts if another window takes the foreground.
#
# Usage: kit_material.ps1 -Material my_test_mat -Diffuse my_test_d [-Normal my_test_n] [-Specular my_test_s] [-Skinning] [-NoSave]
# -Skinning: REQUIRED for skinned meshes (mounts, creatures, clothing). Without the 'skinning' flag in the Vertex layout the
# game draws the mesh frozen in its rest pose (stiff on the map and in the inventory). The 'Skinning' label is an
# rqCheckBox in the Vertex layout. The grid is virtualized: filter the Resource Browser search by name first.
# Picking the Diffuse fills NormalMap/SpecularMap automatically when <base>_n / <base>_s exist (Kit behaviour);
# -Normal/-Specular are only set explicitly when the slot did not end up with that texture.
# The shader of a new material is already pbr_metallic. Rename a new_material first: grid right-click > Rename
# (kit_grid_menu_action.ps1 -Item Rename -OnItem new_material) + kit_type.ps1 -Text <name> -SelectAll -Enter.
param([Parameter(Mandatory=$true)][string]$Material, [Parameter(Mandatory=$true)][string]$Diffuse,
      [string]$Normal = "", [string]$Specular = "", [switch]$Skinning, [switch]$NoSave)
$S = $PSScriptRoot
Add-Type -AssemblyName UIAutomationClient; Add-Type -AssemblyName UIAutomationTypes
$A=[System.Windows.Automation.AutomationElement]; $CT=[System.Windows.Automation.ControlType]; $TS=[System.Windows.Automation.TreeScope]
$proc = Get-Process -Name "Bannerlord","TaleWorlds.MountAndBlade.Launcher" -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "*Win64_Shipping_wEditor*" } | Select-Object -First 1
if (-not $proc) { "Kit not running"; exit 1 }
$pc = New-Object System.Windows.Automation.PropertyCondition($A::ProcessIdProperty, $proc.Id)
function Tops { @($A::RootElement.FindAll($TS::Children, $pc)) }
function RB { Tops | Where-Object { $_.Current.Name -eq "Resource Browser" } | Select-Object -First 1 }
function ByClass($root, $cls) { @($root.FindAll($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ClassNameProperty, $cls)))) }
function Center($el) { $r = $el.Current.BoundingRectangle; return @([int]($r.X + $r.Width/2), [int]($r.Y + $r.Height/2)) }
function InspectorName { $e = (ByClass (RB) "rqLineEdit" | ForEach-Object { $_.FindFirst($TS::Children, (New-Object System.Windows.Automation.PropertyCondition($A::ClassNameProperty, "QLineEdit"))) } | Where-Object { -not $_.Current.IsEnabled } | Select-Object -First 1); if ($e) { $e.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).Current.Value } }
# slot widget -> its texture QToolButton
function SlotButton($slot) {
  foreach ($w in ByClass (RB) "rqTextureSearchandSelectWidget") {
    $lbl = $w.FindFirst($TS::Descendants, (New-Object System.Windows.Automation.AndCondition((New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::Text)), (New-Object System.Windows.Automation.PropertyCondition($A::NameProperty, $slot)))))
    if ($lbl) { return $w.FindFirst($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ClassNameProperty, "QToolButton"))) }
  }
}
function Front { & powershell -NoProfile -File "$S\kit_front.ps1" | Select-Object -Last 1 }

# 1. select the material in the grid so the inspector shows it
if ((InspectorName) -ne $Material) {
  $grid = ByClass (RB) "ThumbnailListView" | Select-Object -First 1
  $it = $grid.FindFirst($TS::Descendants, (New-Object System.Windows.Automation.AndCondition((New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::ListItem)), (New-Object System.Windows.Automation.PropertyCondition($A::NameProperty, $Material)))))
  if (-not $it) { "material '$Material' not in the grid (navigate with kit_rb_goto.ps1)"; exit 1 }
  try { $it.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Select() } catch {}
  Start-Sleep -Milliseconds 700
  if ((InspectorName) -ne $Material) { Front | Out-Null; $c = Center $it; & powershell -NoProfile -File "$S\kit_click.ps1" -X $c[0] -Y $c[1] | Out-Null; Start-Sleep -Milliseconds 900 }
  if ((InspectorName) -ne $Material) { "inspector shows '$(InspectorName)', not '$Material'"; exit 1 }
}
"inspector: $Material"

# 2. one slot: open picker (UIA Invoke), click its search box + type (guarded), click the 2nd row (1st is 'None')
function SetSlot($slot, $tex) {
  $b = SlotButton $slot; if (-not $b) { Write-Host "slot '$slot' not found"; return $false }
  if ($b.Current.Name -eq $tex) { Write-Host "$slot already $tex"; return $true }
  for ($try = 1; $try -le 3; $try++) {
    $f = Front; if ($f -ne "Kit in front") { Write-Host "  $f (try $try)"; Start-Sleep -Milliseconds 500; continue }
    $b = SlotButton $slot
    $b.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke() | Out-Null; Start-Sleep -Milliseconds 800
    $menu = Tops | Where-Object { $_.Current.ClassName -eq "QMenu" } | Select-Object -First 1
    if (-not $menu) { Write-Host "  picker did not open (try $try)"; continue }
    $m = $menu.Current.BoundingRectangle
    $out = & powershell -NoProfile -File "$S\kit_type.ps1" -Text $tex -SelectAll -NoActivate -DelayMs 120 -ClickX ([int]($m.X + $m.Width/2)) -ClickY ([int]($m.Y + 20))
    if ($out -notmatch "^typed") { Write-Host "  $out (try $try)"; continue }
    Start-Sleep -Milliseconds 1200
    # filtered list: row 1 'None' at +~70, row 2 = first match at +~140 (row height ~68 px, measured at 1920x1080)
    & powershell -NoProfile -File "$S\kit_click.ps1" -X ([int]($m.X + 122)) -Y ([int]($m.Y + 140)) | Out-Null
    Start-Sleep -Milliseconds 900
    $now = (SlotButton $slot).Current.Name
    if ($now -eq $tex) { Write-Host "$slot = $tex"; return $true }
    Write-Host "  $slot is '$now' after try $try"
  }
  return $false
}
if (-not (SetSlot "DiffuseMap" $Diffuse)) { "FAILED DiffuseMap"; exit 2 }
if ($Normal)   { if (-not (SetSlot "NormalMap" $Normal))     { "FAILED NormalMap"; exit 2 } }
if ($Specular) { if (-not (SetSlot "SpecularMap" $Specular)) { "FAILED SpecularMap"; exit 2 } }
foreach ($sl in "DiffuseMap","NormalMap","SpecularMap") { "  $sl -> " + (SlotButton $sl).Current.Name }

# 2b. Vertex layout: skinning
if ($Skinning) {
  $done = $false
  foreach ($g in ByClass (RB) "rqCheckBox") {
    $t = $g.FindFirst($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::Text)))
    if (-not $t -or $t.Current.Name -notmatch '(?i)skinning') { continue }
    $c = $g.FindFirst($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::CheckBox)))
    $tp = $c.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern); if ([int]$tp.Current.ToggleState -ne 1) { $tp.Toggle() }
    "  vertex layout $($t.Current.Name) = " + $tp.Current.ToggleState; $done = $true; break
  }
  if (-not $done) { "FAILED Skinning checkbox not found (mark Vertex layout > Skinning by hand)"; exit 2 }
}

# 3. save (UIA Invoke on the inspector's Save button)
if (-not $NoSave) {
  $save = (RB).FindFirst($TS::Descendants, (New-Object System.Windows.Automation.AndCondition((New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::Button)), (New-Object System.Windows.Automation.PropertyCondition($A::NameProperty, "Save")))))
  $save.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); "saved (check <module>/Assets/<folder>/${Material}_mtl.tpac mtime)"
}


