# Open the Bannerlord Modding Kit straight into the scene editor, with no launcher screen and no human click.
# 1) bin\Win64_Shipping_wEditor\Bannerlord.exe "/singleplayer _MODULES_*...*_MODULES_" (the args the launcher would pass)
# 2) wait for the main menu (rgl_log line "TopScreen: GauntletInitialScreen")
# 3) bring the game window to the front and press Ctrl+E (MBInitialScreenBase.OnFrameTick: Ctrl+E = OnEditModeEnterPress)
# 4) confirm edit mode through the bundled editor bridge (editor-bridge/ in this plugin) when the BLEditorBridge module is
#    installed: it is added to the module list and its "ping" must report "edit_mode": true. BL_EDITOR_BRIDGE overrides
#    the helper script. Without the bridge the script only sends Ctrl+E and tells you to check on screen.
# NOTE: "/editor_only" is NOT a way in: it loads resources and quits.
# Usage: powershell -NoProfile -File kit_launch.ps1 [-Modules "Native*SandBoxCore*Sandbox*StoryMode*CustomBattle*<BL_MODULE>"]
param(
  [string]$Modules = "Native*SandBoxCore*Sandbox*StoryMode*CustomBattle*$env:BL_MODULE",
  [int]$TimeoutSec = 900,   # a big module set can take 5+ min to reach the menu
  [switch]$Attach           # Kit already running at the main menu: only send Ctrl+E and wait for edit mode
)
$gameDir = if ($env:BANNERLORD_DIR) { $env:BANNERLORD_DIR } else { "C:\Program Files (x86)\Steam\steamapps\common\Mount & Blade II Bannerlord" }
$bin = "$gameDir\bin\Win64_Shipping_wEditor"
$logs = "$env:ProgramData\Mount and Blade II Bannerlord\logs"
$bridgeModule = Test-Path "$gameDir\Modules\BLEditorBridge\SubModule.xml"
$bundled = Join-Path $PSScriptRoot "..\..\..\editor-bridge\mcp_server\mcp_call.py"
$bridge = if ($env:BL_EDITOR_BRIDGE) { $env:BL_EDITOR_BRIDGE } elseif ($bridgeModule -and (Test-Path $bundled)) { (Resolve-Path $bundled).Path } else { $null }
if ($bridgeModule -and $Modules -notmatch 'BLEditorBridge') { $Modules = "$Modules*BLEditorBridge" }
Add-Type @"
using System; using System.Runtime.InteropServices;
public static class K {
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint p);
  [DllImport("user32.dll")] public static extern void keybd_event(byte vk, byte sc, uint f, UIntPtr e);
}
"@
$running = Get-Process | Where-Object { $_.Path -like "*Win64_Shipping_wEditor*" -and $_.ProcessName -ne "Watchdog" } | Select-Object -First 1
if ($Attach) { if (-not $running) { "nothing open to -Attach to"; exit 1 }; $p = $running }
elseif ($running) { "Editor Kit/game already open (use -Attach)"; exit 1 }
else {
$p = Start-Process -FilePath "$bin\Bannerlord.exe" -WorkingDirectory $bin -ArgumentList "/singleplayer /suppress_message_boxes _MODULES_*$Modules*_MODULES_" -PassThru
# /suppress_message_boxes: without it the launch asserts ("Always Ignore?" boxes) wait for a human click.
"started pid $($p.Id)"
}
$log = Join-Path $logs ("rgl_log_" + $p.Id + ".txt")
$t0 = Get-Date
while (-not ((Test-Path $log) -and (Select-String -Path $log -Pattern "GauntletInitialScreen::HandleResume|TopScreen: GauntletInitialScreen" -Quiet))) {
  if ($p.HasExited) { "process exited before the menu"; exit 1 }
  if (((Get-Date) - $t0).TotalSeconds -gt $TimeoutSec) { "timeout waiting for the menu"; exit 1 }
  Start-Sleep -Seconds 2
}
"main menu after $([int]((Get-Date) - $t0).TotalSeconds) s"
Start-Sleep -Seconds 3
for ($try = 1; $try -le 5; $try++) {
  $p.Refresh()
  [K]::ShowWindow($p.MainWindowHandle, 9) | Out-Null
  [K]::SetForegroundWindow($p.MainWindowHandle) | Out-Null
  Start-Sleep -Milliseconds 500
  # safety: Ctrl+E only into the game window (synthetic keys would otherwise go to whatever window is in front)
  $fg = 0; [K]::GetWindowThreadProcessId([K]::GetForegroundWindow(), [ref]$fg) | Out-Null
  if ($fg -ne $p.Id) { "attempt ${try}: the game is not in the foreground (pid $fg); Ctrl+E NOT sent"; Start-Sleep -Seconds 5; continue }
  # the engine reads physical scancodes: send them (LCtrl 0x1D, E 0x12), scancode-only flag 0x8
  [K]::keybd_event(0xA2, 0x1D, 0x8, [UIntPtr]::Zero)      # LCtrl down
  Start-Sleep -Milliseconds 150
  [K]::keybd_event(0x45, 0x12, 0x8, [UIntPtr]::Zero)      # E down
  Start-Sleep -Milliseconds 150
  [K]::keybd_event(0x45, 0x12, 0xA, [UIntPtr]::Zero)      # E up (IsKeyReleased)
  Start-Sleep -Milliseconds 150
  [K]::keybd_event(0xA2, 0x1D, 0xA, [UIntPtr]::Zero)      # LCtrl up
  if (-not $bridge) { "Ctrl+E sent (attempt $try); no editor bridge configured, check on screen that the editor opened"; exit 0 }
  for ($w = 0; $w -lt 20; $w++) {
    Start-Sleep -Seconds 3
    $out = (& python $bridge ping 2>$null) -join "`n"
    if ($out -match '"edit_mode": true') { "editor open (attempt $try)"; exit 0 }
  }
}
"Ctrl+E sent but the bridge does not report edit_mode"
exit 1
