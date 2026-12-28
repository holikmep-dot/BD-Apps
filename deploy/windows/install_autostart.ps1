# Run ONCE in PowerShell "as Administrator" from this folder:  powershell -ExecutionPolicy Bypass -File .\install_autostart.ps1
# Registers a startup task that runs the app in the background (restarts it if it stops).
$dir = (Resolve-Path "$PSScriptRoot\..\..").Path
$py  = (Get-Command python -ErrorAction Stop).Source
& $py -m pip install --quiet --upgrade openpyxl pywebpush
$action   = New-ScheduledTaskAction -Execute $py -Argument "app.py" -WorkingDirectory $dir
$trigger  = New-ScheduledTaskTrigger -AtStartup
$settings = New-ScheduledTaskSettingsSet -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName "PipelineApp" -Action $action -Trigger $trigger -Settings $settings -RunLevel Highest -User "SYSTEM" -Force | Out-Null
Start-ScheduledTask -TaskName "PipelineApp"
Write-Host "Done. The app now starts automatically at boot. Check:  http://localhost:8000"
Write-Host "Remove later with:  Unregister-ScheduledTask -TaskName PipelineApp -Confirm:`$false"
