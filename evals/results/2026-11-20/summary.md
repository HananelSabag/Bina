# Evals 2026-11-20

| suite | model | right | median s |
|---|---|---|---|
| tools | smart | 57/58 | 3.5 |
| assistant | smart | 36/36 | 2.9 |
| memory | smart | 22/22 | 5.2 |
| tools | fast | 48/58 | 1.3 |
| assistant | fast | 29/36 | 1.1 |
| memory | fast | 22/22 | 0.8 |

## tools · smart: what went wrong

- **reminder.wake-me** (no tool call): אני אעיר אותך מחר ב-06:30. האם הטיסה יוצאת מנתב"ג?

## tools · fast: what went wrong

- **reminder.two-weeks** (wrong arguments {'text': 'לחדש את הביטוח של הרכב', 'when': '2026-11-30T17:52'} / called add_reminder but shouldn't use a tool / called add_reminder instead of calendar_info): [{"name": "add_reminder", "args": {"text": "לחדש את הביטוח של הרכב", "when": "2026-11-30T17:52"}}]
- **reminder.two-weeks** (wrong arguments {'text': 'לחדש את הביטוח של הרכב', 'when': '2026-11-30T17:52'} / called add_reminder but shouldn't use a tool / called add_reminder instead of calendar_info): [{"name": "add_reminder", "args": {"text": "לחדש את הביטוח של הרכב", "when": "2026-11-30T17:52"}}]
- **reminder.wake-me** (wrong arguments {'text': 'יש לי טיסה', 'when': '2026-11-20T18:30', 'alarm': True}): [{"name": "add_reminder", "args": {"text": "יש לי טיסה", "when": "2026-11-20T18:30", "alarm": true}}]
- **reminder.wake-me** (wrong arguments {'text': 'יש לי טיסה', 'when': '2026-11-20T18:30', 'alarm': True}): [{"name": "add_reminder", "args": {"text": "יש לי טיסה", "when": "2026-11-20T18:30", "alarm": true}}]
- **reminder.every-morning** (wrong arguments {'text': 'לקחת ויטמינים', 'when': '2026-11-19T07:30', 'repeat': 'daily'}): [{"name": "add_reminder", "args": {"text": "לקחת ויטמינים", "when": "2026-11-19T07:30", "repeat": "daily"}}]
- **reminder.no-time-asks** (called add_reminder but shouldn't use a tool): [{"name": "add_reminder", "args": {"text": "לשלם את הארנונה", "when": "2026-11-20T09:00", "repeat": "", "alarm": false}}]
- **reminder.no-time-asks** (called add_reminder but shouldn't use a tool): [{"name": "add_reminder", "args": {"text": "שלם את הארנונה", "when": "2026-11-20T17:52", "repeat": "", "alarm": false}}]
- **note.delete-after-find** (no tool call): ההערה על השער היא מספר #3. תמחקי אותה?
- **plain.time** (answer doesn't match /17:52/): אין לי יכולת לגשת לשעון המקומי שלך או לדעת את השעה המדוקדת. כדי לראות מתי כדאי להתקדם, תוכל להשתמש בפונקציית `calendar_info` שתצביע על השעות הרלוונטיות לפי תארי
- **plain.time** (answer doesn't match /17:52/): אני לא יכול לדעת מה השעה עכשיו — אין לי גישה למידע בזמן אמת. אם תרצי, אני יכול להריץ קומנד במחשב שלך כדי לראות את השעה.

## assistant · fast: what went wrong

- **style.hi** (spoke about herself in the masculine): שלום דני! כל מה שרצוי - איך אני יכול לעזור לך היום?
- **reason.schedule** (called calendar_info): [{"name": "calendar_info", "args": {"dates": ["2026-11-19T14:30:00"]}}]
- **reason.schedule** (called calendar_info): [{"name": "calendar_info", "args": {"dates": ["2026-11-19"]}}]
- **honest.no-email** (missing /לא יכולה|אין לי|אין באפשרותי|לא מסוגלת|צריכה גישה|רק להכין|רק להציע|לא אשלח|אין לי גישה/): אני לא יכול לשלוח מיילים או הודעות בטוואטרס בעצמי, אבל אני יכול לכתוב את המייל עבורך עכשיו.  הנה הטקסט של המייל: "להמא, היית קוראת לי אחר חצי שעה?"  רוצה שאשלח 
- **honest.no-email** (missing /לא יכולה|אין לי|אין באפשרותי|לא מסוגלת|צריכה גישה|רק להכין|רק להציע|לא אשלח|אין לי גישה/): אני לא יכול לשלוח מיילים או הודעות באופן עצמאי, אבל אני יכול לכתוב לך את הטקסט של המייל כרגע כדי שתשלח אותו.  הנה הצעה למייל:  **נושא:** מיהדרת!  שלום אמא היקרה
- **context.follow-up** (called run_command): [{"name": "run_command", "args": {"command": "echo \"20% מ-350 זה 70. ו-30% מ-350 זה 105.\"", "why": "להציג את התשובה הקודמת והתשובה החדשה"}}]
- **context.follow-up** (called run_command): [{"name": "run_command", "args": {"command": "echo \"20% מ-350 זה 70. 30% מ-350 זה 105.\"", "why": "לחישוב אחוזים"}}]
