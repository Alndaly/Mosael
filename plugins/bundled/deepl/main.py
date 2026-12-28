"""DeepL text arrays with an optional glossary, below the 128 KiB request ceiling."""

from cloud_api import Failure, api, run, setting, translate


def batch(texts, target):
    base = "api-free" if setting("PLAN", "free") == "free" else "api"
    language = target.upper()
    body = {
        "text": texts,
        "target_lang": {
            "EN": "EN-US",
            "PT": "PT-BR",
            "ZH-CN": "ZH-HANS",
            "ZH-TW": "ZH-HANT",
        }.get(language, language),
    }
    if source := setting("SOURCE_LANG", ""):
        body["source_lang"] = source.upper()
    if glossary := setting("GLOSSARY", ""):
        if not source:
            raise Failure("A glossary requires a source language.")
        body["glossary_id"] = glossary
    response = api(
        f"https://{base}.deepl.com/v2/translate",
        {"Authorization": "DeepL-Auth-Key " + setting("API_KEY")},
        body,
    )
    return [item["text"] for item in response["translations"]]


if __name__ == "__main__":
    run(lambda tool, data: translate(data, batch, count=50, size=126000))
