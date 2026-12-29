"""Words taught by voice: a JSON file of {word: respelling}, read again when it changes."""
import json
import logging
import os
import re

_LOGGER = logging.getLogger(__name__)
PATH = os.environ.get("JARVIS_PRONOUNCE", os.path.expanduser("~/pronounce.json"))
_cache = {"mtime": None, "re": None, "map": {}}


def _load():
    try:
        m = os.path.getmtime(PATH)
    except OSError:
        _cache.update(mtime=None, re=None, map={})
        return
    if m == _cache["mtime"]:
        return
    try:
        with open(PATH, encoding="utf-8") as f:
            d = {k.strip().lower(): str(v).strip() for k, v in json.load(f).items() if k.strip() and str(v).strip()}
    except (OSError, ValueError) as err:
        _LOGGER.warning("pronounce: cannot read %s: %s", PATH, err)
        return
    words = sorted(d, key=len, reverse=True)
    _cache.update(mtime=m, map=d, re=re.compile(r"\b(" + "|".join(re.escape(w) for w in words) + r")\b", re.I) if words else None)
    _LOGGER.info("pronounce: %d taught words", len(d))


def apply(text: str) -> str:
    _load()
    r = _cache["re"]
    return r.sub(lambda m: _cache["map"][m.group(0).lower()], text) if r and text else text
