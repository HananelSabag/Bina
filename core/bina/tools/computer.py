"""The computer: its state (read, no approval) and the terminal (every command needs approval).

`system_status` answers "how is the computer doing?" from a fixed, read-only PowerShell query and
nvidia-smi: it can't change anything, so it runs right away.

`run_command` runs one PowerShell command as the user (the core runs without admin rights), and only
after the user approves the exact command on the card. On top of that:
- a few commands are refused outright, approval or not (formatting disks, boot settings, deleting
  restore points, turning off Defender, user accounts);
- anything that deletes, moves, writes, installs, downloads or stops something gets a red warning;
- 90 seconds at most, output cut at 12K characters, no window, no input.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import subprocess
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field

from bina.chat import title_from as clip
from bina.tools import Context, Level, Preview, Result, Tool, ToolError

NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
OUTPUT_LIMIT = 12_000

STATUS_PS = r"""
$ProgressPreference = 'SilentlyContinue'
$os = Get-CimInstance Win32_OperatingSystem
$cpu = (Get-CimInstance Win32_Processor | Measure-Object -Property LoadPercentage -Average).Average
$bat = Get-CimInstance Win32_Battery -ErrorAction SilentlyContinue | Select-Object -First 1
$disks = @(Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | ForEach-Object {
  @{ drive = $_.DeviceID; free_gb = [math]::Round($_.FreeSpace / 1GB, 1); size_gb = [math]::Round($_.Size / 1GB, 1) } })
$top = @(Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First 6 | ForEach-Object {
  @{ name = $_.ProcessName; mem_mb = [math]::Round($_.WorkingSet64 / 1MB) } })
@{ os = $os.Caption; boot = $os.LastBootUpTime.ToString('yyyy-MM-dd HH:mm');
   mem_total_gb = [math]::Round($os.TotalVisibleMemorySize / 1MB, 1); mem_free_gb = [math]::Round($os.FreePhysicalMemory / 1MB, 1);
   cpu = $cpu; battery = $(if ($bat) { @{ percent = $bat.EstimatedChargeRemaining; status = $bat.BatteryStatus } } else { $null });
   disks = $disks; top = $top } | ConvertTo-Json -Depth 4 -Compress
"""


def tool_dirs() -> list[Path]:
    """Command-line tools that are installed but not on the PATH, added to it for Bina's commands.
    Android's platform-tools (adb): the user's phone is usually connected over wireless debugging
    (20.11: Bina looked for adb with `where adb`, which in PowerShell is Where-Object, and concluded
    it wasn't installed)."""
    local = os.environ.get("LOCALAPPDATA", "")
    candidates = [Path(local) / "Android" / "Sdk" / "platform-tools"] if local else []
    return [d for d in candidates if d.is_dir()]


def _env() -> dict[str, str]:
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join([*map(str, tool_dirs()), env.get("PATH", "")])
    return env


def powershell(script: str, timeout: float, wrap: bool = True) -> tuple[int, str]:
    """Run PowerShell 5.1 hidden, UTF-8 out, errors merged into the output as text. `wrap=False`
    runs the script as it is (for scripts that print exactly what they mean, e.g. JSON)."""
    wrapped = ("[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; $ProgressPreference = 'SilentlyContinue'; "
               + (f"& {{\n{script}\n}} 2>&1 | Out-String -Width 160" if wrap else script))
    encoded = base64.b64encode(wrapped.encode("utf-16-le")).decode()
    try:
        p = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                            "-EncodedCommand", encoded], capture_output=True, timeout=timeout, cwd=Path.home(),
                           stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, env=_env())
    except subprocess.TimeoutExpired:
        raise ToolError(f"the command ran longer than {timeout:.0f}s and was stopped",
                        f"לקח יותר מ-{timeout:.0f} שניות, ונעצר.") from None
    except FileNotFoundError:
        raise ToolError("PowerShell isn't available on this computer", "PowerShell לא זמין במחשב.") from None
    out = (p.stdout + p.stderr).decode("utf-8", errors="replace").strip()
    return p.returncode, out


def gpu_reading() -> dict | None:
    """{name, used_mib, total_mib, temp_c, busy}, or None when nvidia-smi doesn't answer."""
    try:
        p = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.used,memory.total,temperature.gpu,utilization.gpu",
                            "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10, creationflags=NO_WINDOW)
        name, *numbers = [x.strip() for x in p.stdout.strip().splitlines()[0].split(",")]
        used, total, temp, util = (round(float(x)) for x in numbers)  # this driver gives the temperature as 68.62
        return {"name": name, "used_mib": used, "total_mib": total, "temp_c": temp, "busy": util}
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return None


