# Jarvis: a voice assistant that runs at home

Jarvis is a self-hosted voice assistant built on [Home Assistant](https://www.home-assistant.io/). You say "Hey Jarvis", ask for something, and the house does it or a voice answers. Listening, understanding house commands and speaking all happen on a computer at home. The sound never leaves it. When the house rules do not understand a request, its text goes to a language model on the internet, together with the facts that the model needs for the answer.

It belongs to a larger home project with wall screens that show the calendar, timers, lists, music and lights. This repository holds the framework of the voice assistant: the route a request takes, and the parts that make it quick and keep it quiet when nobody is talking to it.

## How a request travels

```mermaid
flowchart TD
    mic["Microphone<br/>hears 'Hey Jarvis'"] --> turn["End of turn<br/>is the person done talking?"]
    turn --> stt["Speech to text"]
    stt --> meant{"Meant for Jarvis?"}
    meant -- no --> quiet["Stay silent"]
    meant -- yes --> dupe{"Did a second<br/>microphone hear it too?"}
    dupe -- yes, already answered --> quiet
    dupe -- no --> rules{"A house command?"}
    rules -- yes --> engine["Engine<br/>acts in the house"]
    rules -- no --> model["Language model"]
    model -- "may use one tool:<br/>a house command" --> engine
    engine --> ha["Home Assistant<br/>lights, timers, lists"]
    engine --> voice["Text to speech"]
    model --> hold["Hold back anything<br/>that is not the answer"]
    hold --> voice
    voice --> speaker["Speaker<br/>then listens a moment for a follow-up"]
```

For "Hey Jarvis, turn on the library lights":

1. **Wake word.** A small model on the microphone device listens for the name.
2. **End of turn.** A pause can mean that the person is done, or only thinking. In this code a sentence that sounds finished ends soon and an unfinished one gets more time.
3. **Speech to text** turns the sound into words.
4. **The agent** drops accidental and double requests, then tries plain rules.
5. **The engine** switches the light through Home Assistant and says what it did.
6. **Text to speech** speaks the answer in short parts, so a long answer starts sooner.

## The ideas behind it

- **Rules first, language model last.** House commands follow plain rules. They are quick, work without internet and do the same thing every time.
- **The model acts through the rules.** To change something in the house it asks for a house command in words, and those words go through the same rules. In this framework that is its only tool. At home it has a few more, such as web search.
- **Silence is an answer.** A television or a talk between people must not switch anything. Without the name nothing happens, except when Jarvis asked something, and for a few seconds after an answer: then a command or a question counts as a follow-up. That is a guess, and it can be wrong.
- **Only the answer is spoken.** A model sometimes writes down its plan before it uses a tool. So its text waits until the message is complete, or until it is so long that it must be an answer.
- **Do not make a long answer wait.** The voice gets the text in short parts and starts with the first one while the others are still being made.
- **Test without touching the house.** The engine talks to a "home" object. That can be the real house, a dry run that only writes down what it would do, or a pretend house.

## Where to look in the code

| Step | File |
| --- | --- |
| The whole route of one turn | [`framework/pipeline.py`](framework/pipeline.py) |
| Who answers: rules, engine or model | [`framework/agent.py`](framework/agent.py) |
| Was the name really said? | [`framework/wake.py`](framework/wake.py) |
| Words to command | [`framework/commands.py`](framework/commands.py) |
| Command to action | [`framework/engine.py`](framework/engine.py) |
| Real, dry-run and pretend house | [`framework/home.py`](framework/home.py) |
| Talking on without the name | [`framework/followup.py`](framework/followup.py) |
| Is the person done talking? | [`turn_end/endpointer.py`](turn_end/endpointer.py) |
| One request, two microphones | [`home_assistant/dupe.py`](home_assistant/dupe.py) |
| Hold back what the model writes before it uses a tool | [`home_assistant/hold.py`](home_assistant/hold.py) |
| Get the first sound out sooner | [`home_assistant/fasttts.py`](home_assistant/fasttts.py), with [`compat.py`](home_assistant/compat.py) for old and new Home Assistant versions |
| Between Home Assistant and the voice | [`speech_bridge/phonon_bridge.py`](speech_bridge/phonon_bridge.py), [`make_lines.py`](speech_bridge/make_lines.py) |
| Say difficult words right | [`speech_bridge/say_right.py`](speech_bridge/say_right.py), [`pronounce.py`](speech_bridge/pronounce.py), [`say-right.txt`](speech_bridge/say-right.txt) |

## How it grew

All of this happened in 2026.

- **October: a wall screen, then a voice.** The project began with a photo frame turned into a family dashboard, based on Wes Bos's project. A first voice assistant followed: Whisper for listening, a small offline voice, and Home Assistant automations that waited for fixed phrases. That was hard to extend, so one agent replaced the automations: rules first, then an engine, then a language model. A dry run made it possible to test it without touching the house. A second check of the wake word cut down false alarms.
- **November: more than one microphone.** Two devices could hear the same request and both answer, so the agent learned to keep one copy. A more natural voice came in, but it needed more time to speak. So the first part of an answer now had to start while the rest was still being made. Words that the voice gets wrong could now be taught by voice.
- **December: quicker, and more like a talk.** A Home Assistant update moved the inside of its voice pipeline, so the code learned to work with both versions. The language model once read its own plan out loud, and its text is held back since then. The voice changed again, now with a bridge in front of it. Short commands started to act sooner, and a follow-up question right after an answer no longer needed the name.

**Tried and not used at home:** letting Smart Turn decide when a person is done. On real requests it was quicker than a fixed pause, but it cut off too many sentences. At home a fixed pause decides, with shortcuts for clear commands, and Smart Turn only keeps score. The code here shows the version in which it decides.

## Try it

You need Python 3.11 or newer (tested with 3.14). The demo uses a pretend house and a stand-in for the language model, so it needs no microphone, account or internet.

```
python -m framework.demo --script     # a ready-made talk
python -m framework.demo              # type your own
```

```
> Hey Jarvis, set a timer
  [command] For how long?
> ten minutes
  [pending] Timer set for 10 minutes.
      house: timer start {'entity_id': 'timer.voice', 'duration': 600}
```

The tests also need NumPy:

```
pip install numpy
python -m unittest discover -s tests
```

## What is real here and what is simplified

- **`framework/` is a new, smaller version written for this repository.** It follows the design of the assistant at home, but it knows only a few example commands. It has run in the demo and the tests, not in a real house. The `HomeAssistant` class in `home.py` has not been run at all.
- **`turn_end/`, `home_assistant/` and `speech_bridge/` come from the assistant at home.** Comments were removed, and some names, port numbers and examples were changed. `endpointer.py` is set differently at home, see "Tried and not used at home" above. In this form they have run only in the tests, with stand-ins for the speech models. `compat.py`, `make_lines.py` and the part of `fasttts.py` that installs itself have no test here.
- **Not included:** the wall screens, the other commands (such as music and television), the microphone app, speech models, settings and recordings. You cannot install this repository as a finished assistant.

The rooms, lists and sentences in the examples are made up.

## Built on

| Project | Used for |
| --- | --- |
| [Home Assistant](https://github.com/home-assistant/core) | The centre of the house and the voice pipeline |
| [Wyoming](https://github.com/OHF-Voice/wyoming) | How the speech services talk to Home Assistant |
| [openWakeWord](https://github.com/dscripka/openWakeWord) and [microWakeWord](https://github.com/kahrendt/microWakeWord) | Hearing "Hey Jarvis" |
| [Silero VAD](https://github.com/snakers4/silero-vad) | Telling speech from silence |
| [Smart Turn](https://github.com/pipecat-ai/smart-turn) | Telling a finished sentence from a pause (at home it only keeps score) |
| [faster-whisper](https://github.com/SYSTRAN/faster-whisper) | Speech to text |
| Phonon | Text to speech |
| [Ava](https://github.com/brownard/Ava) | Turning an Android device into a microphone and speaker |
| [photo-frame-dashboard](https://github.com/wesbos/photo-frame-dashboard) by Wes Bos | The starting point of the wall screens |

None of their code or models is copied into this repository.
