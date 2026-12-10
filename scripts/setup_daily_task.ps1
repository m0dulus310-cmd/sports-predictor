<#
.SYNOPSIS
Create or update the Windows Task Scheduler jobs for Sportizzy's daily refresh & Telegram messages.

Schedules:
1. SportizzyDailyRefresh  -> Daily at 08:00 AM Nigeria time (WAT, UTC+01:00):
   downloads fixtures/results (<=90 req/day), saves picks, sends morning Telegram picks,
   updates snapshot, and pushes to GitHub.
2. SportizzyEveningTelegram -> Daily at 10:30 PM (22:30) Nigeria time (WAT, UTC+01:00):
   checks finished results, sends evening Telegram recap, updates snapshot, and pushes.

Both use -StartWhenAvailable so a missed run executes as soon as possible.
#>
param(
    [string]$TaskName = "SportizzyDailyRefresh",
    [string]$RunTime = "08:00",
    [string]$EveningTaskName = "SportizzyEveningTelegram",
    [string]$EveningRunTime = "22:30",
    [switch]$Unregister
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$PythonExe = if (Test-Path $VenvPython) { $VenvPython } else { (Get-Command python).Source }
$ScriptPath = Join-Path $ProjectRoot "src\daily_refresh.py"

if ($Unregister) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $EveningTaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Removed scheduled tasks '$TaskName' and '$EveningTaskName'."
    exit 0
}

$tz = [System.TimeZoneInfo]::Local
Write-Host "Windows timezone: $($tz.DisplayName) (UTC$($tz.BaseUtcOffset))"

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

$MorningAction = New-ScheduledTaskAction `
    -Execute $PythonExe `
    -Argument "`"$ScriptPath`" --telegram morning" `
    -WorkingDirectory $ProjectRoot

$MorningTrigger = New-ScheduledTaskTrigger -Daily -At $RunTime

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $MorningAction `
    -Trigger $MorningTrigger `
    -Settings $Settings `
    -Principal $Principal `
    -Description "Sportizzy 8:00 AM WAT daily routine: update results & fixtures (<=90 API req/day), check/save picks, send morning Telegram picks, rebuild snapshot, and push to GitHub." `
    -Force | Out-Null

$EveningAction = New-ScheduledTaskAction `
    -Execute $PythonExe `
    -Argument "`"$ScriptPath`" --telegram evening" `
    -WorkingDirectory $ProjectRoot

$EveningTrigger = New-ScheduledTaskTrigger -Daily -At $EveningRunTime

Register-ScheduledTask `
    -TaskName $EveningTaskName `
    -Action $EveningAction `
    -Trigger $EveningTrigger `
    -Settings $Settings `
    -Principal $Principal `
    -Description "Sportizzy 10:30 PM WAT evening routine: check finished results, send evening Telegram recap, rebuild snapshot, and push to GitHub." `
    -Force | Out-Null

Write-Host "Scheduled tasks '$TaskName' ($RunTime) and '$EveningTaskName' ($EveningRunTime) registered successfully."
Get-ScheduledTask | Where-Object TaskName -in @($TaskName, $EveningTaskName) | Get-ScheduledTaskInfo | Format-List TaskName,NextRunTime,LastRunTime,LastTaskResult,NumberOfMissedRuns
