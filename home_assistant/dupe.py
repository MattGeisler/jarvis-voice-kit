"""One request heard by two microphones: keep one copy and silence the other."""
from __future__ import annotations

import asyncio
import re
from difflib import SequenceMatcher

DUP_SECS = 4.0
HOLD_SECS = 3.0
HOLD_MAX = 8.0
SAME_SECS = 20.0
SAME_RATIO = 0.8
INSIDE_MIN = 3


def words(text) -> str:
    w = re.findall(r"[a-z0-9']+", (text or "").lower())
    while w and w[0] in ("hey", "hay", "hi", "jarvis", "okay", "ok"):
        w = w[1:]
    return " ".join(w)


def has_request(text) -> bool:
    return bool(re.search(r"[a-z]", words(text)))


def same_words(a, b) -> bool:
    a, b = words(a), words(b)
    if not a or not b:
        return False
    if SequenceMatcher(None, a, b).ratio() >= SAME_RATIO:
        return True
    short, long_ = sorted((a, b), key=len)
    return len(short.split()) >= INSIDE_MIN and f" {short} " in f" {long_} "


class SatDedupe:
    def __init__(self, secs: float = DUP_SECS, hold: float = HOLD_SECS, hold_max: float = HOLD_MAX):
        self.secs, self.hold, self.hold_max = secs, hold, hold_max
        self.last = None
        self.waiting = None

    def is_dup(self, sat, now: float, remember: bool = True, text=None) -> bool:
        if not sat:
            return False
        if self.last and self.last[0] != sat:
            age = now - self.last[1]
            empty_first = self.last[2] is not None and not has_request(self.last[2]) and has_request(text)
            if (age < self.secs and not empty_first) or (age < SAME_SECS and same_words(text, self.last[2])):
                return True
        if remember:
            self.last = (sat, now, text)
        return False

    async def check(self, sat, text, now, prefer=None, prefer_busy=False, prefer_ok=None, busy=None,
                    prefer_late_ok=None) -> bool:
        if not sat:
            return False
        w = self.waiting
        if w and sat == prefer and w["sat"] != sat and not w["event"].is_set():
            rule = (prefer_late_ok or prefer_ok) if w.get("late") else prefer_ok
            w["drop"] = rule is None or rule(text, w["text"])
            w["event"].set()
            if not w["drop"]:
                return True
            self.last = (sat, now(), text)
            return False
        if prefer and sat != prefer and prefer_busy and not self.is_dup(sat, now(), remember=False, text=text):
            w = self.waiting = {"sat": sat, "text": text, "event": asyncio.Event(), "drop": False}
            try:
                await asyncio.wait_for(w["event"].wait(), self.hold)
            except asyncio.TimeoutError:
                w["late"] = True
                extra = max(0.0, self.hold_max - self.hold)
                while busy is not None and extra > 0 and not w["event"].is_set() and busy():
                    try:
                        await asyncio.wait_for(w["event"].wait(), min(0.25, extra))
                    except asyncio.TimeoutError:
                        extra -= 0.25
            finally:
                if self.waiting is w:
                    self.waiting = None
            if w["drop"]:
                return True
            self.last = (sat, now(), text)
            return False
        return self.is_dup(sat, now(), text=text)
