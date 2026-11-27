# Bina as a Windows app: a window of its own (no tabs, no address bar) with the orb icon, from a
# shortcut on the desktop and in the Start menu. It is the core's own UI (http://127.0.0.1:8420) in
# Chrome's app mode (Edge if there's no Chrome), so it is always the version the core serves:
# nothing to install or update. It connects by itself the first time: on this computer the app
# pairs without a code (POST /api/pair/this-computer: loopback only, Bina's own page only).
#
#   scripts\desktop-app.ps1            # create (or refresh) the shortcuts
#   scripts\desktop-app.ps1 -Remove    # remove them
param([switch]$Remove)

$ErrorActionPreference = 'Stop'
# two windows of the same app (one browser profile, so one pairing): the chat, and the control room (block D)
$apps = @(
    @{ Name = 'בינה'; Url = 'http://127.0.0.1:8420/'; Tmp = 'Bina-app.lnk'; About = 'Bina, the personal assistant that runs on this computer' },
    @{ Name = 'בינה - חדר בקרה'; Url = 'http://127.0.0.1:8420/#control'; Tmp = 'Bina-control.lnk'; About = 'Bina''s control room: her brain, tools, security' }
)
$icon = (Resolve-Path (Join-Path $PSScriptRoot '..\ui\public\icon.ico')).Path
$browser = @(
    "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
    "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
    "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
    "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $browser) { throw 'Neither Chrome nor Edge is installed.' }

$places = @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))
$shell = New-Object -ComObject WScript.Shell
foreach ($place in $places) {
  foreach ($app in $apps) {
    $lnk = Join-Path $place "$($app.Name).lnk"
    if ($Remove) {
        if (Test-Path $lnk) { Remove-Item $lnk; "removed $lnk" }
        continue
    }
    # WScript.Shell saves only ANSI file names ("????.lnk"): save it in English, then rename it
    $tmp = Join-Path $place $app.Tmp
    $s = $shell.CreateShortcut($tmp)
    $s.TargetPath = $browser
    $s.Arguments = "--app=$($app.Url) --window-size=1440,900"
    $s.IconLocation = "$icon,0"
    $s.Description = $app.About
    $s.WorkingDirectory = Split-Path $browser
    $s.Save()
    Move-Item -LiteralPath $tmp -Destination $lnk -Force
    "created $lnk -> $(Split-Path $browser -Leaf) --app=$($app.Url)"
  }
}
