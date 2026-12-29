"""Decide when a spoken request is over: Silero VAD finds pauses, Smart Turn scores if the sentence is finished.

Feed 16 kHz 16-bit mono audio with feed(); it returns None while listening, or the reason the request ended.
"""
import os
import numpy as np
import onnxruntime as ort
from transformers import WhisperFeatureExtractor

HERE = os.path.dirname(os.path.abspath(__file__))
SR = 16000
FRAME = 512


def _session(name):
    so = ort.SessionOptions(); so.inter_op_num_threads = 1; so.intra_op_num_threads = 2
    return ort.InferenceSession(os.path.join(HERE, name), sess_options=so, providers=["CPUExecutionProvider"])


class Models:
    def __init__(self):
        self.vad = _session("silero_vad.onnx")
        self.turn = _session("smart-turn-v3.2-cpu.onnx")
        self.fe = WhisperFeatureExtractor(chunk_length=8)

    def turn_prob(self, audio):
        audio = audio[-8 * SR:]
        audio = np.pad(audio, (8 * SR - len(audio), 0))
        f = self.fe(audio, sampling_rate=SR, return_tensors="np", padding="max_length", max_length=8 * SR,
                    truncation=True, do_normalize=True).input_features.astype(np.float32)
        return float(self.turn.run(None, {"input_features": f})[0][0][0])


class Endpointer:
    START_SPEECH = 0.25
    END_DONE = 0.30
    END_PAUSE = 1.6
    MAX_COMMAND = 10.0
    NO_SPEECH = 6.0
    P_SPEECH, P_KEEP = 0.5, 0.35
    CHECKS = (0.2, 0.45, 0.8, 1.2)
    TAIL_BREATH = 0.0
    TAIL_GAP = 0.15

    def __init__(self, models, pre_roll=0.0):
        self.m = models
        self.pre_roll = pre_roll
        self.h = np.zeros((2, 1, 64), np.float32); self.c = np.zeros((2, 1, 64), np.float32)
        self.pending = np.zeros(0, np.float32)
        self.audio = []
        self.t = 0.0
        self.in_cmd = False; self.cmd_start = 0.0
        self.speech_run = 0.0; self.silence = 0.0
        self.done_p = None; self.next_check = 0
        self.log = []

    def _vad(self, frame):
        out, self.h, self.c = self.m.vad.run(None, {"input": frame[None], "sr": np.array(SR, np.int64), "h": self.h, "c": self.c})
        return float(out[0][0])

    def feed(self, pcm: bytes):
        self.pending = np.concatenate([self.pending, np.frombuffer(pcm, "<i2").astype(np.float32) / 32768])
        while len(self.pending) >= FRAME:
            fr, self.pending = self.pending[:FRAME], self.pending[FRAME:]
            self.audio.append(fr); self.t += FRAME / SR
            r = self._step(self._vad(fr))
            if r: return r
        return None

    def _step(self, p):
        dt = FRAME / SR
        if not self.in_cmd:
            if self.t <= self.pre_roll:
                if p > self.P_SPEECH:
                    self.zone_speech = getattr(self, "zone_speech", 0.0) + dt; self.zone_last = self.t
                if self.t + dt > self.pre_roll:
                    gap = self.t - getattr(self, "zone_last", -9)
                    if self.TAIL_BREATH and gap <= 0.35:
                        self.tail = True; self.tail_run = 0.0; self.tail_gap = 0.0
                    elif getattr(self, "zone_speech", 0.0) >= 0.95 and gap <= 0.35:
                        self.in_cmd = True; self.cmd_start = 0.0; self.silence = gap
                    self.speech_run = 0.0
                return None
            if getattr(self, "tail", False):
                if p > self.P_KEEP:
                    self.tail_run += dt; self.tail_gap = 0.0
                    if self.tail_run >= self.TAIL_BREATH:
                        self.tail = False; self.in_cmd = True; self.cmd_start = 0.0; self.silence = 0.0
                else:
                    self.tail_gap += dt
                    if self.tail_gap >= self.TAIL_GAP:
                        self.tail = False
                return None
            self.speech_run = self.speech_run + dt if p > self.P_SPEECH else max(0.0, self.speech_run - dt / 2)
            if self.speech_run >= self.START_SPEECH:
                self.in_cmd = True; self.cmd_start = max(0.0, self.t - self.speech_run - 0.2); self.silence = 0.0
            elif self.t >= self.NO_SPEECH + self.pre_roll:
                return "no-speech"
            return None
        if self.t - self.cmd_start >= self.MAX_COMMAND:
            return "max-length"
        if p > self.P_KEEP:
            self.silence = 0.0; self.done_p = None; self.next_check = 0
            return None
        self.silence += dt
        while self.next_check < len(self.CHECKS) and self.silence >= self.CHECKS[self.next_check]:
            a = np.concatenate(self.audio[int(self.cmd_start * SR / FRAME):])
            self.done_p = self.m.turn_prob(a); self.next_check += 1
            self.log.append((round(self.t, 2), round(self.silence, 2), round(self.done_p, 3)))
        if self.done_p is not None and self.done_p >= 0.5 and self.silence >= self.END_DONE:
            return "finished"
        if self.silence >= self.END_PAUSE:
            return "pause"
        return None
