"""Words -> command, with plain rules. No language model and no Home Assistant import, so it is quick and easy to test.

parse(text) gives a dict {"kind": ..., ...} or None. None means "not a house command", and the agent goes on to the next
step. The rules claim only what is clear, because a wrong claim does the wrong thing in the house.

To add a command: write a parse_ function here, add it to RULES, and add a do_ method with the same kind in engine.py.
"""
import re

LIGHTS = {"library": "light.library", "greenhouse": "light.greenhouse", "workshop": "light.workshop"}
UNITS = {"second": 1, "minute": 60, "hour": 3600}
NUMBERS = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}
NUMBERS.update(a=1, an=1, fifteen=15, twenty=20, thirty=30, forty=40, fifty=50, sixty=60)


def clean(text):
    text = re.sub(r"[^\w%'.]+", " ", text.lower())
    text = re.sub(r"\.(?!\d)", " ", text)  # the dot in "1.5" stays
    text = re.sub(r"\b(?:please|could you|can you|would you)\b", " ", text)
    return " ".join(text.split())


def number(word):
    """"7", "seven" or "twenty five" -> a number, else None"""
    if word.isdigit():
        return int(word)
    parts = [NUMBERS.get(w) for w in word.split()]
    if None in parts or len(parts) == 2 and not (parts[0] in (20, 30, 40, 50) and parts[1] in range(1, 10)):
        return None
    return sum(parts)


def seconds(text):
    """"ten minutes and 30 seconds" -> 630. 0 when the text is not a length and nothing else: then it is better to ask."""
    text = re.sub(r"\bhalf an hour\b", "30 minutes", text)
    text = re.sub(r"^(an|one) hour and a half$", "90 minutes", text)
    if not re.fullmatch(r"(?:(?:and )?(?:\d+|[a-z]+(?: [a-z]+)?) (?:second|minute|hour)s? ?)+", text):
        return 0
    found = [(number(n), unit) for n, unit in re.findall(r"(?:and )?(\d+|[a-z]+(?: [a-z]+)?) (second|minute|hour)s?", text)]
    return 0 if any(n is None for n, _ in found) else sum(n * UNITS[unit] for n, unit in found)


def parse_timer(t):
    if re.fullmatch(r"(?:cancel|stop) (?:the |my )?timer", t):
        return {"kind": "timer_cancel"}
    if m := re.fullmatch(r"(?:set|start) (?:(?:a|an|the|my) )?(?:(.+) )?timer(?: for (.+))?", t):
        return {"kind": "timer_set", "seconds": seconds(m[2] or m[1] or "")}
    return None


def parse_light(t):
    m = re.fullmatch(r"(?:turn |switch )?(?:the )?(\w+)?(?: lights?)? ?(on|off)", re.sub(r"^(turn|switch) (on|off) (.*)$", r"\1 \3 \2", t))
    if m and m[1] in LIGHTS:
        return {"kind": "light", "entity": LIGHTS[m[1]], "name": m[1], "on": m[2] == "on"}
    m = re.fullmatch(r"(?:set |dim )?(?:the )?(\w+)(?: lights?)? to (\d+) ?(?:%|percent)", t)
    if m and m[1] in LIGHTS:
        return {"kind": "light", "entity": LIGHTS[m[1]], "name": m[1], "on": int(m[2]) > 0, "percent": min(int(m[2]), 100)}
    return None


def parse_list(t):
    m = re.fullmatch(r"(?:add|put) (.+?) (?:to|on) (?:the |my )?shopping list", t)
    return {"kind": "list_add", "item": m[1]} if m else None


RULES = (parse_timer, parse_light, parse_list)


def parse(text):
    t = clean(text)
    halves = t.split(" and ")
    if len(halves) == 2:  # first, or a rule for the whole sentence could take one half and forget the other
        both = [one_command(half) for half in halves]
        if all(both):
            return {"kind": "several", "commands": both}
    return one_command(t)


def one_command(t):
    return next((command for rule in RULES if (command := rule(t))), None)
