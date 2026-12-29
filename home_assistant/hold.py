"""Keep a model's text back until its message ends, so text written before a tool call is never spoken."""
MAX_CHARS = 600


class Hold:
    def __init__(self, chat_log, listener, max_chars=MAX_CHARS, mute=None):
        self._mute = mute
        self._log, self._listener, self._max = chat_log, listener, max_chars
        self._buf, self._assistant, self._tool, self._open = "", False, False, False
        self.spoken, self.dropped = [], []

    def __call__(self, chat_log, delta):
        role = delta.get("role")
        if role:
            self._end()
            self._assistant = role == "assistant"
        if not self._assistant:
            return self._listener(chat_log, delta)
        if delta.get("tool_calls"):
            self._tool = True
            self._drop()
        text = delta.get("content")
        if not text or self._open:
            if text:
                self.spoken.append(text)
            return self._listener(chat_log, delta)
        rest = {k: v for k, v in delta.items() if k != "content"}
        if rest:
            self._listener(chat_log, rest)
        self._buf += text
        if self._tool:
            self._drop()
        elif len(self._buf) > self._max:
            self._open = True
            self._flush()

    def _drop(self):
        if self._buf.strip():
            self.dropped.append(self._buf)
        self._buf = ""

    def _flush(self):
        text, self._buf = self._buf, ""
        if text:
            self.spoken.append(text)
            self._listener(self._log, {"content": text})

    def _end(self):
        if self._mute and not self._open and self._mute.match(self._buf):
            self._drop()
        self._flush()
        self._tool = self._open = False


def install(chat_log, mute=None):
    listener = getattr(chat_log, "delta_listener", None)
    if listener is None:
        return None
    chat_log.delta_listener = hold = Hold(chat_log, listener, mute=mute)
    return hold


def remove(chat_log, hold):
    if hold is not None:
        chat_log.delta_listener = hold._listener
        hold._end()
