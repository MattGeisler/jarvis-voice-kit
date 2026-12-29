"""One spoken turn: sound in, spoken answer out.

    microphone -> wake word -> turn_end (is the person done?) -> speech to text -> agent -> text to speech

In a real house Home Assistant runs these stages and each one is a separate service. This file shows the same order in
one place. Every stage is passed in, so the demo and the tests can use small stand-ins.
"""


class Pipeline:
    def __init__(self, new_turn, to_text, agent, voice):
        self.new_turn = new_turn    # () -> object with feed(audio): None while listening, else why the turn ended
        self.to_text = to_text      # async (audio) -> text
        self.agent = agent          # agent.Agent
        self.voice = voice          # async (text): speaks one piece of an answer

    async def run(self, microphone, audio, woke=True):
        """microphone: which one hears this. audio: async iterator of sound after the wake word. -> agent.Answer or None"""
        turn, heard = self.new_turn(), bytearray()
        async for piece in audio:
            heard += piece
            reason = turn.feed(piece)
            if reason == "no-speech":
                return None
            if reason:
                break
        text = await self.to_text(bytes(heard))
        return await self.agent.handle(text, microphone=microphone, woke=woke, speak=self.voice)
