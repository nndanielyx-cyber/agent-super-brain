# BrainHub Hub - Windows Task Scheduler installer.
# Pure ASCII on purpose: Windows PowerShell 5.1 reads BOM-less UTF-8 as ANSI.
# Install:  powershell -NoProfile -ExecutionPolicy Bypass -File install-hub-service.ps1
# Uninstall: powershell -NoProfile -ExecutionPolicy Bypass -File uninstall-hub-service.ps1
$ErrorActionPreference = 'Stop'

$taskName = 'BrainHub Hub'
$pythonw = Join-Path $env:USERPROFILE '.workbuddy\binaries\python\versions\3.13.12\pythonw.exe'
$repo = Join-Path $env:USERPROFILE 'WorkBuddy\agent-super-brain'
$entry = Join-Path $repo 'scripts\hub_service.py'
$user = whoami

if (-not (Test-Path -LiteralPath $pythonw)) { throw "pythonw.exe not found: $pythonw" }
if (-not (Test-Path -LiteralPath $entry)) { throw "service entry not found: $entry" }

$action = New-ScheduledTaskAction -Execute $pythonw -Argument ('"' + $entry + '"') -WorkingDirectory $repo
$triggerLogon = New-ScheduledTaskTrigger -AtLogOn -User $user
$triggerRepeat = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) `
    -RepetitionInterval (New-TimeSpan -Minutes 1) `
    -RepetitionDuration ([TimeSpan]::FromDays(3650))
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries

Register-ScheduledTask -TaskName $taskName -Action $action `
    -Trigger @($triggerLogon, $triggerRepeat) -Principal $principal -Settings $settings `
    -Description 'BrainHub hub service: uvicorn hub.app:app on 127.0.0.1:8765 with persistent DB (~/.brainhub/hub.db). 1-min self-heal.' -Force | Out-Null

Start-ScheduledTask -TaskName $taskName
Get-ScheduledTask -TaskName $taskName | Select-Object TaskName, State, TaskPath | Format-Table -AutoSize
Get-ScheduledTaskInfo -TaskName $taskName | Select-Object LastRunTime, LastTaskResult, NextRunTime | Format-List
