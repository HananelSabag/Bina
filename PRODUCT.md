# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

One React UI served by the core, shipped three ways: the Android app (Capacitor shell, the main
device), the laptop window (Chrome `--app` on the same UI), and a browser tab. Hebrew, RTL.

## Users

One person: the owner, a full-stack engineer, who runs Bina on his own laptop and uses her mostly
from his phone, at home and away (Tailscale). He judges the product by opening it on the phone and
using it, not by reading docs. Noise annoys him: stacked banners, too many approval cards, states
he can't read at a glance.

When he opens the app on the phone he is there to:
- **Reach the laptop through her:** the live camera, a specific file, a screenshot, a command.
- **See what's waiting:** a reminder that went off, a WhatsApp message she prepared, an approval,
  a task's result.
- **Set something up:** a reminder, a routine, a daily message, a task she runs on her own.
- Ask her things in chat, as the way all of the above starts.

The laptop is second: the same app in a window, plus the control room.

## Product Purpose

A Jarvis-style personal assistant that runs locally (llama.cpp on a 6 GB laptop GPU), knows the
owner (memory, profile, contacts, calendar), acts through typed tools behind an approval gate, and
reaches out on her own (reminders, routines, scheduled tasks, push). Success: one look at the phone
tells him what is happening and what waits for him, and anything he wants done takes one sentence
or one tap.

## Positioning

Not a cloud chatbot: she lives on his own machine, can reach that machine (camera, screen, files,
commands) and his phone (calendar, alarms, WhatsApp hand-off), and nothing leaves without his say.
A cloud assistant can't truthfully claim either.

## Operating Context

- Phone in hand, often for seconds: a notification tap, a quick ask, a glance at what's waiting.
- Laptop at the desk: longer conversations, dropping files, the control room for debugging.
- The model can be unloaded (game mode, card busy) or loading; the app must say so plainly and
  never block reading what's already there.
- Everything works over the WebSocket event protocol (`ui/src/protocol.ts`); approvals, push,
  local notifications and the phone's calendar/alarms are part of the product, not extras.

## Capabilities and Constraints

- Chat with streaming, tool steps, approval cards (write-level tools wait; some are quiet), files
  both ways, image viewer, interactive pages Bina makes (`make_page`), voice in and out.
- Time-based things, today split across names: reminders (once/repeating, nag "until done",
  phone alarm, calendar event), routine messages (WhatsApp text she writes at fire time, sent by
  the owner through a wa.me tap), scheduled tasks (a full turn she runs on her own), birthdays.
- The control room: model/GPU/context, live activity, tools on/off, what she made, memory,
  security and devices, evals, the call log. Laptop first; on the phone a one-line status.
- Settings: phone permissions, about me, memories and suggestions, contacts, camera code, server
  address, devices/pairing.
- Must not break: the protocol, the approval gate, notifications, the 220 tests. Presentation and
  flows can change; capabilities are removed only with the owner's OK.
- The repo is public: no personal data in code, docs, or screenshots (demo data only).

## Brand Commitments

- Name: בינה (Bina). She speaks in the feminine in Hebrew; the user-facing language is Hebrew.
- The app icon / emblem exists (a network orb, recently gilded); its look is open to change with
  the rest.
- Feel the owner asked for: premium and modern, "like Jarvis"; explicitly not a console and not a
  website. Earlier rounds he rejected: liquid glass with an amber lamp on ink, Frank Ruhl serif
  for Bina's voice, the 1.2–1.5 redesign, the warm-ink-and-gold palette. Those are evidence, not
  authority.

## Evidence on Hand

- `docs/ux/bina-ux-audit-2026-11-24.md`: measured problems (8 banners stacking to 618 px over the
  chat, 18 open cards in "what she sent", secondary text at 3.49:1 dark / 2.59:1 light, one
  vocabulary missing across screens).
- No real screenshots may be published; demo data must be visibly made up.

## Product Principles

1. What waits for him comes first, once, in one place; nothing covers the chat or the composer.
2. One word per thing across every screen and notification; a state is text, not only colour.
3. Reaching the laptop is a first-class action, not a chat trick.
4. The phone is the product; the laptop gets more room, not a different app.
5. Quiet by default: she reports when it matters, and the rest is one tap away.

## Accessibility & Inclusion

Hebrew RTL throughout; body text at least 4.5:1; touch targets around 48 dp; visible focus and
keyboard paths on the laptop; reduced motion respected.
