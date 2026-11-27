<#
Run the Bina core on its own, without the Claude app: a Task Scheduler task "Bina" starts it at
logon with no window, restarts it if it crashes, and keeps it running on battery.

    scripts\bina-service.ps1 install    # register the task (current user, no admin) and start it
    scripts\bina-service.ps1 status     # task state, the port, /api/health
    scripts\bina-service.ps1 restart    # after a code change (ask first if someone is chatting)
    scripts\bina-service.ps1 stop | start
    scripts\bina-service.ps1 remove     # stop it and delete the task

The task runs `uv run bina up --lan` through `conhost --headless` (no window, and not handed to
Windows Terminal). It is the same python.exe as before, so the existing Windows Firewall rule
keeps the phone connected. Output goes to <data dir>\logs\core.log.
#>
param([ValidateSet('install', 'remove', 'start', 'stop', 'restart', 'status', 'run')] [string]$Action = 'status')

$Repo = Split-Path -Parent $PSScriptRoot
$TaskName = 'Bina'
$Uv = Join-Path $env:USERPROFILE '.local\bin\uv.exe'
$AiHome = if ($env:BINA_AI_HOME) { $env:BINA_AI_HOME } else { 'D:\AI' }
$Log = Join-Path $AiHome 'bina-data\logs\core.log'
$Port = 8420

function Get-CoreProcesses {
    # uv.exe "run bina up" -> bina.exe up -> the venv's python.exe -> the real python.exe
    Get-CimInstance Win32_Process -Filter "Name='uv.exe' OR Name='bina.exe' OR Name='python.exe'" |
        Where-Object { $_.CommandLine -match 'bina\.exe"?\s+up\b' -or $_.CommandLine -match '\brun bina up\b' }
}

function Stop-Core {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) { Stop-ScheduledTask -TaskName $TaskName }
    # the task's own process is the wrapper; the core may outlive it. Killing the core also kills
    # its llama-server (a Windows job object ties them together).
    Get-CoreProcesses | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" |
        Where-Object { $_.CommandLine -match 'bina-service\.ps1.*\brun\b' } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

function Show-Status {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    "task:   " + $(if ($task) { "$($task.State)" } else { 'not installed' })
    $listen = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    "port:   " + $(if ($listen) { "$($listen.LocalAddress):$Port (pid $($listen.OwningProcess))" } else { 'nothing listening' })
    try { "health: " + ((Invoke-RestMethod "http://127.0.0.1:$Port/api/health" -TimeoutSec 3) | ConvertTo-Json -Compress) }
    catch { "health: no answer" }
    "log:    $Log"
}

switch ($Action) {
    'run' {
        # what the task executes, hidden. Keep the log small: start over past 5 MB.
        New-Item -ItemType Directory -Force (Split-Path $Log) | Out-Null
        if ((Test-Path $Log) -and (Get-Item $Log).Length -gt 5MB) { Move-Item $Log "$Log.old" -Force }
        $env:UV_PYTHON_INSTALL_DIR = Join-Path $AiHome 'python'
        $env:PATH = "$(Split-Path $Uv);$env:PATH"
        $env:PYTHONIOENCODING = 'utf-8'
        $env:PYTHONUNBUFFERED = '1'
        Add-Content -Path $Log -Value "`n=== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') starting the core ===" -Encoding utf8
        # cmd does the redirect: it keeps the bytes as they are (PowerShell 5.1 would write UTF-16)
        & cmd.exe /c "`"$Uv`" --directory `"$Repo`" run bina up --lan >> `"$Log`" 2>&1"
        exit $LASTEXITCODE  # non-zero = a crash, and the task restarts it
    }
    'install' {
        $ErrorActionPreference = 'Stop'
        $user = "$env:USERDOMAIN\$env:USERNAME"
        $ps = Join-Path $PSHOME 'powershell.exe'
        # (not $action: PowerShell names are case-insensitive, and $Action is this script's parameter)
        $taskAction = New-ScheduledTaskAction -Execute (Join-Path $env:SystemRoot 'System32\conhost.exe') `
            -Argument "--headless `"$ps`" -NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" run" -WorkingDirectory $Repo
        $trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
        $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
            -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
        $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
        Register-ScheduledTask -TaskName $TaskName -Action $taskAction -Trigger $trigger -Settings $settings -Principal $principal `
            -Description 'Bina, the local assistant: the core (UI + API on port 8420), started at logon with no window.' -Force | Out-Null
        Stop-Core
        Start-ScheduledTask -TaskName $TaskName
        "installed and started; give the model ~30 s, then: scripts\bina-service.ps1 status"
    }
    'remove' { Stop-Core; Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false; 'removed' }
    'start' { Start-ScheduledTask -TaskName $TaskName; 'started' }
    'stop' { Stop-Core; 'stopped' }
    'restart' { Stop-Core; Start-Sleep -Seconds 2; Start-ScheduledTask -TaskName $TaskName; 'restarted' }
    'status' { Show-Status }
}
