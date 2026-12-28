"""Read a layout model result only from the resource to which the file was sent."""

from cloud_api import (
    Failure,
    api,
    identifier,
    output_dir,
    read_file,
    run,
    safe_url,
    send,
    setting,
    wait,
)


def parse(tool, data):
    host = identifier("RESOURCE").lower() + ".cognitiveservices.azure.com"
    url = f"https://{host}/documentintelligence/documentModels/prebuilt-layout:analyze"
    headers = {"Ocp-Apim-Subscription-Key": setting("API_KEY")}
    _, response = send(
        url + "?api-version=2024-11-30&outputContentFormat=markdown",
        {**headers, "Content-Type": "application/octet-stream"},
        data=read_file(data, 40),
    )
    poll = safe_url(response["Operation-Location"], domain=host)
    if not poll.startswith(f"https://{host}/documentintelligence/"):
        raise Failure("Invalid layout status location.")
    for _ in range(300):
        result = api(poll, headers)
        if result["status"].lower() == "succeeded":
            layout = result["analyzeResult"]
            if not layout["content"].strip():
                raise Failure("The provider found no text.")
            (output_dir() / "document.md").write_text(
                layout["content"], encoding="utf-8"
            )
            return {"markdown": "document.md", "pages": len(layout.get("pages", []))}
        if result["status"].lower() not in {"running", "notstarted"}:
            raise Failure("Document analysis failed.")
        wait()
    raise Failure(
        "Document analysis is still pending. Verify provider status before resubmitting."
    )


if __name__ == "__main__":
    run(parse)
