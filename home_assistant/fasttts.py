"""Start speech sooner: make Home Assistant's ffmpeg skip its long look at the start of the audio."""
import asyncio
import logging

_LOGGER = logging.getLogger(__name__)
FAST = ["-probesize", "32", "-analyzeduration", "0"]


def patch_args(args):
    a = list(args)
    try:
        i = a.index("-i")
    except ValueError:
        return a
    if i + 1 < len(a) and a[i + 1] == "pipe:0" and i >= 2 and a[i - 2: i] == ["-f", "wav"] and "-analyzeduration" not in a:
        return a[:i] + FAST + a[i:]
    return a


class _Asyncio:
    def __getattr__(self, name):
        return getattr(asyncio, name)

    async def create_subprocess_exec(self, *args, **kwargs):
        return await asyncio.create_subprocess_exec(*patch_args(args), **kwargs)


def install():
    from homeassistant.components import tts

    if isinstance(getattr(tts, "asyncio", None), _Asyncio):
        return
    if getattr(tts, "asyncio", None) is not asyncio or not hasattr(tts, "_async_convert_audio"):
        _LOGGER.warning("fasttts: HA's tts module changed; fast_tts not installed")
        return
    tts.asyncio = _Asyncio()
