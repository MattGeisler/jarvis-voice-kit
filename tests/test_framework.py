"""The framework in a pretend house, with invented sentences."""
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path[:0] = [str(ROOT), str(Path(__file__).parent)]

from test_parts import FakeModels, audio, endpointer

from framework import commands, followup, wake
from framework.agent import Agent
from framework.demo import PretendModel
from framework.engine import Engine
from framework.home import DryRun, PretendHome
from framework.pipeline import Pipeline


class RulesTest(unittest.TestCase):
    def test_commands(self):
        for text, want in {
            "Turn on the library lights.": {"kind": "light", "entity": "light.library", "name": "library", "on": True},
            "library lights off": {"kind": "light", "entity": "light.library", "name": "library", "on": False},
            "Turn the greenhouse light off, please": {"kind": "light", "entity": "light.greenhouse", "name": "greenhouse", "on": False},
            "Set the workshop lights to 30%": {"kind": "light", "entity": "light.workshop", "name": "workshop", "on": True, "percent": 30},
            "set a timer for one hour and 5 minutes": {"kind": "timer_set", "seconds": 3900},
            "set a timer": {"kind": "timer_set", "seconds": 0},
            "start a twenty five minute timer": {"kind": "timer_set", "seconds": 1500},
            "set a timer for half an hour": {"kind": "timer_set", "seconds": 1800},
            "set a timer for an hour and a half": {"kind": "timer_set", "seconds": 5400},
            "set a timer for 1.5 hours": {"kind": "timer_set", "seconds": 0},
            "Add 1.5 metres of blue ribbon to the shopping list": {"kind": "list_add", "item": "1.5 metres of blue ribbon"},
            "Put paper clips on the shopping list": {"kind": "list_add", "item": "paper clips"},
        }.items():
            self.assertEqual(commands.parse(text), want, text)
        for text in ("library lights off and cancel the timer", "set a timer for ten minutes and turn on the workshop lights"):
            self.assertEqual(commands.parse(text)["kind"], "several", text)

    def test_not_a_command(self):
        for text in ("", "why is copper orange", "turn on the charm", "the library is on fire and I like it", "what is a timer",
                     "should I set a timer", "tell me a joke and cancel the timer"):
            self.assertIsNone(commands.parse(text), text)

    def test_wake(self):
        self.assertEqual(wake.split_wake("Hey Jarvis, lights on"), (True, "lights on"))
        self.assertEqual(wake.split_wake("Hey, Jarviss. Hello"), (True, "Hello"))
        self.assertEqual(wake.split_wake("Hey Jarvis."), (True, ""))
        for text in ("Hey there, how are you", "The butler was called Jarvis", ""):
            self.assertFalse(wake.split_wake(text)[0], text)

    def test_follow_up(self):
        self.assertTrue(followup.allowed("And why is that?", "Copper soaks up blue light.", 3))
        self.assertFalse(followup.allowed("And why is that?", "Copper soaks up blue light.", 30))
        self.assertFalse(followup.allowed("copper soaks up", "Copper soaks up blue light.", 3))
        self.assertFalse(followup.allowed("that kite is stuck in the tree", "Copper soaks up blue light.", 3))


class AgentTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.home = PretendHome({"light.library": "off", "light.workshop": "off"})
        self.time, self.heard = 100.0, []
        self.agent = Agent(Engine(self.home), PretendModel(), clock=lambda: self.time)

    async def say(self, text, microphone="desk", woke=True, later=10.0):
        self.time += later

        async def speak(piece):
            self.heard.append(piece)
        answer = await self.agent.handle(text, microphone, woke, speak)
        return answer.route, answer.speech

    async def test_question_back_and_its_answer(self):
        self.assertEqual(await self.say("Hey Jarvis, start a timer"), ("command", "For how long?"))
        self.assertEqual(self.home.calls, [])
        self.assertEqual(await self.say("90 seconds", woke=False), ("pending", "Timer set for 1 minute 30 seconds."))
        await self.say("Hey Jarvis, start a timer")
        self.assertEqual((await self.say("90 seconds", woke=False, later=70))[0], "not-for-me")

    async def test_false_alarm_is_silent(self):
        self.assertEqual(await self.say("turn on the library lights"), ("not-for-me", ""))
        self.assertEqual((self.home.calls, self.heard), ([], []))

    async def test_a_false_alarm_does_not_block_the_other_microphone(self):
        await self.say("some talk on the television", "shelf")
        self.assertEqual((await self.say("Hey Jarvis, library lights on", later=1))[0], "command")

    async def test_other_talk_does_not_set_the_timer(self):
        await self.say("Hey Jarvis, start a timer")
        self.assertEqual((await self.say("the parade took two hours", woke=False))[0], "not-for-me")
        self.assertEqual((await self.say("For two hours.", woke=False))[1], "Timer set for 2 hours.")

    async def test_only_the_name(self):
        self.assertEqual(await self.say("Hey Jarvis."), ("wake-only", "Yes?"))

    async def test_two_microphones_act_once(self):
        await self.say("Hey Jarvis, library lights on")
        self.assertEqual((await self.say("Hey Jarvis, library lights on", "shelf", later=1))[0], "duplicate")
        self.assertEqual(len(self.home.calls), 1)

    async def test_follow_up_without_the_name(self):
        await self.say("Hey Jarvis, why is copper orange?")
        self.assertEqual((await self.say("What about zinc?", woke=False, later=3))[0], "model")
        self.assertEqual((await self.say("When does the puppet show start", woke=False, later=30))[0], "not-for-me")

    async def test_model_uses_the_tool_and_its_thoughts_are_not_spoken(self):
        self.assertEqual(await self.say("Hey Jarvis, I can barely see the workshop bench"), ("model", "The workshop light is on."))
        self.assertEqual(self.heard, ["The workshop light is on."])
        self.assertEqual(self.home.state("light.workshop"), "on")

    async def test_the_model_can_not_do_more_than_the_rules(self):
        self.assertEqual(await self.agent.home_command("open the front gate"), "That is not a house command.")

    async def test_unknown_light_and_dry_run(self):
        self.assertEqual((await self.say("Hey Jarvis, greenhouse lights on"))[1], "I can't find the greenhouse light.")
        dry = DryRun(self.home)
        await Agent(Engine(dry)).handle("Hey Jarvis, library lights on")
        self.assertEqual((len(dry.would), self.home.calls), (1, []))

    async def test_from_sound_to_answer(self):
        async def microphone():
            yield audio(1.0, 9000)
            yield audio(3.0, 0)

        async def to_text(sound):
            self.assertGreater(len(sound), 32000)
            return "Hey Jarvis, library lights on"

        async def voice(piece):
            self.heard.append(piece)
        turn = lambda: endpointer.Endpointer(FakeModels(0.9))
        answer = await Pipeline(turn, to_text, self.agent, voice).run("desk", microphone())
        self.assertEqual((answer.route, self.heard), ("command", ["The library light is on."]))

        async def silence():
            yield audio(7.0, 0)
        self.assertIsNone(await Pipeline(turn, to_text, self.agent, voice).run("desk", silence()))


if __name__ == "__main__":
    unittest.main()
