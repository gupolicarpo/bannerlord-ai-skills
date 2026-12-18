# Fill an Animation clip in the Resource Browser's "Animation clip inspector" from a JSON of settings, then Save.
# The clip must already exist and be selected (Create > Animation clip, Rename). NOBODY may use the PC while it runs.
# JSON keys (all optional except source): source (skeleton animation name), duration, source1, source2, param1..3,
# priority, blend_in, blend_out, step_points [x,y,z,w], sound_code, voice_code, blends_with_action, continue_to_action,
# facial_animation_id, combat_parameter_id, left_hand_pose, right_hand_pose, flags [names], do_not_interpolate (bool).
# Usage: kit_clip.ps1 -Clip my_horse_canterfast -Json clip.json [-NoSave] [-ReadOnly]
param([Parameter(Mandatory=$true)][string]$Clip, [string]$Json = "", [switch]$NoSave, [switch]$ReadOnly)
$S = $PSScriptRoot
Add-Type -AssemblyName UIAutomationClient; Add-Type -AssemblyName UIAutomationTypes
$A=[System.Windows.Automation.AutomationElement]; $CT=[System.Windows.Automation.ControlType]; $TS=[System.Windows.Automation.TreeScope]
$proc = Get-Process -Name "Bannerlord","TaleWorlds.MountAndBlade.Launcher" -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "*Win64_Shipping_wEditor*" } | Select-Object -First 1
if (-not $proc) { "Kit not running"; exit 1 }
$pc = New-Object System.Windows.Automation.PropertyCondition($A::ProcessIdProperty, $proc.Id)
function Tops { @($A::RootElement.FindAll($TS::Children, $pc)) }
function RB { Tops | Where-Object { $_.Current.Name -eq "Resource Browser" } | Select-Object -First 1 }
function ByClass($root, $cls) { @($root.FindAll($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ClassNameProperty, $cls)))) }
function Front { & powershell -NoProfile -File "$S\kit_front.ps1" | Select-Object -Last 1 }
function TextChild($g, $name) { $g.FindFirst($TS::Descendants, (New-Object System.Windows.Automation.AndCondition((New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::Text)), (New-Object System.Windows.Automation.PropertyCondition($A::NameProperty, $name))))) }
# label -> the QLineEdit inside the same rq* group
function EditFor($label, [string[]]$classes = @("rqSpinBox","rqLineEdit")) {
  foreach ($cls in $classes) { foreach ($g in ByClass (RB) $cls) { if (TextChild $g $label) { return $g.FindFirst($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ClassNameProperty, "QLineEdit"))) } } }
}
function GetVal($e) { try { $e.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).Current.Value } catch { "?" } }
function SetVal($label, $value) {
  $e = EditFor $label; if (-not $e) { Write-Host "  '$label' NOT FOUND"; return }
  $v = [string]$value
  try { $e.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).SetValue($v) } catch { Write-Host "  '$label' SetValue failed: $_"; return }
  try { $e.SetFocus() } catch {}
  Write-Host ("  {0} = {1} (now '{2}')" -f $label, $v, (GetVal $e))
}
function CheckFor($label) {
  foreach ($g in ByClass (RB) "rqCheckBox") { if (TextChild $g $label) { return $g.FindFirst($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::CheckBox))) } }
}
if ($ReadOnly) {
  foreach ($l in "Duration","Source 1","Source 2","Param 1","Param 2","Param 3","Priority","Blend in period","Blend out period","Sound code","Voice code") { $e = EditFor $l; "  $l = " + $(if ($e) { GetVal $e } else { "NOT FOUND" }) }
  foreach ($g in ByClass (RB) "rqCheckBox") { $t = $g.FindFirst($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::Text))); $c = $g.FindFirst($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::CheckBox))); if ($t -and $c) { $st = ""; try { $st = $c.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern).Current.ToggleState } catch {}; "  [flag] " + $t.Current.Name + " = $st" } }
  exit 0
}
$cfg = Get-Content $Json -Raw | ConvertFrom-Json
# 1. animation source via the picker (same flow as kit_material.ps1)
function SourceButton { foreach ($w in ByClass (RB) "rqSkeletonAnimSearchandSelectWidget") { if (TextChild $w "Animation source") { return $w.FindFirst($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ClassNameProperty, "QToolButton"))) } } }
if ($cfg.source) {
  $ok = $false
  for ($try = 1; $try -le 3 -and -not $ok; $try++) {
    $b = SourceButton; if (-not $b) { "Animation source widget NOT FOUND"; exit 2 }
    if ($b.Current.Name -eq $cfg.source) { $ok = $true; break }
    $f = Front; if ($f -ne "Kit in front") { Start-Sleep -Milliseconds 500; continue }
    $b.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke() | Out-Null; Start-Sleep -Milliseconds 900
    $menu = Tops | Where-Object { $_.Current.ClassName -eq "QMenu" } | Select-Object -First 1
    if (-not $menu) { "  picker did not open (try $try)"; continue }
    $m = $menu.Current.BoundingRectangle
    $out = & powershell -NoProfile -File "$S\kit_type.ps1" -Text $cfg.source -SelectAll -NoActivate -DelayMs 60 -ClickX ([int]($m.X + $m.Width/2)) -ClickY ([int]($m.Y + 20))
    Start-Sleep -Milliseconds 1500
    & powershell -NoProfile -File "$S\kit_click.ps1" -X ([int]($m.X + 122)) -Y ([int]($m.Y + 140)) | Out-Null
    Start-Sleep -Milliseconds 1000
    $now = (SourceButton).Current.Name; "  source after try ${try}: '$now'"
    if ($now -eq $cfg.source) { $ok = $true }
  }
  if (-not $ok) { "FAILED source"; exit 2 }
}
# 2. numbers and strings
$map = [ordered]@{ duration="Duration"; source1="Source 1"; source2="Source 2"; param1="Param 1"; param2="Param 2"; param3="Param 3"; priority="Priority";
  blend_in="Blend in period"; blend_out="Blend out period"; sound_code="Sound code"; voice_code="Voice code"; blends_with_action="Blends with action";
  continue_to_action="Continue to action"; facial_animation_id="Facial animation id"; combat_parameter_id="Combat parameter id"; left_hand_pose="Left hand pose"; right_hand_pose="Right hand pose" }
