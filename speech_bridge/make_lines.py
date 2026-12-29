"""Make the ready-made first lines for phonon_bridge.py.

  python make_lines.py VOICE "Good question." "Just a second."
"""
import asyncio
import sys
from pathlib import Path

from phonon_bridge import read_event, write_event


async def make(voice, text):
    reader, writer = await asyncio.open_connection("127.0.0.1", 10400, limit=1 << 20)
    await write_event(writer, "synthesize", {"text": text, "voice": {"name": voice}})
    pcm = b""
    while (ev := await read_event(reader)) is not None and ev[0] != "audio-stop":
        pcm += ev[2] if ev[0] == "audio-chunk" else b""
    writer.close()
    return pcm


folder = Path(__file__).with_name("lines")
folder.mkdir(exist_ok=True)
for n, line in enumerate(sys.argv[2:]):
    sound = asyncio.run(make(sys.argv[1], line))
    (folder / f"{n}.pcm").write_bytes(sound)
    (folder / f"{n}.txt").write_text(line, encoding="utf-8")
    print(f"{len(sound) / 192000:.2f} s  {line}")
