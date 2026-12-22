# Weekday idea search. Runs while signed in, catches up on missed starts, never wakes the PC.
$ErrorActionPreference = 'Stop'
$python = (Resolve-Path -LiteralPath "$PSScriptRoot\.venv\Scripts\pythonw.exe").Path
$action = New-ScheduledTaskAction -Execute $python -Argument '-m trading_research.futures.loop' -WorkingDirectory $PSScriptRoot
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday, Tuesday, Wednesday, Thursday, Friday -At '18:00'
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 2)
$principal = New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
$name = 'Trading Research - Futures idea search'
$existing = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
if ($existing -and ($existing.Actions.WorkingDirectory -ne $PSScriptRoot -or $existing.Actions.Arguments -ne $action.Arguments)) {
    throw "A different task already uses $name."
}
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description 'Ask Claude for up to three futures ideas per market and test them on stored history.' -Force
