<#
.SYNOPSIS
Create a Desktop shortcut (Scoutly.lnk) with the Scoutly icon to open the app in one double-click.
#>
$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$LauncherScript = Join-Path $ProjectRoot "scripts\launch_scoutly.ps1"
$IconPath = Join-Path $ProjectRoot "assets\scoutly.ico"
$DesktopDir = [Environment]::GetFolderPath("Desktop")
$ShortcutPath = Join-Path $DesktopDir "Scoutly.lnk"

$WshShell = New-Object -ComObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = "powershell.exe"
$Shortcut.Arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$LauncherScript`""
$Shortcut.WorkingDirectory = $ProjectRoot
if (Test-Path $IconPath) {
    $Shortcut.IconLocation = "$IconPath,0"
}
$Shortcut.Description = "Launch Scoutly — Honest picks. Tested accuracy."
$Shortcut.Save()

Write-Host "Shortcut created: $ShortcutPath"
