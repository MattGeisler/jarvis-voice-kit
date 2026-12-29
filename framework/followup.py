"""After an answer the microphone stays open for a moment, so nobody has to say the name again.

Such a turn can also be people talking to each other, the television, or the assistant's own voice. Only words that
clearly go on with the conversation count. Everything else gets no answer at all.
"""
import re
from difflib import SequenceMatcher

from . import commands

OPEN_SECONDS = 8.0
QUESTION = re.compile(r"^(?:and |so |okay |but )?(?:what|who|when|where|why|how|which|is|are|does|do|can you|could you|tell me|explain)\b", re.I)


def is_echo(text, last_answer):
    """The microphone heard the assistant's own words."""
    a, b = commands.clean(text), commands.clean(last_answer)
    return bool(a) and (a in b or SequenceMatcher(None, a, b).ratio() > 0.8)


def allowed(text, last_answer, seconds_since):
    if seconds_since > OPEN_SECONDS or is_echo(text, last_answer):
        return False
    return commands.parse(text) is not None or bool(QUESTION.match(text.strip()))
