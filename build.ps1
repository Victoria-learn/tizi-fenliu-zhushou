param([string]$Python = "python")
$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $true
$build = Join-Path ([IO.Path]::GetTempPath()) "sparkle-app-router-build"
New-Item -ItemType Directory -Path $build -Force | Out-Null
Push-Location $PSScriptRoot
try {
    $options = @(
        '--noconfirm', '--onefile', '--windowed', '--noupx',
        '--name', '应用分流台', '--icon', 'app.ico', '--add-data', 'art;art',
        '--hidden-import', 'glcontext.wgl', '--hidden-import', 'win32timezone',
        '--workpath', "$build\work", '--specpath', $PSScriptRoot, '--distpath', $build
    )
    & $Python -m PyInstaller @options app.py
    Copy-Item -LiteralPath "$build\应用分流台.exe" -Destination "$PSScriptRoot\应用分流台.exe" -Force
} finally {
    Pop-Location
}
