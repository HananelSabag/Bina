# Bina · design system: security print under a sky (1.8, 30.11)

One engraving ink over a sky: blue at the top melting into white. Everything that waits for the owner is a note in
that ink, acted on in place; every tool is a tap away and runs in its own sheet. First approved from
`docs/ux/redesign/a-security-print.html` (28.11), then moved under the sky with a navy ink at his request (30.11).
Source: `ui/src/theme.css`, `notes.css`, `shell.css`, `tools.css`, `engraving.ts`.

## Color

One ink. A kind of thing (approval, message, reminder, task) reads from its engraving, icon and word, never a hue.

| Token | Day | Evening | Role |
|---|---|---|---|
| `--sky-bg` | `#a3cbef` → `#ffffff` by 74% | `#1b3d6b` → `#0a1729` | the page: a sky (not `--sky`, an old hue name now mapped to the ink) |
| `--paper` | `#f2f6fb` | `#0d1b2e` | inputs, quiet surfaces |
| `--sheet` | `#ffffff` | `#13243c` | sheets, tiles, the composer, my messages |
| `--ink` / `--ink-2` / `--ink-3` | `#10233d` / `#3f5068` / `#56657b` | `#e6eef8` / `#b2c2d6` / `#93a4ba` | text, secondary, meta |
| `--rule` | `#cad6e3` | `#253a55` | hairlines between rows |
| `--note` | `#1d4a86` (deep sky navy) | `#a6cdf2` | notes, the primary action, links, badges, the Claude tile |
| `--note-fg` | `#ffffff` | `#0c1c33` | text on a note |
| `--tint` | paper + 10% note | `#10213a` | kind badges, pressed tiles |
| `--error` | `#a2233a` | `#ff8d8d` | errors only |

The old names (`--accent`, `--glass`, `--sun`, `--rose`…) are mapped onto these roles, so older screens follow.
No glass, glow or blur. Day is the default; evening is one tap away in Bina's status sheet.

## Type

Assistant (variable, bundled through @fontsource) for every voice. Tabular figures for times. Sizes: body 16,
Bina's answers 17/1.6, row titles 16 bold, times 19 bold, note titles 20 bold, view titles 24 extra-bold. In lists,
rank comes from weight before size.

## Components

- **Note** (`Note.tsx`): one waiting item, its kind's engraving as a CSS mask, the kind label and time, the title,
  one primary (white on ink) and one ghost action. Approvals add the lines, the code, a PIN field and the countdown.
- **NoteStack**: the newest note open, up to three peeking behind it in deeper shades of the same ink, "ועוד N".
- **Rows**: time · title and meta · kind badge, ruled with hairlines. Never boxed cards.
- **Tiles**: the laptop's four actions (live view, screenshot, a file, a command).
- **Shell** (`Shell.tsx`): phone header (rosette, name, one status line), the tab bar
  (היום · כלים · לו״ז · שיחה). From 900px a rail with the conversations; from 1180px today's column beside the chat.
- **Rosette** (`Rosette.tsx`): Bina's mark, drawn from math in `engraving.ts`.

## Words

One vocabulary everywhere: מחכה לך · תזכורת · הודעה · משימה · הסתיימה · נכשלה · פתיחה ב-WhatsApp · כבר שלחתי.
A state is always said in words, never only by color.

## Motion

Exponential ease-out (`cubic-bezier(.16, 1, .3, 1)`), 150–450 ms. The rosette turns while she writes, draws itself
while a model loads, and goes faint in game mode. Approving stamps the rosette as a seal before the note leaves.
Reduced motion turns all of it off.

## Tools (30.11)

- **ToolsView** (`ToolsView.tsx`): the Claude tile in the ink on top, then the tools in groups (המחשב · לזמן · מידע · זיכרון · יצירה) as tiles.
- **ToolSheets** (`ToolSheet.tsx`, `tools.css`): one sheet, a stack of pages. The tool (its input, or why it can't run and the button that fixes that) → the run (rosette turning, what is happening, how long; "אפשר לסגור") → the tool's own card, in the ink with the approval engraving, when he has to see what will run → the result. A page opened from a result goes on top of it, and back (the chevron, the phone's gesture, Escape) returns. Claude is a thread, kept on the computer.
- **Outcome** (`Outcome.tsx`, `outcome.css`): a view per kind of result, on hairline rows; the actions are `.tool-chip`s under what they act on. A saved thing can be edited or deleted there, a scheduled one leads to the schedule, a file opens or downloads from its row. Units and paths inside Hebrew go in `<bdi>`.
- **What went wrong** (`Trouble`): the words, the one button that puts it right filled in ink, technical words folded away. Red is only the icon.
- **At a glance**: Home has "רצים עכשיו" (a turning rosette per run) above "מחכה לך" (cards to approve, results unread); the header says עובדת. **ConnectionNote** names the cause of being offline (Tailscale off, no internet, network blocked, the computer asleep, Bina not running) and what to do.
- The icon (`ui/scripts/make_icons.py`): a white rosette on a sky square, deep blue at the top.