foreach ($k in $map.Keys) { if ($cfg.PSObject.Properties.Name -contains $k -and $null -ne $cfg.$k -and ("$($cfg.$k)" -ne "" -or $k -in "sound_code","voice_code")) { SetVal $map[$k] $cfg.$k } }  # sound/voice vazios limpam o campo
# 3. step points: the 4 spin boxes of the "Step points" group (X,Y,Z,W)
if ($cfg.step_points) {
  $lbl = (RB).FindFirst($TS::Descendants, (New-Object System.Windows.Automation.AndCondition((New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::Text)), (New-Object System.Windows.Automation.PropertyCondition($A::NameProperty, "Step points")))))
  if ($lbl) {
    $ly = $lbl.Current.BoundingRectangle.Y + $lbl.Current.BoundingRectangle.Height/2; $lx = $lbl.Current.BoundingRectangle.X
    $eds = @(ByClass (RB) "QLineEdit" | Where-Object { $r = $_.Current.BoundingRectangle; [Math]::Abs(($r.Y + $r.Height/2) - $ly) -lt 8 -and $r.X -gt $lx -and $r.X -lt ($lx + 400) } | Sort-Object { $_.Current.BoundingRectangle.X })
    for ($i = 0; $i -lt [Math]::Min(4, $eds.Count); $i++) { try { $eds[$i].GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).SetValue(([double]$cfg.step_points[$i]).ToString('0.00', [Globalization.CultureInfo]::InvariantCulture)) } catch {} }  # box takes max 2 decimals, rejects more silently
    "  step points (" + $eds.Count + " boxes) = " + (($eds | Select-Object -First 4 | ForEach-Object { GetVal $_ }) -join ",")
  } else { "  step points label NOT FOUND" }
}
# 4. flags
foreach ($fl in @($cfg.flags)) { if (-not $fl) { continue }; $c = CheckFor $fl; if (-not $c) { "  flag '$fl' NOT FOUND"; continue }
  $tp = $c.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern); if ([int]$tp.Current.ToggleState -ne 1) { $tp.Toggle() }; "  flag $fl = " + $tp.Current.ToggleState }
# clear flag boxes (snake_case labels) that are on but not in the JSON: a new clip can come with stray flags
$want = @($cfg.flags | Where-Object { $_ })
foreach ($g in ByClass (RB) "rqCheckBox") { $t = $g.FindFirst($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::Text))); $c = $g.FindFirst($TS::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::CheckBox)))
  if (-not $t -or -not $c) { continue }; $nm = $t.Current.Name; if ($nm -cnotmatch '^[a-z0-9]+(_[a-z0-9]+)*$' -or $want -contains $nm) { continue }
  $tp = $c.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern); if ([int]$tp.Current.ToggleState -eq 1) { $tp.Toggle(); "  flag $nm cleared" } }
if ($cfg.do_not_interpolate) { $c = CheckFor "Do not interpolate"; if ($c) { $tp = $c.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern); if ([int]$tp.Current.ToggleState -ne 1) { $tp.Toggle() } } }
# 5. save
if (-not $NoSave) {
  $save = (RB).FindFirst($TS::Descendants, (New-Object System.Windows.Automation.AndCondition((New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $CT::Button)), (New-Object System.Windows.Automation.PropertyCondition($A::NameProperty, "Save")))))
  $save.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); "saved $Clip"
}


