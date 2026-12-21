"""AI 生成内容的标识(ADR 0028 §5、《人工智能生成合成内容标识办法》):成片里用了 AI 生成 / 合成的素材时 ——

- 显式:片头左上角一块大字、整片右上角一行「AI 生成」,**默认开、允许关**;
- 隐式:成片元数据里的 AIGC 字段,**总写**,不随显式开关变,而且 remux / 转码之后还在;
- 一份 AI 素材都没有的成片一样都不加。

画出来的样子见 test_film_picture,转码之后元数据还在见 test_film_render。

「AI 素材」不只数字人:文生 / 图生视频、AI 图片、AI 音乐、配音(含克隆音色)、播客对话、数字人拼出的整段。
此前只认数字人,其余的进了成片什么标识都没有。
"""

from __future__ import annotations

import json

import pytest

from app.core.db import SessionLocal
from app.db.models import Asset, Clip, GenerationJob, Project, Sequence, Track, Workspace
from app.domain.render import ai_generated_assets, build_plan_for_sequence
from app.media.scene import text_layers
from tests.util import fresh_client


def _sequence(*, video: str = "plain", voice: str | None = None, voice_muted: bool = False) -> str:
    """一条 8 秒的时间线:视频轨一段画面,可选一条音频轨上的一段声音。

    video:plain(自己导入的)/ i2v(图生视频的产出)/ talking(数字人:生成时带驱动音频)。
    voice:None / tts(配音)/ imported(自己录的)。"""
    with SessionLocal() as db:
        ws = Workspace(name="W")
        db.add(ws)
        db.flush()
        project = Project(workspace_id=ws.id, name="P")
        db.add(project)
        db.flush()
        #: 「是不是 AI 做的」登记时就定下了(生成任务的产出、配音都带 ai_generated=True,见 assets/lineage)。
        picture = Asset(workspace_id=ws.id, project_id=project.id, name="v.mp4", kind="video", file_key="v.mp4",
                        source="generated" if video != "plain" else "imported", ai_generated=video != "plain")
        db.add(picture)
        db.flush()
        if video != "plain":
            roles = [{"asset_id": "face", "role": "first_frame"}]
            if video == "talking":
                roles.append({"asset_id": "line", "role": "driving_audio"})
            db.add(GenerationJob(workspace_id=ws.id, provider="alibaba", model="wan2.2-s2v", kind="video",
                                 request={"source_assets": roles, "parameters": {}}, result_asset_id=picture.id))
        sequence = Sequence(workspace_id=ws.id, project_id=project.id, name="S")
        v1 = Track(sequence=sequence, kind="video", name="V1", position=0)
        db.add_all([sequence, v1])
        db.flush()
        db.add(Clip(workspace_id=ws.id, sequence_id=sequence.id, track_id=v1.id, asset_id=picture.id,
                    timeline_start=0, src_in=0, src_out=8))
        if voice:
            sound = Asset(workspace_id=ws.id, project_id=project.id, name="a.wav", kind="audio", file_key="a.wav",
                          source="tts" if voice == "tts" else "imported", ai_generated=voice == "tts")
            a1 = Track(sequence=sequence, kind="audio", name="A1", position=1)
            db.add_all([sound, a1])
            db.flush()
            db.add(Clip(workspace_id=ws.id, sequence_id=sequence.id, track_id=a1.id, asset_id=sound.id,
                        timeline_start=0, src_in=0, src_out=4, muted=voice_muted))
        db.commit()
        return sequence.id


def _plan(sequence_id: str, params: dict | None = None):
    with SessionLocal() as db:
        return build_plan_for_sequence(db, sequence_id, params if params is not None else {})


def test_打开标识_数字人成片_片头和角上加_元数据写_AIGC() -> None:
    fresh_client()
    sequence_id = _sequence(video="talking")
    plan = _plan(sequence_id, {"ai_label": True})
    labels = [(item.start, item.duration, item.text, item.placement) for item in plan.ai_labels]
    assert labels == [(0.0, 3.0, "AI 生成", "top_left"), (0.0, 8.0, "AI 生成", "top_right")], "片头 3 秒一块,整片角上一行"
    assert text_layers(plan.picture.sequence["tracks"]).titles == [], "标识不是花字"
    aigc = json.loads(dict(plan.output.metadata)["comment"])["AIGC"]
    assert aigc["Label"] == "1" and aigc["ProduceID"].startswith(sequence_id)


@pytest.mark.parametrize(("video", "voice"), [("i2v", None), ("plain", "tts")], ids=["图生视频", "AI配音"])
def test_打开标识_不是数字人的_AI_素材也加(video, voice) -> None:
    fresh_client()
    plan = _plan(_sequence(video=video, voice=voice), {"ai_label": True})
    assert len(plan.ai_labels) == 2
    assert "AIGC" in json.loads(dict(plan.output.metadata)["comment"])


def test_静音的_AI_配音不进成片_不算() -> None:
    fresh_client()
    plan = _plan(_sequence(voice="tts", voice_muted=True))
    assert plan.ai_labels == () and plan.output.metadata == ()


@pytest.mark.parametrize("params", [{}, {"ai_label": False}], ids=["没说", "关着"])
def test_默认画面上不加标识_元数据照写(params) -> None:
    # 维护者 2026-10-06:「生成的视频不要有『AI 生成』这种额外字幕」—— 画面上的标识只在导出时明确打开才烧(ADR 0028 后续修正)。
    fresh_client()
    plan = _plan(_sequence(video="talking"), params)
    assert plan.ai_labels == ()
    assert "AIGC" in json.loads(dict(plan.output.metadata)["comment"]), "隐式标识不随开关变,总写"


def test_各处导出的默认都是不加() -> None:
    from app.api.schemas.sequences import ExportRequest
    from app.domain.boards.producers import SequenceExportConfig
    from app.domain.workflows.node_types import NODE_TYPES

    assert ExportRequest().ai_label is False, "剪辑页 / 接口"
    assert SequenceExportConfig().ai_label == "no", "画板的时间线格"
    assert NODE_TYPES["export_sequence"]["config"]["ai_label"]["default"] == "no", "工作流的导出节点"


def test_一份_AI_素材都没有_一样都不加() -> None:
    fresh_client()
    plan = _plan(_sequence(voice="imported"))
    assert plan.ai_labels == () and plan.output.metadata == ()


def test_哪些素材算_AI_生成() -> None:
    """看登记时定下的 ai_generated,不看来源名:截帧、导出这些 generated / exported 来源的,只要没含 AI 就不算。"""
    fresh_client()
    with SessionLocal() as db:
        ws = Workspace(name="W")
        db.add(ws)
        db.flush()

        def asset(source: str, ai: bool) -> str:
            one = Asset(workspace_id=ws.id, name="x", kind="video", file_key="x", source=source, ai_generated=ai)
            db.add(one)
            db.flush()
            return one.id

        made = {asset("generated", True), asset("tts", True), asset("podcast", True), asset("digital_human", True),
                asset("exported", True)}
        plain = {asset("imported", False), asset("generated", False), asset("exported", False)}
        db.commit()
        assert ai_generated_assets(db, made | plain | {"missing"}) == made
