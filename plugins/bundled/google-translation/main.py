from cloud_api import api, identifier, run, setting, translate


def batch(texts, target):
    parent = f"projects/{identifier('PROJECT_ID')}/locations/{identifier('REGION', 'global')}"
    response = api(
        f"https://translation.googleapis.com/v3/{parent}:translateText",
        {"Authorization": "Bearer " + setting("ACCESS_TOKEN")},
        {"contents": texts, "mimeType": "text/plain", "targetLanguageCode": target},
    )
    return [entry["translatedText"] for entry in response["translations"]]


if __name__ == "__main__":
    run(lambda tool, data: translate(data, batch, count=100, size=29000))
