---
version: 1
slug: "ui-src-app-tsx"
primary_target: "ui/src/App.tsx"
related_targets: ["ui/src/Chat.tsx"]
---

# Bina app shell (phone first, laptop second)

Mode: operate. Audience: the owner, phone in hand for seconds; laptop for longer work.
Job: see what waits for him and act in one tap; set things up in a sentence; reach the laptop; ask.
Approved mockup: docs/ux/redesign/a-security-print.html (one-ink revision of 28.11).

## Direction contract

THESIS: What waits for you is a stack of banknotes in one ink, each acted on in place. It refuses the blank chat screen with banners stacked over it.

OWN-WORLD: Security paper tinted from a single ink (banknote green #1e5541), engraving-ink text, white guilloche engraving per kind (approval, message, reminder, task), a microprint rule under the header, and a guilloche rosette as Bina's mark. Assistant for every voice, tabular figures. Hairline-ruled rows instead of cards. Evening version: the ink becomes the ground.

STORY: He opens the app, sees how many things wait and the top one already open, acts with one tap, glances at what's next today, and asks or reaches the laptop from the same screen.

FIRST VIEWPORT: Phone: header with the rosette, "בינה" and a one-line status; "מחכה לך" with the front note open and up to three peeking behind; "בהמשך היום" rows; tab bar (היום · שיחה · לו״ז · מחשב). Laptop: rail with nav and conversations, chat in the middle, today's column at the side.

FORM: own grounded candidate 6 of 7 (banknote security print), assigned by the roll. seed:a784fc9a4f484442

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance

## Signature interaction and motion

The rosette turns while she writes and draws itself while a model loads; approving stamps the rosette as a seal on the note before it leaves the stack. Motion is exponential ease-out, 250–450 ms, no floating glows.

## Open decisions

- Creating from a sentence goes through Bina (her tools save it, her reply shows what she set); a dry-run preview before saving needs core support and is not built yet.
