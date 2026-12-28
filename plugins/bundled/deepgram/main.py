"""Deepgram prerecorded speech, using timed utterances and punctuated words."""

import json
from urllib.parse import urlencode

from cloud_api import Failure, identifier, read_file, run, send, setting
from timings import segment, span, transcript


def utterance(row):
    items = row.get("words") or []
    words = [
        {**span(w["start"], w["end"]), "word": w.get("punctuated_word") or w["word"]}
        for w in items
    ]
    if not words and "start" not in row:
        raise Failure("Missing timestamps.")
    return segment(
        row["start"] if "start" in row else words[0]["start"],
        row["end"] if "end" in row else words[-1]["end"],
        row["transcript"],
        row.get("speaker"),
        words,
    )


def handle(tool, data):
    params = {
        "model": identifier("ASR_MODEL", "nova-3"),
        "diarize_model": "latest",
        "utterances": "true",
        "smart_format": "true",
    }
    lang = data.get("language")
    if lang and lang != "auto":
        params["language"] = lang
    else:
        params["detect_language"] = "true"
    headers = {
        "Authorization": "Token " + setting("API_KEY"),
        "Content-Type": "audio/wav",
    }
    raw, _ = send(
        "https://api.deepgram.com/v1/listen?" + urlencode(params),
        headers,
        data=read_file(data, 256),
        timeout=600,
    )
    results = json.loads(raw)["results"]
    channels = results.get("channels") or [{}]
    rows = results.get("utterances")
    if rows is None:
        rows = channels[0]["alternatives"][:1]
    return transcript(
        channels[0].get("detected_language") or params.get("language"),
        (utterance(row) for row in rows if row["transcript"]),
    )


if __name__ == "__main__":
    run(handle)
