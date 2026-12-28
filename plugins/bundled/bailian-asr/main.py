"""Beijing DashScope asynchronous file transcription using temporary OSS storage."""

import os
import re
import uuid

from cloud_api import (
    Failure,
    api,
    identifier,
    multipart,
    read_file,
    run,
    safe_url,
    send,
    setting,
    wait,
)
from timings import milliseconds, transcript

MODEL = "qwen-audio-3.1-asr-flash-filetrans"


def upload(auth, content):
    base = "https://dashscope.aliyuncs.com/api/v1"
    policy = api(base + "/uploads?action=getPolicy&model=" + MODEL, auth)["data"]
    filename = uuid.uuid4().hex + ".wav"
    key = policy["upload_dir"].rstrip("/") + "/" + filename
    headers, body = multipart(
        content,
        {
            "OSSAccessKeyId": policy["oss_access_key_id"],
            "Signature": policy["signature"],
            "policy": policy["policy"],
            "x-oss-object-acl": policy["x_oss_object_acl"],
            "x-oss-forbid-overwrite": policy["x_oss_forbid_overwrite"],
            "key": key,
            "success_action_status": "200",
        },
        filename,
    )
    send(safe_url(policy["upload_host"], domain="aliyuncs.com"), headers, data=body)
    return "oss://" + key


def handle(tool, data):
    host = "dashscope.aliyuncs.com"
    if os.getenv("WORKSPACE", "").strip():
        host = identifier("WORKSPACE") + ".cn-beijing.maas.aliyuncs.com"
    base = f"https://{host}/api/v1"
    auth = {"Authorization": "Bearer " + setting("API_KEY")}
    url = upload(auth, read_file(data, 256))
    options = {"diarization_enabled": True}
    if data.get("language") and data["language"] != "auto":
        options["language_hints"] = [data["language"].split("-")[0].lower()]
    response = api(
        base + "/services/audio/asr/transcription",
        {
            **auth,
            "X-DashScope-OssResourceResolve": "enable",
            "X-DashScope-Async": "enable",
        },
        {
            "model": MODEL,
            "input": {"file_urls": [url]},
            "parameters": options,
        },
    )
    task = response["output"]["task_id"]
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", task):
        raise Failure("Invalid transcription task.")
    for _ in range(360):
        output = api(base + "/tasks/" + task, auth)["output"]
        if output["task_status"] == "SUCCEEDED":
            file = output["results"][0]
            if file.get("subtask_status", "SUCCEEDED") != "SUCCEEDED":
                raise Failure("Transcription of the uploaded file failed.")
            result = file["transcription_url"]
            channel = api(safe_url(result, domain="aliyuncs.com"))["transcripts"][0]
            return transcript(
                channel.get("language") or data.get("language"),
                (milliseconds(line) for line in channel["sentences"]),
            )
        if output["task_status"] not in ("PENDING", "RUNNING"):
            raise Failure(
                "Bailian transcription failed. Check file and workspace access."
            )
        wait(3)
    raise Failure("Timed out waiting for the transcript.")


if __name__ == "__main__":
    run(handle)
