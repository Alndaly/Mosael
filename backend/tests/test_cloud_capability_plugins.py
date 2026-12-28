"""用官方响应形状覆盖随包脚本的进程协议。网络边界由内存应答替代。"""

from __future__ import annotations

import base64
import io
import json
import runpy
import sys
import urllib.error
import urllib.request
import wave
import zipfile

import pytest

from app.core.config import settings
from tests.util import fresh_client


@pytest.fixture
def service(monkeypatch, tmp_path, capsys):
    fresh_client()
    requests = []
    responses = []

    class Server:
        def open(self, request, **kwargs):
            requests.append(request)
            reply = responses.pop(0)
            if isinstance(reply, Exception):
                raise reply
            headers = {}
            if isinstance(reply, tuple):
                reply, headers = reply
            raw = io.BytesIO(reply if isinstance(reply, bytes) else json.dumps(reply).encode())
            raw.headers = headers
            return raw

    monkeypatch.setattr(urllib.request, "build_opener", lambda *args: Server())
    monkeypatch.setenv("MOSAEL_PLUGIN_OUTPUT_DIR", str(tmp_path))
    monkeypatch.setenv("API_KEY", "private-key")
    monkeypatch.setenv("ACCESS_TOKEN", "test-token")
    monkeypatch.setenv("PROJECT_ID", "project")
    monkeypatch.setenv("REGION", "eastus")

    def call(package, tool, data, *replies, error=False):
        folder = settings.plugins_dir / ("dev.mosael." + package)
        monkeypatch.syspath_prepend(str(folder))
        responses.extend(replies)
        requests.clear()
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"tool": tool, "input": data, "locale": "en"})))
        capsys.readouterr()
        runpy.run_path(str(folder / "main.py"), run_name="__main__")
        out = capsys.readouterr()
        assert "private-key" not in out.out + out.err
        response = json.loads(out.out)
        assert response["ok"] is not error, response
        assert not responses
        return response.get("output", response), list(requests)

    return call


def test_translation_handles_order_limits_and_credentials(service, monkeypatch):
    lines = ["早", "晚"] * 26
    responses = [{"translations": [{"text": x} for x in batch]} for batch in (lines[:50], lines[50:])]
    output, sent = service("deepl", "translation", {"texts": lines, "target": "en"}, *responses)
    assert output["texts"] == lines
    assert len(sent) == 2 and sent[0].host == "api-free.deepl.com"
    assert json.loads(sent[0].data)["target_lang"] == "EN-US"
    assert sent[0].get_header("Authorization") == "DeepL-Auth-Key private-key"
    monkeypatch.setenv("PLAN", "pro")
    monkeypatch.setenv("GLOSSARY", "abc")
    monkeypatch.setenv("SOURCE_LANG", "fr")
    data = {"texts": ["bon"], "target": "zh"}
    _, sent = service("deepl", "translation", data, {"translations": [{"text": "好"}]})
    assert json.loads(sent[0].data)["glossary_id"] == "abc" and sent[0].host == "api.deepl.com"
    _, sent = service("azure-translator", "translation", data, [{"translations": [{"text": "好"}]}])
    assert sent[0].get_header("Ocp-apim-subscription-region") == "eastus"
    output, sent = service("google-translation", "translation", data, {"translations": [{"translatedText": "好"}]})
    assert output == {"texts": ["好"]} and "projects/project/locations/" in sent[0].full_url
    service("google-translation", "translation", data, {"translations": []}, error=True)


def test_translation_does_not_send_blank_slots_or_coerce_missing_results(service):
    data = {"texts": ["", "hello", "   ", "hi"], "target": "de"}
    out, sent = service("deepl", "translation", data, {"translations": [{"text": "Hallo"}, {"text": "Hi"}]})
    assert out["texts"] == ["", "Hallo", "   ", "Hi"]
    assert json.loads(sent[0].data)["text"] == ["hello", "hi"]
    service("deepl", "translation", data, {"translations": [{"text": "Hallo"}, {"text": ""}]}, error=True)


def test_cancelled_transcription_stops_before_upload(service, recording, monkeypatch, tmp_path):
    flag = tmp_path / "cancel"
    flag.touch()
    monkeypatch.setenv("MOSAEL_PLUGIN_CANCEL_FILE", str(flag))
    result, calls = service("bailian-asr", "transcription", recording, error=True)
    assert not calls and result["error"] == "Cancelled"


def _wav(samples=20):
    stream = io.BytesIO()
    with wave.open(stream, "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", ""))
        audio.writeframes(b"\x12\x00" * samples)
    return stream.getvalue()


