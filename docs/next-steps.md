# Next steps (written 21.11.2026, for the next session: Claude or Codex)

Read `CLAUDE.md` first (the rules: nothing personal in git, approvals, game mode, idle checks before a
restart), then this. Steps in order of value. Build each one only after the user approves its rules: a
feature that acts by itself gets its rules laid out first (what triggers it, what it never does).

## 26.11 (Thursday): what changed, and what's left

Built on top of GPT's 1.2–1.5 (Tasks screen, contact picker, icons; see docs/ux/), now version 1.6:
- **Pearl** (the `gemma` profile, Gemma 4 E4B): it wrote tool calls as text with Bina's long prompt. Now it gets
  `chat.LEAN_PROMPT`, always thinks, temperature 0.3 (models.toml), and `chat.rescue_text_calls` turns a call
  written as text into a real one. Measured on the user's real asks: 5 of 5 tool calls (was 0 of 6).
- **Routines**: repeat rules beyond daily/weekly/monthly/yearly: `workdays` (Sun–Thu), `days:sun,wed`,
  `daily/3`, `hours/2@08:00-22:00` (reminders.parse_rule). "Until I do it" reminders (`nag`, up to 6 times).
  "Done" / "snooze 10 min" from the in-app banner and from the phone notification's buttons. The Tasks form
  saves a reminder directly (no model) and has ready-made routines.
- **The banner** (AlertBanner.tsx): a reminder that goes off or a WhatsApp message that's ready shows at the
  top of every screen. A ready message always pushes to the phone now, even with the computer's screen on.
- **WhatsApp opens directly**: a tap on "לשלוח ל...?" opens the chat with the text (MainActivity +
  OutsidePlugin), not a wa.me page in the browser.
- **phone_action** (tools/phone.py): Waze, the dialer, a timer, the flashlight, apps, music: on the open app
  right away, otherwise a notification that does it when tapped. Nothing is ever sent or called for the user.
- **Live camera**: the home screen's "שידור חי": the personal code opens a live view (POST /api/camera/live,
  one viewer, 10 minutes, 3 wrong codes lock it for 10 minutes, logged in security.log, a notice on the laptop).
- **Colors**: warm ink, gold accent, one hue per kind of thing (bina-theme.css); gold icons (make_icons.py).

Not done / not checked on the phone yet: the 1.6 APK is on the Desktop (wireless adb was off). To check
there: a reminder's buttons, the banner, a WhatsApp tap, phone_action, the live view with the real code.

## 0. Push to the phone: done (21.11 evening)

The user added both files; a test push reached the phone with the app in the background. Kept below for reference.

Already built (`core/bina/push.py`, `ui/src/push.ts`, commit 6421b51). It needs:
- `ui/android/app/google-services.json`, from the Firebase console: Android app, package `dev.bina.app`;
- `D:\AI\bina-data\firebase.json`, the service-account key: Project settings, then Service accounts, then
  "Generate new private key".

Both are gitignored. Then: `cd ui && npm run build && npx cap sync android`, `cd android && gradlew.bat
assembleDebug`, `adb install -r ...`, open the app once (it registers its token), and send a test push from
the core. Done when a push arrives with the app swiped away.

## 1. Bina starts the conversation (the user's top ask, 21.11): built 21.11 evening

Done:
- **Contacts:** table and API, and Settings → אנשי קשר. `schedule_message` takes a name; a number must be in
  contacts or written by the user in that conversation, otherwise it's refused.
- **A push when a prepared message is ready:** tapping it opens WhatsApp with the text (`data.wa`).
- **`schedule_task(may_use=["weather"|"web_search"])`:** standing approvals checked in `agent.run_call`;
  repeats keep them.

Left:
- **A PC toast for task results:** today they reach the phone by push and the PC app's conversation list.
- **A "הודעות מוכנות" list to edit upcoming drafts.**


All of this runs on the PC core, so it works with the app closed. It reaches the user by push (phone) and by
a Windows notification (PC).

**1a. Morning briefing at 07:00.** This is a scheduled task (`schedule_task` exists) with a fixed recipe:
- today's calendar and reminders;
- the weather where the user is, plus what to wear;
- anything Bina is waiting on (approvals, unread answers).

Delivered as a message in its own conversation, plus a push ("בוקר טוב: ...first line") and a PC toast.
- **Needs:** a scheduled task may use `weather` without a card each morning. The user approves that once,
  when the task is created; the card says so ("בכל בוקר תבדוק מזג אוויר ב-X"). Store the allowed external
  tools on the reminder row (a new column like `allowed`), and `run_task` lets only those through.
- **Done when:** it arrives at 07:00 with the app closed, on the phone and the PC.

