[CmdletBinding()]
param(
    [string]$Python = (Join-Path $PSScriptRoot ".venv\Scripts\python.exe")
)

$ErrorActionPreference = "Stop"
$ProjectRoot = $PSScriptRoot
$DistPath = Join-Path $ProjectRoot "dist"
$BuildPath = Join-Path $ProjectRoot "build"
$SpecPath = Join-Path $BuildPath "spec"

if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw "64-bit Python not found: $Python"
}
& $Python -c "import struct; assert struct.calcsize('P') == 8, 'Polar build requires 64-bit Python'; import PyInstaller, bleak, polar_python"
if ($LASTEXITCODE -ne 0) {
    throw "Install requirements first: & '$Python' -m pip install -r requirements.txt"
}

New-Item -ItemType Directory -Force -Path $DistPath, $SpecPath | Out-Null

$prefixes = @(& $Python -c "import sys; print(sys.prefix); print(sys.base_prefix)") | Select-Object -Unique
$tcl = $null
$tk = $null
foreach ($prefix in $prefixes) {
    foreach ($pair in @(
        @((Join-Path $prefix "tcl\tcl8.6"), (Join-Path $prefix "tcl\tk8.6")),
        @((Join-Path $prefix "Library\lib\tcl8.6"), (Join-Path $prefix "Library\lib\tk8.6"))
    )) {
        if ((Test-Path -LiteralPath $pair[0] -PathType Container) -and
            (Test-Path -LiteralPath $pair[1] -PathType Container)) {
            $tcl = $pair[0]
            $tk = $pair[1]
            break
        }
    }
    if ($tcl) { break }
}
if (-not $tcl) { throw "Could not locate Tcl/Tk libraries for $Python" }

$common = @(
    "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile",
    "--paths", $ProjectRoot, "--specpath", $SpecPath
)

& $Python @common `
    "--name", "Polar_GUI", "--windowed", `
    "--distpath", $DistPath, "--workpath", (Join-Path $BuildPath "work_gui"), `
    "--hidden-import", "GUI_script.polar.polar_gui", `
    "--collect-all", "polar_python", "--collect-submodules", "bleak", "--collect-submodules", "winrt", `
    "--add-data", "$tcl;_tcl_data", "--add-data", "$tk;_tk_data", `
    (Join-Path $ProjectRoot "packaging\standalone_gui_launcher.py")
if ($LASTEXITCODE -ne 0) { throw "Failed to build Polar_GUI.exe" }
Write-Host "Build complete: $DistPath\Polar_GUI.exe"