def test_azure_speech_lists_speakers_and_escapes_ssml(service, tmp_path):
    voices, _ = service(
        "azure-speech",
        "speech",
        {"op": "voices"},
        [{"ShortName": "zh-CN-XiaoxiaoNeural", "LocalName": "晓晓", "Locale": "zh-CN"}],
    )
    voice = voices["voices"][0]["id"]
    assert voice == "zh-CN-XiaoxiaoNeural"
    output, sent = service(
        "azure-speech", "speech", {"op": "speak", "text": "X & <Y>", "speed": 1.2, "voice": voice}, _wav()
    )
    assert "X &amp; &lt;Y&gt;" in sent[0].data.decode()
    assert (tmp_path / output["artifact"]["path"]).read_bytes() == _wav()
    service("azure-speech", "speech", {"op": "speak", "voice": voice, "text": "Hi"}, b"<html>", error=True)


def test_google_speech_splits_utf8_text_without_corrupting_wav(service, tmp_path):
    voice = "cmn-CN-Standard-A"
    reply = {"audioContent": base64.b64encode(_wav()).decode()}
    data = {"op": "speak", "voice": voice, "text": "你" * 1800, "speed": 0.85}
    output, sent = service("google-speech", "speech", data, reply, reply)
    assert "".join(json.loads(row.data)["input"]["text"] for row in sent) == data["text"]
    assert json.loads(sent[0].data)["audioConfig"]["speakingRate"] == 0.85
    with wave.open(str(tmp_path / output["artifact"]["path"])) as wav:
        assert wav.getnframes() == 40


def test_document_extractors_validate_status_and_output(service, tmp_path, monkeypatch):
    monkeypatch.setenv("RESOURCE", "demo")
    monkeypatch.setenv("PROCESSOR", "proc")
    monkeypatch.setenv("REGION", "us")
    source = tmp_path / "test.pdf"
    source.write_bytes(b"%PDF-1.7")
    data = {"file": str(source)}
    operation = "https://demo.cognitiveservices.azure.com/documentintelligence/documentModels/layout/analyzeResults/job"
    out, calls = service(
        "azure-document",
        "document_parse",
        data,
        ({}, {"Operation-Location": operation}),
        {"status": "succeeded", "analyzeResult": {"content": "# Extracted"}},
    )
    assert (tmp_path / out["markdown"]).read_text() == "# Extracted"
    assert calls[1].full_url == operation
    _, calls = service(
        "azure-document", "document_parse", data, ({}, {"Operation-Location": "https://example.net/key"}), error=True
    )
    assert len(calls) == 1
    result = {
        "document": {"text": "Page one", "pages": [{"layout": {"textAnchor": {"textSegments": [{"endIndex": "8"}]}}}]}
    }
    out, calls = service("google-document", "document_parse", data, result)
    assert "Page one" in (tmp_path / out["markdown"]).read_text()
    assert json.loads(calls[0].data)["rawDocument"]["mimeType"] == "application/pdf"


@pytest.fixture
def recording(tmp_path):
    source = tmp_path / "private title.wav"
    source.write_bytes(_wav(16000))
    return {"file": str(source), "language": "zh"}


def test_tencent_flash_authorization_and_timestamps(service, recording, monkeypatch):
    for name, value in (("SECRET_ID", "app"), ("SECRET_KEY", "private-key"), ("APP_ID", "123")):
        monkeypatch.setenv(name, value)
    word = {"start_time": 20, "end_time": 400, "word": "早"}
    line = {**word, "text": "早。", "speaker_id": 0, "word_list": [word]}
    reply = {"code": 0, "flash_result": [{"sentence_list": [line]}]}
    result, calls = service("tencent-asr", "transcription", recording, reply)
    assert calls[0].get_header("Authorization") and "word_info=3" in calls[0].full_url
    assert "private-key" not in calls[0].full_url
    (segment,) = result["segments"]
    assert segment["speaker"] == "0" and segment["start"] == 0.02
    assert segment["words"] == [{"word": "早", "start": 0.02, "end": 0.4}]


