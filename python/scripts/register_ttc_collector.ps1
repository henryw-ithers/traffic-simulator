# Registers the daily Windows Task Scheduler entry for `traffic-sim collect-ttc`
# (ADR-0019): starts at 06:00 (or as soon as the PC is on after a missed
# start), the collector stops itself at 20:00. Run from python/:
#   powershell -File scripts\register_ttc_collector.ps1 -RawDir <data\raw>
param([Parameter(Mandatory)][string]$RawDir)
$python = Join-Path $PSScriptRoot "..\.venv\Scripts\pythonw.exe" | Resolve-Path
$action = New-ScheduledTaskAction -Execute $python `
    -Argument "-m traffic_sim collect-ttc --raw-dir `"$RawDir`"" `
    -WorkingDirectory (Resolve-Path (Join-Path $PSScriptRoot ".."))
$trigger = New-ScheduledTaskTrigger -Daily -At 06:00
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 22) `
    -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 5) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName "traffic-sim TTC 505 collector" -Force `
    -Description "ADR-0019: records route 505 positions 06:00-20:00 into $RawDir\ttc-gtfs-realtime" `
    -Action $action -Trigger $trigger -Settings $settings
