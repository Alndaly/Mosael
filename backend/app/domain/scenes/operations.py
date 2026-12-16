"""Workspace-owned scene revisions and bounded, self-contained glTF imports.

**为什么抛领域异常而不是 HTTPException**:场景不只从路由进来 —— 画板保存要校验它引用的
3D 场景、MCP 的 `get_scene` / `edit_scene` 也走这里。领域层抛 FastAPI 的异常,这些非 HTTP 的
调用方就得反过来 catch 再翻回自己的领域错误。状态码由边界统一翻(见 main.py 的处理器),
与 `domain/permissions`、`domain/notes` 同构。
"""
from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.orm import Session
from app.core.i18n import LocalizedError, tr
from app.core.unit_of_work import after_commit
from app.db.models import Project, Scene3D, Scene3DRevision, Scene3DModel, Asset, Board, Entity, GenerationJob
from app.db.model_base import now
from app.db import references
from app.domain.referrers import referrers
from app.ai.providers.contracts.generation import FIRST_FRAME, LAST_FRAME, REFERENCE_IMAGE, REFERENCE_VIDEO
from app.domain.scenes import glb
from app.domain.scenes.types import SceneContent
from app.media.paths import resolve_key, scene_model_dir, scene_model_key, scene_preview_dir
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, BinaryIO, Callable
from app.domain.assets.importer import register_file_asset
from app.domain.scenes.render import (
    FREE_VIEWS,
    SceneRenderError,
    describe_camera_move,
    figures_in_shot,
    find_shot,
    render_frame,
    render_shot_video,
    render_view,
)
from app.domain.scenes.render.model_mesh import ModelLibrary, library_for

if TYPE_CHECKING:  # 渲染器带着 numpy,按这个文件一贯的做法留到函数里再导
    from app.domain.scenes.render.model_mesh import ModelLibrary


class SceneDomainError(LocalizedError, ValueError):
    """场景领域说不行。带文案 key(`sceneErr_*`);`status` 由子类给,边界照着翻(见 main.py)。"""

    status = 422


class SceneNotFound(SceneDomainError):
    """要么不存在,要么不属于这个工作区 —— 两种情况**同一个答案**,分开答等于告诉外人
    这个 id 是存在的。"""

    status = 404


class SceneConflict(SceneDomainError):
    """场景在,但修订号对不上:别人在你读到写之间存过一版。"""

    status = 409


class SceneTooLarge(SceneDomainError):
    """模型超出体积上限。**413 而不是 422** —— 它答的是"这份文件太大",不是"这份文件不对",
    而用户要做的事也不同(换个模型 vs 修模型)。"""

    status = 413


#: 卡片上画得下的物体数。上限存在的理由是**响应体积**:列表一次最多 200 个场景,
#: 每个都带着它的物体,不设限一个大场景就能把列表页拖垮。40 个之后缩略图上也早已看不清谁是谁。
PREVIEW_OBJECT_LIMIT = 40


def scene_preview(content: dict) -> dict:
    """列表卡片要画的那点东西。

    **这里只挑字段,不解释几何** —— "一个 room 俯视占多大"属于造型知识,它在前端
    (SceneViewport 按同一批 parameters 建 mesh);后端再算一遍就是同一份知识的第二个实现,
    而两份实现必然分岔。所以这里只负责把画得着的字段挑出来、把画不着的留下。

    留下的大头是 `track`:一条运镜轨可以有 100 个关键帧,而缩略图只需要相机走过哪儿,
    所以相机只带位置点,别的物体的轨整条不带(静物的缩略图本来就画它的静止姿态)。
    """
    objects: list[dict] = []
    raws = content.get("objects", [])
    by_id = {raw.get("id"): raw for raw in raws}

    shots = content.get("shots") or []
    #: 缩略图画第一个镜头的样子:只属于别的镜头的物体(每镜各一份的人偶,ADR 0102)不画,否则同一个地点里
    #: 二十个人偶叠在一起。
    first_shot = shots[0].get("id") if shots and isinstance(shots[0], dict) else None

    def hidden(raw: dict | None) -> bool:
        """自己或任一上级藏了、或不属于第一个镜头 —— 和出片(scene_render `_visible`)同一条规则。只看自己的话,
        藏起来的分组里的东西照样画在缩略图上。父链上的环、缺失的父级都按"没藏"走到头。"""
        seen: set = set()
        while raw is not None and raw.get("id") not in seen:
            if raw.get("hidden") or (raw.get("shot_ids") and first_shot not in raw["shot_ids"]):
                return True
            seen.add(raw.get("id"))
            raw = by_id.get(raw.get("parent_id")) if raw.get("parent_id") else None
        return False

    for raw in raws:
        if len(objects) >= PREVIEW_OBJECT_LIMIT:
            break
        if hidden(raw):
            continue
        parameters = raw.get("parameters") or {}
        item = {
            "kind": raw.get("kind"),
            "position": raw.get("position"),
            "rotation": raw.get("rotation"),
            "scale": raw.get("scale"),
            "color": raw.get("color"),
            "parameters": {k: parameters[k] for k in ("width", "depth", "radius") if k in parameters},
        }
        if raw.get("kind") == "camera":
            item["path"] = [frame.get("position") for frame in (raw.get("track") or []) if frame.get("position")]
        objects.append(item)
    return {"objects": objects}


