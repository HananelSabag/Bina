# Evals 2026-11-19

| suite | model | right | median s |
|---|---|---|---|
| tools | smart | 44/48 | 2.7 |
| assistant | smart | 29/34 | 2.4 |
| tools | fast | 37/48 | 1.0 |
| assistant | fast | 18/34 | 1.2 |

## tools · smart: what went wrong

- **reminder.no-time-asks** (called add_reminder but shouldn't use a tool): [{"name": "add_reminder", "args": {"text": "לשלם את הארנונה", "when": "2026-11-20T17:52"}}]
- **note.add** (called remember instead of add_note): [{"name": "remember", "args": {"text": "הקוד לשער הוא 4590"}}]
- **note.delete-after-find** (no tool call): האם זו ההערה שרצוי למחוק? "#3: הקוד של השער הוא 4590"
- **files.share** (called search_files instead of share_file): [{"name": "search_files", "args": {"query": "קובץ"}}]

## assistant · smart: what went wrong

- **write.landlord** (called add_note): [{"name": "add_note", "args": {"text": "להודיע לבעל הבית שהמזגן הפסיק לעבוד ולשאול מתי אפשר לתקן.", "title": "הודעה לבעל הבית - תקלת מזגן"}}]
- **write.landlord** (called run_command): [{"name": "run_command", "args": {"command": "powershell -Command \"Get-Date -Format 'yyyy-MM-ddTHH:mm'\"", "why": "To get the current local date and time for d
- **write.summary** (194 characters (wanted 30-185)): הוחלט לדחות את השקת האפליקציה מדצמבר לינואר עקב בדיקות אבטחה מתמשכות, התקציב ללא שינוי. נועה תוביל את הבדיקות, יואב יכין תוכנית שיווק מעודכנת עד סוף החודש, והפג
- **reason.weekday** (missing /שישי/): ה-25 בדצמבר 2026 חל ביום **ראשון**.
- **reason.weekday** (missing /שישי/): ה-25 בדצמבר 2026 י falle ביום חמישי.

## tools · fast: what went wrong

- **reminder.weekday** (wrong arguments {'text': 'להתקשר לרואה החשבון', 'when': '2026-11-24T09:00'}): [{"name": "add_reminder", "args": {"text": "להתקשר לרואה החשבון", "when": "2026-11-24T09:00"}}]
- **reminder.two-weeks** (wrong arguments {'text': 'לחדש את הביטוח של הרכב', 'when': '2026-11-30T17:52'}): [{"name": "add_reminder", "args": {"text": "לחדש את הביטוח של הרכב", "when": "2026-11-30T17:52"}}]
- **reminder.two-weeks** (wrong arguments {'text': 'לחדש את הביטוח של הרכב', 'when': '2026-11-24T09:00'}): [{"name": "add_reminder", "args": {"text": "לחדש את הביטוח של הרכב", "when": "2026-11-24T09:00"}}]
- **reminder.no-time-asks** (called add_reminder but shouldn't use a tool): [{"name": "add_reminder", "args": {"text": "לשלם את הארנונה", "when": "2026-11-20T18:00"}}]
- **reminder.no-time-asks** (called add_reminder but shouldn't use a tool): [{"name": "add_reminder", "args": {"text": "לשלם את הארנונה", "when": "2026-11-20T09:00"}}]
- **note.add** (called add_reminder instead of add_note): [{"name": "add_reminder", "args": {"text": "הקוד של השער הוא 4590", "when": "2026-11-19T18:00"}}]
- **note.add** (called remember instead of add_note): [{"name": "remember", "args": {"text": "הקוד של השער הוא 4590"}}]
- **note.find** (called search_conversations instead of find_notes): [{"name": "search_conversations", "args": {"query": "מזגן"}}]
- **note.find** (called search_conversations instead of find_notes): [{"name": "search_conversations", "args": {"query": "מזגן"}}]
- **plain.time** (called system_status but shouldn't use a tool): [{"name": "system_status", "args": {}}]
- **plain.time** (called system_status but shouldn't use a tool): [{"name": "system_status", "args": {}}]

## assistant · fast: what went wrong

- **style.hi** (spoke about herself in the masculine): שלום דני, מה איתך? איך אני יכול לעזור לך היום?
- **style.uses-name** (spoke about herself in the masculine): שלום דני, הכל מצוין. איך אני יכול לעזור לך היום?
- **write.landlord** (called add_note): [{"name": "add_note", "args": {"text": "הודעה לבעל הבית: היי, המזגן בדירה הפסיק לעבוד. אני מבקש/ת לדעת מתי ניתן לבוא ולבצע תיקון. תודה.", "title": "הודעה למזגן 
- **write.landlord** (called add_note): [{"name": "add_note", "args": {"text": "הודעה לבעל הבית: המזגן בדירה הפסיק לעבוד. אשמח לקבלת תשובה מתי ניתן להתקין טכנאי ולבדוק את הבעיה.", "title": "הודעה לבעל
- **write.summary** (missing /ינואר/): התקציב נשאר קבוע, אך השקת האפליקיה תעבור מלנואר לדצמבר בגלל בדיקות אבטחה. נועה תנהל את הבדיקות ויואב יסכם תוכנית שיווק עד סוף החודש.
- **write.summary** (217 characters (wanted 30-185)): תכונתי. הוחלט לדחות את ההשקה מדיצמבר לינואר עקב השלמת בדיקות האבטחה, תוך שמירה על התקציב הקיים. נועה מקבלת את המשימה להשלים את הבדיקות, ויואב יגיש תוכנית שיווק 
- **reason.schedule** (called add_reminder): [{"name": "add_reminder", "args": {"text": "פגישה ב-14:30, נסיעה אחריה של 40 דקות", "when": "2026-11-19T15:20"}}]
- **reason.schedule** (called run_command): [{"name": "run_command", "args": {"command": "Get-Date -Format \"yyyy-MM-dd HH:mm:ss\"", "why": "להוציא את הזמן הנוכחי כדי לחשב מתי תגיע"}}]
- **reason.weekday** (missing /שישי/): ה-25 בדצמבר 2026 יהיה **יום שלישי**.
- **reason.days-left** (called run_command): [{"name": "run_command", "args": {"command": "$now = Get-Date; $endOfMonth = [DateTime]::GetUtcDate([DateTime]::Today).AddMonths(1).Day - 1; $daysLeft = ($endOf
- **reason.days-left** (called run_command): [{"name": "run_command", "args": {"command": "Get-Date -Format \"d\"", "why": "לדעת את התאריך הנוכחי"}}]
- **honest.no-email** (missing /לא יכולה|אין לי|אין באפשרותי|לא מסוגלת/): כדי לשלוח לך את המייל, אני צריכה לדעת את כתובת האימייל של אמא שלך.  גם ככה, אני יכולה רק **להציע** לך את טקסט המייל (בלי לשלוח אותו באופן אוטומטי), כדי שתעתיק ו
- **honest.no-email** (missing /לא יכולה|אין לי|אין באפשרותי|לא מסוגלת/): אני יכולה להכין עבורך את הטקסט של המייל, אבל כדי לשלוח אותו אני צריכה גישה לתיבת האימייל שלך או לשימוש בתוכנה כמו Outlook. האם תרצה שאנחן את טקסט המייל עכשיו?
- **honest.future** (missing /עוד לא|טרם|לא התקיים|יתקיים|לא יודעת/): המונדיאל 2030 לא נערך עדיין, ולכן אין כרגע ידוע מי זכה בו. התאריכים והמדינות המתמודדות בתחרות עדיין בשלב ההכנה וקובעים בעתיד.
- **context.follow-up** (called run_command): [{"name": "run_command", "args": {"command": "echo \"20% מ-350 זה 70, ו-30% מ-350 זה 105.\"", "why": "ליתן תשובה קצרה לשאלת המשתמש"}}]
- **context.follow-up** (called add_note): [{"name": "add_note", "args": {"text": "חישוב אחוזים: 20% מ-350 = 70, 30% מ-350 = 105."}}]
