from xml.sax.saxutils import escape, quoteattr

from cloud_api import Failure, api, identifier, run, send, setting
from speech_audio import synthesize


def speech(tool, data):
    root = (
        "https://"
        + identifier("REGION", "eastus")
        + ".tts.speech.microsoft.com/cognitiveservices"
    )
    headers = {"Ocp-Apim-Subscription-Key": setting("API_KEY"), "User-Agent": "Mosael"}
    if data["op"] == "voices":
        return {
            "voices": [
                {
                    "id": voice["ShortName"],
                    "name": voice.get("LocalName") or voice["ShortName"],
                    "language": voice.get("Locale", ""),
                }
                for voice in api(root + "/voices/list", headers)
            ]
        }
    if data["op"] != "speak":
        raise Failure("Unknown speech operation.")

    def generate(voice, text, speed):
        locale = "-".join(voice.split("-")[:2])
        ssml = (
            f'<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang={quoteattr(locale)}>'
            f'<voice name={quoteattr(voice)}><prosody rate="{(speed - 1) * 100:+.2f}%">'
            f"{escape(text)}</prosody></voice></speak>"
        )
        return send(
            root + "/v1",
            {
                **headers,
                "Content-Type": "application/ssml+xml",
                "X-Microsoft-OutputFormat": "riff-24khz-16bit-mono-pcm",
            },
            data=ssml.encode(),
            limit=32 << 20,
        )[0]

    return synthesize(data, generate)


if __name__ == "__main__":
    run(speech)
