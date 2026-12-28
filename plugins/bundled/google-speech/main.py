import base64

from cloud_api import Failure, api, run, setting
from speech_audio import synthesize


def speech(tool, data):
    root = "https://texttospeech.googleapis.com/v1"
    headers = {"Authorization": "Bearer " + setting("ACCESS_TOKEN")}
    if data["op"] == "voices":
        return {
            "voices": [
                {
                    "id": row["name"],
                    "name": row["name"],
                    "language": row["languageCodes"][0],
                }
                for row in api(root + "/voices", headers)["voices"]
            ]
        }
    if data["op"] != "speak":
        raise Failure("Unknown speech operation.")

    def generate(voice, text, speed):
        result = api(
            root + "/text:synthesize",
            headers,
            {
                "input": {"text": text},
                "voice": {
                    "languageCode": "-".join(voice.split("-")[:2]),
                    "name": voice,
                },
                "audioConfig": {
                    "audioEncoding": "LINEAR16",
                    "speakingRate": speed,
                    "sampleRateHertz": 24000,
                },
            },
        )
        return base64.b64decode(result["audioContent"], validate=True)

    return synthesize(data, generate)


if __name__ == "__main__":
    run(speech)
