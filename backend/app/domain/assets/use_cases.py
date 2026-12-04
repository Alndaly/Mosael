"""素材的用例:**谁能做**和**做什么**写在一起(见 CONVENTIONS「一次用例一个事务,授权在领域里」)。

每个函数第一个参数之后是行动人,自己过闸(`require_asset` / `ensure_workspace_*`),不提交事务。
HTTP 路由、智能体工具、工作流节点调同一个函数,走的就是同一道闸 —— 此前闸写在路由里,
别的入口要么经 HTTP 回连借路由的检查,要么各自补一份。

对外的领域错误(NotVisible / PermissionDenied / LocalizedError 家族)由 api 统一翻成状态码;
这里不认识 HTTP。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Asset, Board, Clip, Job, Project, Sequence, Transcript, User, Workflow
from app.domain.assets import listing, beautify, denoise, video_gif
from app.domain.assets.deletion import Deleted, delete_asset as _delete
from app.domain.assets.listing import DEFAULT_PAGE_SIZE, AssetFacets, AssetPage, AssetScope
from app.domain.assets.project_scope import asset_project
from app.domain.assets.web_capture import (
    RunOrigin,
    NODE_SCREENSHOT_KINDS,
    read_capped,
    register_web_capture,
    remember_run_origin,
    web_source,
)
from app.domain.referrers import referrers
from app.domain.permissions import (
    NotVisible,
    ensure_workspace_access,
    ensure_workspace_perm,
    require_asset,
    require_sequence_access,
)
from app.domain.assets.frames import save_frame_as_asset
from app.domain.assets.from_url import start_url_import
from app.domain.assets.importer import import_uploaded_asset, register_file_asset
from app.domain.assets.lineage import lineage_tree
from app.domain.assets.masks import make_mask_asset, save_painted_mask as save
from app.domain.assets.proxies import start_proxy_job
from app.domain.assets.scrub.task import report_path_for, start_scrub_job
from app.domain.assets.separation import start_separation_job
from app.domain.assets.source_url import find_transcript_by_source
from app.domain.assets.web_download import PAGE_DOWNLOAD, check_download_name, register_web_download
from app.domain.transcripts.operations import attach_transcript as attach, get_transcript_for_asset
from app.media.paths import resolve_key

#: 标签的长度上限;更长的截断。
TAG_MAX_CHARS = 40


# ---------------- 读 ----------------


def readable(db: Session, user: User, asset_id: str) -> Asset:
    """他看得到的一份素材(不是成员 / 不存在都是 404,见 NotVisible)。"""
    return require_asset(db, user, asset_id)


def readable_file(db: Session, user: User, asset_id: str) -> Asset:
    """他看得到、且底下有文件的素材 —— 取文件、预览、缩略图、帧条、波形、代理都从这里进。"""
    asset = db.get(Asset, asset_id)
    if asset is None or not asset.file_key:
        raise NotVisible("Not found")
    ensure_workspace_access(db, user, asset.workspace_id)
    return asset


def lineage(db: Session, user: User, asset_id: str) -> dict[str, Any]:
    """这份素材的来源链(他看得到这份素材才行;出处和它在同一个工作区)。"""

    asset = require_asset(db, user, asset_id)
    return {"asset_id": asset.id, "ai_generated": bool(asset.ai_generated), "parents": lineage_tree(db, asset)}


def asset_revision(db: Session, user: User, workspace_id: str) -> tuple[int, str | None]:
    """素材库的轻量修订号(不取素材本体)。别的设备上传 / 改名 / 改标签后,这个值会变。"""
    ensure_workspace_access(db, user, workspace_id)
    count, latest = db.execute(
        select(func.count(), func.max(Asset.updated_at)).where(
            Asset.workspace_id == workspace_id, Asset.intermediate == ""
        )
    ).one()
    return int(count or 0), latest.isoformat() if latest is not None else None


def list_assets(
    db: Session,
    user: User,
    scope: AssetScope,
    *,
    sort: str = "created",
    cursor: str | None = None,
    limit: int = DEFAULT_PAGE_SIZE,
) -> AssetPage:
    """素材库的一页(筛选、排序、游标见 domain/assets/listing)。"""
    ensure_workspace_access(db, user, scope.workspace_id)
    return listing.page(db, scope, sort=sort, cursor=cursor, limit=limit)


def asset_usage(db: Session, user: User, asset_id: str) -> dict[str, Any]:
    """这份素材**用在哪里**:画板格、工作流节点、时间线片段。

    素材删除会清文件、把时间线片段转成脱机占位;画板和工作流不是同一种后果,所以在删之前
    至少让人看得见影响面。这里只读 —— 返回的名字和 id 都按当前工作区取。
    """
    asset = require_asset(db, user, asset_id)
    boards = list(db.scalars(
        select(Board)
        .where(Board.workspace_id == asset.workspace_id, Board.id.in_(referrers("asset", asset.id, "board")))
        .order_by(Board.updated_at.desc())
    ))
    workflows = list(db.scalars(
        select(Workflow)
        .where(Workflow.workspace_id == asset.workspace_id, Workflow.id.in_(referrers("asset", asset.id, "workflow")))
        .order_by(Workflow.updated_at.desc())
    ))
    counts = {
        sequence_id: int(count)
        for sequence_id, count in db.execute(
            select(Clip.sequence_id, func.count()).where(Clip.asset_id == asset.id).group_by(Clip.sequence_id)
        )
    }
    sequences = []
    if counts:
        sequences = [
            {
                "id": sequence.id,
                "name": sequence.name,
                "project_id": sequence.project_id,
                "project_name": project_name,
                "clips": counts[sequence.id],
            }
            for sequence, project_name in db.execute(
                select(Sequence, Project.name)
                .join(Project, Project.id == Sequence.project_id)
                .where(Sequence.workspace_id == asset.workspace_id, Sequence.id.in_(counts))
                .order_by(Sequence.updated_at.desc())
            )
        ]
    return {
        "boards": [{"id": row.id, "name": row.name} for row in boards],
        "workflows": [{"id": row.id, "name": row.name} for row in workflows],
        "sequences": sequences,
        "clip_count": sum(counts.values()),
    }


def asset_facets(
    db: Session, user: User, workspace_id: str, *, project_id: str | None = None, intermediate: str = ""
) -> AssetFacets:
    """页签上的数字和标签筛选的候选(整个范围的,不跟着搜索和这一页走),和每种中间产物各几份。"""
    ensure_workspace_access(db, user, workspace_id)
    return listing.facets(db, workspace_id, project_id=project_id, intermediate=intermediate)


def assets_on_sequence(db: Session, user: User, sequence_id: str) -> list[Asset]:
    """这条时间线上的片段用到的素材,每份一行、完整字段 —— 剪辑台画时间线、监视器、检查器要的就是这些。

    素材库的列表只给卡片字段,而且只列素材库里的;剪辑台按时间线取,才不会因为列表分了页、或者某份素材
    不在列表里,时间线上就有一段认不出来。
    """
    require_sequence_access(db, user, sequence_id)
    used = select(Clip.asset_id).where(Clip.sequence_id == sequence_id, Clip.asset_id.is_not(None))
    return list(db.scalars(select(Asset).where(Asset.id.in_(used)).order_by(Asset.created_at, Asset.id)))


def transcript_by_source(db: Session, user: User, workspace_id: str, url: str) -> Transcript | None:

    ensure_workspace_access(db, user, workspace_id)
    return find_transcript_by_source(db, workspace_id, url)


def transcript_of(db: Session, user: User, asset_id: str) -> Transcript | None:

    readable(db, user, asset_id)
    return get_transcript_for_asset(db, asset_id)


def ensure_can_browse(db: Session, user: User, workspace_id: str) -> None:
    """只读地看这个工作区(链接识别这类不碰任何素材的查询)。"""
    ensure_workspace_access(db, user, workspace_id)


# ---------------- 改 ----------------


def clean_tags(tags: list[str]) -> list[str]:
    """标签去重且保序;空白标签直接丢弃,过长的截断。"""
    cleaned: list[str] = []
    for tag in tags:
        value = tag.strip()[:TAG_MAX_CHARS]
        if value and value not in cleaned:
            cleaned.append(value)
    return cleaned


def update_asset(
    db: Session,
    user: User,
    asset_id: str,
    *,
    name: str | None = None,
    tags: list[str] | None = None,
    project_id: str | None = None,
) -> Asset:
    asset = require_asset(db, user, asset_id, perm="edit")
    if name is not None:
        asset.name = name
    if tags is not None:
        asset.tags = clean_tags(tags)
    if project_id is not None:
        # 跨工作区归档会让素材从原工作区消失 —— 拒绝而不是静默照做(见 assets/project_scope);
        # 空串 = 移出项目。
        asset.project_id = asset_project(db, asset.workspace_id, project_id)
    db.flush()
    return asset


def delete_asset(db: Session, user: User, asset_id: str) -> Deleted:
    """删除的三个后果(清文件、引用它的片段转脱机占位、受影响序列推版本号)全在 assets/deletion 一处。"""
    return _delete(db, require_asset(db, user, asset_id, perm="delete"))


def attach_transcript(db: Session, user: User, asset_id: str, **fields: Any) -> Transcript:
    """给素材挂一份逐字稿。素材不存在时交给 transcripts 说「找不到」(它有自己的错误与状态码)。"""

    if db.get(Asset, asset_id) is not None:
        require_asset(db, user, asset_id, perm="edit")
    transcript = attach(db, asset_id=asset_id, **fields)
    return get_transcript_for_asset(db, asset_id) or transcript


def grab_frame(db: Session, user: User, asset_id: str, at: float, *, project_id: str | None = None) -> Asset:
    """取某一帧存成一份**新**素材;原素材不动。"""

    asset = db.get(Asset, asset_id)
    if asset is None or not asset.file_key:
        raise NotVisible("Not found")
    ensure_workspace_perm(db, user, asset.workspace_id, "edit")
    return save_frame_as_asset(db, asset, at, project_id=project_id)


def make_mask(
    db: Session,
    user: User,
    asset_id: str,
    *,
    source: str = "luminance",
    threshold: float = 0.5,
    invert: bool = False,
    grow: int = 0,
    feather: float = 0,
    project_id: str | None = None,
) -> Asset:
    """按配方(亮度 / alpha 阈值 → 反选 → 扩张 → 羽化)从这张图算一张蒙版,存成一份**新**素材;原素材不动。

    浏览器那块画布读不到原图像素的场景(批量、智能体)走这一条;交给的是蒙版唯一的写出口(ADR 0057)。
    """

    asset = require_asset(db, user, asset_id, perm="edit")
    return make_mask_asset(
        db, asset, source=source, threshold=threshold, invert=invert, grow=grow, feather=feather, project_id=project_id,
    )


def save_painted_mask(
    db: Session,
    user: User,
    workspace_id: str,
    *,
    source_asset_id: str | None,
    project_id: str | None,
    upload,
) -> Asset:
    """编辑器里画出来的那张蒙版入库:归一成契约那个形状,交给蒙版唯一的写出口(ADR 0057 决定 2)。

    **先过闸、再认源图、最后才读字节**:没权限、源图看不见或不在这个工作区的请求,一个字节都不落盘。
    源图要**看得见**才行 —— 出处是一条会被导出时的 AI 标识读到的事实,不能对着别人工作区里的素材说。
    """

    ensure_workspace_perm(db, user, workspace_id, "upload")
    source = None
    if source_asset_id:
        source = require_asset(db, user, source_asset_id)
        if source.workspace_id != workspace_id:
            raise NotVisible("Not found")
    return save(
        db, workspace_id=workspace_id, project_id=project_id, source=source, painted=upload.file,
        filename=upload.filename or "",
    )


# ---------------- 导入 ----------------


def import_upload(
    db: Session, user: User, workspace_id: str, *, project_id: str | None, name: str | None, upload,
) -> Asset:
    """浏览器上传的一份素材入库(见 domain/assets/importer)。

    这条路**不收出处**:派生素材由做它的那道工序登记(浏览器画出来的蒙版走 `save_painted_mask`)。
    """

    ensure_workspace_perm(db, user, workspace_id, "upload")
    return import_uploaded_asset(db, workspace_id=workspace_id, project_id=project_id, name=name, upload=upload)


def import_web_capture(
    db: Session,
    user: User,
    workspace_id: str,
    *,
    project_id: str | None,
    upload,
    name: str | None,
    capture: str,
    page_url: str,
    page_title: str,
    captured_at: str,
    source_url: str = "",
) -> Asset:
    """内嵌浏览器里截的图、采的页面图片,带着出处入库(见 assets/web_capture)。

    先过闸、再看出处、最后才读字节:没权限或出处不像样的请求,一个字节都不落盘。
    """

    ensure_workspace_perm(db, user, workspace_id, "upload")
    source = web_source(
        page_url=page_url, page_title=page_title, captured_at=captured_at, capture=capture, source_url=source_url,
    )
    data = read_capped(upload.file)
    return register_web_capture(db, workspace_id=workspace_id, project_id=project_id, data=data, source=source, name=name)


def import_web_download(
    db: Session,
    user: User,
    workspace_id: str,
    *,
    project_id: str | None,
    upload,
    filename: str,
    source_url: str,
    page_url: str,
    page_title: str,
    captured_at: str,
) -> Asset:
    """用户在内嵌浏览器里点下载的文件入库,带着出处(见 assets/web_download)。

    先过闸、再看出处和文件名,最后才收字节:没权限、出处不像样、类型不收的请求,一个字节都不落盘。
    """

    ensure_workspace_perm(db, user, workspace_id, "upload")
    source = web_source(
        page_url=page_url, page_title=page_title, captured_at=captured_at, capture=PAGE_DOWNLOAD,
        source_url=source_url, allowed=(PAGE_DOWNLOAD,),
    )
    check_download_name(filename)
    return register_web_download(
        db, workspace_id=workspace_id, project_id=project_id, stream=upload.file, filename=filename, source=source,
    )


@dataclass(frozen=True)
class ActionArtifact:
    """浏览器执行器在一条动作里交来的一份产物:下载的文件,或「截图」节点截的图。"""

    kind: str
    workspace_id: str
    filename: str
    source_url: str
    page_url: str
    page_title: str
    captured_at: str
    capture: str
    name: str
    origin: RunOrigin


def import_action_artifact(db: Session, artifact: ActionArtifact, stream) -> Asset:
    """执行器交来的产物入库(权限由调用方的执行器通道与动作租约担保,见 api/routes/browser_worker)。

    下载走 web_download 的闸(大小、类型、文件名);截图走 web_capture 的闸(只收图片、40 MB),出处种类只认
    节点截得出来的那三种。两种都再记上是哪次运行、哪个节点、哪个会话触发的。
    """

    if artifact.kind == "screenshot":
        source = web_source(
            page_url=artifact.page_url, page_title=artifact.page_title, captured_at=artifact.captured_at,
            capture=artifact.capture, allowed=NODE_SCREENSHOT_KINDS,
        )
        asset = register_web_capture(
            db, workspace_id=artifact.workspace_id, project_id=None, data=read_capped(stream), source=source,
            name=artifact.name or source.page_title or None,
        )
        remember_run_origin(asset, artifact.origin)
        return asset
    source = web_source(
        page_url=artifact.page_url, page_title=artifact.page_title, captured_at=artifact.captured_at,
        capture=PAGE_DOWNLOAD, source_url=artifact.source_url, allowed=(PAGE_DOWNLOAD,),
    )
    return register_web_download(
        db, workspace_id=artifact.workspace_id, project_id=None, stream=stream, filename=artifact.filename,
        source=source, origin=artifact.origin,
    )


def import_local(db: Session, user: User, workspace_id: str, *, project_id: str | None, path: Path) -> Asset:
    """登记一个**已经放行过**的本机文件(路径的闸在 host_files,由调用方先过)。"""

    ensure_workspace_perm(db, user, workspace_id, "upload")
    return register_file_asset(
        db, workspace_id=workspace_id, project_id=project_id, source_path=path, name=path.name, source="imported",
    )


def ensure_can_import(db: Session, user: User, workspace_id: str) -> None:
    """能往这个工作区里放东西。探测链接也按它判:能看的人不等于能往这里塞东西。"""
    ensure_workspace_perm(db, user, workspace_id, "upload")


def import_from_url(db: Session, user: User, workspace_id: str, **request: Any) -> Job:

    ensure_workspace_perm(db, user, workspace_id, "upload")
    return start_url_import(db, workspace_id=workspace_id, created_by=user.id, **request)


# ---------------- 派生任务(产出新素材,原素材不动) ----------------


def start_gif(db: Session, user: User, asset_id: str, **options: Any) -> Job:

    return video_gif.start_video_to_gif(db, asset=require_asset(db, user, asset_id, perm="edit"), created_by=user.id, **options)


def start_scrub(db: Session, user: User, asset_id: str, *, provenance: bool = False) -> Job:
    """排一条「清除元数据」后台任务(ADR 0062)。产出是一份**新的**派生素材,原素材一个字节不动。

    `provenance=True` 是那个单独的开关(默认关):连 AI 生成标记(C2PA)一起清。那不是"去掉你的
    隐私",是抹掉"这段是 AI 生成的"这个声明 —— 后果写在 `domain/assets/scrub/policy.PROVENANCE`。
    """

    asset = require_asset(db, user, asset_id, perm="edit")
    return start_scrub_job(db, asset=asset, created_by=user.id, provenance=provenance)


def scrub_report(db: Session, user: User, asset_id: str) -> dict[str, Any]:
    """这份素材上一次清除元数据的**对账文本**。

    **没清过是 200 + `status="none"`**,不是 404 —— 和「镜头表」同一个态度:还没做过是一次正常的
    回答,和「这份素材你看不到」不是一回事。
    """

    asset = require_asset(db, user, asset_id)
    if not asset.file_key:
        return {"asset_id": asset.id, "status": "none"}
    path = report_path_for(resolve_key(asset.file_key))
    if not path.is_file():
        return {"asset_id": asset.id, "status": "none"}
    return {"asset_id": asset.id, "status": "ready", "markdown": path.read_text(encoding="utf-8")}


def start_separation(db: Session, user: User, asset_id: str, *, engine: str = "") -> Job:

    return start_separation_job(db, asset=require_asset(db, user, asset_id, perm="edit"), created_by=user.id, engine=engine)


def start_denoise(db: Session, user: User, asset_id: str, *, engine: str, strength: Any) -> Job:

    asset = require_asset(db, user, asset_id, perm="edit")
    return denoise.start_denoise_job(db, asset=asset, created_by=user.id, engine=engine, strength=strength)


def start_beautify(db: Session, user: User, asset_id: str, *, strength: Any) -> Job:
    """排一条人像局部美颜后台任务(ADR 0117 §6)。产出是一份**新**素材,原视频一个字节不动。"""

    asset = require_asset(db, user, asset_id, perm="edit")
    return beautify.start_beautify_job(db, asset=asset, created_by=user.id, strength=strength)


def regenerate_proxy(db: Session, user: User, asset_id: str) -> Job | None:

    return start_proxy_job(db, require_asset(db, user, asset_id, perm="edit"), created_by=user.id, force=True)


# ---------------- 镜头表(ADR 0061,是这份素材的派生物) ----------------


def shot_breakdown(db: Session, user: User, asset_id: str) -> dict[str, Any]:
    """这份视频的镜头表。**没拆过也照答**:`status="none"`,不是 404 —— 「还没拆」是一次正常的回答,
    和「这份素材你看不到」不是一回事(界面据此决定显示「拆镜头」按钮还是那一列镜头)。"""
    from app.domain.shots import breakdowns

    asset = require_asset(db, user, asset_id)
    row = breakdowns.breakdown_for(db, asset.id)
    if row is None or not row.shots:
        return {"asset_id": asset.id, "status": "none"}
    return {"asset_id": asset.id, "status": "ready", **breakdowns.public_shape(row, asset)}


def shot_motion_track(db: Session, user: User, asset_id: str) -> dict[str, Any]:
    """这份视频**整条**动静曲线(全量,机器证据那一份)。和 `shot_breakdown` 同一个态度:**没有曲线也是
    一次正常的回答**(`status="none"` / `"missing"`,见 breakdowns.motion_track_shape),不是 404。"""
    from app.domain.shots import breakdowns

    asset = require_asset(db, user, asset_id)
    return breakdowns.motion_track_shape(db, asset)
