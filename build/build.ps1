# Build trên Windows: powershell -ExecutionPolicy Bypass -File build\build.ps1
# Kết quả: dist\release\  (claude-agent.exe, claude-remote.mcpb, claude-remote-standalone.zip, remote-control.skill)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
python -m pip install -r requirements.txt pyinstaller
$common = @("--noconfirm", "--clean", "--onefile", "--paths", ".", "--collect-all", "uiautomation",
            "--hidden-import", "comtypes.stream", "--hidden-import", "comtypes.client")

python -m PyInstaller @common --noconsole --name claude-agent build\agent_entry.py
python -m PyInstaller @common --console --name claude-remote build\remote_entry.py

$cf = "dist\cloudflared.exe"
if (-not (Test-Path $cf)) {
  Invoke-WebRequest "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe" -OutFile $cf
}

$rel = "dist\release"; New-Item -ItemType Directory -Force $rel | Out-Null
Copy-Item dist\claude-agent.exe $rel

# .mcpb (Claude Desktop extension)
$m = "dist\mcpb"; Remove-Item -Recurse -Force $m -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force "$m\server" | Out-Null
Copy-Item build\mcpb\manifest.json $m
Copy-Item dist\claude-remote.exe, $cf "$m\server"
npx -y @anthropic-ai/mcpb validate "$m\manifest.json"
npx -y @anthropic-ai/mcpb pack $m "$rel\claude-remote.mcpb"

# bản không dùng mcpb: tự cấu hình claude_desktop_config.json
Compress-Archive -Force -Path dist\claude-remote.exe, $cf -DestinationPath "$rel\claude-remote-standalone.zip"

# skill
$s = "dist\skill\remote-control"; Remove-Item -Recurse -Force dist\skill -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force $s | Out-Null
Copy-Item -Recurse skill\* $s
Compress-Archive -Force -Path $s -DestinationPath "$rel\remote-control.zip"
Move-Item -Force "$rel\remote-control.zip" "$rel\remote-control.skill"
Get-ChildItem $rel
