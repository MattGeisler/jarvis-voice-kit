"""Respell words that the voice gets wrong: say-right.txt plus the words taught by voice (pronounce.py)."""
import logging
import os
import re
from pathlib import Path

import pronounce

_LOGGER = logging.getLogger(__name__)
PATH = Path(os.environ.get("JARVIS_SAY_RIGHT", Path(__file__).with_name("say-right.txt")))
_cache = {"key": None, "words": {}, "re": None, "map": {}}


def parse(text):
    words = {}
    for n, line in enumerate(text.splitlines(), 1):
        line = line.lstrip("\ufeff").split("#")[0].strip()
        if not line:
            continue
        word, eq, say = line.partition("=")
        say, _, old = say.partition("| not:")
        word = " ".join(word.lower().split())
        if not (eq and word and say.strip()):
            _LOGGER.warning("say-right: line %d is not 'word = how to say it'", n)
            continue
        words[word] = (say.strip(), old.strip().lower() or None)
    return words


def _load():
    pronounce._load()
    try:
        stat = PATH.stat()
        mtime = (stat.st_mtime_ns, stat.st_size)
    except OSError:
        mtime = None
    key = (mtime, pronounce._cache["mtime"])
    if key == _cache["key"]:
        return
    if mtime is None:
        _cache["words"] = {}
    elif not _cache["key"] or mtime != _cache["key"][0]:
        try:
            _cache["words"] = parse(PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError) as err:
            _LOGGER.warning("say-right: cannot read %s: %s", PATH, err)
    out = {w: say for w, (say, _) in _cache["words"].items()}
    for w, say in pronounce._cache["map"].items():
        if w not in out or say.lower() != _cache["words"][w][1]:
            out[w] = say
    parts = (r"\s+".join(map(re.escape, w.split())) for w in sorted(out, key=len, reverse=True))
    _cache.update(key=key, map=out, re=re.compile(r"(?<!\w)(" + "|".join(parts) + r")((?:['’]?s)?)(?!\w)", re.I) if out else None)
    _LOGGER.info("say-right: %d words", len(out))


def apply(text):
    _load()
    r = _cache["re"]
    return r.sub(lambda m: _cache["map"][" ".join(m[1].lower().split())] + m[2], text) if r and text else text