def _gpu(g: dict | None) -> str:
    if not g:
        return "GPU: no reading (nvidia-smi didn't answer)"
    return f"GPU: {g['name']}, VRAM {g['used_mib']}/{g['total_mib']} MiB, {g['temp_c']}°C, {g['busy']}% busy"


def _status() -> tuple[str, dict]:
    """(for the model, for the app)"""
    code, out = powershell(STATUS_PS, 30)
    try:
        s = json.loads(out[out.index("{"):])
    except ValueError:
        raise ToolError(f"couldn't read the system state: {out[:300]}", "לא הצלחתי לקרוא את מצב המחשב. אפשר לנסות שוב.", "retry") from None
    gpu = gpu_reading()
    lines = [f"{s['os']}, running since {s['boot']}",
             f"CPU: {s['cpu']}% busy",
             f"RAM: {s['mem_total_gb'] - s['mem_free_gb']:.1f} of {s['mem_total_gb']} GB used",
             _gpu(gpu)]
    if b := s.get("battery"):
        lines.append(f"Battery: {b['percent']}%, {'on AC power' if b['status'] == 2 else 'on battery'}")
    lines.append("Disks: " + ", ".join(f"{d['drive']} {d['free_gb']} GB free of {d['size_gb']}" for d in s["disks"]))
    lines.append("Using the most memory: " + ", ".join(f"{p['name']} {p['mem_mb']} MB" for p in s["top"]))
    lines.append(f"(checked at {datetime.now():%H:%M})")
    b = s.get("battery")
    data = {"kind": "system", "os": s["os"], "boot": s["boot"], "cpu": s["cpu"], "mem_total": s["mem_total_gb"],
            "mem_used": round(s["mem_total_gb"] - s["mem_free_gb"], 1), "gpu": gpu, "disks": s["disks"], "top": s["top"],
            "battery": {"percent": b["percent"], "charging": b["status"] == 2} if b else None, "at": datetime.now().timestamp()}
    return "\n".join(lines), data


class SystemStatus(BaseModel):
    pass


async def system_status(a: SystemStatus, ctx: Context) -> Result:
    text, data = await asyncio.to_thread(_status)
    return Result(text, "מצב המחשב", data=data)


SCREENSHOT_PS = r"""
Add-Type -TypeDefinition 'using System.Runtime.InteropServices; public static class Dpi { [DllImport("user32.dll")] public static extern bool SetProcessDPIAware(); }'
[Dpi]::SetProcessDPIAware() | Out-Null
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$b = [System.Windows.Forms.SystemInformation]::VirtualScreen
$bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.CopyFromScreen($b.Left, $b.Top, 0, 0, $bmp.Size)
$bmp.Save('__PATH__', [System.Drawing.Imaging.ImageFormat]::Png)
$g.Dispose(); $bmp.Dispose()
Write-Output "$($b.Width)x$($b.Height)"
"""


class TakeScreenshot(BaseModel):
    pass


def _screenshot(ctx: Context) -> tuple[Path, str]:
    if not ctx.inbox:
        raise ToolError("there's no inbox folder to save it in (bina.toml, [tools] inbox)", "אין תיקייה לשמור בה (inbox ב-bina.toml).")
    folder = ctx.inbox / datetime.now().strftime("%Y-%m")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"screen-{datetime.now():%Y-%m-%d-%H%M%S}.png"
    code, out = powershell(SCREENSHOT_PS.replace("__PATH__", str(path).replace("'", "''")), 30)
    if not path.exists():
        raise ToolError("the screen couldn't be captured (it may be locked or asleep)" + (f": {out[:200]}" if out else ""),
                        "לא הצלחתי לצלם את המסך. ייתכן שהמחשב נעול או ישן.", "retry")
    return path, out.strip().splitlines()[-1] if out.strip() else ""


async def take_screenshot(a: TakeScreenshot, ctx: Context) -> Result:
    from bina.tools.files import public_file

    path, size = await asyncio.to_thread(_screenshot, ctx)
    f = ctx.store.add_file(path.name, str(path), path.stat().st_size, "image/png", "made")
    # whether the model sees it is said under the result (chat.to_api): it depends on the model loaded
    return Result(f"Screenshot taken ({size}); the user has it in the chat as an image.", "צילום מסך",
                  file=public_file(f))


