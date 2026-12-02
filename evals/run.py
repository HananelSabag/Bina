"""Run the evals on one or more models, through the running core, and write a summary.

    uv run evals/run.py                                  # smart and fast, all three suites, 2 reps
    uv run evals/run.py --models smart --suites tools --reps 1

The core decides which model is on the GPU, so this asks it (REST, with its own paired device
"evals", whose token is kept in the data folder) to load each model in turn, then talks to that
model's llama-server directly. It waits while the user is chatting, loads its model again if the
user switched meanwhile, and puts the default model back at the end.

Results: evals/results/<date>/<model>-<suite>.json (every answer) and summary.md.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

import assistant
import memory
import tool_calls
from bina import chat, config, models
from bina.server import issue_pairing_code
from bina.store import Store
from harness import Setup, run_cases, user_is_chatting

SUITES = {"tools": (tool_calls.CASES, tool_calls.SYSTEM), "assistant": (assistant.CASES, assistant.SYSTEM),
          "memory": (memory.CASES, assistant.SYSTEM)}  # memory: its own runner (a review, not a chat step)
LEAN = {"tools": chat.system_prompt(lean=True), "assistant": chat.system_prompt(assistant.PROFILE, lean=True)}
HERE = Path(__file__).parent


class GameMode(Exception):
    """The user turned on game mode: the GPU is theirs. The evals never turn it off."""


class Core:
    def __init__(self, url: str, data_dir: Path) -> None:
        self.url, self.data_dir = url, data_dir
        self.token = self._token()

    def _token(self) -> str:
        """The eval runner's own device token (paired once, kept in the data folder, outside the repo)."""
        path = self.data_dir / "evals.token"
        if path.exists():
            return path.read_text(encoding="utf-8").strip()
        store = Store(self.data_dir / "bina.db")
        code, _ = issue_pairing_code(store)
        store.close()
        token = self._call("/api/pair", {"code": code, "name": "evals (run.py)"}, auth=False)["token"]
        path.write_text(token, encoding="utf-8")
        return token

    def _call(self, path: str, body: dict | None = None, auth: bool = True) -> dict:
        headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {self.token}"} if auth else {})}
        req = urllib.request.Request(self.url + path, data=json.dumps(body).encode() if body is not None else None,
                                     headers=headers, method="POST" if body is not None else "GET")
        return json.loads(urllib.request.urlopen(req, timeout=30).read())

    def loaded(self) -> str | None:
        m = self._call("/api/status")["model"]
        if m.get("game_mode"):
            raise GameMode()
        return m["profile"] if m["state"] == "ready" else None

    def load(self, profile: str) -> None:
        if self.loaded() == profile:
            return
        print(f"loading {profile}…", flush=True)
        while True:
            try:
                self._call(f"/api/models/{profile}/load", {})
                break
            except urllib.error.HTTPError as e:
                if e.code != 409:  # 409: an answer is streaming from the other model; wait for it
                    raise
                time.sleep(15)
        deadline = time.time() + 300
        while self.loaded() != profile:
            if time.time() > deadline:
                raise RuntimeError(f"{profile} didn't load in 5 minutes")
            time.sleep(2)


def summarize(results: dict[tuple[str, str], list[dict]]) -> str:
    lines = [f"# Evals {date.today():%Y-%m-%d}", "", "| suite | model | right | median s |", "|---|---|---|---|"]
    for (model, suite), rows in results.items():
        ok = sum(r["ok"] for r in rows)
        lines.append(f"| {suite} | {model} | {ok}/{len(rows)} | {statistics.median(r['wall_s'] for r in rows):.1f} |")
    for (model, suite), rows in results.items():
        bad = [r for r in rows if not r["ok"]]
        if bad:
            lines += ["", f"## {suite} · {model}: what went wrong", ""]
            for r in bad:
                shown = r["content"].replace("\n", " ")[:160] or json.dumps(r["calls"], ensure_ascii=False)[:160]
                lines.append(f"- **{r['case']}** ({r['problem']}): {shown}")
    return "\n".join(lines) + "\n"


def day_results(out: Path, tag: str = "") -> dict[tuple[str, str], list[dict]]:
    """Every <model>-<suite>{tag}.json of the day: the summary covers the latest run of each pair,
    so running one suite again doesn't drop the others from it."""
    found: dict[tuple[str, str], list[dict]] = {}
    for suite in SUITES:  # every model that ran today, by file name (fast-tuned too, 21.11)
        for p in sorted(out.glob(f"*-{suite}{tag}.json")):
            model = p.name[: -len(f"-{suite}{tag}.json")]
            if model and (tag or not model.endswith(("-subset", "-think"))):
                found[(model, suite)] = json.loads(p.read_text(encoding="utf-8"))
    return dict(sorted(found.items(), key=lambda kv: (list(SUITES).index(kv[0][1]), kv[0][0] != "smart", kv[0][0])))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default="smart,fast")
    ap.add_argument("--suites", default="tools,assistant,memory")
    ap.add_argument("--reps", type=int, default=2)
    ap.add_argument("--core", default="http://127.0.0.1:8420")
    ap.add_argument("--think", action="store_true", help="with thinking on, as the app's switch does (its own result files)")
    ap.add_argument("--only", help="only the cases whose name starts with one of these (comma-separated)")
    args = ap.parse_args()

    registry = models.load()
    settings = config.load(registry)
    core = Core(args.core, settings.data_dir)
    tools = tool_calls.TOOLS
    out = HERE / "results" / f"{date.today():%Y-%m-%d}"
    out.mkdir(parents=True, exist_ok=True)
    tag = ("-think" if args.think else "") + ("-subset" if args.only else "")  # a partial run never overwrites the day's full results
    results: dict[tuple[str, str], list[dict]] = {}

    try:
        core.loaded()  # raises GameMode right away, before anything is loaded
    except GameMode:
        print("Game mode is on: the GPU is free for the game, so the evals don't run. Try again after it.")
        return 2
    try:
        for profile in args.models.split(","):
            m = registry.get(profile)
            base = m.root_url
            setup = Setup(think=args.think or m.think, sampling=m.sampling, ctx=m.ctx)

            def wait(profile: str = profile, base: str = base) -> None:
                while user_is_chatting(base):
                    time.sleep(20)
                if core.loaded() != profile:  # the user switched models meanwhile
                    core.load(profile)

            core.load(profile)
            for suite in args.suites.split(","):
                cases, system = SUITES[suite]
                if m.prompt == "lean":
                    system = LEAN.get(suite, system)
                if args.only:
                    cases = [c for c in cases if c[0].startswith(tuple(args.only.split(",")))]
                print(f"\n=== {suite} on {profile}: {len(cases)} cases x {args.reps}", flush=True)
                if suite == "memory":
                    rows = memory.run_memory(base, cases, args.reps, wait, label=f"[{profile}] ")
                else:
                    rows = run_cases(base, cases, system, tools, args.reps, wait, label=f"[{profile}] ", setup=setup)
                results[(profile, suite)] = rows
                (out / f"{profile}-{suite}{tag}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1),
                                                                  encoding="utf-8")
                (out / f"summary{tag}.md").write_text(summarize(day_results(out, tag)), encoding="utf-8")
    except GameMode:
        print("\nGame mode was turned on during the run: stopped, and the GPU is left alone. Partial results are saved.")
    finally:
        try:
            if core.loaded() != settings.default_profile:
                core.load(settings.default_profile)  # leave the user's default model loaded
        except GameMode:
            pass  # never load anything while the user is gaming
    print("\n" + summarize(results))


if __name__ == "__main__":
    sys.exit(main())
