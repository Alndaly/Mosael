"""ElevenLabs Scribe, dialogue isolation and two-stem separation."""

import io
import json
import re
import zipfile
from pathlib import PurePosixPath

from cloud_api import MIB, Failure, multipart, output_dir, read_file, run, send, setting
from timings import segment, span, transcript


def request(endpoint, data, fields, *, limit=16 * MIB):
    headers, body = multipart(read_file(data, 192), fields)
    headers["xi-api-key"] = setting("API_KEY")
    return send(
        "https://api.elevenlabs.io/v1/" + endpoint,
        headers,
        data=body,
        timeout=600,
        limit=limit,
    )[0]


def transcribe(data):
    params = {
        "model_id": "scribe_v2",
        "timestamps_granularity": "word",
        "diarize": "true",
    }
    if data.get("language") and data["language"] != "auto":
        params["language_code"] = data["language"]
    reply = json.loads(request("speech-to-text", data, params))
    segments, words, pieces = [], [], []
    speaker = None

    def flush():
        if words:
            segments.append(
                segment(
                    words[0]["start"],
                    words[-1]["end"],
                    "".join(pieces),
                    speaker,
                    words.copy(),
                )
            )
        pieces.clear()
        words.clear()

    for token in reply["words"]:
        text = token["text"]
        if token["type"] == "spacing":
            pieces.append(text)
            continue
        if token["type"] != "word" or not text.strip():
            continue
        times = span(token["start"], token["end"])
        if words and (
            speaker != token.get("speaker_id")
            or times["start"] - words[-1]["end"] >= 0.8
            or times["end"] - words[0]["start"] > 8
            or words[-1]["word"].endswith(("。", "！", "？", ".", "!", "?"))
        ):
            flush()
        speaker = token.get("speaker_id")
        pieces.append(text)
        words.append({**times, "word": text})
    flush()
    return transcript(reply.get("language_code"), segments)


def store_audio(name, content):
    if content[:4] == b"RIFF" and content[8:12] == b"WAVE":
        suffix = ".wav"
    elif content.startswith(b"ID3") or (
        len(content) > 2 and content[0] == 255 and content[1] & 224 == 224
    ):
        suffix = ".mp3"
    else:
        raise Failure("Expected MP3 or WAV audio.")
    path = output_dir() / (name + suffix)
    path.write_bytes(content)
    return {"path": path.name}


def separate(data):
    raw = request(
        "music/stem-separation",
        data,
        {"stem_variation_id": "two_stems_v1"},
        limit=256 * MIB,
    )
    stems = {}
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            for item in archive.infolist():
                path = PurePosixPath(item.filename)
                if item.is_dir() or path.suffix.lower() not in {".mp3", ".wav"}:
                    continue
                if (
                    path.is_absolute()
                    or ".." in path.parts
                    or not 0 < item.file_size <= 128 * MIB
                ):
                    raise Failure("Invalid stem entry.")
                name = re.sub("[^a-z]+", "_", path.stem.lower()).strip("_")
                if re.search(
                    r"(?:^|_)(instrumental|accompaniment|backing|background|no_vocals|other)$",
                    name,
                ):
                    key = "background"
                elif re.search(r"(?:^|_)vocals?$", name):
                    key = "vocals"
                else:
                    continue
                if key in stems:
                    raise Failure("Duplicate audio stem.")
                # Never use a path from the remote archive for writing.
                stems[key] = {**store_audio(key, archive.read(item)), "output": key}
    except (zipfile.BadZipFile, RuntimeError, EOFError) as exc:
        raise Failure("Invalid stem archive.") from exc
    if len(stems) != 2:
        raise Failure("Expected both vocals and backing audio.")
    return {"artifacts": list(stems.values())}


def handle(tool, data):
    if tool == "transcription":
        return transcribe(data)
    if tool == "audio_separation":
        return separate(data)
    if tool == "audio_denoise":
        return {
            "artifact": store_audio(
                "clean", request("audio-isolation", data, {}, limit=128 * MIB)
            )
        }
    raise Failure("Unknown audio operation.")


if __name__ == "__main__":
    run(handle)