# Refused even with approval: nothing here is something to do from a phone in a chat.
BLOCKED = re.compile(
    r"(^|[;&|(\s])(format\s+[a-z]:|format-volume|clear-disk|initialize-disk|remove-partition|diskpart|bcdedit"
    r"|cipher\s+/w|vssadmin|wbadmin|set-mppreference|add-mppreference|set-executionpolicy|takeown"
    r"|net\s+user|net\s+localgroup|reg(\.exe)?\s+delete\s+hk(lm|ey_local_machine)|remove-localuser|disable-localuser)",
    re.IGNORECASE)
# Allowed with approval, but the card says plainly that this one changes, deletes, sends or installs.
DANGER = re.compile(
    r"remove-item|\b(rm|del|erase|rd|rmdir|ri|mv|move|kill|taskkill|iex|iwr|irm|curl|wget|winget|choco|scoop)\b"
    r"|move-item|rename-item|stop-process|stop-service|restart-service|set-service|shutdown|restart-computer"
    r"|stop-computer|set-itemproperty|new-itemproperty|remove-itemproperty|\breg(\.exe)?\s+add|set-content"
    r"|add-content|out-file|clear-content|>|invoke-webrequest|invoke-restmethod|start-process|pip\s+install"
    r"|npm\s+(i|install|uninstall)\b|git\s+(push|reset|clean|checkout)|invoke-expression|uninstall|-encodedcommand"
    r"|new-item|copy-item|\bcopy\b|\bxcopy\b|robocopy|schtasks|register-scheduledtask|unregister-",
    re.IGNORECASE)
DANGER_TEXT = "הפקודה הזו משנה, מוחקת, מתקינה או שולחת משהו. כדאי לאשר רק אם ברור לך מה היא עושה."


# Read-only commands run without a card (20.11: the user was asked to approve every single folder
# listing while Bina looked for something, and said so). PowerShell's own parser reads the command;
# every command in it must be on this list, and nothing else may happen: no method calls
# ([IO.File]::Delete, $p.Kill()), no assignments, no file redirection, no & or dot-sourcing, no
# command whose name is computed. Reading a file's contents isn't here (Get-Content could read a
# key that read_file refuses), and neither is anything that talks to the phone beyond listing it.
READ_ONLY = {
    # files and folders: names, sizes, dates (not contents)
    "get-childitem", "gci", "ls", "dir", "get-item", "gi", "test-path", "resolve-path", "split-path", "join-path",
    "get-itemproperty", "gp", "get-filehash", "get-acl", "get-psdrive", "get-volume", "get-disk", "get-partition",
    # programs, processes, the system
    "get-command", "gcm", "where.exe", "get-process", "gps", "ps", "get-service", "gsv", "get-date", "get-location",
    "pwd", "get-ciminstance", "gcim", "get-wmiobject", "gwmi", "get-computerinfo", "get-hotfix", "get-package",
    "get-appxpackage", "get-timezone", "get-culture", "get-printer", "get-pnpdevice", "get-scheduledtask",
    "tasklist", "tasklist.exe", "systeminfo", "systeminfo.exe", "whoami", "whoami.exe", "hostname", "hostname.exe",
    "driverquery", "driverquery.exe", "nvidia-smi", "nvidia-smi.exe",
    # the network, as this computer sees it. Not ping, nslookup, Resolve-DnsName, Test-NetConnection or
    # tracert: they reach a host the command names, and a name can carry data out ("<files>.evil.com"),
    # so they wait for a yes (review 20.11)
    "get-netipaddress", "get-netadapter", "get-netipconfiguration", "get-nettcpconnection", "get-netconnectionprofile",
    "get-dnsclientcache", "ipconfig", "ipconfig.exe", "arp", "arp.exe", "netstat", "netstat.exe", "getmac", "getmac.exe",
    # shaping the output
    "select-object", "select", "where-object", "where", "?", "sort-object", "sort", "measure-object", "measure",
    "group-object", "group", "format-table", "ft", "format-list", "fl", "format-wide", "fw", "out-string",
    "convertto-json", "convertto-csv", "get-member", "gm", "get-unique", "write-output", "echo", "write-host",
    "foreach-object", "%",
}
# adb only to see which devices are there; anything that reaches into the phone waits for a yes
ADB_READ = {"devices", "version", "mdns", "help"}
# programs on the list that also have switches that change things or reach another computer:
# only these switches run without a card (ipconfig /release, arp -d, tasklist /s <host>...)
SWITCHES = {"ipconfig": {"/all", "/displaydns"}, "arp": {"-a", "/a", "-g", "/g", "-v"},
            "tasklist": {"/v", "/svc", "/m", "/fo", "/nh", "/fi", "table", "list", "csv"},
            "systeminfo": {"/fo", "/nh", "table", "list", "csv"}, "driverquery": {"/v", "/si", "/fo", "/nh", "table", "list", "csv"}}
