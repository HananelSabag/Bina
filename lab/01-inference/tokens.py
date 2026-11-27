"""How does the tokenizer see Hebrew vs English?

Runs llama-tokenize (vocabulary only, no GPU) on the same sentences in both
languages, prints tokens per word, and shows how single words are split.

    uv run lab/01-inference/tokens.py            # fast model's tokenizer
    uv run lab/01-inference/tokens.py smart
"""

from __future__ import annotations

import subprocess
import sys

from bina import models

PAIRS = [
    ("Remind me tomorrow at five to call my mother.",
     "תזכיר לי מחר בחמש להתקשר לאמא שלי."),
    ("What's on my calendar this week?",
     "מה יש לי ביומן השבוע?"),
    ("Summarize the messages I got today and tell me if anything is urgent.",
     "תסכם לי את ההודעות שקיבלתי היום ותגיד לי אם יש משהו דחוף."),
    ("Tomorrow will be rainy, so it's worth taking an umbrella.",
     "מחר יהיה גשום, אז כדאי לקחת מטרייה."),
    ("I need to buy milk, eggs, bread and coffee on the way home.",
     "אני צריך לקנות חלב, ביצים, לחם וקפה בדרך הביתה."),
]

# Hebrew glues prefixes (ו, ה, ב, כש, ש...) and suffixes onto words.
WORDS = ["שלום", "שלומך", "וכשהתקשרתי", "ההודעות", "מטרייה", "umbrella", "understanding", "calendar"]


def tokenize(reg: models.Registry, model: models.ModelProfile, text: str) -> list[tuple[int, str]]:
    out = subprocess.run(
        [str(reg.tool("llama-tokenize")), "-m", str(model.path), "--stdin", "--no-bos", "--log-disable"],
        input=text.encode("utf-8"),
        capture_output=True,
        check=True,
    )
    pieces = []
    for line in out.stdout.splitlines():  # b"  1234 -> 'piece'"
        tid, sep, piece = line.partition(b" -> ")
        if sep:
            pieces.append((int(tid), piece.strip()[1:-1].decode("utf-8", errors="replace")))
    return pieces


def main() -> None:
    reg = models.load()
    model = reg.get(sys.argv[1] if len(sys.argv) > 1 else "fast")
    print(f"tokenizer of {model.path.name}\n")

    print(f"{'':4}{'EN words':>9}{'EN tok':>8}{'tok/word':>9}   {'HE words':>9}{'HE tok':>8}{'tok/word':>9}   HE/EN")
    total_en = total_he = 0
    for i, (en, he) in enumerate(PAIRS, 1):
        t_en, t_he = len(tokenize(reg, model, en)), len(tokenize(reg, model, he))
        w_en, w_he = len(en.split()), len(he.split())
        total_en, total_he = total_en + t_en, total_he + t_he
        print(f"{i:<4}{w_en:>9}{t_en:>8}{t_en / w_en:>9.2f}   {w_he:>9}{t_he:>8}{t_he / w_he:>9.2f}   {t_he / t_en:5.2f}")
    print(f"\nsame meaning: Hebrew used {total_he / total_en:.2f}x the tokens of English\n")

    for word in WORDS:
        pieces = tokenize(reg, model, word)
        shown = " | ".join(p for _, p in pieces)
        print(f"{word:>15}  {len(pieces)} tokens:  {shown}")


if __name__ == "__main__":
    main()
