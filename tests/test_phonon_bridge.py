"""Tests for phonon_bridge.py with a fake Home Assistant and a fake Phonon."""
import asyncio
import socket
import sys
import time
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "speech_bridge"))

import phonon_bridge as b

RATE = 24000


def sound(seconds, level):
    t = np.arange(int(seconds * RATE))
    return (level * np.sin(t * 2 * np.pi * 200 / RATE)).astype("<i2").tobytes()


def trim(pcm, size):
    t = b.Trimmer()
    return b"".join(t.push(pcm[i:i + size]) for i in range(0, len(pcm), size))


class TrimTest(unittest.TestCase):
    def test_cuts_the_end_and_keeps_the_pause(self):
        reply = sound(0.2, 0) + sound(0.5, 8000) + sound(0.4, 0) + sound(0.5, 8000) + sound(0.8, 0)
        for size in (2, 700, 4096, len(reply)):
            out = trim(reply, size)
            self.assertEqual(len(out) // 2, round(1.58 * RATE), size)
            start = 2 * round(0.17 * RATE)
            self.assertEqual(out, reply[start:start + len(out)])

    def test_quiet_voice_is_kept(self):
        self.assertGreaterEqual(len(trim(sound(0.5, 300), 4096)) / 2 / RATE, 0.5)

    def test_the_voice_goes_on_at_once(self):
        t = b.Trimmer()
        self.assertEqual(t.push(sound(0.08, 0)), b"")
        self.assertGreaterEqual(len(t.push(sound(0.08, 8000))), len(sound(0.08, 8000)))

    def test_a_pause_does_not_hold_back_what_stays_anyway(self):
        t = b.Trimmer()
        t.push(sound(0.1, 8000))
        self.assertEqual(len(t.push(sound(0.4, 0))) / 2 / RATE, 0.15)
        self.assertAlmostEqual(len(t.push(sound(0.1, 8000))) / 2 / RATE, 0.35, places=2)

    def test_empty_reply(self):
        self.assertEqual(trim(b"", 10), b"")


class OpenerTest(unittest.IsolatedAsyncioTestCase):
    LINE = {"Good question.": bytes([1, 0]) * (96000 // 5)}

    async def asyncSetUp(self):
        self.texts, self.wait, self.gone = [], 0.05, 0

        async def phonon(reader, writer):
            text = ""
            try:
                while (event := await b.read_event(reader)) is not None:
                    if event[0] in ("synthesize-chunk", "synthesize"):
                        text += event[1]["text"]
                    if event[0] in ("synthesize-stop", "synthesize"):
                        self.texts.append(text)
                        await asyncio.sleep(self.wait)
                        fmt = {"rate": RATE, "width": 2, "channels": 1}
                        await b.write_event(writer, "audio-start", fmt)
                        await b.write_event(writer, "audio-chunk", fmt, sound(0.3, 8000))
                        await b.write_event(writer, "audio-stop", {})
                        await b.write_event(writer, "synthesize-stopped", {})
            except asyncio.CancelledError:
                pass
            self.gone += 1
            writer.close()

        self.up = await asyncio.start_server(phonon, "127.0.0.1", 0)
        port = self.up.sockets[0].getsockname()[1]
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.bridge = asyncio.create_task(b.serve("127.0.0.1", self.port, "127.0.0.1", port, self.LINE))
        await asyncio.sleep(0.1)

    async def asyncTearDown(self):
        self.bridge.cancel()
        self.up.close()

    async def reply(self, chunks, gap=0.0):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port, limit=1 << 20)
        t0, out = time.monotonic(), []

        async def send():
            await b.write_event(writer, "synthesize-start", {})
            for t in chunks:
                await b.write_event(writer, "synthesize-chunk", {"text": t})
                await asyncio.sleep(gap)
            await b.write_event(writer, "synthesize", {"text": "".join(chunks)})
            await b.write_event(writer, "synthesize-stop", {})

        task = asyncio.create_task(send())
        while (event := await asyncio.wait_for(b.read_event(reader), 5)) is not None:
            out.append((time.monotonic() - t0, event[0], event[2]))
            if event[0] == "synthesize-stopped":
                break
        await task
        writer.close()
        return out

    async def test_line_at_once_then_silence_then_the_answer(self):
        self.wait = 0.6
        ev = await self.reply(["Good question. ", "The comet is far. ", "Very."])
        sounds = [(t, p) for t, k, p in ev if k == "audio-chunk"]
        self.assertLess(sounds[0][0], 0.1)
        self.assertEqual(sounds[0][1], self.LINE["Good question."])
        quiet = []
        for _, p in sounds[1:]:
            if any(p):
                break
            quiet.append(p)
        self.assertAlmostEqual(sum(map(len, quiet)) / 192000, 0.6 - 0.2 + 0.08, delta=0.15)
        self.assertEqual("".join(self.texts), "The comet is far. Very.")
        self.assertEqual([k for _, k, _ in ev if k != "audio-chunk"], ["audio-start", "audio-stop", "synthesize-stopped"])

    async def test_first_sentence_does_not_wait_for_the_next(self):
        ev = await self.reply(["The comet is far. ", "It is very, very far. ", "Yes."], 0.4)
        self.assertLess(next(t for t, k, p in ev if k == "audio-chunk" and any(p)), 0.3)
        self.assertEqual([t.strip() for t in self.texts], ["The comet is far.", "It is very, very far.", "Yes."])

    async def test_answer_starts_at_a_comma(self):
        await self.reply(["Good question. ", "The comet is about 812,000 miles from Saturn, ", "roughly. ", "It is far, ", "yes."], 0.2)
        self.assertEqual([t.strip() for t in self.texts], ["The comet is about 812,000 miles from Saturn,", "roughly.", "It is far, yes."])

    async def test_a_whole_answer_at_once_starts_with_a_short_part(self):
        text = ("The comet is about 812,000 miles from Saturn, which is far. Dr. Smith at St. Example says it is a long way to go. "
                "It is quiet there. Nobody walks around, and the days last about four weeks in total. Yes.")
        ev = await self.reply([text])
        self.assertEqual(self.texts, ["The comet is about 812,000 miles from Saturn,", " which is far. Dr. Smith at St. Example says it is a long way to go.",
                                      " It is quiet there. Nobody walks around, and the days last about four weeks in total.", " Yes."])
        self.assertEqual([k for _, k, _ in ev if k != "audio-chunk"], ["audio-start", "audio-stop", "synthesize-stopped"])

    async def test_the_pause_between_two_parts(self):
        self.wait = 0.0
        for text, want in (("The comet is really far. It is very, very far away.", b.PAUSE), ("The comet is really far away, and it is cold.", b.PAUSE_COMMA)):
            pcm = b"".join(p for _, k, p in await self.reply([text]) if k == "audio-chunk")
            loud = np.nonzero(np.abs(np.frombuffer(pcm, "<i2")[::2]) > 300)[0]
            self.assertAlmostEqual(np.diff(loud).max() / 48000, want - (b.Trimmer.TAIL + b.Trimmer.LEAD) / 100, delta=0.03)

    async def test_a_newer_answer_goes_first(self):
        self.wait = 0.4
        old = asyncio.create_task(self.reply(["This is the older answer. " + "It has many sentences that nobody will ever listen to at all. " * 3]))
        await asyncio.sleep(0.6)
        new = await self.reply(["Newer. "])
        self.assertTrue(any(k == "audio-chunk" for _, k, _ in new))
        self.assertEqual((await old)[-1][1], "synthesize-stopped")
        at = self.texts.index("Newer. ")
        self.assertEqual(at, 2)
        self.assertEqual(len(self.texts), 5)

    async def test_only_the_line(self):
        ev = await self.reply(["Good question. "])
        self.assertEqual((self.texts, ev[-1][1]), ([], "synthesize-stopped"))

    async def test_other_replies_are_as_before(self):
        ev = await self.reply(["Good questions help. ", "Yes."])
        self.assertTrue(any([p for _, k, p in ev if k == "audio-chunk"][0]))
        self.assertEqual("".join(self.texts), "Good questions help. Yes.")

    async def test_a_whole_text(self):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port, limit=1 << 20)
        await b.write_event(writer, "synthesize", {"text": "Done."})
        kinds = []
        while "audio-stop" not in kinds:
            kinds.append((await asyncio.wait_for(b.read_event(reader), 5))[0])
        writer.close()
        self.assertEqual((self.texts, kinds[0]), (["Done."], "audio-start"))

    async def test_ha_hangs_up(self):
        self.wait = 30
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port, limit=1 << 20)
        await b.write_event(writer, "synthesize-start", {})
        await b.write_event(writer, "synthesize-chunk", {"text": "Good question. The comet is far. Yes."})
        await asyncio.sleep(0.2)
        writer.close()
        await asyncio.sleep(0.3)
        self.assertFalse([t for t in asyncio.all_tasks() if "speak" in repr(t)])


if __name__ == "__main__":
    unittest.main()
