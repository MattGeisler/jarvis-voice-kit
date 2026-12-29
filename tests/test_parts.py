"""Tests for the small parts, with invented sentences and fake models."""
import asyncio
import sys
import tempfile
import types
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).parents[1]
for folder in ("speech_bridge", "turn_end", "home_assistant"):
    sys.path.insert(0, str(ROOT / folder))
for name, attr in (("onnxruntime", "InferenceSession"), ("transformers", "WhisperFeatureExtractor")):
    if name not in sys.modules:
        sys.modules[name] = types.SimpleNamespace(**{attr: None})

import dupe
import endpointer
import fasttts
import hold
import pronounce
import say_right


class FakeModels:
    """Loud audio is speech; the sentence is always `finished`."""

    def __init__(self, finished):
        self.finished = finished
        self.vad = types.SimpleNamespace(run=lambda _, x: ([[float(np.abs(x["input"]).max() > 0.1)]], x["h"], x["c"]))

    def turn_prob(self, audio):
        return self.finished


def audio(seconds, level):
    return np.full(int(seconds * 16000), level, "<i2").tobytes()


class EndpointerTest(unittest.TestCase):
    def run_turn(self, finished, *parts):
        e = endpointer.Endpointer(FakeModels(finished))
        return e.feed(b"".join(audio(*p) for p in parts)), e.t

    def test_finished_sentence_ends_soon(self):
        reason, t = self.run_turn(0.9, (1.0, 9000), (3.0, 0))
        self.assertEqual(reason, "finished")
        self.assertLess(t, 1.5)

    def test_unfinished_sentence_waits(self):
        reason, t = self.run_turn(0.1, (1.0, 9000), (3.0, 0))
        self.assertEqual(reason, "pause")
        self.assertGreater(t, 2.5)

    def test_silence_and_endless_talk(self):
        self.assertEqual(self.run_turn(0.9, (7.0, 0))[0], "no-speech")
        self.assertEqual(self.run_turn(0.9, (12.0, 9000))[0], "max-length")


class DupeTest(unittest.IsolatedAsyncioTestCase):
    def test_second_microphone_is_dropped(self):
        d = dupe.SatDedupe()
        self.assertFalse(d.is_dup("mic_a", 0.0, text="how tall is a giraffe"))
        self.assertTrue(d.is_dup("mic_b", 2.0, text="how tall is the giraffe"))
        self.assertTrue(d.is_dup("mic_b", 9.0, text="how tall is a giraffe"))
        self.assertFalse(d.is_dup("mic_b", 9.0, text="what does a zebra eat"))

    async def test_better_microphone_wins(self):
        d = dupe.SatDedupe(hold=0.5, hold_max=0.5)
        held = asyncio.create_task(d.check("mic_b", "tall graph", lambda: 1.0, prefer="mic_a", prefer_busy=True))
        await asyncio.sleep(0.05)
        self.assertFalse(await d.check("mic_a", "how tall is a giraffe", lambda: 1.1, prefer="mic_a"))
        self.assertTrue(await held)


class HoldTest(unittest.TestCase):
    def test_text_before_a_tool_call_is_not_spoken(self):
        out = []
        log = types.SimpleNamespace(delta_listener=lambda _, d: out.append(d.get("content")))
        h = hold.install(log)
        for delta in ({"role": "assistant"}, {"content": "I will look that up."}, {"tool_calls": ["x"]},
                      {"role": "tool_result"}, {"role": "assistant"}, {"content": "Five metres."}):
            log.delta_listener(log, delta)
        hold.remove(log, h)
        self.assertEqual([t for t in out if t], ["Five metres."])
        self.assertEqual(h.dropped, ["I will look that up."])


class WordsTest(unittest.TestCase):
    def test_respelling_and_taught_words(self):
        with tempfile.TemporaryDirectory() as folder:
            taught = Path(folder, "p.json")
            taught.write_text('{"zyzzyva": "zizziva"}', encoding="utf-8")
            pronounce.PATH = str(taught)
            self.assertEqual(say_right.apply("Colonel, yachts and a zyzzyva"), "kernel, yots and a zizziva")
            self.assertEqual(say_right.apply("a wind, wind the clock"), "a wind, wined the clock")


class FfmpegTest(unittest.TestCase):
    def test_only_wav_from_a_pipe_changes(self):
        self.assertEqual(fasttts.patch_args(["ffmpeg", "-f", "wav", "-i", "pipe:0"]),
                         ["ffmpeg", "-f", "wav", *fasttts.FAST, "-i", "pipe:0"])
        self.assertEqual(fasttts.patch_args(["ffmpeg", "-i", "a.mp3"]), ["ffmpeg", "-i", "a.mp3"])


if __name__ == "__main__":
    unittest.main()
