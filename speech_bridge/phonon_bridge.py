"""Wyoming bridge between Home Assistant and a Phonon text-to-speech server.

It sends a long answer in short parts so speech starts sooner, trims silence, plays a ready-made first line,
converts to 48 kHz stereo and applies the spelling rules of say_right.py.

  python phonon_bridge.py --listen 127.0.0.1:10400 --phonon 127.0.0.1:10401
"""
import argparse
import asyncio
import json
import logging
import re
import time
from pathlib import Path

import numpy as np

import say_right

_LOGGER = logging.getLogger("phonon_bridge")
SENTENCE_END = re.compile(r"[.!?…](?=\s)|\n")
CLAUSE_END = re.compile(r"(?<=[a-z]{2})[,;:](?=\s)")
CLAUSE_MIN = 24
FIRST_MIN = 20
SHORT_FORM = re.compile(r"(?:\b(?:Dr|Mr|Mrs|Ms|St|Mt|Ft|Jr|Sr|vs|approx|No|[A-Z])|\b[ap]\.m|\d)\.$", re.I)
PART_MIN = 60
PAUSE, PAUSE_COMMA = 0.6, 0.45
FIRST_WAIT = 3.0
FMT = {"rate": 48000, "width": 2, "channels": 2}


class Upsampler:

    HALF = 16

    def __init__(self):
        n = np.arange(-self.HALF, self.HALF) + 0.5
        taps = np.sinc(n) * np.kaiser(2 * self.HALF, 7.0)
        self.taps = taps / taps.sum()
        self.buf = np.zeros(self.HALF - 1, dtype=np.float64)

    def push(self, pcm: bytes) -> bytes:
        return self._run(np.frombuffer(pcm, dtype="<i2").astype(np.float64))

    def flush(self) -> bytes:
        return self._run(np.zeros(self.HALF))

    def _run(self, x):
        self.buf = np.concatenate([self.buf, x])
        count = len(self.buf) - 2 * self.HALF + 1
        if count <= 0:
            return b""
        out = np.empty(2 * count)
        out[0::2] = self.buf[self.HALF - 1: self.HALF - 1 + count]
        out[1::2] = np.convolve(self.buf, self.taps, "valid")
        self.buf = self.buf[count:]
        mono = np.clip(np.rint(out), -32768, 32767).astype("<i2")
        return np.repeat(mono, 2).tobytes()


class Trimmer:

    STEP = 240
    LOUD = 0.004 * 32768
    TAIL = 15
    LEAD = 3

    def __init__(self):
        self.rest, self.held, self.started = b"", [], False
        self.quiet = 0

    def push(self, pcm: bytes) -> bytes:
        self.rest += pcm
        size, out = 2 * self.STEP, []
        while len(self.rest) >= size:
            step, self.rest = self.rest[:size], self.rest[size:]
            x = np.frombuffer(step, dtype="<i2").astype(np.float64)
            if np.sqrt(np.mean(x * x)) >= self.LOUD:
                out += [*(self.held if self.started else self.held[-self.LEAD:]), step]
                self.held, self.started, self.quiet = [], True, 0
            elif self.started and self.quiet < self.TAIL:
                out.append(step)
                self.quiet += 1
            else:
                self.held.append(step)
        return b"".join(out)


def load_lines(folder):
    return {f.read_text(encoding="utf-8").strip(): f.with_suffix(".pcm").read_bytes()
            for f in sorted(Path(folder).glob("*.txt")) if f.with_suffix(".pcm").exists()}


