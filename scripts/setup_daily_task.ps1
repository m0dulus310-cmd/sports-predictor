<#
.SYNOPSIS
Create or update the Windows Task Scheduler job for Sportizzy's daily refresh.

Runs every day at 2:00 AM Nigeria time (W. Central Africa Standard Time, UTC+01:00)
and runs as soon as possible after a missed run (-StartWhenAvailable).
#>
param(
    [string]$TaskName = "SportizzyDailyRefresh",
    [string]$RunTime = "02:00",
    [switch]$Unregister
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$PythonExe = if (Test-Path $VenvPython) { $VenvPython } else { (Get-Command python).Source }
$ScriptPath = Join-Path $ProjectRoot "src\daily_refresh.py"

if ($Unregister) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Removed scheduled task '$TaskName'."
    exit 0
}

$tz = [System.TimeZoneInfo]::Local
Write-Host "Windows timezone: $($tz.DisplayName) (UTC$($tz.BaseUtcOffset))"

$Action = New-ScheduledTaskAction `
    -Execute $PythonExe `
    -Argument "`"$ScriptPath`"" `
    -WorkingDirectory $ProjectRoot

$Trigger = New-ScheduledTaskTrigger -Daily -At $RunTime

$Settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 20)

$Principal = New-ScheduledTaskPrincipal `
    -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) `
    -LogonType Interactive `
    -RunLevel Limited

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Principal $Principal `
    -Description "Sportizzy daily routine: update results & fixtures (<=90 API req/day), check/save picks, rebuild snapshot, and push to GitHub." `
    -Force | Out-Null

Write-Host "Scheduled task '$TaskName' registered successfully."
Get-ScheduledTask -TaskName $TaskName | Get-ScheduledTaskInfo | Format-List TaskName,NextRunTime,LastRunTime,LastTaskResult,NumberOfMissedRuns
