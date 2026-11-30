"""A demo core with made-up data, for screenshots and design work (28.11). Never touches the real data folder.

    uv run scripts/demo.py seed     # (re)write the demo data: conversations, reminders, a WhatsApp message, tasks
    uv run scripts/demo.py up       # a second core on :8421 against that data, no model loaded

Then `npm run dev` in ui/ with BINA_CORE=127.0.0.1:8421 (port 5174 in the launch config), pair it with a code from
POST /api/pairing on the demo core, and take shots with ui/scripts/shots.mjs. Everything here is invented: no real
names, numbers or places.
"""
import os
import sys
import tempfile
import time
from pathlib import Path

HOME = Path(tempfile.gettempdir()) / "bina-demo"
os.environ["BINA_AI_HOME"] = str(HOME)  # before bina reads its settings: the data folder lives under it

from bina import cli  # noqa: E402
from bina.store import Store  # noqa: E402


def seed() -> None:
    data = HOME / "bina-data"
    data.mkdir(parents=True, exist_ok=True)
    db = data / "bina.db"
    if db.exists():
        db.unlink()
    s = Store(db)
    now = time.time()
    hour = 3600

    c1 = s.create_conversation("תכנון סוף השבוע")
    s.add_message(c1["id"], "user", "מה מזג האוויר בשבת? רוצה לצאת לטיול בבוקר")
    s.add_message(c1["id"], "assistant", "בשבת צפוי בהיר, 22° בצהריים ו-14° בבוקר. רוח קלה ממערב.\n\n"
                  "לטיול בוקר זה מצוין: כדאי לצאת עד 9:00, לקחת שכבה דקה ולפחות ליטר וחצי מים לאדם.")
    s.add_message(c1["id"], "user", "תזכירי לי בשישי בערב להכין תיק")
    s.add_message(c1["id"], "assistant", "קבעתי: **שישי, 20:00** · להכין תיק לטיול.")
    c2 = s.create_conversation("סיכום מסמך ביטוח")
    s.add_message(c2["id"], "user", "תסכמי לי את הפוליסה ששלחתי")
    s.add_message(c2["id"], "assistant", "שלוש נקודות שחשוב לדעת:\n\n1. השתתפות עצמית 450 ₪ לכל תביעה.\n"
                  "2. כיסוי לנזקי מים רק מצנרת גלויה.\n3. חידוש אוטומטי ב-1 בינואר, אפשר לבטל עד 30 יום לפני.")
    s.create_conversation("רעיונות לארוחת ערב")

    s.add_contact("דנה", "972500000001")
    s.add_contact("אבא", "972500000002")

    r = s.add_reminder("להוציא את הכביסה", now - 120)
    s.set_reminder_state(r["id"], "fired")
    s.add_reminder("לשתות מים", now + 0.5 * hour, repeat="hours/2@08:00-22:00")
    s.add_reminder("להתקשר לרופא שיניים", now + 3 * hour, nag=1)
    s.add_reminder("להכין תיק לטיול", now + 30 * hour)
    s.add_reminder("יום הולדת לאבא", now + 5 * 24 * hour, repeat="yearly")
    m = s.add_reminder("בוקר טוב לדנה", now - 600, send_to="972500000001", compose="בוקר טוב חם ואוהב", repeat="daily")
    s.set_reminder_message(m["id"], "בוקר טוב אהובה ☀️ שיהיה לך יום רגוע ומלא דברים טובים")
    s.set_reminder_state(m["id"], "fired")
    s.add_reminder("סיכום בוקר", now + 14 * hour, repeat="daily",
                   task="יומן, תזכורות ומזג אוויר להיום, בשלוש שורות", allowed="weather")
    s.add_reminder("מחירי טיסות לאילת", now + 2 * 24 * hour, repeat="weekly",
                   task="לבדוק מחירי טיסות לאילת בסוף החודש", allowed="web_search")
    s.add_reminder("השכמה", now + 10 * hour, alarm=True, repeat="workdays")

    s.add_memory("גר בתל אביב, עובד מהבית בימי שלישי")
    s.add_memory("אוהב קפה שחור בלי סוכר")
    s.add_note("רשימת קניות: חלב, ביצים, לחם, עגבניות", "קניות")
    s.add_note("הקוד של חניון הבניין: 1357", "חניה")
    (data / "profile.md").write_text("קוראים לי דני. פני אליי בלשון זכר.\n", encoding="utf-8")  # a made-up owner
    print("demo data in", db)


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else ""
    if what == "seed":
        seed()
    elif what == "up":
        cli.main(["up", "--port", "8421", "--no-model"])
    else:
        print(__doc__)
        sys.exit(2)
