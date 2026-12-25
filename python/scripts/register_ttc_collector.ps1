# Registers the daily Windows Task Scheduler entry for `traffic-sim collect-ttc`
# (ADR-0019 amendment 1): starts at 00:00 (or as soon as the PC is on after a
# missed start); the collector stops itself at midnight, and a run still going
# when the next day's starts is stopped. Run from python/:
#   powershell -File scripts\register_ttc_collector.ps1 -RawDir <data\raw>
param([Parameter(Mandatory)][string]$RawDir)
$python = Join-Path $PSScriptRoot "..\.venv\Scripts\pythonw.exe" | Resolve-Path
$action = New-ScheduledTaskAction -Execute $python `
    -Argument "-m traffic_sim collect-ttc --raw-dir `"$RawDir`"" `
    -WorkingDirectory (Resolve-Path (Join-Path $PSScriptRoot ".."))
$trigger = New-ScheduledTaskTrigger -Daily -At 00:00
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 26) `
    -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 5) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName "traffic-sim TTC 505 collector" -Force `
    -Description "ADR-0019: records route 505 positions all day into $RawDir\ttc-gtfs-realtime" `
    -Action $action -Trigger $trigger -Settings $settings
# The cmdlets can't set "stop the existing instance"; the Task Scheduler COM
# API can (TASK_INSTANCES_STOP_EXISTING = 3, update = 4, interactive token = 3).
$service = New-Object -ComObject Schedule.Service
$service.Connect()
$folder = $service.GetFolder("\")
$definition = $folder.GetTask("traffic-sim TTC 505 collector").Definition
$definition.Settings.MultipleInstances = 3
$folder.RegisterTaskDefinition("traffic-sim TTC 505 collector", $definition, 4, $null, $null, 3) | Out-Null