# what an argument may be: plain values, variables, a property ($_.Name), a script block (its own
# commands are checked one by one). Not a computed expression: ("\\\\" + "host") builds a path at run time
ARG_TYPES = {"StringConstantExpressionAst", "CommandParameterAst", "ScriptBlockExpressionAst", "ConstantExpressionAst",
             "ExpandableStringExpressionAst", "VariableExpressionAst", "MemberExpressionAst", "ArrayLiteralAst",
             "HashtableAst"}
# a path on another computer (\\host\share, //host: Windows connects to it, and sends the user's
# hashed password), a URL, "$(...)" inside a string (computes text at run time), or a parameter
# that points a cmdlet at another computer
REMOTE = re.compile(r"\\\\|//|\$\(")
REMOTE_PARAM = re.compile(r"^-(cn|comp\w*|cim\w*|sess\w*)$", re.IGNORECASE)

AST_PS = r"""
$src = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__SRC__'))
$tokens = $null; $errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseInput($src, [ref]$tokens, [ref]$errors)
$bad = New-Object System.Collections.ArrayList
$cmds = New-Object System.Collections.ArrayList
if ($errors.Count) { [void]$bad.Add('parse error') }
foreach ($n in $ast.FindAll({ $true }, $true)) {
  switch ($n.GetType().Name) {
    'CommandAst' {
      if ($n.InvocationOperator -ne 'Unknown') { [void]$bad.Add('& or dot') }
      $name = $n.GetCommandName()
      if (-not $name) { [void]$bad.Add('computed command name') }
      else { [void]$cmds.Add(@{ name = $name; args = @($n.CommandElements | Select-Object -Skip 1 | ForEach-Object { @{ t = $_.GetType().Name; x = $_.Extent.Text } }) }) }
    }
    'InvokeMemberExpressionAst' { [void]$bad.Add('method call') }
    'AssignmentStatementAst' { [void]$bad.Add('assignment') }
    'FileRedirectionAst' { [void]$bad.Add('redirection') }
    'UsingExpressionAst' { [void]$bad.Add('using') }
  }
}
[Console]::Out.Write((@{ bad = @($bad); commands = @($cmds) } | ConvertTo-Json -Depth 5 -Compress))
"""


def _commands(command: str) -> tuple[list[str], list[dict]]:
    """(problems, [{name, args}]) as PowerShell's parser sees the command. Can't parse = a problem."""
    src = base64.b64encode(command.encode("utf-8")).decode()
    try:
        _, out = powershell(AST_PS.replace("__SRC__", src), 20, wrap=False)
        data = json.loads(out[out.index("{"):])
    except (ToolError, ValueError):
        return ["couldn't be checked"], []
    cmds = data.get("commands") or []
    return list(data.get("bad") or []), cmds if isinstance(cmds, list) else [cmds]


def read_only(a: RunCommand) -> bool:
    """True when the command can only look: every command in it is on READ_ONLY (adb: only
    `adb devices` and the like), and PowerShell's parser found nothing that acts."""
    if BLOCKED.search(a.command) or DANGER.search(a.command):
        return False
    bad, cmds = _commands(a.command)
    if bad or not cmds:
        return False
    for c in cmds:
        name = str(c.get("name", "")).casefold()
        raw = c.get("args") or []
        parts = [x if isinstance(x, dict) else {"t": "", "x": x} for x in (raw if isinstance(raw, list) else [raw])]
        args = [str(x.get("x", "")) for x in parts]
        if name in ("adb", "adb.exe"):
            if not args or args[0].casefold() not in ADB_READ:
                return False
        elif name not in READ_ONLY:
            return False
        if name in ("foreach-object", "%") and not (len(args) == 1 and args[0].lstrip().startswith("{")):
            return False  # `% Kill` calls a method by name, past the parser's method-call check
        if (allowed_switches := SWITCHES.get(name.removesuffix(".exe"))) is not None                 and any(x.casefold().strip("'\"") not in allowed_switches for x in args):
            return False
        for part, text in zip(parts, args, strict=True):
            if part.get("t") not in ARG_TYPES or REMOTE_PARAM.match(text):
                return False
            if part.get("t") not in ("ScriptBlockExpressionAst", "HashtableAst") and REMOTE.search(text):
                return False
    return True


