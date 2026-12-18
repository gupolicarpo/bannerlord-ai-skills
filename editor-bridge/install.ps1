# Build and install the Bannerlord Editor Bridge module. Run with the GAME AND THE MODDING KIT CLOSED.
# Usage: powershell -NoProfile -ExecutionPolicy Bypass -File install.ps1 [-HotReload]
#   -HotReload: the module loads the commands DLL from this folder's build output instead of its own copy, so
#               rebuilding bridge/commands while the Kit is open reloads the commands live (for people extending it).
param([switch]$HotReload)
$ErrorActionPreference = "Stop"
$game = if ($env:BANNERLORD_DIR) { $env:BANNERLORD_DIR } else { "C:\Program Files (x86)\Steam\steamapps\common\Mount & Blade II Bannerlord" }
if (-not (Test-Path "$game\bin\Win64_Shipping_wEditor")) { throw "Modding Kit not found in $game (set BANNERLORD_DIR)" }
$busy = Get-Process | Where-Object { $_.ProcessName -match 'Bannerlord|TaleWorlds' }
if ($busy) { throw "Close the game / Modding Kit first: $($busy.ProcessName -join ', ')" }
$here = $PSScriptRoot
dotnet build "$here\bridge\BLEditorBridge.csproj" -c Release -nologo -v q; if ($LASTEXITCODE) { throw "loader build failed" }
dotnet build "$here\bridge\commands\BLEditorBridge.Commands.csproj" -c Release -nologo -v q; if ($LASTEXITCODE) { throw "commands build failed" }
$cfg = "$here\Module\BLEditorBridge\bridge_commands_path.txt"
if ($HotReload) { Set-Content $cfg (Resolve-Path "$here\bridge\commands\bin\Release\netstandard2.0\BLEditorBridge.Commands.dll").Path }
else { Set-Content $cfg "" }
$dst = "$game\Modules\BLEditorBridge"
if (Test-Path $dst) { Remove-Item $dst -Recurse -Force }
Copy-Item "$here\Module\BLEditorBridge" $dst -Recurse
python -m pip install -q -r "$here\mcp_server\requirements.txt"
"Installed to $dst. Enable 'Bannerlord Editor Bridge' in the Modding Kit launcher (kit_launch.ps1 adds it automatically)."