def get_scene(db: Session, workspace_id: str, scene_id: str) -> Scene3D:
    scene = db.scalar(select(Scene3D).where(Scene3D.id == scene_id, Scene3D.workspace_id == workspace_id))
    if scene is None:
        raise SceneNotFound("sceneErr_sceneNotFound")
    return scene


def check_models(db: Session, workspace_id: str, content: SceneContent):
    """场景引用的模型都得是**这个工作区的**。

    边界是工作区而不是场景:模型归工作区(见 Scene3DModel 的说明),一件道具导一次、处处能摆。
    拦的仍然是同一件事 —— 别人工作区的模型在这里既看不到也下载不到,引用它只会得到一个
    加载失败的空位。
    """
    ids = {o.model_id for o in content.objects if o.model_id}
    if ids:
        owned = set(db.scalars(select(Scene3DModel.id).where(
            Scene3DModel.workspace_id == workspace_id, Scene3DModel.id.in_(ids))))
        if owned != ids:
            raise SceneDomainError("sceneErr_modelNotInWorkspace")


def create_scene(db: Session, workspace_id: str, name: str, content: SceneContent) -> Scene3D:
    # 建场景时就可以引用模型 —— 模型归工作区,先于场景存在。此前这里拦着"建完再导",
    # 那是模型挂在场景下面时的必然:那会儿场景还没有 id,模型没处挂。
    check_models(db, workspace_id, content)
    scene = Scene3D(workspace_id=workspace_id, name=name, content=content.model_dump(mode="json"))
    db.add(scene)
    db.flush()
    db.add(Scene3DRevision(scene_id=scene.id, revision=1, snapshot={"name": name, "content": scene.content}))
    db.flush()
    db.refresh(scene)
    return scene


def save_scene(db: Session, scene: Scene3D, base_revision: int, name: str, content: SceneContent) -> Scene3D:
    if scene.revision != base_revision:
        raise SceneConflict("sceneErr_changedKeepDraft")
    check_models(db, scene.workspace_id, content)
    data = content.model_dump(mode="json")
    if data == scene.content and name == scene.name:
        return scene
    result = db.execute(update(Scene3D).where(Scene3D.id == scene.id, Scene3D.revision == base_revision).values(
        name=name, content=data, revision=base_revision+1, updated_at=now()), execution_options={"synchronize_session": False})
    if result.rowcount != 1:
        # 条件 UPDATE 一行没动,不用回滚(那会把调用方这次用例里别的改动一起丢掉);内存里这份作废,下次读库里的。
        db.expire(scene)
        raise SceneConflict("sceneErr_changed")
    references.resync(db, "scene", scene.id)
    db.add(Scene3DRevision(scene_id=scene.id, revision=base_revision+1, snapshot={"name": name, "content": data}))
    db.flush()
    db.refresh(scene)
    return scene


#: GLB 的体积上限。**只此一处** —— 路由、Blender 互通都引它。
#:
#: 512 MB 这个数是这样来的:字节现在既不进数据库、也不整份进内存(落盘走分块拷贝,校验只读
#: 文件头,下载走 sendfile),后端这边基本不随文件变大而变贵。剩下的天花板在**浏览器**:
#: 一份 GLB 要先成为 ArrayBuffer、再被 GLTFLoader 解析、贴图再进显存,几份拷贝叠起来。
#: 超过 300 MB 左右开始明显卡的是那一头,不是这一头。真要更大就该压(Draco / KTX2 都支持了),
#: 而不是继续抬这个数。
MODEL_LIMIT_BYTES = 512 * 1024 * 1024

#: 内嵌 glTF 的上限**低得多,而且是有道理的**:它是一整份 JSON,资源全是 base64 塞在里面,
#: 校验必须 `json.loads` 整份 —— 那一下就是文件大小的好几倍内存,没有"只读文件头"这条路。
#: GLB 把资源放在二进制块里,我们只解析前面那段 JSON,所以它可以大得多。
#: 换句话说这不是两个产品决定,是两种格式的代价不同。
EMBEDDED_GLTF_LIMIT_BYTES = 100 * 1024 * 1024


def _limit_for(fmt: str) -> int:
    return MODEL_LIMIT_BYTES if fmt == "glb" else EMBEDDED_GLTF_LIMIT_BYTES


