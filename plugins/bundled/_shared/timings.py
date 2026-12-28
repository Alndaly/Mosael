"""Map provider timestamps to Mosael seconds; never synthesize a word alignment."""

from __future__ import annotations

import math

from cloud_api import Failure


def span(start, end):
    start, end = float(start), float(end)
    if not (0 <= start <= end and math.isfinite(end)):
        raise Failure("Invalid transcription timestamps.")
    return {"start": start, "end": end}


def segment(start, end, text, speaker, words):
    result = {**span(start, end), "text": text.strip(), "words": words}
    if speaker is not None:
        result["speaker"] = str(speaker)
    return result


def milliseconds(line, offset=0):
    def times(item):
        start = item["begin_time"] if "begin_time" in item else item["start_time"]
        return span(offset + start / 1000, offset + item["end_time"] / 1000)

    words = []
    for item in line.get("words") or line.get("word_list") or []:
        word = item.get("word") or item.get("text") or ""
        word += item.get("punctuation") or ""
        if word.strip():
            words.append({**times(item), "word": word})
    return segment(
        **times(line), text=line["text"], speaker=line.get("speaker_id"), words=words
    )


def transcript(language, rows):
    return {
        "language": language or "",
        "segments": [row for row in rows if row["text"]],
    }
