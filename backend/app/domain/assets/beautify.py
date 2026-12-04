"""给一份视频做**人像局部美颜**,产出一份**新**素材(ADR 0117 §6 第 7 步)。

形状和降噪(ADR 0017)一样:上面(素材库、智能体工具)只跟这里说话,下面由
`media.beautify` 抽帧、画蒙版、交给 ffmpeg。**只在人脸和肤色相交的地方磨皮**,眼睛和嘴
不进蒙版(见 `media/beautify.elliptical_face_mask`);原素材一个字节不动。

**找不到人脸也照样产出。** 一份原样重封装的新素材,`media_info.beauty_applied=False` ——
比一条「没找到脸」的失败更容易预期:用户点完按钮,素材库里就该多一份能用视频。这条选择
同样记录在任务结果里(`faces_detected=0`)。

依赖的是 OpenCV 自带的正脸级联,不另下模型;所以任务开始前没有「引擎准备好没有」这一步。
"""

from __future__ import annotations

import logging
import tempfile
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.unit_of_work import unit_of_work
from app.db.models import Asset, Job
from app.domain.assets.importer import register_file_asset
from app.domain.assets.lineage import BEAUTIFY, derived
from app.domain.jobs import (
    RENDER_SLOTS,
    begin_job,
    complete_job,
    create_job,
    dispatch_job,
    ensure_wanted,
)
from app.media.beautify import (
    DEFAULT_STRENGTH,
    BeautifyError,
    BeautifyResult,
    beautify_video,
    checked_strength,
)
from app.media.paths import resolve_key

logger = logging.getLogger(__name__)

BEAUTIFIABLE_KINDS = frozenset({"video"})


class BeautifyDomainError(BeautifyError):
    """这一层说的「做不了」:带文案 key(`beautifyErr_*`)。仍是 BeautifyError,上面的 except 接得住。"""


def _level(value: str) -> str:
    """档位判在领域这一层:API 出口按 BeautifyDomainError 翻状态码(见 api/domain_errors)。"""
    try:
        return checked_strength(value)
    except BeautifyError as exc:
        raise BeautifyDomainError(exc.key, **exc.params) from exc


def beautify_asset(
    db: Session,
    asset: Asset,
    *,
    strength: str = DEFAULT_STRENGTH,
    project_id: str | None = None,
) -> tuple[Asset, BeautifyResult]:
    """做一条美颜,返回(新素材, 结果)。`owner_user_id` 这类东西不需要 —— 没有引擎可选。"""
    if asset.kind not in BEAUTIFIABLE_KINDS:
        raise BeautifyDomainError("beautifyErr_notVideo")
    level = _level(strength)

    source = _source_path(asset)
    if source is None or not source.is_file():
        raise BeautifyDomainError("beautifyErr_fileMissing")

    with tempfile.TemporaryDirectory(prefix="mosael-beautify-asset-") as tmp:
        output = Path(tmp) / "beautified.mp4"
        result = beautify_video(source, output, strength=level)
        # 处理的时候这件活被取消了:ffmpeg 已被停下,产出不进素材库。
        ensure_wanted()
        made = register_file_asset(
            db,
            workspace_id=asset.workspace_id,
            project_id=project_id or asset.project_id,
            source_path=output,
            name=f"{asset.name} · 美颜",
            source="beautified",
            # 派生关系记在新素材上(同降噪、转 GIF)。
            derived_from=derived(BEAUTIFY, asset.id),
            move=True,  # 产出的落在这次的临时目录里
        )
    made.media_info = {
        **(made.media_info or {}),
        "beauty_engine": "opencv-haar",
        "beauty_strength": level,
        "beauty_faces": result.faces,
        "beauty_applied": result.applied,
    }
    return made, result


def _source_path(asset: Asset) -> Path | None:
    if not asset.file_key:
        return None
    return resolve_key(asset.file_key)


# ---------------------------------------------------------------------------
# 当作任务跑(界面和智能体走这条)
# ---------------------------------------------------------------------------
def start_beautify_job(
    db: Session,
    *,
    asset: Asset,
    created_by: str | None,
    strength: str = DEFAULT_STRENGTH,
) -> Job:
    """排成任务。一小时的视频抽帧 + 重编码要一阵,不挂在一个 HTTP 请求上。

    **排队之前就把能判的判掉**(素材类型、档位、本地文件):排一个注定失败的任务,
    只是把同一句话推迟几秒说。
    """
    if asset.kind not in BEAUTIFIABLE_KINDS:
        raise BeautifyDomainError("beautifyErr_notVideo")
    if not asset.file_key:
        raise BeautifyDomainError("beautifyErr_noLocalFile")
    level = _level(strength)

    job = create_job(
        db,
        workspace_id=asset.workspace_id,
        kind="beautify_video",
        created_by=created_by,
        payload={"asset_id": asset.id, "subject": asset.name, "strength": level},
        message="jobMsg_beautifyQueued",
    )
    job_id, asset_id = job.id, asset.id
    dispatch_job(db, job, lambda: _run_job(job_id, asset_id, level))
    return job


def _run_job(job_id: str, asset_id: str, strength: str) -> None:
    # 和导出、转 GIF 同一档:"这台机器要忙一阵",不该几个一起抢 CPU。
    with RENDER_SLOTS:
        _job_body(job_id, asset_id, strength)


def _job_body(job_id: str, asset_id: str, strength: str) -> None:
    with unit_of_work() as db:
        job = db.get(Job, job_id)
        asset = db.get(Asset, asset_id)
        if job is None or asset is None:
            return
        # 状态经 begin_job 写,理由同降噪:排队时就被取消的,不写回 running。
        if not begin_job(db, job, "jobMsg_beautifyRunning", progress=0.1):
            return
        # 「在跑」先落库:要跑一阵,界面要马上看得到;也把 finish_job 拿的写锁放掉。
        db.commit()

        made, result = beautify_asset(db, asset, strength=strength)

        complete_job(
            db,
            job,
            {
                "asset_id": made.id,
                "source_asset_id": asset.id,
                "faces_detected": result.faces,
                "applied": result.applied,
            },
            "jobMsg_beautifyDone",
        )
        logger.info("asset %s -> beautified %s (%d face(s))", asset.id, made.id, result.faces)
