"""The house as the engine sees it. Three versions with the same methods, so the engine never knows which one it has.

    HomeAssistant  the real one
    DryRun         reads the real one, but only writes down what it would change
    PretendHome    lives in memory, for tests and the demo
"""


class PretendHome:
    def __init__(self, states=None):
        self.states, self.calls = dict(states or {}), []

    def state(self, entity):
        return self.states.get(entity)

    async def call(self, domain, service, data):
        self.calls.append((domain, service, data))
        if domain == "light":
            self.states[data["entity_id"]] = "on" if service == "turn_on" else "off"


class DryRun:
    def __init__(self, home):
        self.home, self.would = home, []

    def state(self, entity):
        return self.home.state(entity)

    async def call(self, domain, service, data):
        self.would.append((domain, service, data))


class HomeAssistant:
    """For use inside a Home Assistant custom component; hass is the object that Home Assistant gives you."""

    def __init__(self, hass):
        self.hass = hass

    def state(self, entity):
        state = self.hass.states.get(entity)
        return state.state if state else None

    async def call(self, domain, service, data):
        await self.hass.services.async_call(domain, service, data, blocking=True)
