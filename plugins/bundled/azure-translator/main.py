from urllib.parse import urlencode

from cloud_api import api, run, setting, translate


def batch(texts, target):
    language = {"zh": "zh-Hans", "zh-cn": "zh-Hans", "zh-tw": "zh-Hant"}.get(
        target.lower(), target
    )
    query = urlencode({"api-version": "3.0", "to": language})
    headers = {"Ocp-Apim-Subscription-Key": setting("API_KEY")}
    if region := setting("REGION", ""):
        headers["Ocp-Apim-Subscription-Region"] = region
    result = api(
        "https://api.cognitive.microsofttranslator.com/translate?" + query,
        headers,
        [{"Text": text} for text in texts],
    )
    return [row["translations"][0]["text"] for row in result]


if __name__ == "__main__":
    run(lambda tool, data: translate(data, batch, count=100, size=48000))
