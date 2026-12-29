"""Type to the assistant in a pretend house: python -m framework.demo   (add --script for a ready-made talk)

No microphone, no internet and no Home Assistant. A stand-in plays the language model.
"""
import asyncio
import sys

from .agent import Agent
from .engine import Engine
from .home import PretendHome

SCRIPT = ["Hey Jarvis, turn on the greenhouse lights", "Hey Jarvis, set a timer", "ten minutes", "And now the weather for sailors",
          "Hey Jarvis, set the library lights to 40% and add paper clips to the shopping list",
          "Hey Jarvis, why is copper orange?", "What about zinc?", "Hey Jarvis, I can barely see the workshop bench"]


class PretendModel:
    """Streams like a real model. It can call the one tool, and it talks before it does, which must not be heard."""

    async def stream(self, request, history, home_command):
        yield {"role": "assistant"}
        if "barely see the workshop" in request:
            yield {"content": "The user wants light, so I will call the tool."}
            yield {"tool_calls": ["home_command"]}
            result = await home_command("turn on the workshop lights")
            yield {"role": "tool_result"}
            yield {"role": "assistant"}
            yield {"content": result}
        else:
            yield {"content": "A real language model "}
            yield {"content": "would answer this one."}


async def main(lines):
    home = PretendHome({"light.library": "off", "light.greenhouse": "off", "light.workshop": "off"})
    agent = Agent(Engine(home), PretendModel())
    for line in lines:
        before = len(home.calls)
        answer = await agent.handle(line, woke=False)  # as if the microphone is still open
        print(f"  [{answer.route}] {answer.speech or '(silence)'}")
        for call in home.calls[before:]:
            print("      house:", *call)


def typed():
    print('Start with "Hey Jarvis, ...". An empty line ends the demo.')
    while line := input("> ").strip():
        yield line


def scripted():
    for line in SCRIPT:
        print(">", line)
        yield line


if __name__ == "__main__":
    asyncio.run(main(scripted() if "--script" in sys.argv else typed()))
