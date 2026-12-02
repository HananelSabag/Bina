<p align="center"><img src="ui/art/bina-icon.png" width="120" alt="Bina"></p>

# Bina

**A personal AI assistant that runs entirely on my own laptop.** I built it from scratch, from the
inference server up to the phone app: partly to have an assistant I actually use, mostly to learn how
LLMs, inference, agents and fine-tuning really work underneath.

> **Bina** (בינה) is Hebrew for insight, understanding. It's also the word behind "artificial
> intelligence" in Hebrew: בינה מלאכותית.

She speaks Hebrew, lives on a gaming laptop with a 6 GB GPU, and is reachable from my phone anywhere
over Tailscale. The models run locally, and conversations, memory and logs stay on the machine. The one
cloud step is Claude, on my own subscription: Bina may ask it with approval, and the app has a direct line to it
for the hard things.

**Stack:** Python 3.12 · FastAPI · llama.cpp (CUDA) · SQLite (FTS5 + vectors) · React 19 · TypeScript ·
Vite · Capacitor 8 (Android, with native Java plugins) · Firebase Cloud Messaging · OpenCV ·
sounddevice · PyTorch + PEFT (QLoRA)

<p align="center">
  <img src="docs/screenshots/phone.png" width="200" alt="Today: what waits for you as cards with their own buttons, then what's next">
  <img src="docs/screenshots/phone-tools.png" width="200" alt="Tools: Claude on top, then every tool in groups">
  <img src="docs/screenshots/phone-tool.png" width="200" alt="A tool sheet: the output, sent on to Claude, a note or memory, or saved as a shortcut">
  <img src="docs/screenshots/phone-evening.png" width="200" alt="The evening version: a night sky">
</p>
<p align="center">
  <img src="docs/screenshots/laptop.png" width="820" alt="The laptop: a rail with the conversations, the tools, and today in a side column">
</p>
<p align="center"><sub>Made-up demo data (<code>scripts/demo.py</code>, shots by <code>ui/scripts/shots.mjs</code>). See <a href="DESIGN.md">DESIGN.md</a> for the design system.</sub></p>

---

## How it's used: tools first, chat last

Small local models are weak at picking the right tool out of 33, especially in Hebrew. So the app doesn't make
the model decide when it doesn't have to:

- **היום (Today).** Everything that waits for me, in one place: an approval, a reminder that went off, a WhatsApp
  message she wrote for me to send, a task's result. Each is a card with its own buttons; nothing covers the screen.
  Then what's next today, and the laptop one tap away.
- **כלים (Tools).** Every tool laid out. Pick one, say what you need, and the output comes back right there, with no
  conversation. What I type is the argument, word for word (a command, a search, a city). Where a description needs
  structure (a reminder, a scheduled message, a task), the model fills only that one tool with a forced call, and the
  card shows exactly what will be saved before I tap.
- **Shortcuts, repeats, send-on.** Any run can be saved as a one-tap shortcut; recent runs have "again"; any output
  can be sent on to Claude, a note or memory, with no model in between (outside content only goes to Claude).
- **Claude, directly.** A tile sends my own words to Claude through the Claude Code CLI and shows its answer as-is,
  in a conversation of its own.
- **לו״ז (Schedule)** for everything time-based, and **שיחה (Chat)** for the classic conversation.

The look is "security print under a sky": one navy ink on a blue-to-white sky, banknote-like cards, a guilloche
rosette as Bina's mark. Day by default, an evening version one tap away.

## What she does

**Conversation.** Streaming Hebrew chat (RTL) on the laptop and on the phone, with three local models
to pick from, image understanding, and thinking mode for harder questions.

**33 tools, each with a permission level** (read / write / external). Anything that writes, sends or
deletes stops and asks first, with an approval card that shows exactly what will happen:

| Area | What it covers |
|---|---|
| Reminders and routines | Relative dates ("in two weeks at five"), repeat rules (daily, weekdays only, certain days, every N days, every two hours between 8 and 22, yearly birthdays), reminders that come back until marked done, done/snooze straight from the notification |
| Messages | "Every morning at eight, write my wife a good-morning message": a fresh message each day, written when it's due. The phone opens WhatsApp with it ready. Bina never sends on her own |
| Phone | Navigate home in Waze, open the dialer with a contact's number, set a timer, turn on the flashlight, open an app, play music |
| Memory | A memory bank she fills with my approval: suggestions after conversations, a screen to review, edit and delete, and search over past conversations (FTS + embeddings) |
| Files | Search and read inside allowed folders (read-only), files sent from the phone land in an inbox folder |
| Web | Search and weather with no API keys; pages from outside are marked untrusted and can't trigger tools |
| Calendar | Reads the phone's calendar (the app syncs it), and "wake me at six" sets the phone's alarm clock |
| Email | Searches and reads the inbox over IMAP and writes drafts. It never sends |
| The computer | System status, screenshots, and terminal commands, each one approved first |
| Pages | Builds small interactive pages (a game, a calculator, a checklist) in a sandboxed frame with a strict CSP |
| Scheduled tasks | "Every Sunday morning, summarize my week": runs on its own, and the result waits on the Today screen |
| Ask Claude | Hands a hard question to a much stronger model, with approval each time |
| Camera | Photo, short video, and a live view of the laptop camera with sound both ways: hear the room, hold to talk back. Each use needs a personal code, wrong codes lock it, the laptop shows when it's on, and every use goes to the audit log |

**The control room** shows which model is loaded, VRAM, task runs and tool settings. **Game mode** unloads
the model so the GPU is free for games, and the core keeps running.

## Architecture

```
 phone (Android APK) ─┐                       ┌──────────── bina core (Python, one process) ───────────┐
 laptop (window/PWA) ─┼── HTTP + WebSocket ──▶│  server.py   REST + /ws typed events, devices, pairing │
                      │   device token        │  security.py network guard, rate limits, audit log     │
                      ┘                       │  agent.py    model step → tools → ... → answer         │
                                              │              + the approval gate ("bulldog")           │
                                              │  tools/      33 tools with schemas and levels          │
                                              │  manager.py  one llama-server at a time, game mode     │
                                              │  store.py    SQLite: conversations, memory, reminders  │
                                              │  push.py     FCM to the phone, with action buttons     │
                                              └───────┬──────────────────────────────┬─────────────────┘
                                                      │ OpenAI-compatible, streaming │
                                                      ▼                              ▼
                                           llama-server (one of five models)     data folder outside
                                           127.0.0.1 only                         the repo
```

- **Tools straight from the app.** `direct.py` + `/api/tools`: the app lists the tools, prepares a run (text as the
  argument, or one forced tool call), and runs it on the owner's tap. The approval gate holds: previews are rendered
  by code and rebuilt on every run (the block list lives there), the camera takes the personal code with the same
  lockout as the live view, and every run and its result go to the audit log.
- **One core, many clients.** The laptop window, the phone app and anything later (voice, chat channels)
  speak the same typed event protocol: `token`, `tool_call`, `approval_request`, `tool_result`, `error`.
- **Approvals are part of the protocol** from day one, not a UI add-on.
- **Security:** device pairing with per-device tokens, only this computer and Tailscale by default
  (home Wi-Fi is opt-in), rate limits, lockouts, and an audit log. Content from the web or from files is
  untrusted and can never call a tool.
- **Every model call is logged** (prompt, answer, tokens, timings) in the private data folder. That log
  is the raw material for the evals and for the training data.

More in [docs/architecture.md](docs/architecture.md).

## Models on a 6 GB laptop GPU

The hardware drove most of the design: an RTX 3060 Laptop (6 GB VRAM), 32 GB of RAM, a 6-core CPU, Windows.

| Profile | Model | How it fits | Role |
|---|---|---|---|
| **fast** | Qwen3.5-4B, Q4_K_M | Fully on the GPU, ~4 GB with a 32K context | Quick answers in about a second |
| **smart** | Qwen3.6-35B-A3B (MoE), IQ4_XS, + vision | Attention on the GPU, all 256 experts in system RAM, ~3.4 GB VRAM | The default: best Hebrew and tool use |
| **Pearl** | Gemma 4 E4B, Q4_0 | llama.cpp fits it to the free VRAM | Good Hebrew for its size, with a lean prompt |
| **Gemma 26B** | Gemma 4 26B A4B (MoE), UD-Q4_K_M | Attention on the GPU, all experts in system RAM | Optional, ~18 tok/s; being compared with smart |
| **Dicta 12B** | DictaLM 3.0 Nemotron 12B, Q4_K_M | llama.cpp fits what it can to the free VRAM | Optional, trained for Hebrew, slow (~4 tok/s) |

What the measurements in [lab/01-inference](lab/01-inference/README.md) showed:

- **Only one model fits at a time,** so a model manager swaps them (3–6 s) and game mode unloads them.
- **On Windows, "loaded" doesn't mean "fits".** The NVIDIA driver silently spills into system memory when
  VRAM runs out, and everything crawls. The real limit is the free VRAM, about 5 GB.
- **The 35B MoE runs at ~18–20 tokens/s** with its experts in RAM. Only 8 of 256 experts are active per
  token, so the bottleneck is CPU work and GPU↔CPU hops in each of the 40 layers, not RAM bandwidth.
  Putting some experts on the GPU gained ~5% and cost over a gigabyte of VRAM, so they all stay in RAM.
- **Prefix caching is part of the architecture.** The system prompt and tools are byte-for-byte identical
  between turns, which takes a 2,600-token prompt from ~12 s to ~0.7 s on smart.

## Experiments, evals and the things that didn't work

- **Evals** ([evals/](evals/)): tool calling, assistant behaviour and memory, run against the live models.
  The Nov 21 run: smart got 45/47 tool cases, fast 73/96 (it runs every case twice). Results for each
  run are in [evals/results](evals/results).
- **Distillation** ([lab/05-distill](lab/05-distill/README.md)): a QLoRA for fast, trained on the laptop on
  smart's own good answers. It lost to plain fast (65/96 against 73/96): the data taught one tool 28 times
  and another never. A good lesson in balancing data; it's off until there's a better-balanced set.
- **Getting a small model to use tools:** Gemma wrote its tool calls as text with Bina's full prompt. A
  lean prompt, thinking always on, a lower temperature and parsers that rescue calls written in its own
  native syntax took it from 3 of 5 real requests to 5 of 5.
- **Runaway answers** ([lab/01-inference/runaway.py](lab/01-inference/runaway.py)): reproducing a loop
  the model fell into on a real conversation, and measuring the sampling fix.
- **The roadmap** ([ROADMAP.md](ROADMAP.md), Hebrew) and the [design and UX notes](docs/) record each step,
  including the UX audit and the redesigns.

## The apps

- **The core** (`core/bina`): the server, agent loop, tools, model manager and storage. Runs at logon as a
  Windows background service (`scripts/bina-service.ps1`).
- **The web app** (`ui/`): React + TypeScript, RTL, a PWA. The laptop gets its own window with a Start menu
  shortcut (`scripts/desktop-app.ps1`) that pairs by itself.
- **The Android app** (`ui/android`): a Capacitor shell with native plugins for push and notifications with action buttons,
  local alarms, the phone's calendar, opening WhatsApp with the message ready, and phone actions. The APK
  is in the [Releases](../../releases).

## Running it

Windows with an NVIDIA GPU. Model weights and the llama.cpp build live outside the repo, under `D:/AI` by
default (set `BINA_AI_HOME` to change it):

```
D:/AI/llama.cpp/b12359/          llama.cpp, Windows CUDA build
D:/AI/models/Qwen3.5-4B/         fast
D:/AI/models/Qwen3.6-35B-A3B/    smart (+ mmproj for vision)
D:/AI/models/Gemma-4-E4B/        Pearl (optional)
D:/AI/models/Gemma-4-26B-A4B/    Gemma 26B (optional)
D:/AI/models/DictaLM-3.0-Nemotron-12B/   Dicta 12B (optional)
```

Python is managed with [uv](https://docs.astral.sh/uv/), the UI needs Node 20+:

```
cd ui && npm install && npm run build && cd ..
uv run bina up              # the core: open http://127.0.0.1:8420 (the first run prints a pairing link)
uv run bina doctor          # check everything: core, model, GPU, Tailscale, devices, data, logs
uv run bina models          # model profiles and whether their weights are there
uv run python -m unittest discover -s tests    # 220 tests, no GPU or weights needed
```

Settings are in `bina.toml`, model profiles in `models/models.toml`. Personal data (the database,
`profile.md`, secrets, logs) lives in a data folder outside the repo, and `.gitignore` keeps copies out.

## Layout

```
core/bina/   the core (Python): server, agent + approvals, tools, model manager, memory, storage, CLI
ui/          React PWA, and ui/android: the Capacitor app with native plugins
models/      model profiles (models.toml)
lab/         experiments that explain what the core does, with results
evals/       evals against the live models, and their results
tests/       unit tests (no GPU or weights needed)
docs/        architecture, design sketches, UX audits
scripts/     Windows service and desktop app
```

## License

[MIT](LICENSE)