def test_bailian_upload_and_download_never_receive_bearer(service, recording, monkeypatch):
    monkeypatch.setenv("WORKSPACE", "ws-abc")
    policy = {
        "data": {
            "upload_host": "https://test.oss-cn-beijing.aliyuncs.com",
            "upload_dir": "tmp",
            "signature": "sig",
            "policy": "policy",
            "oss_access_key_id": "oss",
            "x_oss_object_acl": "private",
            "x_oss_forbid_overwrite": "true",
        }
    }
    task = {"output": {"task_id": "job-1"}}

    def done(url):
        return {"output": {"task_status": "SUCCEEDED", "results": [{"transcription_url": url}]}}

    word = {"begin_time": 100, "end_time": 620, "text": "早", "punctuation": "。"}
    result = {"transcripts": [{"sentences": [{**word, "text": "早。", "words": [word]}]}]}
    out, sent = service(
        "bailian-asr",
        "transcription",
        recording,
        policy,
        b"",
        task,
        done("https://download.aliyuncs.com/signed"),
        result,
    )
    assert out["segments"][0]["words"] == [{"word": "早。", "start": 0.1, "end": 0.62}]
    assert [bool(x.get_header("Authorization")) for x in sent] == [True, False, True, True, False]
    assert sent[0].host == "dashscope.aliyuncs.com"
    assert sent[2].host == "ws-abc.cn-beijing.maas.aliyuncs.com"
    assert json.loads(sent[2].data)["parameters"]["language_hints"] == ["zh"]
    assert b"private title" not in sent[1].data
    assert json.loads(sent[2].data)["input"]["file_urls"][0].startswith("oss://tmp/")
    service("bailian-asr", "transcription", recording, policy, b"", task, done("https://example.com/"), error=True)


def test_deepgram_diarization_and_error_privacy(service, recording):
    word = {"start": 0.0, "end": 0.5, "word": "早", "punctuated_word": "早。"}
    data = {"results": {"utterances": [{**word, "speaker": 1, "transcript": "早。", "words": [word]}]}}
    out, sent = service("deepgram", "transcription", recording, data)
    assert "diarize_model=latest" in sent[0].full_url and "language=zh" in sent[0].full_url
    assert out["segments"][0]["speaker"] == "1" and out["segments"][0]["words"][0]["word"] == "早。"
    error = urllib.error.HTTPError("https://test.invalid/private-key", 401, "private-key", {}, None)
    result, _ = service("deepgram", "transcription", recording, error, error=True)
    assert "401" in result["error"]


def test_elevenlabs_speakers_and_artifacts(service, recording, tmp_path):
    word = {"text": "hello", "type": "word", "start": 0, "end": 0.3, "speaker_id": "s0"}
    data = {
        "language_code": "eng",
        "words": [
            word,
            {**word, "type": "spacing", "text": " "},
            {**word, "start": 0.4, "end": 0.6},
            {**word, "start": 0.6, "end": 0.9, "speaker_id": "s1"},
        ],
    }
    out, sent = service("elevenlabs-audio", "transcription", recording, data)
    assert b"scribe_v2" in sent[0].data and [s["text"] for s in out["segments"]] == ["hello hello", "hello"]
    clean, _ = service("elevenlabs-audio", "audio_denoise", recording, b"ID3" + bytes(128))
    assert (tmp_path / clean["artifact"]["path"]).read_bytes().startswith(b"ID3")

    def archive(names):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as z:
            for name in names:
                z.writestr(name, _wav())
        return data.getvalue()

    out, sent = service("elevenlabs-audio", "audio_separation", recording, archive(["vocals.wav", "instrumental.wav"]))
    assert b"two_stems_v1" in sent[0].data
    artifacts = out["artifacts"]
    assert {item["output"] for item in artifacts} == {"vocals", "background"}
    assert all((tmp_path / item["path"]).read_bytes() == _wav() for item in artifacts)
    service("elevenlabs-audio", "audio_separation", recording, archive(["../vocals.wav", "unclear.wav"]), error=True)


def test_bundled_cloud_connection_must_be_selected_and_can_run_from_host():
    client = fresh_client()
    packages = {row["id"]: row for row in client.get("/api/plugins").json()}
    for name in "deepl azure-translator google-translation azure-speech google-speech google-document azure-document tencent-asr deepgram bailian-asr elevenlabs-audio".split():
        package = packages[f"dev.mosael.{name}"]
        assert not any(i["enabled"] for i in package["instances"])
    created = client.post(
        "/api/plugins/dev.mosael.deepl/instances", json={"config": {"PLAN": "pro", "GLOSSARY": "abc"}}
    )
    assert created.is_success, created.text
    instance = created.json()["id"]
    base = "/api/plugins/instances/" + instance
    assert client.patch(base + "/credentials", json={"values": {"API_KEY": "private-key"}}).is_success
    assert client.patch(base + "/permissions", json={"grants": {"network:deepl": True}}).is_success
    assert client.patch(base, json={"enabled": True}).is_success
    item = next(x for x in client.get("/api/settings/capabilities").json() if x["capability"] == "translation")
    assert item["current"] is None and item["automatic"] != instance
    assert any(x["id"] == instance and not x["missing"] for x in item["options"])
    assert "private-key" not in json.dumps(item)
    # Exercise the installed Python entry point, its module search path and host config. Fail before network IO.
    result = client.post(base + "/tools/translation/invoke", json={"input": {"texts": ["早"], "target": "en"}})
    assert "glossary requires" in result.text and "private-key" not in result.text, result.text
