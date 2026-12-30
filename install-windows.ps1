# gpuos for Windows: one-time setup for the current user (no admin rights needed).
#   * a Python environment in .venv with PySide6, Qt WebEngine, pyte and psutil
#   * "gpuos" in the Start menu and on the desktop
#   * the `gx` command (assistant) for Command Prompt / PowerShell
#
# Run it from the gpuos folder:  right-click install-windows.ps1 -> "Run with PowerShell"
# or in PowerShell:              powershell -ExecutionPolicy Bypass -File .\install-windows.ps1
# Remove it again:               powershell -ExecutionPolicy Bypass -File .\install-windows.ps1 -Uninstall

param([switch]$Uninstall)
$ErrorActionPreference = "Stop"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$StartMenu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\gpuos.lnk"
$Desktop = Join-Path ([Environment]::GetFolderPath("Desktop")) "gpuos.lnk"
$BinDir = Join-Path $env:LOCALAPPDATA "gpuos\bin"

if ($Uninstall) {
    Remove-Item -Force -ErrorAction SilentlyContinue $StartMenu, $Desktop, (Join-Path $BinDir "gx.cmd")
    Write-Host "Removed the gpuos shortcuts and the gx command."
    Write-Host "Your settings stay in $env:APPDATA\gpuos; delete that folder and .venv to remove everything."
    exit 0
}

# ---- Python 3.11-3.13 (PySide6 6.8 has Windows wheels for these) ----
$py = $null
foreach ($v in "3.12", "3.13", "3.11") {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        & py "-$v" -c "import sys" 2>$null
        if ($LASTEXITCODE -eq 0) { $py = @("py", "-$v"); break }
    }
}
if (-not $py -and (Get-Command python -ErrorAction SilentlyContinue)) {
    $ver = & python -c "import sys; print('%d.%d' % sys.version_info[:2])"
    if ($ver -in "3.11", "3.12", "3.13") { $py = @("python") }
}
if (-not $py) {
    Write-Host "Python 3.12 is needed. Install it from https://www.python.org/downloads/windows/"
    Write-Host "(tick 'Add python.exe to PATH'), or run:  winget install Python.Python.3.12"
    exit 1
}
Write-Host "Using Python: $($py -join ' ')"

# ---- NVIDIA driver check (not required to install, but gpuos reads the GPU through nvidia-smi) ----
if (-not (Get-Command nvidia-smi -ErrorAction SilentlyContinue)) {
    Write-Warning "nvidia-smi wasn't found: the GPU panels will stay empty until the NVIDIA driver is installed."
}

# ---- Python environment ----
$venv = Join-Path $Here ".venv"
$vpy = Join-Path $venv "Scripts\python.exe"
if (-not (Test-Path $vpy)) {
    $exe = $py[0]; $rest = @($py | Select-Object -Skip 1)
    & $exe @rest -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw "Couldn't create the Python environment in $venv" }
}
& $vpy -m pip install -q --upgrade pip
& $vpy -m pip install -q -r (Join-Path $Here "requirements.txt") -r (Join-Path $Here "requirements-windows.txt")
if ($LASTEXITCODE -ne 0) { throw "pip install failed (see the messages above)" }

# ---- icon (.ico made from shell\gpuos.svg with Qt; shortcuts can't use SVG) ----
$ico = Join-Path $env:LOCALAPPDATA "gpuos\gpuos.ico"
New-Item -ItemType Directory -Force -Path (Split-Path $ico) | Out-Null
$svg = Join-Path $Here "shell\gpuos.svg"
& $vpy -c "import sys; from PySide6.QtGui import QGuiApplication, QIcon; a = QGuiApplication(['x', '-platform', 'offscreen']); QIcon(sys.argv[1]).pixmap(256, 256).save(sys.argv[2])" $svg $ico 2>$null

# ---- shortcuts ----
$pyw = Join-Path $venv "Scripts\pythonw.exe"
$shellPy = Join-Path $Here "shell\gpuos_shell.py"
$wsh = New-Object -ComObject WScript.Shell
foreach ($lnk in $StartMenu, $Desktop) {
    $s = $wsh.CreateShortcut($lnk)
    $s.TargetPath = $pyw
    $s.Arguments = "`"$shellPy`""
    $s.WorkingDirectory = $Here
    $s.Description = "gpuos: full-screen gaming shell"
    if (Test-Path $ico) { $s.IconLocation = $ico }
    $s.Save()
}

# ---- gx command ----
New-Item -ItemType Directory -Force -Path $BinDir | Out-Null
$gx = Join-Path $Here "assistant\gx.py"
Set-Content -Encoding ASCII -Path (Join-Path $BinDir "gx.cmd") -Value "@`"$vpy`" `"$gx`" %*"
$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
if (-not (($userPath -split ";") -contains $BinDir)) {
    [Environment]::SetEnvironmentVariable("Path", (($userPath.TrimEnd(";"), $BinDir) -join ";").TrimStart(";"), "User")
    Write-Host "Added $BinDir to your PATH (open a new terminal to use gx)."
}

Write-Host ""
Write-Host "Done. Start gpuos from the Start menu or the desktop (or double-click gpuos.cmd)."
Write-Host "gx assistant: put your key from https://build.nvidia.com in $env:APPDATA\gpuos\nvidia_api_key"
Write-Host "Press Alt+F4 or the power button (top right) to close gpuos."
