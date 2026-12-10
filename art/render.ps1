# Regenerates every package card icon: runs each art/*.py, then screenshots the HTML with headless Edge
# straight into the package overlay. Windows only. Usage: pwsh art/render.ps1
$ErrorActionPreference = "Stop"
$art = $PSScriptRoot
$repo = Split-Path $art -Parent
$edge = @("${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
          "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $edge) { throw "Microsoft Edge not found" }

# script -> icon path in the package (must match X-Icon-Path in that package's control file)
$icons = [ordered]@{
    "hello.py"           = "helloworld\overlay\usr\share\frc302-hello.png"
    "questnav_bridge.py" = "questnav-bridge\overlay\usr\share\frc302-questnav-bridge.png"
    "pi5_vcan.py"        = "pi5-vcan\overlay\usr\share\frc302-pi5-vcan.png"
    "terminal.py"        = "terminal\overlay\usr\share\frc302-terminal.png"
    "cv_tuner.py"        = "cv-tuner\overlay\usr\share\frc302-cv-tuner.png"
    "power.py"           = "power\overlay\usr\share\frc302-power.png"
    "spark_emu.py"       = "spark-emu\overlay\usr\share\frc302-spark-emu.png"
}
$edgeProfile = Join-Path ([IO.Path]::GetTempPath()) "frc302-icon-edge"
foreach ($script in $icons.Keys) {
    Push-Location $art
    try { python $script | Out-Null } finally { Pop-Location }
    $html = Join-Path $art ("out\" + ($script -replace '_', '-' -replace '\.py$', '.html'))
    $png = Join-Path $repo $icons[$script]
    New-Item -ItemType Directory -Force (Split-Path $png) | Out-Null
    $url = "file:///" + ($html -replace '\\', '/')
    Start-Process -FilePath $edge -Wait -NoNewWindow -ArgumentList @(
        "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
        "--window-size=845,480", "--user-data-dir=$edgeProfile", "--screenshot=$png", $url)
    Write-Host "rendered $png"
}
