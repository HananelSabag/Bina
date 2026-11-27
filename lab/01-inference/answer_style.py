"""Bina's answer style before and after the 19.11 change, on real questions.

  before - temperature 0.7 and the server's defaults, one shared 16K max_tokens, and the old prompt
           line "Be warm, direct and concise"
  after  - what the core sends now: chat.SAMPLING per mode (Qwen's numbers), chat.THINKING_BUDGET,
           and BASE_PROMPT's "practical, fit the length to the request" rules

It talks to the core's own llama-server, so it competes with the user for the one GPU slot: ask
before running it while Bina is in use. --yield-db waits while someone chatted in the last two
minutes, retries when the model was swapped away, and an interrupted run resumes from the JSON.

    uv run lab/01-inference/answer_style.py out.json [--reps 1] [--port 8082] [--only plain|think]
        [--yield-db D:/AI/bina-data/bina.db]
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import statistics
import time
import urllib.error
import urllib.request
from pathlib import Path

from bina import chat

OLD_LINE = "- Be warm, direct and concise. Answer in the language the user writes in; Hebrew is common.\n"
PROMPT_BEFORE = re.sub(r"- Be warm, direct and practical.*?(?=- In Hebrew)", OLD_LINE, chat.SYSTEM_PROMPT, flags=re.S)
assert PROMPT_BEFORE != chat.SYSTEM_PROMPT, "BASE_PROMPT changed: update the re.sub() above"

CONFIGS = {
    "before": (PROMPT_BEFORE, lambda think: {"temperature": 0.7, "max_tokens": 16384 if think else chat.MAX_ANSWER_TOKENS}),
    "after": (chat.SYSTEM_PROMPT, lambda think: {
        **chat.SAMPLING[think], "max_tokens": chat.MAX_THINKING_TOKENS if think else chat.MAX_ANSWER_TOKENS,
        **({"thinking_budget_tokens": chat.THINKING_BUDGET} if think else {})}),
}

# Real questions from the history, plus some that must stay long or need real reasoning.
PLAIN = [
    ("chat", "מה קורה בינה?"),
    ("fact", "וואלה מה היא בירת צרפת"),
    ("explain", "תסבירי לי מה זה KV cache"),
    ("neural", "תסבירי לי קצת איך דברים עובדים מבחינת רשתות נוירונים איך זה משתקף במחשב ? אני מבין שזה רשת ענקית אני מבין "
               "שיש נודים יש צמתים כל אחד מחליט וזה כאילו מדמה מוח נכון? מה ההגיון ?"),
    ("meta", "אם אני מתחיל לספר לך דברים את אוספת עלי נתונים? שמנו לך זכרון? או שעדיין לא? שיחה אחרת זה שיחה אחרת?"),
    ("code", "תכתבי לי פונקציית Python שמוצאת קבצים כפולים בתיקייה לפי hash ומחזירה אותם בקבוצות"),
    ("vague", "תעזרי לי לתכנן את השבוע"),
]
THINK = [
    ("fact", "וואלה מה היא בירת צרפת", r"פריז"),
    ("schedule", "יש לי פגישה ב-14:30 שנמשכת 90 דקות, ואחריה נסיעה של 40 דקות. אני מספיק להגיע עד 17:00? כמה זמן נשאר לי?",
     r"16:40|20 דק"),
    ("boxes", "יש שלושה ארגזים: אחד עם תפוחים, אחד עם תפוזים ואחד מעורב. כל שלוש התוויות שגויות. מותר להוציא פרי אחד "
              "מארגז אחד בלי להסתכל פנימה. מאיזה ארגז כדאי להוציא, ואיך מתקנים את כל התוויות?", r"מעורב"),
    ("closure", "למה הקוד הזה לא מדפיס [0, 1, 2]?\n```python\nfns = [lambda: i for i in range(3)]\nprint([f() for f in fns])\n```",
     r"2, 2, 2|late binding|i=i"),
]


def post(url: str, body: dict) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=900).read())


def latin_share(text: str) -> float:
    """Share of Latin letters in an answer, code removed: a sign of English leaking into Hebrew."""
    text = re.sub(r"```.*?```|`[^`]*`", "", text, flags=re.S)
    latin, hebrew = len(re.findall(r"[A-Za-z]", text)), len(re.findall(r"[\u0590-\u05FF]", text))
    return round(latin / max(1, latin + hebrew), 3)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--reps", type=int, default=1)
    ap.add_argument("--port", type=int, default=8082)
    ap.add_argument("--only", choices=["plain", "think"])
    ap.add_argument("--yield-db", help="the core's bina.db: pause while the user is chatting")
    args = ap.parse_args()
    base = f"http://127.0.0.1:{args.port}"

    def ntok(text: str) -> int:
        return len(post(f"{base}/tokenize", {"content": text})["tokens"]) if text else 0

    def wait_for_quiet() -> None:
        while True:
            busy = False
            if args.yield_db:
                db = sqlite3.connect(f"file:{args.yield_db}?mode=ro", uri=True)
                busy = time.time() - (db.execute("SELECT MAX(created_at) FROM messages").fetchone()[0] or 0) < 120
                db.close()
            try:
                urllib.request.urlopen(f"{base}/health", timeout=3)
                up = True
            except (urllib.error.URLError, OSError):
                up = False
            if up and not busy:
                return
            print(f"  waiting ({'user is chatting' if busy else 'model is not loaded'})", flush=True)
            time.sleep(30)

    jobs = ([(c, False, q, t, None) for c in CONFIGS for q, t in PLAIN] if args.only != "think" else []) + \
           ([(c, True, q, t, k) for c in CONFIGS for q, t, k in THINK] if args.only != "plain" else [])
    results = json.loads(Path(args.out).read_text(encoding="utf-8")) if Path(args.out).exists() else []
    done = {(r["config"], r["think"], r["q"], r["rep"]) for r in results}
    for n, (cfg, think, q, text, check) in enumerate(jobs, 1):
        system, params = CONFIGS[cfg]
        for rep in range(args.reps):
            if (cfg, think, q, rep) in done:
                continue
            body = {"messages": [{"role": "system", "content": system}, {"role": "user", "content": text}],
                    "chat_template_kwargs": {"enable_thinking": think}, **params(think)}
            while True:
                wait_for_quiet()
                t0 = time.time()
                try:
                    d = post(f"{base}/v1/chat/completions", body)
                    break
                except (urllib.error.URLError, ConnectionError, TimeoutError) as e:  # model swapped mid-answer
                    print(f"  retrying after: {e}", flush=True)
            msg = d["choices"][0]["message"]
            answer, reasoning = msg.get("content") or "", msg.get("reasoning_content") or ""
            tps = d["timings"]["predicted_per_second"]
            r = {"config": cfg, "think": think, "q": q, "rep": rep, "wall_s": round(time.time() - t0, 1),
                 "reason_tok": ntok(reasoning), "answer_tok": ntok(answer), "tps": round(tps, 1),
                 "finish": d["choices"][0]["finish_reason"], "latin": latin_share(answer),
                 "correct": bool(re.search(check, answer)) if check else None, "answer": answer, "reasoning": reasoning}
            results.append(r)
            print(f"[{n}/{len(jobs)}] {cfg:6} think={int(think)} {q:8} rep{rep} answer={r['answer_tok']:4}t "
                  f"reason={r['reason_tok']:5}t wall={r['wall_s']:5}s latin={r['latin']} correct={r['correct']}", flush=True)
            json.dump(results, open(args.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    print("\nmedians (answer tokens / reasoning tokens / wall s), max latin share, correct:")
    for think in (False, True):
        for cfg in CONFIGS:
            rs = [r for r in results if r["config"] == cfg and r["think"] == think]
            if not rs:
                continue
            ok = [r["correct"] for r in rs if r["correct"] is not None]
            print(f"  think={int(think)} {cfg:6} answer={statistics.median(r['answer_tok'] for r in rs):6.0f} "
                  f"reason={statistics.median(r['reason_tok'] for r in rs):6.0f} wall={statistics.median(r['wall_s'] for r in rs):6.1f} "
                  f"latin={max(r['latin'] for r in rs):.3f} correct={sum(ok)}/{len(ok)}")


if __name__ == "__main__":
    main()