def _refuse_too_large(measured: int, fmt: str) -> None:
    limit_bytes = _limit_for(fmt)
    if measured <= limit_bytes:
        return
    limit = limit_bytes // 1024 // 1024
    actual = f"{measured/1024/1024:.1f}"
    # 真实大小只在**它能多说一句**的时候才报:四舍五入之后恰好等于上限时,写出来就成了
    # "100.0 MB 超出上限 100 MB",读起来像 bug。
    key = "sceneErr_tooLargeGlb" if fmt == "glb" else "sceneErr_tooLargeGltf"
    if actual != f"{limit}.0":
        key += "Sized"
    raise SceneTooLarge(key, limit=limit, actual=actual, glbLimit=MODEL_LIMIT_BYTES // 1024 // 1024)


def _validate_document(doc: object) -> None:
    """校验 glTF 文档本身。**只看结构,不看字节** —— 所以 GLB 只要前面那段 JSON 就够。"""
    if not isinstance(doc, dict) or doc.get("asset", {}).get("version") != "2.0":
        raise SceneDomainError("sceneErr_needsGltf2")

    # 导入的模型永远不许去取网址或本地文件。
    def inspect(value, depth=0):
        if depth > 48:
            raise SceneDomainError("sceneErr_tooDeep")
        if isinstance(value, dict):
            for key, child in value.items():
                if key == "uri" and (not isinstance(child, str) or not child.startswith("data:")):
                    raise SceneDomainError("sceneErr_externalRefs")
                inspect(child, depth+1)
        elif isinstance(value, list):
            for child in value:
                inspect(child, depth+1)

    inspect(doc)
    if len(doc.get("nodes", [])) > 5000 or len(doc.get("meshes", [])) > 2000:
        raise SceneDomainError("sceneErr_tooComplex", nodes=len(doc.get("nodes", [])), meshes=len(doc.get("meshes", [])))


def validate_model_file(path: Path) -> str:
    """校验磁盘上的一份模型,返回格式。**不整份读进内存。**

    GLB 的资源都在后面的二进制块里,我们一个字节都不看 —— 只要文件头(20 字节)和它声明的那段
    JSON。一份 500 MB 的模型,这里读进来的通常是几百 KB。

    内嵌 glTF 没有这条路:它是一整份 JSON,资源是 base64 塞在里面的,不解析完就没法校验。
    它的上限因此低得多(见 EMBEDDED_GLTF_LIMIT_BYTES)。
    """
    size = path.stat().st_size
    try:
        with path.open("rb") as stream:
            fmt = "glb" if glb.peek_is_glb(stream) else "gltf"
            _refuse_too_large(size, fmt)
            doc = glb.read_document(stream, size) if fmt == "glb" else json.loads(stream.read())
        _validate_document(doc)
    except SceneDomainError:
        raise
    except glb.GlbError as exc:
        raise SceneDomainError("sceneErr_badGlb") from exc
    except (ValueError, TypeError, AttributeError, RecursionError, OSError) as exc:
        raise SceneDomainError("sceneErr_unreadableModel", detail=str(exc)) from exc
    return fmt


CHUNK = 1024 * 1024


def _model_slot(workspace_id: str) -> Path:
    directory = scene_model_dir(workspace_id)
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def import_model(db: Session, workspace_id: str, name: str, source: BinaryIO,
                 *, declared_size: int | None = None) -> Scene3DModel:
    """把一份模型收进这个**工作区**。**从流分块搬到磁盘,任何时候都不整份进内存。**

    顺序是:先按声明的大小挡一道(一份 2 GB 的文件不必落盘就能拒绝)、分块拷到 `.part`、
    校验(GLB 只读文件头和那段 JSON)、改名、落行。

    `.part` 这个中间名是有用的:校验没过或落行失败时删掉它,目录里不会留下一个**看起来像
    成品**的文件 —— 那种残骸最难认,它和真模型只差在能不能解析。
    """
    fmt = "glb" if glb.peek_is_glb(source) else "gltf"
    if declared_size is not None:
        _refuse_too_large(declared_size, fmt)

    model_id = uuid4().hex
    directory = _model_slot(workspace_id)
    staged = directory / f"{model_id}.part"
    try:
        size = 0
        with staged.open("wb") as out:
            while chunk := source.read(CHUNK):
                size += len(chunk)
                # 边搬边挡:调用方没给大小(或给错了)时,这里仍然不会写下一份超限的文件。
                _refuse_too_large(size, fmt)
                out.write(chunk)
        fmt = validate_model_file(staged)
        final = directory / f"{model_id}.{fmt}"
        staged.replace(final)
    except BaseException:
        staged.unlink(missing_ok=True)
        raise

    model = Scene3DModel(id=model_id, workspace_id=workspace_id, name=name[:160], format=fmt,
                         file_key=scene_model_key(workspace_id, final.name), size=size)
    db.add(model)
    try:
        db.flush()
    except Exception:
        final.unlink(missing_ok=True)   # 行没落成,文件不留
        raise
    db.refresh(model)
    return model


def model_file(model: Scene3DModel) -> Path:
    """这份模型在磁盘上的位置。"""
    return resolve_key(model.file_key)


def list_models(db: Session, workspace_id: str) -> list[Scene3DModel]:
    """这个工作区里能摆的模型。选择器、工作流、智能体都读这一份。"""
    return list(db.scalars(
        select(Scene3DModel).where(Scene3DModel.workspace_id == workspace_id).order_by(Scene3DModel.name)
    ))


def scenes_using_model(db: Session, workspace_id: str, model_id: str) -> list[str]:
    """还有哪些场景摆着这份模型(名字)。删之前要知道 —— 删了那些场景里就是一个空位。"""
    return list(db.scalars(
        select(Scene3D.name).where(Scene3D.workspace_id == workspace_id, Scene3D.id.in_(referrers("scene_model", model_id, "scene")))
    ))


def entities_using_scene(db: Session, workspace_id: str, scene_id: str) -> list[str]:
    """哪些场景资产的 `scene_id` 指着这个 3D 场景。属性引用不在引用索引里,删除前单独查一次。"""
    rows = db.scalars(select(Entity).where(Entity.workspace_id == workspace_id, Entity.kind == "location"))
    return sorted(row.name for row in rows if (row.attributes or {}).get("scene_id") == scene_id)


def entities_using_model(db: Session, workspace_id: str, model_id: str) -> list[str]:
    """哪些道具资产的 `model_asset_id` 指着这份导入模型。"""
    rows = db.scalars(select(Entity).where(Entity.workspace_id == workspace_id, Entity.kind == "prop"))
    return sorted(row.name for row in rows if (row.attributes or {}).get("model_asset_id") == model_id)


def boards_using_scene(db: Session, workspace_id: str, scene_id: str) -> list[str]:
    """还有哪些画板摆着这个 3D 场景(名字)。"""

    return list(db.scalars(
        select(Board.name).where(Board.workspace_id == workspace_id, Board.id.in_(referrers("scene", scene_id, "board")))
    ))


def ensure_deletable(db: Session, workspace_id: str, scene_id: str) -> Scene3D:
    """校验这个 3D 场景能不能删(画板 / 资产引用)，返回场景行但不删除。"""
    scene = get_scene(db, workspace_id, scene_id)
    using = boards_using_scene(db, workspace_id, scene_id)
    if using:
        raise SceneDomainError("sceneErr_usedByBoards", names=tr("punct_listSep").join(using[:5]))
    linked = entities_using_scene(db, workspace_id, scene_id)
    if linked:
        raise SceneDomainError("sceneErr_usedByEntities", names=tr("punct_listSep").join(linked[:5]))
    return scene


def delete_scene(db: Session, workspace_id: str, scene_id: str) -> None:
    """删一个 3D 场景。**还有画板摆着它就不让删**,并说出是哪几个 —— 和 `delete_model` 同构。

    ## 为什么删除必须在领域层

    此前这件事**整个落在路由里**(`routes/scenes.py` 里一句裸的 `db.delete(scene)`),而
    `domain/scenes` 里根本没有 `delete_scene` 这个函数。于是"被引用者被删除时怎么办"在同一层
    里有三种答案,而只有两种是想过的:

    | 被删的 | 行为 |
    | --- | --- |
    | 导入模型 | 拒绝,并点名还有哪几个场景在用 |
    | 笔记 | 允许;画板上那条坏引用仍可移动、可删除(专门留了豁免) |
    | 3D 场景 | 允许,**且没有任何人检查画板** |

    第三条的后果是可验证的:画板保存时 `_validate_references` 要求每个 `scene_id` 都
    属于本工作区。场景删掉之后,引用它的那张画板**此后任何一次保存都 422** —— 哪怕用户只是
    挪了一张便签;而错误里不说是哪一个节点,唯一的出路是自己找到那个 3D 节点删掉。

    `delete_model` 的说明把这件事想得很透(「删掉就是在别处留一个加载失败的空位,而那个空位
    没有任何线索说明它本来是什么」)—— 那段推理对场景一字不差地成立,只是没人把它搬过去,
    **因为场景的删除不在领域层**。三种答案不是三次权衡的结果,是两次权衡加一次空缺。
    """
    scene = ensure_deletable(db, workspace_id, scene_id)
    db.delete(scene)
    # 预览图是文件:行真的删掉(提交)之后再清,回滚了就留着。
    after_commit(db, lambda: _drop_previews(workspace_id, scene_id))


def _drop_previews(workspace_id: str, scene_id: str) -> None:
    for stale in scene_preview_dir(workspace_id).glob(f"{scene_id}-*.jpg"):
        stale.unlink(missing_ok=True)


def scene_overview_image(db: Session, scene: Scene3D) -> Path:
    """画板上 3D 场景格里画的那张:**整个场景**的全景白模(自由视角 overview,不是某个镜头的机位),文件路径。

    格子上要的是「这个场景长什么样」—— 此前那里是一句「选一个镜头,渲出首尾帧或运镜视频」,刚搭好的场景看不到
    任何东西。和出片参考同一个渲染器(scene_render),所以格子上看到的就是交给模型的白模。**按修订号缓存**:
    场景没改就不重渲;改了,旧修订那一张随手删掉(一个场景只留当前这一张)。
    """

    directory = scene_preview_dir(scene.workspace_id)
    path = directory / f"{scene.id}-{scene.revision}.jpg"
    if path.is_file():
        return path
    content = SceneContent.model_validate(scene.content)
    try:
        frame = render_view(content, "overview", models=model_library(db, scene, content))
    except SceneRenderError as exc:
        raise SceneDomainError(str(exc)) from exc
    directory.mkdir(parents=True, exist_ok=True)
    _drop_previews(scene.workspace_id, scene.id)
    #: 先写到旁边再换名:两次请求同时渲同一修订时,谁也读不到写了一半的文件。
    partial = directory / f".{scene.id}-{scene.revision}-{uuid4().hex}.part"
    frame.image.save(partial, "JPEG", quality=85)
    partial.replace(path)
    return path


def delete_model(db: Session, workspace_id: str, model_id: str) -> None:
    """删一份模型的行和文件。**还有场景摆着它就不让删**,并说出是哪几个。

    此前模型随场景 CASCADE 一起走,没有"还有谁在用"的问题 —— 它只属于那一个场景。现在它
    归工作区、能被多个场景摆,删掉就是在别处留一个加载失败的空位,而那个空位没有任何线索
    说明它本来是什么。
    """
    model = db.get(Scene3DModel, model_id)
    if model is None or model.workspace_id != workspace_id:
        raise SceneNotFound("sceneErr_modelNotFound")
    using = scenes_using_model(db, workspace_id, model_id)
    if using:
        raise SceneDomainError("sceneErr_usedByScenes", names=tr("punct_listSep").join(using[:5]))
    linked = entities_using_model(db, workspace_id, model_id)
    if linked:
        raise SceneDomainError("sceneErr_modelUsedByEntities", names=tr("punct_listSep").join(linked[:5]))
    path = model_file(model)
    db.delete(model)
    # 行没了(提交成功)才删文件:反过来的话,删文件成功、提交失败就只剩一条指空的行
    after_commit(db, lambda: path.unlink(missing_ok=True))


def _without_dropped_shots(objects: list[dict], kept: set) -> list[dict]:
    """镜头被删掉之后:从每个物体的 `shot_ids` 里摘掉它;**摘空了的物体连同后代一起删** —— 它原本只属于那几镜
    (ADR 0102),留着就成了「每一镜都有」,一个删掉的镜头的人偶会出现在所有镜头里。前端同一条规则见 `removeShot`。"""
    dropped: set = set()
    kept_objects: list[dict] = []
    for obj in objects:
        own = obj.get('shot_ids') or []
        remaining = [one for one in own if one in kept]
        if own and not remaining:
            dropped.add(obj.get('id'))
        kept_objects.append({**obj, 'shot_ids': remaining} if own else obj)
    for _ in range(16):
        dropped.update(o.get('id') for o in kept_objects if o.get('parent_id') in dropped)
    return [o for o in kept_objects if o.get('id') not in dropped]


def apply_scene_operations(db: Session, scene: Scene3D, base_revision: int, objects: list[dict], remove_ids: list[str], shots: list[dict] | None, name: str | None) -> Scene3D:
    """Merge object fields atomically; deletion includes descendants. No executable code."""
    from copy import deepcopy
    from pydantic import ValidationError
    content = deepcopy(scene.content)
    removed = set(remove_ids)
    for _ in range(16):
        removed.update(o['id'] for o in content['objects'] if o.get('parent_id') in removed)
    by_id = {o['id']: o for o in content['objects'] if o['id'] not in removed}
    for patch in objects:
        if not isinstance(patch.get('id'), str):
            raise SceneDomainError("sceneErr_objectOpNeedsId")
        obj = {**by_id.get(patch['id'], {}), **patch}
        if 'parameters' in patch and isinstance(patch['parameters'], dict):
            obj['parameters'] = {**by_id.get(patch['id'], {}).get('parameters', {}), **patch['parameters']}
        by_id[patch['id']] = obj
    content['objects'] = list(by_id.values())
    if shots is not None:
        content['shots'] = shots
        content['objects'] = _without_dropped_shots(content['objects'], {shot.get('id') for shot in shots if isinstance(shot, dict)})
    try:
        validated = SceneContent.model_validate(content)
    except ValidationError as exc:
        raise SceneDomainError(str(exc)) from exc
    return save_scene(db, scene, base_revision, name if name is not None else scene.name, validated)


#: 「渲染白模参考」渲哪几样。静帧两张约两秒;运镜视频要逐帧渲,一个 5 秒镜头半分钟上下 ——
#: 所以默认只要静帧,用得上运镜视频(交给视频模型当参考视频)的时候再要。
REFERENCE_RENDERS = ("stills", "video", "both")

#: 一次最多看几张。每张图都进模型上下文,一次要四个角度通常说明它其实在找别的东西。
VIEW_LIMIT = 4


def model_library(db: Session, scene: Scene3D, content: SceneContent) -> ModelLibrary:
    """这个场景**用到的**导入模型的几何。渲染前装一次,整段渲染共用。

    只读 content 里真的被引用的那几份:场景目录里可能还躺着换下来的旧模型,解一份没人看的
    GLB 是白花的时间。**一个模型都没引用时连库都不查** —— 绝大多数白模场景是这一档。
    """

    wanted = {obj.model_id for obj in content.objects if obj.kind == "model" and obj.model_id}
    if not wanted:
        return ModelLibrary()
    rows = db.scalars(
        select(Scene3DModel).where(Scene3DModel.workspace_id == scene.workspace_id,
                                   Scene3DModel.id.in_(wanted))
    ).all()
    library = library_for({row.id: resolve_key(row.file_key) for row in rows if row.file_key})
    missing = wanted - {row.id for row in rows}
    if not missing:
        return library
    # 物体指着一份这个工作区里没有的模型 —— 照样要说出来,否则画面里少一件道具而没人知道为什么。
    return ModelLibrary(meshes=library.meshes,
                        failures={**library.failures, **{one: "这个工作区里找不到这份模型。" for one in missing}})


def model_warnings(db: Session, scene: Scene3D, library: ModelLibrary) -> list[str]:
    """读不了的那几份,说成人话(带模型的名字)。**空列表才是"都渲进去了"**。"""
    if not library.failures:
        return []
    names = dict(db.execute(
        select(Scene3DModel.id, Scene3DModel.name).where(Scene3DModel.workspace_id == scene.workspace_id)
    ).all())
    return [f"「{names.get(model_id, model_id)}」没有渲进白模:{reason}"
            for model_id, reason in library.failures.items()]


def view_scene(db: Session, scene: Scene3D, *, views: list[str], shot_id: str = "", time: float = 0.0) -> dict:
    """把场景渲成几张图**给智能体看** —— 改完摆位后自己检查,而不是凭数字想象。不登记素材、不落盘。

    `views` 里的 `shot` 是那个镜头的机位看到的画面(构图),其余是自由视角(见
    render.FREE_VIEWS):从上面看布局、从正面/侧面看高度关系。不超采样:给模型检查摆位用,
    边缘锯齿无所谓,而智能体一轮里会看很多次,快四倍比好看有用。
    """
    import base64
    import io


    wanted = list(dict.fromkeys(views or ["shot", "overview"]))[:VIEW_LIMIT]
    unknown = [one for one in wanted if one != "shot" and one not in FREE_VIEWS]
    if unknown:
        raise SceneDomainError("sceneErr_unknownViews", views=", ".join(unknown), choices=", ".join(FREE_VIEWS))
    content = SceneContent.model_validate(scene.content)
    library = model_library(db, scene, content)
    images, skipped = [], 0
    try:
        shot = find_shot(content, shot_id) if shot_id else content.shots[0]
        for view in wanted:
            if view == "shot":
                frame = render_frame(content, shot.id, min(time, shot.duration), supersample=1, models=library)
            else:
                frame = render_view(content, view, time=time, shot_id=shot.id, supersample=1, models=library)
            buffer = io.BytesIO()
            frame.image.save(buffer, "JPEG", quality=85)
            images.append({"view": view, "mime_type": "image/jpeg",
                           "data": base64.b64encode(buffer.getvalue()).decode()})
            skipped = frame.skipped_models
    except SceneRenderError as exc:
        raise SceneDomainError(str(exc)) from exc
    return {"revision": scene.revision, "shot_id": shot.id, "time": time,
            "skipped_models": skipped, "model_warnings": model_warnings(db, scene, library), "images": images}


def _pick_shot(content: SceneContent, shot_id: str) -> str:
    """没指定镜头:场景只有一个时就是它(表单把它显示成当前值,见节点声明的 sole_option_default);
    有好几个时不猜 —— 渲错了镜头的参考比报错更难发现。"""
    if shot_id:
        return shot_id
    if len(content.shots) != 1:
        raise SceneDomainError("sceneErr_pickShot", shots=", ".join(shot.name for shot in content.shots))
    return content.shots[0].id


#: 「3D 参考」的三种用法(ADR 0029 §2)和各自交给模型的素材角色。首尾帧里尾帧是「模型收才给」。
REFERENCE_USES = ("composition", "frames", "motion")
_USE_ROLES = {"composition": (REFERENCE_IMAGE,), "frames": (FIRST_FRAME,), "motion": (REFERENCE_VIDEO,)}


@dataclass(frozen=True)
class SceneReference:
    """渲好的「3D 参考」:挂给模型的素材、并进提示词的几句、镜头里看得见的人偶演的人物(当 `@` 了它们)。"""

    source_assets: list[dict[str, str]] = field(default_factory=list)
    prompt: str = ""
    entity_ids: list[str] = field(default_factory=list)
    receipt: dict[str, Any] = field(default_factory=dict)
    #: 这一次**新渲**出来的素材(不含复用的):生成随后被拒时由调用方删掉,不在素材库里留下没人用的白模。
    rendered_asset_ids: list[str] = field(default_factory=list)


#: 往回找多少次生成,看同一个场景修订、同一个镜头、同一种用法渲过没有。
_REUSE_LOOKBACK = 50


def _reusable_render(db: Session, workspace_id: str, key: dict[str, Any], roles: list[str]) -> list[dict[str, str]] | None:
    """同一个场景修订、同一个镜头、同一种用法、同一组角色之前渲过、素材还在:直接用那几份,不再渲一遍
    (运镜一渲半分钟;重新生成几次是常事)。场景一改修订就变,自然渲新的。"""

    rows = db.scalars(select(GenerationJob).where(GenerationJob.workspace_id == workspace_id)
                      .order_by(GenerationJob.created_at.desc()).limit(_REUSE_LOOKBACK))
    for row in rows:
        receipt = (row.request or {}).get("scene_reference") or {}
        if any(receipt.get(name) != value for name, value in key.items()):
            continue
        asset_ids = [str(one) for one in receipt.get("asset_ids") or []]
        if len(asset_ids) != len(roles):
            continue
        present = set(db.scalars(select(Asset.id).where(Asset.workspace_id == workspace_id, Asset.id.in_(asset_ids))))
        if present == set(asset_ids):
            return [{"asset_id": asset_id, "role": role} for asset_id, role in zip(asset_ids, roles, strict=True)]
    return None


def scene_reference(db: Session, workspace_id: str, *, scene_id: str, shot_id: str, use: str, kind: str,
                    accepts: Callable[[str], bool]) -> SceneReference:
    """把一个场景的一个镜头**现渲**成一次生成的参考(ADR 0029 §2):用场景此刻的修订,改了场景下一次就是新的。

    - `composition`:这个镜头第 0 秒的白模,当参考图(图片、视频都行)。
    - `frames`:首、尾两帧,当首帧 / 尾帧(视频;模型不收尾帧就只给首帧)。
    - `motion`:这个镜头的运镜白模视频,当参考视频(视频;要逐帧渲,一个 5 秒镜头半分钟上下)。
    角色名见 `_USE_ROLES`。

    `accepts(role)` 问这次的模型收不收某种素材角色(描述符说了算;查不到的模型一律当收)。用法要的角色它不收就
    当场说,不渲 —— 面板上本来只列模型收得下的用法,走到这里多半是换了模型。视频另附一句从机位轨迹算出的运镜描述。
    镜头里看得见的人偶指着人物资产的,交回那几个资产(调用方当 `@` 处理:拼描述、挂参考图),提示词写明谁是谁。
    """
    import tempfile


    if use not in REFERENCE_USES:
        raise SceneDomainError("sceneErr_badReferenceUse", choices=", ".join(REFERENCE_USES))
    if use != "composition" and kind != "video":
        raise SceneDomainError("sceneErr_referenceUseVideoOnly")
    for role in _USE_ROLES[use]:
        if not accepts(role):
            raise SceneDomainError("sceneErr_referenceRoleUnsupported", role=role)
    scene = get_scene(db, workspace_id, scene_id)
    content = SceneContent.model_validate(scene.content)
    library = model_library(db, scene, content)
    try:
        shot = find_shot(content, _pick_shot(content, shot_id))
        first = render_frame(content, shot.id, 0, models=library)
        last = render_frame(content, shot.id, shot.duration, models=library) if kind == "video" else None
        figures = figures_in_shot(content, shot)
    except SceneRenderError as exc:
        raise SceneDomainError(str(exc)) from exc

    label = f"{scene.name} · {shot.name}"
    roles = [*_USE_ROLES[use], *([LAST_FRAME] if use == "frames" and last is not None and accepts(LAST_FRAME) else [])]
    key = {"scene_id": scene.id, "revision": scene.revision, "shot_id": shot.id, "use": use}
    reused = _reusable_render(db, workspace_id, key, roles)
    sources: list[dict[str, str]] = list(reused or [])
    with tempfile.TemporaryDirectory(prefix="mosael-scene-ref-") as folder:
        work = Path(folder)

        def keep(path: Path, name: str, role: str) -> None:
            asset = register_file_asset(db, workspace_id=workspace_id, project_id=None, source_path=path,
                                        name=name, source="graybox")
            sources.append({"asset_id": asset.id, "role": role})

        if reused is not None:
            pass
        elif use == "composition":
            first.image.save(work / "composition.png")
            keep(work / "composition.png", f"{label} · 白模构图", REFERENCE_IMAGE)
        elif use == "frames":
            first.image.save(work / "first.png")
            keep(work / "first.png", f"{label} · 白模首帧", FIRST_FRAME)
            if last is not None and accepts(LAST_FRAME):
                last.image.save(work / "last.png")
                keep(work / "last.png", f"{label} · 白模尾帧", LAST_FRAME)
        else:
            try:
                video = render_shot_video(content, shot.id, work / "move.mp4", library)
            except SceneRenderError as exc:
                raise SceneDomainError(str(exc)) from exc
            keep(video, f"{label} · 白模运镜", REFERENCE_VIDEO)

    lines = [tr({"composition": "sceneRef_image", "frames": "sceneRef_frames", "motion": "sceneRef_video"}[use],
                name=scene.name), tr("sceneRef_realism")]
    cast = [one for one in figures if one.entity_id]
    known = {row.id: row.name for row in db.query(Entity).filter(
        Entity.workspace_id == workspace_id, Entity.id.in_([one.entity_id for one in cast])).all()} if cast else {}
    entity_ids: list[str] = []
    for figure in cast:
        name = known.get(figure.entity_id or "")
        if name:
            lines.append(tr("sceneRef_figure", color=figure.color, name=name))
            if figure.entity_id not in entity_ids:
                entity_ids.append(str(figure.entity_id))
    if last is not None:
        lines.append(tr("sceneRef_cameraMove", move=describe_camera_move(first.camera, last.camera)))
    return SceneReference(
        source_assets=sources, prompt="\n".join(lines), entity_ids=entity_ids,
        receipt={**key, "asset_ids": [one["asset_id"] for one in sources], "entity_ids": entity_ids,
                 "shot_angle": shot.shot_angle or ""},
        rendered_asset_ids=[] if reused is not None else [one["asset_id"] for one in sources],
    )


def render_shot_references(db: Session, scene: Scene3D, shot_id: str, *, render: str = "stills",
                           project_id: str | None = None) -> dict:
    """从一个镜头渲出白模参考,登记成本工作区的素材。**工作流节点、接口、智能体工具共用这一份。**

    返回首帧/尾帧/运镜视频的素材 id(没渲的是空串)、一句从机位轨迹算出来的镜头语言,以及
    有几个导入模型没渲进去(后端渲不了 GLB,见 domain/scenes/render)。
    """
    import tempfile


    if render not in REFERENCE_RENDERS:
        raise SceneDomainError("sceneErr_badRender", choices=", ".join(REFERENCE_RENDERS))
    if project_id:
        # 渲出来的素材归场景所在的工作区,归档的项目也得在那儿。project_id 常常来自上游节点
        # 或手填 —— 原样写进去,素材就挂在别人工作区的项目下:本工作区哪个项目里都看不到它,
        # 那个项目被删时它还会被一起收走。三个入口(接口、工作流、智能体)都经过这里。
        project = db.get(Project, project_id)
        if project is None or project.workspace_id != scene.workspace_id:
            raise SceneDomainError("sceneErr_projectNotInWorkspace")
    content = SceneContent.model_validate(scene.content)
    shot_id = _pick_shot(content, shot_id)
    library = model_library(db, scene, content)
    try:
        shot = find_shot(content, shot_id)
        first = render_frame(content, shot.id, 0, models=library)
        last = render_frame(content, shot.id, shot.duration, models=library)
    except SceneRenderError as exc:
        raise SceneDomainError(str(exc)) from exc

    label = f"{scene.name} · {shot.name}"
    out = {
        "first_frame_asset_id": "",
        "last_frame_asset_id": "",
        "video_asset_id": "",
        "camera_move": describe_camera_move(first.camera, last.camera),
        "skipped_models": first.skipped_models,
        "model_warnings": model_warnings(db, scene, library),
    }
    with tempfile.TemporaryDirectory(prefix="mosael-graybox-") as folder:
        work = Path(folder)

        def keep(path: Path, name: str) -> str:
            return register_file_asset(
                db, workspace_id=scene.workspace_id, project_id=project_id,
                source_path=path, name=name, source="graybox",
            ).id

        if render in ("stills", "both"):
            first.image.save(work / "first.png")
            last.image.save(work / "last.png")
            out["first_frame_asset_id"] = keep(work / "first.png", f"{label} · 白模首帧")
            out["last_frame_asset_id"] = keep(work / "last.png", f"{label} · 白模尾帧")
        if render in ("video", "both"):
            try:
                video = render_shot_video(content, shot.id, work / "move.mp4", library)
            except SceneRenderError as exc:
                raise SceneDomainError(str(exc)) from exc
            out["video_asset_id"] = keep(video, f"{label} · 白模运镜")
    return out
