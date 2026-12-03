param(
    [switch]$AddToStartup
)

$ErrorActionPreference = "Stop"
$widgetDir = Split-Path -Parent $MyInvocation.MyCommand.Path

function Resolve-PythonW {
    $venvPy = Join-Path $widgetDir ".venv\Scripts\pythonw.exe"
    if (Test-Path $venvPy) { return $venvPy }

    $cmd = Get-Command pythonw.exe -ErrorAction SilentlyContinue |
        Where-Object { $_.Source -notlike "*WindowsApps*" } |
        Select-Object -First 1
    if ($cmd) { return $cmd.Source }

    $pyBase = Join-Path $env:LOCALAPPDATA "Programs\Python"
    if (Test-Path $pyBase) {
        $found = Get-ChildItem -Path $pyBase -Directory -Filter "Python3*" |
            Sort-Object Name -Descending |
            ForEach-Object { Join-Path $_.FullName "pythonw.exe" } |
            Where-Object { Test-Path $_ } |
            Select-Object -First 1
        if ($found) { return $found }
    }

    return "pyw.exe"
}

$pythonw = Resolve-PythonW
$pyExe = $pythonw -replace "pythonw\.exe$", "python.exe"
$ico = Join-Path $env:LOCALAPPDATA "gemini-token-monitor\app_icon.ico"
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $ico) | Out-Null

try {
    & $pyExe -c "from gemini_monitor.win32_utils import create_tray_icon_file; from pathlib import Path; create_tray_icon_file(Path(r'$ico'))"
} catch {
    $ico = Join-Path $env:TEMP "gemini_token_widget.ico"
}

$wsh = New-Object -ComObject WScript.Shell

function New-WidgetShortcut([string]$ShortcutPath) {
    $sc = $wsh.CreateShortcut($ShortcutPath)
    $sc.TargetPath = $pythonw
    $sc.Arguments = "`"$widgetDir\main.py`""
    $sc.WorkingDirectory = $widgetDir
    $sc.Description = "Real-time Gemini Model Token Usage Monitor"
    if (Test-Path $ico) {
        $sc.IconLocation = $ico
    }
    $sc.Save()
    Write-Host "Created shortcut: $ShortcutPath"
}

$desktopShortcut = Join-Path ([Environment]::GetFolderPath("Desktop")) "Gemini Token Monitor.lnk"
New-WidgetShortcut $desktopShortcut

if ($AddToStartup) {
    $startupShortcut = Join-Path ([Environment]::GetFolderPath("Startup")) "Gemini Token Monitor.lnk"
    New-WidgetShortcut $startupShortcut
}
