param([string]$Python = 'python')
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    & $Python -m unittest discover -s tests -v
    if ($LASTEXITCODE) { throw 'Tests failed' }
    & $Python -m PyInstaller --clean --noconfirm --noupx --onefile --name ScreenSwitch.Engine src/engine.py
    if ($LASTEXITCODE) { throw 'Engine build failed' }
    $csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    $source = Join-Path $PSScriptRoot 'src\ScreenSwitch.cs'
    $output = Join-Path $PSScriptRoot 'dist\ScreenSwitch.exe'
    & $csc /nologo /codepage:65001 /platform:x64 /target:winexe "/out:$output" /r:System.Windows.Forms.dll /r:System.Drawing.dll $source
    if ($LASTEXITCODE) { throw 'UI build failed' }
    Get-Item dist/ScreenSwitch.exe, dist/ScreenSwitch.Engine.exe | Select-Object Name, Length
} finally { Pop-Location }