class RunCommand(BaseModel):
    command: str = Field(min_length=1, max_length=2000, description="One Windows PowerShell 5.1 command (or a few joined with ;)")
    why: str = Field(default="", max_length=200, description="One short line in the user's language: what it's for")


def run_command_preview(a: RunCommand, ctx: Context) -> Preview:
    if m := BLOCKED.search(a.command):
        raise ToolError(f"{m.group(2)!r} is never run from the chat (disks, boot, security settings, user accounts); "
                        "tell the user to do it themselves if they really need it",
                        f"הפקודה חסומה: ״{m.group(2).strip()}״ לא רצה מהאפליקציה (דיסקים, אתחול, אבטחה, משתמשים). אם צריך, מריצים אותה ידנית במחשב.")
    why = [f"לפי בינה: {clip(a.why, 200)}"] if a.why.strip() else []
    return Preview(why + ["תרוץ ב-PowerShell, בתיקיית המשתמש, בלי הרשאות מנהל"], code=a.command,
                   danger=DANGER_TEXT if DANGER.search(a.command) else None)


async def run_command(a: RunCommand, ctx: Context) -> Result:
    run_command_preview(a, ctx)  # the block list holds even if a preview was skipped somehow
    code, out = await asyncio.to_thread(powershell, a.command, 90)
    total = len(out)
    if total > OUTPUT_LIMIT:
        out = out[:OUTPUT_LIMIT] + f"\n(cut: {total:,} characters in all)"
    # the command heads the result: in the chat it shows what ran (a read-only one has no card)
    return Result(f"PS> {a.command}\nexit code {code}\n{out or '(no output)'}", "בוצע" if code == 0 else f"הסתיים עם קוד {code}",
                  data={"kind": "command", "command": a.command, "code": code, "out": out[:OUTPUT_LIMIT], "total": total})


TOOLS = [
    Tool("system_status", "מצב המחשב",
         "How the computer is doing right now: CPU, memory, GPU, battery, disk space, the apps using the most memory. "
         "Read-only; use it for any question about the computer's state.", SystemStatus, Level.READ, system_status),
    Tool("run_command", "פקודה בטרמינל",
         "Run a Windows PowerShell 5.1 command on the user's computer, as the user, when no other tool can answer "
         "(what's installed, where a program is, network devices, a folder's size, the phone over adb). Read-only "
         "commands (listing files and folders, Get-Process, Get-Command, network info, `adb devices`) run right away, "
         "so use several in a row when a task needs it; anything that changes something waits for the user's approval "
         "of the exact command. Tips: `where` in PowerShell is Where-Object, so find a program with "
         "`Get-Command adb` or `where.exe adb`; Get-ChildItem skips hidden folders such as AppData unless you add "
         "-Force. adb (Android platform-tools) is installed and on the PATH, and the user's phone is usually "
         "connected over wireless debugging (`adb devices`). Not for writing a page or any long file: an HTML page "
         "goes through make_page. Never use it to get around another tool's limits.",
         RunCommand, Level.WRITE, run_command, run_command_preview, timeout_s=100, safe=read_only),
    Tool("take_screenshot", "צילום מסך",
         "Capture what's on the computer's screen (all monitors) and put the image in the chat for the user, e.g. "
         "when they're away and want to see what's open on the laptop (\"צילום מסך\", \"מה פתוח על המסך\"). Not "
         "for a photo from the camera (that's camera_photo). Also when they ask what's on the screen or about "
         "something open on it. The user approves it.",
         TakeScreenshot, Level.EXTERNAL, take_screenshot,
         lambda a, ctx: Preview(["צילום של כל המסכים במחשב, עכשיו",
                                 "התמונה תגיע אליך לצ'אט ותישמר במחשב, וגם בינה תראה אותה (הכל נשאר במחשב)"]),
         timeout_s=40),
]