class Opener:

    RATE = 192000
    STEP = 0.04
    AHEAD = 0.08
    LONGEST = 30.0

    def __init__(self, writer, lines):
        self.writer, self.lines, self.task, self.stop = writer, lines, None, False
        self.t0 = self.text = None

    def take(self, text):
        for line, pcm in self.lines.items():
            if text.startswith(line) and (len(text) == len(line) or text[len(line)].isspace()):
                self.task = asyncio.create_task(self._play(pcm))
                return text[len(line):].lstrip()
        return text

    async def _play(self, pcm):
        await write_event(self.writer, "audio-start", FMT)
        t0, sent = time.monotonic(), len(pcm) / self.RATE
        self.t0 = t0
        await write_event(self.writer, "audio-chunk", FMT, pcm)
        quiet = bytes(int(self.RATE * self.STEP))
        while not self.stop and time.monotonic() - t0 < self.LONGEST:
            if sent - (time.monotonic() - t0) < self.AHEAD:
                await write_event(self.writer, "audio-chunk", FMT, quiet)
                sent += self.STEP
            else:
                await asyncio.sleep(0.01)

    async def done(self):
        first, self.stop = not self.stop, True
        if self.task:
            await self.task
            if first and self.t0:
                _LOGGER.info("after the first line: answer text %.2f s, its voice %.2f s", (self.text or self.t0) - self.t0,
                             time.monotonic() - self.t0)


async def read_event(reader):
    line = await reader.readline()
    if not line:
        return None
    head = json.loads(line)
    data = head.get("data") or {}
    if head.get("data_length"):
        data = {**data, **json.loads(await reader.readexactly(head["data_length"]))}
    payload = await reader.readexactly(head["payload_length"]) if head.get("payload_length") else b""
    return head["type"], data, payload


async def write_event(writer, kind, data, payload=b""):
    body = json.dumps(data, ensure_ascii=False).encode()
    head = {"type": kind, "version": "1.7.0", "data_length": len(body)}
    if payload:
        head["payload_length"] = len(payload)
    writer.write(json.dumps(head).encode() + b"\n" + body + payload)
    await writer.drain()


async def to_phonon(reader, writer):
    while (event := await read_event(reader)) is not None:
        kind, data, payload = event
        if kind == "synthesize-start":
            return data
        if kind == "synthesize":
            data = {**data, "text": say_right.apply(data.get("text", ""))}
        await write_event(writer, kind, data, payload)
    return None


async def to_client(reader, writer):
    up = trim = None
    while (event := await read_event(reader)) is not None:
        kind, data, payload = event
        if kind == "audio-start":
            up = Upsampler() if (data["rate"], data["width"], data["channels"]) == (24000, 2, 1) else None
            trim = Trimmer()
        elif kind == "audio-chunk" and up:
            payload = up.push(trim.push(payload))
            if not payload:
                continue
        elif kind == "audio-stop" and up:
            await write_event(writer, "audio-chunk", FMT, up.flush())
            up = None
        if kind in ("audio-start", "audio-chunk") and up:
            data = {**data, **FMT}
        await write_event(writer, kind, data, payload)


class Turns:

    def __init__(self):
        self.last, self.silent = 0, {}

    def begin(self):
        self.last += 1
        self.silent[self.last] = asyncio.Event()
        return self.last

    def heard(self, me):
        if event := self.silent.pop(me, None):
            event.set()

    async def after_newer(self, me):
        end = time.monotonic() + FIRST_WAIT
        while newer := [e for n, e in self.silent.items() if n > me]:
            try:
                await asyncio.wait_for(newer[0].wait(), end - time.monotonic())
            except TimeoutError:
                return


