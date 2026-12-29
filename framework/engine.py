"""Command -> action in the house, and a short answer that says what was done."""
from dataclasses import dataclass


@dataclass
class Reply:
    speech: str
    waiting_for: dict | None = None  # a command that still needs something: the next turn can complete it


def say_length(seconds):
    parts = [(seconds // 3600, "hour"), (seconds % 3600 // 60, "minute"), (seconds % 60, "second")]
    return " ".join(f"{n} {unit}{'s' if n > 1 else ''}" for n, unit in parts if n)


class Engine:
    TIMER, LIST = "timer.voice", "todo.example_list"

    def __init__(self, home):
        self.home = home

    async def run(self, command):
        return await getattr(self, "do_" + command["kind"])(command)

    async def do_several(self, c):
        replies = [await self.run(one) for one in c["commands"]]
        waiting = next((r.waiting_for for r in replies if r.waiting_for), None)
        return Reply(" ".join(r.speech for r in replies), waiting)

    async def do_light(self, c):
        if self.home.state(c["entity"]) is None:
            return Reply(f"I can't find the {c['name']} light.")
        data = {"entity_id": c["entity"]}
        if c["on"] and "percent" in c:
            data["brightness_pct"] = c["percent"]
        await self.home.call("light", "turn_on" if c["on"] else "turn_off", data)
        level = f"at {c['percent']} percent" if "brightness_pct" in data else "on" if c["on"] else "off"
        return Reply(f"The {c['name']} light is {level}.")

    async def do_timer_set(self, c):
        if not c["seconds"]:
            return Reply("For how long?", waiting_for=c)
        await self.home.call("timer", "start", {"entity_id": self.TIMER, "duration": c["seconds"]})
        return Reply(f"Timer set for {say_length(c['seconds'])}.")

    async def do_timer_cancel(self, c):
        await self.home.call("timer", "cancel", {"entity_id": self.TIMER})
        return Reply("Timer cancelled.")

    async def do_list_add(self, c):
        await self.home.call("todo", "add_item", {"entity_id": self.LIST, "item": c["item"]})
        return Reply(f"I added {c['item']} to the shopping list.")
