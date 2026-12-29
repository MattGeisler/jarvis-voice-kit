"""Text -> answer. The first step that knows what to do wins, from quick and certain to slow and clever:

    1. was the assistant meant at all?          -> if not, silence   (wake.py, followup.py)
    2. did a second microphone hear it too?     -> if so, silence    (home_assistant/dupe.py)
    3. an answer to its own question            -> finish that command
    4. a house command                          -> commands.py, engine.py
    5. anything else                            -> a language model, with home_assistant/hold.py in front of the voice

Steps 1 to 4 stay in the house and need no internet.
"""
import time
from dataclasses import dataclass
from types import SimpleNamespace

from home_assistant import hold
from home_assistant.dupe import SatDedupe

from . import commands, followup, wake

PENDING_SECONDS = 60  # how long "For how long?" waits for its answer


@dataclass
class Answer:
    route: str   # which step answered: "not-for-me", "duplicate", "wake-only", "pending", "command", "model"
    speech: str


class Agent:
    def __init__(self, engine, model=None, clock=time.monotonic):
        self.engine, self.model, self.clock = engine, model, clock
        self.dupes = SatDedupe()
        self.pending = {}  # microphone -> (time, unfinished command)
        self.last = {}     # microphone -> (time, last answer)
        self.history = []  # (question, answer) of the talks with the model

    async def handle(self, text, microphone="typed", woke=True, speak=None):
        now = self.clock()
        named, request = wake.split_wake(text)
        asked_at, unfinished = self.pending.get(microphone, (0, None))
        length = commands.seconds(commands.clean(request).removeprefix("for ")) if unfinished and now - asked_at < PENDING_SECONDS else 0

        if not (length or named or self._meant(request, microphone, woke, now)):
            return Answer("not-for-me", "")
        if await self.dupes.check(microphone, text, self.clock):
            return Answer("duplicate", "")
        self.pending.pop(microphone, None)
        if length:
            return await self._command({**unfinished, "seconds": length}, "pending", microphone, speak)
        if not request:
            return await self._say(Answer("wake-only", "Yes?"), microphone, speak)
        if command := commands.parse(request):
            return await self._command(command, "command", microphone, speak)
        return await self._ask_model(request, microphone, speak)

    def _meant(self, request, microphone, woke, now):
        """The name was not in the words. With a wake word that is a false alarm; without one it may be a follow-up."""
        if woke or microphone not in self.last:
            return False
        at, answer = self.last[microphone]
        return followup.allowed(request, answer, now - at)

    async def _command(self, command, route, microphone, speak):
        reply = await self.engine.run(command)
        if reply.waiting_for:
            self.pending[microphone] = (self.clock(), reply.waiting_for)
        return await self._say(Answer(route, reply.speech), microphone, speak)

    async def _ask_model(self, request, microphone, speak):
        if self.model is None:
            return await self._say(Answer("model", "I can't answer that without a language model."), microphone, speak)
        ready = []
        log = SimpleNamespace(delta_listener=lambda _, delta: ready.append(delta.get("content") or ""))
        guard, said = hold.install(log), []

        async def pass_on():
            while ready:
                if piece := ready.pop(0):
                    said.append(piece)
                    if speak:
                        await speak(piece)

        async for delta in self.model.stream(request, list(self.history), self.home_command):
            log.delta_listener(log, delta)
            await pass_on()
        hold.remove(log, guard)
        await pass_on()
        answer = Answer("model", "".join(said))
        self.history = [*self.history, (request, answer.speech)][-6:]
        self.last[microphone] = (self.clock(), answer.speech)
        return answer

    async def home_command(self, text):
        """The one tool that the model gets: a house command in plain words. It uses the same rules as everybody else and
        never goes back to the model, so the model cannot do more than the rules allow and cannot call itself."""
        command = commands.parse(text)
        return (await self.engine.run(command)).speech if command else "That is not a house command."

    async def _say(self, answer, microphone, speak):
        if speak and answer.speech:
            await speak(answer.speech)
        self.last[microphone] = (self.clock(), answer.speech)
        return answer
