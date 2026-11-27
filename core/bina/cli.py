"""The `bina` command line.

    bina up [--lan]        the core: chat UI + API on http://127.0.0.1:8420 (phase 1)
    bina pair              print the pairing link for a new device
    bina models            model profiles and whether the weights exist
    bina doctor            is everything working? (read-only)
    bina serve <profile>   a bare llama-server, for experiments (phase 0)
"""

from __future__ import annotations

import argparse
import shlex
import subprocess
import sys

from bina import models


def cmd_models(args: argparse.Namespace) -> None:
    reg = models.load()
    ok = reg.tool("llama-server").exists()
    print(f"llama.cpp  {'ok' if ok else 'MISSING'}  {reg.llama_cpp}")
    for m in reg.models.values():
        if m.path.exists():
            state = f"{m.path.stat().st_size / 2**30:5.2f} GB"
        else:
            state = "  MISSING"
        print(f"  {m.name:<6} {state}  {m.base_url}  {m.path.name}")


def cmd_serve(args: argparse.Namespace) -> None:
    extra = args.extra[1:] if args.extra[:1] == ["--"] else args.extra
    cmd = models.load().server_command(args.profile, *extra)
    print(subprocess.list2cmdline(cmd) if sys.platform == "win32" else shlex.join(cmd), flush=True)
    if args.dry_run:
        return
    try:
        subprocess.run(cmd, check=False)
    except KeyboardInterrupt:
        pass


def cmd_up(args: argparse.Namespace) -> None:
    from bina import server

    def ready(settings, store) -> None:
        print(f"Bina core on http://127.0.0.1:{settings.port}  (data: {settings.data_dir})")
        if not store.list_devices():  # first run: nothing paired yet, so print a way in
            print_pairing(settings, store, lan=args.lan)
        print("Ctrl+C stops the core and unloads the model.", flush=True)

    server.serve(lan=args.lan, port=args.port, autoload=False if args.no_model else None, on_ready=ready)


def print_pairing(settings, store, *, lan: bool) -> None:
    from bina import server

    code, _ = server.issue_pairing_code(store)
    print(f"pair a device with the one-time code {code} (valid 10 minutes, works once):")
    print(f"  this computer:  http://127.0.0.1:{settings.port}/#code={code}")
    for ip in server.lan_addresses():
        note = "" if lan else "   (needs `bina up --lan`)"
        print(f"  same Wi-Fi:     http://{ip}:{settings.port}/#code={code}{note}")


def cmd_pair(args: argparse.Namespace) -> None:
    from bina import config
    from bina.store import Store

    settings = config.load(models.load())
    store = Store(settings.db_path)
    print_pairing(settings, store, lan=False)
    devices = store.list_devices()
    if devices:
        print(f"{len(devices)} paired device(s): {', '.join(d['name'] for d in devices)}. "
              "Remove one in the app: Devices.")
    store.close()


def cmd_doctor(args: argparse.Namespace) -> None:
    from bina import doctor

    sys.exit(doctor.run())


def main(argv: list[str] | None = None) -> None:
    # Hebrew (a device named "המחשב הזה") and °C, whatever the console's code page: 20.11 `bina doctor`
    # crashed with UnicodeEncodeError when its output went to a pipe (cp1252)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="bina")
    sub = parser.add_subparsers(dest="command", required=True)

    up = sub.add_parser("up", help="run the Bina core (chat UI + API)")
    up.add_argument("--lan", action="store_true", help="listen on the local network too (for the phone)")
    up.add_argument("--port", type=int, help="override the port from bina.toml")
    up.add_argument("--no-model", action="store_true", help="don't load the default model at start")
    up.set_defaults(func=cmd_up)

    sub.add_parser("pair", help="print the pairing link for a new device").set_defaults(func=cmd_pair)
    sub.add_parser("models", help="list model profiles").set_defaults(func=cmd_models)
    sub.add_parser("doctor", help="check the whole system (read-only)").set_defaults(func=cmd_doctor)

    serve = sub.add_parser("serve", help="run llama-server for a model profile")
    serve.add_argument("profile", help="profile name from models/models.toml, e.g. fast")
    serve.add_argument("--dry-run", action="store_true", help="print the command, don't run it")
    serve.set_defaults(func=cmd_serve)

    # Anything bina doesn't know (e.g. `bina serve fast -- -fa on`) is passed through to llama-server.
    args, args.extra = parser.parse_known_args(argv)
    if args.extra and args.command != "serve":
        parser.error(f"unrecognized arguments: {' '.join(args.extra)}")
    try:
        args.func(args)
    except models.UnknownProfile as e:
        parser.exit(2, f"bina: {e.args[0]}\n")


if __name__ == "__main__":
    main()
