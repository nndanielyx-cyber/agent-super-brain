# BrainHub Hub - Task Scheduler uninstaller. Stops the task and any live service process.
# Pure ASCII on purpose: Windows PowerShell 5.1 reads BOM-less UTF-8 as ANSI.
$ErrorActionPreference = 'SilentlyContinue'

$taskName = 'BrainHub Hub'

Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" | Where-Object {
    $_.CommandLine -like '*hub_service.py*'
} | ForEach-Object {
    Stop-Process -Id $_.ProcessId -Force
    Write-Output "stopped service pid $($_.ProcessId)"
}

Stop-ScheduledTask -TaskName $taskName
Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
Write-Output "BrainHub Hub task removed."