class Reply:

    def __init__(self, writer, opener, connect, turns):
        self.writer, self.opener, self.connect, self.turns = writer, opener, connect, turns
        self.t0, self.sent = None, 0.0
        self.text, self.ended, self.news = "", False, asyncio.Event()
        self.begun = False

    async def read(self, reader):
        while (event := await read_event(reader)) is not None:
            kind, data, _ = event
            if kind == "synthesize-chunk":
                self.text += data.get("text", "")
            elif kind == "synthesize-stop":
                self.ended = True
            self.news.set()
            if self.ended:
                return
        raise asyncio.IncompleteReadError(b"", None)

    def part(self):
        if not self.begun and (self.ended or SENTENCE_END.search(self.text)):
            self.text, self.begun = self.opener.take(self.text), True
        first, every = not self.opener.text, [m.end() for m in SENTENCE_END.finditer(self.text)]
        ends = [e for e in every if e >= (FIRST_MIN if first else PART_MIN) and not SHORT_FORM.search(self.text[:e])]
        if first:
            ends += [m.end() for m in CLAUSE_END.finditer(self.text) if m.end() >= CLAUSE_MIN]
        cut = min(ends, default=len(self.text) if self.ended else every[-1] if every else 0)
        out, self.text = self.text[:cut], self.text[cut:]
        if not out.strip():
            return None
        self.begun = True
        self.opener.text = self.opener.text or time.monotonic()
        return out

    async def send(self, sound):
        self.sent += len(sound) / Opener.RATE
        await write_event(self.writer, "audio-chunk", FMT, sound)

    async def speak(self, voice):
        me = self.turns.begin()
        try:
            await self._speak(voice, me)
        finally:
            self.turns.heard(me)

    async def _speak(self, voice, me):
        pause = 0.0
        while True:
            self.news.clear()
            text = self.part()
            if text is None:
                if self.ended:
                    break
                await self.news.wait()
                continue
            if self.t0:
                await self.turns.after_newer(me)
            reader, writer = await self.connect()
            try:
                await write_event(writer, "synthesize-start", voice)
                await write_event(writer, "synthesize-chunk", {"text": say_right.apply(text)})
                await write_event(writer, "synthesize-stop", {})
                up, trim = Upsampler(), Trimmer()
                while (event := await read_event(reader)) is not None and event[0] != "synthesize-stopped":
                    if event[0] != "audio-chunk" or not (sound := up.push(trim.push(event[2]))):
                        continue
                    if not self.t0:
                        await self.opener.done()
                        if not self.opener.task:
                            await write_event(self.writer, "audio-start", FMT)
                        self.t0 = time.monotonic()
                        self.turns.heard(me)
                    if pause:
                        late = max(0.0, time.monotonic() - self.t0 - self.sent)
                        await self.send(bytes(4 * round(48000 * max(0.0, pause - late))))
                        pause = 0.0
                    await self.send(sound)
                await self.send(up.flush())
                pause = (PAUSE if SENTENCE_END.search(text[-2:] + " ") else PAUSE_COMMA) - (Trimmer.TAIL + Trimmer.LEAD) / 100
            finally:
                writer.close()
        await self.opener.done()
        await write_event(self.writer, "audio-stop", {})
        await write_event(self.writer, "synthesize-stopped", {})


async def serve(host, port, up_host, up_port, lines=None):
    turns = Turns()

    async def handle(reader, writer):
        async def both(*jobs):
            tasks.extend(asyncio.create_task(j) for j in jobs)
            done, _ = await asyncio.wait(tasks[-len(jobs):], return_when=asyncio.FIRST_COMPLETED)
            return [t.result() for t in done]

        tasks, up_writer, opener = [], None, Opener(writer, lines or {})
        try:
            up_reader, up_writer = await asyncio.open_connection(up_host, up_port)
            voice = next((v for v in await both(to_phonon(reader, up_writer), to_client(up_reader, writer)) if v is not None), None)
            if voice is not None:
                tasks[-1].cancel()
                reply = Reply(writer, opener, lambda: asyncio.open_connection(up_host, up_port), turns)
                speak = asyncio.create_task(reply.speak(voice))
                tasks.append(speak)
                await both(reply.read(reader))
                hung_up = asyncio.create_task(reader.read(1))
                tasks.append(hung_up)
                await asyncio.wait([speak, hung_up], return_when=asyncio.FIRST_COMPLETED)
                if speak.done():
                    speak.result()
        except (OSError, asyncio.IncompleteReadError, ValueError) as err:
            _LOGGER.warning("connection ended: %r", err)
        finally:
            tasks += [opener.task] if opener.task else []
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            for w in (writer, up_writer):
                if w:
                    w.close()

    server = await asyncio.start_server(handle, host, port, limit=1 << 20)
    _LOGGER.info("listening on %s:%s, Phonon at %s:%s", host, port, up_host, up_port)
    async with server:
        await server.serve_forever()


def address(text):
    host, port = text.rsplit(":", 1)
    return host, int(port)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--listen", type=address, default="127.0.0.1:10400")
    p.add_argument("--phonon", type=address, default="127.0.0.1:10401")
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO)
    ready = load_lines(Path(__file__).with_name("lines"))
    _LOGGER.info("%d ready-made first lines", len(ready))
    asyncio.run(serve(*a.listen, *a.phonon, ready))
