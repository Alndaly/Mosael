"""一条用例的「准备」:一个新工作区、几张种子图、一个摆好时间线的项目、一个临时信任目录 —— 全走 HTTP 接口。

每条用例一个**新工作区**,跑完删掉:用例之间不串味,真用户的数据一样不碰(连接归人,新工作区照样用得上)。
信任目录用部署级的「共享给成员的目录」登记 —— 部署管理员的信任目录里本来就含它;跑完把那份清单原样放回去。
"""

from __future__ import annotations

import io
import math
import re
import shutil
import struct
import tempfile
import wave
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from PIL import Image

from evals.case import EvalCase
from evals.http import ok

_PLACEHOLDER = re.compile(r"\{(workspace_id|project_id|sequence_id|folder|asset:[\w.-]+)\}")


@dataclass
class Seeded:
    """准备好的这一份:占位符要填的值都在这里。"""

    workspace_id: str
    project_id: str | None = None
    sequence_id: str | None = None
    folder: Path | None = None
    assets: dict[str, str] = field(default_factory=dict)

    def fill(self, text: str) -> str:
        """把 `{workspace_id}`、`{asset:beach.png}` 这类占位符换成真值;用了没准备的东西就报错 —— 那是用例写错了。"""

        def value(match: re.Match[str]) -> str:
            key = match.group(1)
            if key.startswith("asset:"):
                name = key.removeprefix("asset:")
                if name not in self.assets:
                    raise ValueError(f"用例没准备素材 {name}")
                return self.assets[name]
            found = {"workspace_id": self.workspace_id, "project_id": self.project_id, "sequence_id": self.sequence_id,
                     "folder": str(self.folder) if self.folder else None}[key]
            if found is None:
                raise ValueError(f"用例没准备 {key}")
            return found

        return _PLACEHOLDER.sub(value, text)


@contextmanager
def seeded(client: httpx.Client, case: EvalCase, *, run_id: str, keep: bool = False) -> Iterator[Seeded]:
    workspace = ok(client.post("/api/workspaces", json={"name": f"评测 · {case.id} · {run_id}"}))["id"]
    seed = Seeded(workspace_id=workspace)
    shared_before: list[str] | None = None
    try:
        for image in case.setup.images:
            seed.assets[image.name] = _upload_png(client, workspace, image.name, image.color)
        for audio in case.setup.audio:
            seed.assets[audio.name] = _upload_wav(client, workspace, audio.name, audio.seconds, audio.frequency)
        if case.setup.project is not None:
            _seed_project(client, seed, case.setup.project.name, case.setup.project.clips)
        if case.setup.folder is not None:
            seed.folder = _write_folder(case.setup.folder)
            shared_before = ok(client.get("/api/admin/shared-host-folders"))["folders"]
            _share(client, [*shared_before, str(seed.folder)])
        yield seed
    finally:
        if shared_before is not None:
            _share(client, shared_before)
        if not keep:
            client.delete(f"/api/workspaces/{workspace}")
            if seed.folder is not None:
                shutil.rmtree(seed.folder, ignore_errors=True)


def _upload_png(client: httpx.Client, workspace: str, name: str, color: str) -> str:
    buffer = io.BytesIO()
    Image.new("RGB", (64, 64), color).save(buffer, format="PNG")
    response = client.post(
        "/api/assets/import",
        data={"workspace_id": workspace, "name": name},
        files={"file": (name, buffer.getvalue(), "image/png")},
    )
    return ok(response)["id"]


def _upload_wav(client: httpx.Client, workspace: str, name: str, seconds: float, frequency: int) -> str:
    sample_rate = 16_000
    frames = max(1, int(sample_rate * seconds))
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        samples = bytearray()
        for index in range(frames):
            value = int(12_000 * math.sin(2 * math.pi * frequency * index / sample_rate))
            samples += struct.pack("<h", value)
        wav.writeframes(bytes(samples))
    response = client.post(
        "/api/assets/import",
        data={"workspace_id": workspace, "name": name},
        files={"file": (name, buffer.getvalue(), "audio/wav")},
    )
    return ok(response)["id"]


def _seed_project(client: httpx.Client, seed: Seeded, name: str, clips: list[str]) -> None:
    project = ok(client.post("/api/projects", json={"workspace_id": seed.workspace_id, "name": name}))
    seed.project_id = project["id"]
    seed.sequence_id = project.get("active_sequence_id") or ok(
        client.post("/api/sequences", json={"workspace_id": seed.workspace_id, "project_id": project["id"], "name": name})
    )["id"]
    for clip in clips:
        ok(client.post(f"/api/sequences/{seed.sequence_id}/append", json={"asset_id": seed.assets[clip]}))


def _write_folder(files: dict[str, str]) -> Path:
    #: realpath:macOS 的临时目录在 /var 下,而 /var 是 /private/var 的链接 —— 信任目录比的是真实路径。
    folder = Path(tempfile.mkdtemp(prefix="mosael-eval-")).resolve()
    for relative, content in files.items():
        path = folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return folder


def _share(client: httpx.Client, folders: list[str]) -> None:
    ok(client.put("/api/admin/shared-host-folders", json={"folders": folders}))
