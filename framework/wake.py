"""The second opinion on the wake word.

A small wake word model runs all the time and is easily fooled by a television. So the first words of the text must hold
the name too. Speech to text often misspells a name, so close spellings count.
"""
import re
from difflib import SequenceMatcher

NAME = "jarvis"
GREETINGS = {"hey", "hi", "ok", "okay"}
CLOSE = 0.72  # 1 = the same spelling
FIRST_WORDS = 3


def split_wake(text):
    """-> (was the name in the first words?, the text after it)"""
    parts = list(re.finditer(r"[A-Za-z']+", text))[:FIRST_WORDS]
    for i, m in enumerate(parts):
        if SequenceMatcher(None, m[0].lower(), NAME).ratio() >= CLOSE:
            return True, text[m.end():].lstrip(" ,.!?")
        if m[0].lower() not in GREETINGS and i:
            break
    return False, text.strip()
