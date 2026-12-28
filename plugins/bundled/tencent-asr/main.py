"""Tencent Cloud Flash ASR. Use the host's 16 kHz mono PCM audio."""

import base64
import hmac
import io
import json
import time
import wave
from urllib.parse import urlencode

from cloud_api import Failure, identifier, run, send, setting
from timings import milliseconds, transcript


def recognize(wav, engine):
    params = {
        "engine_type": engine,
        "secretid": identifier("SECRET_ID"),
        "timestamp": int(time.time()),
        "voice_format": "wav",
        "word_info": 3,
    }
    if engine == "16k_zh":
        params["speaker_diarization"] = 1
    route = f"asr.cloud.tencent.com/asr/flash/v1/{identifier('APP_ID')}?{urlencode(sorted(params.items()))}"
    signature = hmac.digest(
        setting("SECRET_KEY").encode(), ("POST" + route).encode(), "sha1"
    )
    headers = {
        "Authorization": base64.b64encode(signature).decode(),
        "Content-Type": "application/octet-stream",
    }
    raw, _ = send("https://" + route, headers, data=wav, timeout=480)
    response = json.loads(raw)
    if response["code"] != 0:
        raise Failure(
            "Tencent ASR rejected the file. Check the engine, account and recording."
        )
    return response["flash_result"][0]["sentence_list"]


def handle(tool, data):
    engine = identifier("ENGINE_TYPE", "16k_zh")
    segments = []
    try:
        with wave.open(data["file"], "rb") as source:
            if source.getparams()[:3] != (1, 2, 16000) or not source.getnframes():
                raise Failure("Expected a 16 kHz mono PCM WAV.")
            # 40 min = 76.8 MB including headroom under the 100 MB per-request cap.
            while source.tell() < source.getnframes():
                offset = source.tell() / 16000
                frames = source.readframes(16000 * 2400)
                if not frames:
                    raise Failure("Incomplete recording.")
                buf = io.BytesIO()
                with wave.open(buf, "wb") as part:
                    part.setparams((1, 2, 16000, 0, "NONE", ""))
                    part.writeframes(frames)
                segments.extend(
                    milliseconds(line, offset)
                    for line in recognize(buf.getvalue(), engine)
                )
    except (wave.Error, EOFError) as exc:
        raise Failure("Invalid audio.") from exc
    return transcript(
        engine.split("_")[1] if "_" in engine else data.get("language"), segments
    )


if __name__ == "__main__":
    run(handle)
