# Build a single-file Windows executable: dist\artnet_tester.exe
# Usage (from the repository root):  powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

uv sync --group build
uv run --group build pyinstaller `
    --noconfirm --clean --onefile --windowed `
    --name artnet_tester `
    --paths src `
    --distpath dist --workpath build --specpath build `
    scripts/exe_entry.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed ($LASTEXITCODE)" }
Write-Host "Built: $(Resolve-Path dist\artnet_tester.exe)"
