# Builds "MTS Pi Installer" for Windows in dist\ (not signed). One build, 64-bit x86: it runs on Intel and AMD
# computers and, through Windows' own emulation, on Arm ones (a native Arm build would need .NET installed by hand).
#   py -3.12 -m venv .venv ; .venv\Scripts\pip install pywebview pyinstaller
#   powershell -ExecutionPolicy Bypass -File build-win.ps1 [path-to-venv]
param([string]$Venv = ".venv")
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
& "$Venv\Scripts\pyinstaller.exe" --noconfirm --clean --windowed --name "MTS Pi Installer" `
    --icon art\icon.ico --add-data "mtspi_installer\ui;ui" --collect-submodules mtspi_installer run.py
$v = & "$Venv\Scripts\python.exe" -c "import mtspi_installer; print(mtspi_installer.__version__)"
$zip = "dist\MTS-Pi-Installer-$v-windows.zip"
if (Test-Path $zip) { Remove-Item $zip }
Compress-Archive -Path "dist\MTS Pi Installer" -DestinationPath $zip
Write-Output "built: dist\MTS Pi Installer\MTS Pi Installer.exe and $zip, version $v"