**1b. Messages that are ready, never sent.** Example: a love note to the user's wife each morning.
- **Already works:** `schedule_message` writes the text by itself when it fires (no daily approval;
  `ReminderClock` and `compose`), and the app shows a card with a wa.me link.
- **Add:** a push when it's ready ("ההודעה לאשתך מוכנה"). Tapping it opens WhatsApp with her number and the
  text, and the user presses send. Never sent automatically.
- **Add:** the user can see and edit the next few drafts in the app before they're used (a "הודעות מוכנות"
  list).

**1c. Contacts, so numbers are never guessed** (the user's worry: fast once got a number wrong).
- A contacts list in Settings: a name ("אשתי") and a number, typed or checked by the user.
- `schedule_message` takes a contact name, not a number. The core looks the number up, the model never
  writes digits, and an unknown name means the tool asks.
- Every card and push shows the name and the last 4 digits.
- Migrate existing routines: show their numbers for the user to confirm once.
- Personal data: contacts live in bina.db (the data folder), never in the repo or evals.

## 2. ask_claude: Bina asks Claude: built 21.11 evening (core/bina/tools/claude.py)

Live, and waiting on one thing: the user signs the CLI in once (`claude` in a terminal, /login). The
first test answered 401 "OAuth access token is invalid" (the CLI is separate from the desktop app).


The `claude` CLI is installed (`~/.local/bin/claude`) and uses the user's own subscription: no API key and
no card.
- **The tool** `ask_claude(question)`, level external (approval each time; it spends the user's weekly
  Claude quota, so the card says so).
- **One ongoing conversation**, just for Bina and Claude: the first call creates a session id saved in
  `<data>/control.json`, and later calls run `claude -p --resume <id>`.
- **No tools for Claude** in that session (`--allowedTools` empty / plan mode): it answers, it doesn't act.
- **Untrusted content stays fenced** as everywhere else.
- **Timeout** about 120 s, run hidden (no console window).
- **Done when:** in the app, "תשאלי את Claude ..." shows a card; after approval the answer comes back
  in the same conversation, and the session shows up in Claude Code's history.

## 3. Stage 5 again, with balanced data (lower priority: fast already works)

See `lab/05-distill/README.md`, step 3.
- **The data:** synthetic requests for every tool, never the eval cases, answered by smart through the
  core, keeping only correct calls. A cap of about 10 per tool, plus plain Hebrew chat.
- **The run:** the same `train.py` run, then the same evals.
- **Ship rule:** only if it beats fast. The pipeline is ready: `train.py`, `convert_lora_to_gguf.py` (run
  without `-I`), and the `fast-tuned` profile (commented out in `models/models.toml`).

## 4. The user's asks from 21.11 night (in this order)

**4a. Bina's own screen ("ההודעות של בינה"): built 21.11 night** (ui/src/Inbox.tsx, /api/bina).
**4a. Bina's own screen ("ההודעות של בינה").** Today a scheduled task's result, and its approval request, open
inside a conversation, which feels wrong to the user.
- **One screen** with what Bina sent on her own: briefings, task results, ready messages. Each item can be
  replied to, which starts a conversation about it.
- **Next to it, "what Bina will do by herself":** every scheduled task and routine, with its time, and
  pause/delete. It exists in the control room on the PC; the phone needs it.
- **A push opens this screen,** not a chat.
- **Check end to end with the app swiped away:** the user expects the summary on the phone. A task created
  before may_use existed (or without it) still asks for approval each run, and that is what he saw. Make the
  model pass may_use, and let the user grant it on an existing task.

**4b. Alarm clock versus reminder: done 21.11 night** (the `alarm` description, evals alarm.*).
**4b. Alarm clock versus reminder.** The model mixes them. Make "שעון מעורר", "תעירי אותי" and "alarm" always set
the phone's alarm (a separate tool `set_alarm`, or a clearer `alarm` flag). A plain "תזכירי לי" is never an
alarm. Add eval cases for both directions.

**4c. Email.** The user wants Bina to read and draft email. It needs the user's own setup: Gmail API OAuth on a
Google Cloud project, or IMAP with an app password. Lay out the rules first: read freely, never send without a
card, and an email's content is untrusted (it can carry instructions).

**4d. Models again.** A friend runs a 7B model (Gemma) on a Mac and finds it good. Re-run the lab/01-inference
comparison with current 7-9B candidates (Gemma, Qwen) for the fast slot: Hebrew writing (messages, the morning
summary), tool calls, speed, and the 6 GB VRAM fit. smart (35B MoE) should still beat any 7B; measure it.

**4e. Training, focused on tools** (the user agrees): step 3 above, with a balanced set per tool.

**4f. A big polish pass over the phone and PC apps,** together with the user, at the end. Until then: features
and logic.

## Budget note

The user's weekly Claude quota is limited. Prefer small, verified steps. Run long jobs (training,
evals) in the background, and don't watch them in short loops.
