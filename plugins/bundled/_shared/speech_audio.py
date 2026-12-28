"""Split UTF-8 utterances and join PCM frames without embedding secondary WAV headers."""

from __future__ import annotations

import io
import math
import wave

from cloud_api import Failure, output_dir


def chunks(text: str, budget: int):
    start = last_stop = size = 0
    for pos, char in enumerate(text):
        width = len(char.encode())
        if size + width > budget:
            end = last_stop if last_stop > start else pos
            yield text[start:end]
            start = end
            size = len(text[start:pos].encode())
        size += width
        if char in "。！？.!?\n":
            last_stop = pos + 1
    if text[start:]:
        yield text[start:]


def synthesize(data, generate):
    text = data["text"].strip()
    voice = data["voice"].strip()
    speed = float(data.get("speed", 1))
    if not text or not voice or not math.isfinite(speed) or not 0.25 <= speed <= 3:
        raise Failure("Select a voice, enter text and set speed between 0.25 and 3.")
    target = output_dir() / "speech.wav"
    fmt = None
    try:
        with wave.open(str(target), "wb") as output:
            for part in chunks(text, min(4200, int(3500 * speed))):
                with wave.open(io.BytesIO(generate(voice, part, speed)), "rb") as audio:
                    params = audio.getparams()[:3]
                    if fmt is None:
                        fmt = params
                        output.setparams((*params, 0, "NONE", ""))
                    frames = audio.readframes(audio.getnframes())
                    if (
                        fmt != params
                        or not frames
                        or len(frames) != audio.getnframes() * params[0] * params[1]
                    ):
                        raise Failure("Incomplete or incompatible audio segment.")
                    output.writeframesraw(frames)
    except (EOFError, wave.Error) as exc:
        raise Failure("Expected a PCM WAV from the speech provider.") from exc
    return {"artifact": {"path": target.name}}
