"""资产库的读写:资产本身、参考图、变体、封面,以及「在哪里用过」「属于哪些资产」。

**归工作区**(ADR 0027 §1):每个入口先按工作区取行,取不到和不属于这个工作区是同一个答案(404)。
授权(谁能读、谁能写)在调用方 —— 路由点名 `ensure_workspace_perm`,智能体的工具走同一组路由。

参考图是素材库里的素材,这里只存引用;素材删掉时由 `forget_asset` 摘掉引用并记一笔「少了哪一张」
(素材的删除在 domain/assets/deletion,它在删行之前调这里)。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.i18n import LocalizedError
from app.db.models import (
    Asset,
    Board,
    Entity,
    EntityReference,
    GenerationJob,
    Workflow,
    now,
    Scene3D,
    Scene3DModel,
)
from app.domain.referrers import referrers
from app.domain.entities.catalog import (
    DEFAULT_ROLE,
    KINDS,
    MAX_LABEL_CHARS,
    MAX_LOST,
    MAX_NAME_CHARS,
    MAX_REFERENCES,
    MAX_TAG_CHARS,
    MAX_TAGS,
    MAX_TEXT_CHARS,
    ROLES_BY_KIND,
    AttributeProblem,
    normalize_attributes,
    normalize_keywords,
    normalize_palette,
)
from app.domain.voices.defaults import VoiceDefaultError
from app.domain.voices.engine_catalog import check_voice
from app.domain.voices.errors import VoiceError
from app.domain.voices.voice_ref import VoiceRef


class EntityDomainError(LocalizedError, ValueError):
    """资产库说不行。带文案 key(`entityErr_*`);`status` 由子类给,边界照着翻(见 main.py)。"""

    status = 422


class EntityNotFound(EntityDomainError):
    """不存在和不属于这个工作区是同一个答案 —— 分开答等于告诉外人这个 id 存在。"""

    status = 404


class EntityConflict(EntityDomainError):
    status = 409


# ---------------------------------------------------------------------------------------------
# 取行


def get_entity(db: Session, workspace_id: str, entity_id: str) -> Entity:
    entity = db.get(Entity, entity_id)
    if entity is None or entity.workspace_id != workspace_id:
        raise EntityNotFound("entityErr_notFound")
    return entity


def entity_workspace(db: Session, entity_id: str) -> str:
    """一个资产在哪个工作区。路由先拿它去过闸,再按工作区取行。"""
    entity = db.get(Entity, entity_id)
    if entity is None:
        raise EntityNotFound("entityErr_notFound")
    return entity.workspace_id


def references_of(db: Session, entity_id: str) -> list[tuple[EntityReference, Asset]]:
    """这个资产的参考图(连同素材行),按 position 排。"""
    rows = db.execute(
        select(EntityReference, Asset)
        .join(Asset, Asset.id == EntityReference.asset_id)
        .where(EntityReference.entity_id == entity_id)
        .order_by(EntityReference.position, EntityReference.created_at)
    ).all()
    return [(ref, asset) for ref, asset in rows]


def effective_references(db: Session, entity: Entity) -> list[tuple[EntityReference, Asset]]:
    """这个资产**生成时实际会用的**参考图:自己的 + 母体的(变体适用)。

    变体不是另一个人:它换的是服装、年龄或形态,脸通常仍在母体上。此前只有变体一张图都没有时才
    用母体的图 —— 于是加一张冬装图之后,母体的正面 / 侧面 / 三视图全都不再发送,生成出来的人
    没有脸。现在按角色合并:变体自己的同角色图覆盖母体,母体其余角度的图继续保留。

    分组里带名字的图(表情「微笑」、服装「冬装」)按**角色 + 名字**合并(ADR 0058):变体画了一张「生气」,
    母体的「微笑」照样留着;多角度的图名字都是空的,合并规则和此前一样。
    """
    own = references_of(db, entity.id)
    if not entity.parent_id:
        return own
    parent = db.get(Entity, entity.parent_id)
    if parent is None:
        return own
    own_assets = {ref.asset_id for ref, _ in own}
    own_slots = {(ref.role, ref.label) for ref, _ in own}
    inherited = references_of(db, parent.id)
    return [
        *own,
        *(
            (ref, asset)
            for ref, asset in inherited
            if ref.asset_id not in own_assets and (ref.role, ref.label) not in own_slots
        ),
    ]


def effective_attributes(db: Session, entity: Entity) -> dict[str, Any]:
    """资产**生效的**专有字段。

    变体继承母体的音色、真人/授权、人偶颜色与同种类的其它字段;变体自己写了的字段覆盖母体。
    真人 / 授权是同一件事实,不能因为变体没填 `real_person` 就被 Pydantic 的默认值改成「虚构」——
    那会让一个真人人物的变体绕过数字人前的语义检查。
    """
    own = dict(entity.attributes or {})
    if not entity.parent_id:
        return own
    parent = db.get(Entity, entity.parent_id)
    if parent is None:
        return own
    inherited = dict(parent.attributes or {})
    merged = {
        **inherited,
        **{key: value for key, value in own.items() if value not in (None, "", [], {})},
    }
    if entity.kind == "character" and inherited.get("real_person"):
        # 同一人物的变体不改变「他是不是真人」;变体没写声明时继续用母体的声明。
        merged["real_person"] = True
        merged["consent"] = own.get("consent") or inherited.get("consent")
    return merged


def variants_of(db: Session, entity_id: str) -> list[Entity]:
    return list(db.scalars(select(Entity).where(Entity.parent_id == entity_id).order_by(Entity.created_at)))


def list_entities(
    db: Session,
    workspace_id: str,
    *,
    kind: str = "",
    tag: str = "",
    query: str = "",
    parent_id: str = "",
    include_variants: bool = False,
) -> list[Entity]:
    """列资产。缺省只列母体(变体在母体的详情里);点名 `parent_id` 就列它的变体。

    `query` 同时在名字、描述、提示词描述里找 —— 找「红围巾」的时候,名字里往往没有这三个字。
    """
    stmt = select(Entity).where(Entity.workspace_id == workspace_id)
    if kind:
        if kind not in KINDS:
            raise EntityDomainError("entityErr_kind", kinds=" / ".join(KINDS))
        stmt = stmt.where(Entity.kind == kind)
    if parent_id:
        stmt = stmt.where(Entity.parent_id == parent_id)
    elif not include_variants:
        stmt = stmt.where(Entity.parent_id.is_(None))
    needle = query.strip().lower()
    if needle:
        like = f"%{needle}%"
        stmt = stmt.where(
            func.lower(Entity.name).like(like)
            | func.lower(Entity.description).like(like)
            | func.lower(Entity.prompt).like(like)
        )
    rows = list(db.scalars(stmt.order_by(Entity.updated_at.desc(), Entity.id)))
    wanted = tag.strip()
    if wanted:
        # 标签存在 JSON 列里,按行比对 —— 一个工作区的资产是几十到几百个,不是素材那种成千上万。
        rows = [row for row in rows if wanted in (row.tags or [])]
    return rows


def find_by_name(db: Session, workspace_id: str, kind: str, name: str) -> Entity | None:
    """按种类和名字找一个资产(母体;名字不分大小写、不计首尾空白)。同名的有几个时取最近改过的那个。

    「认已有的资产」靠它:一部片子的剧本里写着「林小满」,资产库里有这个人物,就用它的参考图,不再重画一遍。
    """
    if kind not in KINDS:
        raise EntityDomainError("entityErr_kind", kinds=" / ".join(KINDS))
    wanted = " ".join(str(name or "").split()).lower()
    if not wanted:
        return None
    stmt = (
        select(Entity)
        .where(Entity.workspace_id == workspace_id, Entity.kind == kind, Entity.parent_id.is_(None))
        .where(func.lower(func.trim(Entity.name)) == wanted)
        .order_by(Entity.updated_at.desc(), Entity.id)
    )
    return db.scalars(stmt).first()


def counts_for(db: Session, entity_ids: list[str]) -> tuple[dict[str, int], dict[str, int], dict[str, str]]:
    """一批资产的参考图张数、变体个数、第一张参考图(没有封面时的封面)。列表页一次查齐,不逐个问。"""
    if not entity_ids:
        return {}, {}, {}
    refs: dict[str, int] = {}
    first: dict[str, str] = {}
    for entity_id, asset_id, _position in db.execute(
        select(EntityReference.entity_id, EntityReference.asset_id, EntityReference.position)
        .join(Asset, Asset.id == EntityReference.asset_id)
        .where(EntityReference.entity_id.in_(entity_ids), Asset.kind == "image")
        .order_by(EntityReference.entity_id, EntityReference.position, EntityReference.created_at)
    ):
        refs[entity_id] = refs.get(entity_id, 0) + 1
        first.setdefault(entity_id, asset_id)
    variants = {
        parent: count
        for parent, count in db.execute(
            select(Entity.parent_id, func.count()).where(Entity.parent_id.in_(entity_ids)).group_by(Entity.parent_id)
        )
    }
    return refs, variants, first


def cover_of(entity: Entity, first_reference: str | None) -> str | None:
    """封面:设过就用设的那张;没设(或那张素材删了)就是第一张参考图。"""
    return entity.cover_asset_id or first_reference


# ---------------------------------------------------------------------------------------------
# 写


def _name(value: Any) -> str:
    name = str(value or "").strip()
    if not name:
        raise EntityDomainError("entityErr_nameRequired")
    if len(name) > MAX_NAME_CHARS:
        raise EntityDomainError("entityErr_nameTooLong", limit=MAX_NAME_CHARS)
    return name


def _long_text(value: Any, field: str) -> str:
    text = str(value or "").strip()
    if len(text) > MAX_TEXT_CHARS:
        raise EntityDomainError("entityErr_textTooLong", field=field, limit=MAX_TEXT_CHARS)
    return text


def _tags(value: Any) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise EntityDomainError("entityErr_tagsNotList")
    cleaned: list[str] = []
    for tag in value:
        text = str(tag).strip()[:MAX_TAG_CHARS]
        if text and text not in cleaned:
            cleaned.append(text)
    if len(cleaned) > MAX_TAGS:
        raise EntityDomainError("entityErr_tooManyTags", limit=MAX_TAGS)
    return cleaned


def _keywords(value: Any) -> list[str]:
    try:
        return normalize_keywords(value)
    except AttributeProblem as exc:
        raise EntityDomainError(exc.key, **exc.params) from exc


def _palette(value: Any) -> list[dict[str, str]]:
    try:
        return normalize_palette(value)
    except AttributeProblem as exc:
        raise EntityDomainError(exc.key, **exc.params) from exc


def _attributes(db: Session, workspace_id: str, kind: str, raw: Any, stored: dict[str, Any] | None,
                actor_id: str | None) -> dict[str, Any]:
    try:
        attributes = normalize_attributes(kind, raw, stored, actor_id=actor_id)
    except AttributeProblem as exc:
        raise EntityDomainError(exc.key, **exc.params) from exc
    _check_attribute_targets(db, workspace_id, attributes, actor_id)
    return attributes


def _check_attribute_targets(db: Session, workspace_id: str, attributes: dict[str, Any], actor_id: str | None) -> None:
    """专有字段指着的东西得在:音色要是这个引擎念得了的那一把(配音库里的嗓子要在这个工作区;引擎音色要在它的目录里,
    见 voices.engine_catalog.check_voice —— 补齐之后的那把写回属性),3D 场景、3D 模型要在这个工作区(别处的 id 当场拒,
    不存一个死链接)。"""

    if attributes.get("voice"):
        try:
            attributes["voice"] = check_voice(
                db, VoiceRef.of(attributes["voice"]), user_id=actor_id, workspace_id=workspace_id,
            ).to_json()
        except (VoiceError, VoiceDefaultError) as exc:
            raise EntityDomainError(exc.key, **exc.params) from exc
    for field, model in (("scene_id", Scene3D), ("model_asset_id", Scene3DModel)):
        target_id = attributes.get(field)
        if not target_id:
            continue
        row = db.get(model, target_id)
        if row is None or row.workspace_id != workspace_id:
            raise EntityDomainError("entityErr_attributeTargetGone", field=field)


def create_entity(
    db: Session,
    *,
    workspace_id: str,
    kind: str,
    name: str,
    description: str = "",
    prompt: str = "",
    attributes: Any = None,
    tags: Any = None,
    keywords: Any = None,
    palette: Any = None,
    parent_id: str | None = None,
    actor_id: str | None = None,
) -> Entity:
    """建一个资产;给了 `parent_id` 就是那个资产的一个变体(种类跟着母体走,变体下面不再挂变体)。"""
    if parent_id:
        parent = get_entity(db, workspace_id, parent_id)
        if parent.parent_id:
            raise EntityDomainError("entityErr_variantOfVariant")
        if kind and kind != parent.kind:
            raise EntityDomainError("entityErr_variantKind")
        kind = parent.kind
    if kind not in KINDS:
        raise EntityDomainError("entityErr_kind", kinds=" / ".join(KINDS))
    entity = Entity(
        workspace_id=workspace_id,
        kind=kind,
        parent_id=parent_id or None,
        name=_name(name),
        description=_long_text(description, "description"),
        prompt=_long_text(prompt, "prompt"),
        attributes=_attributes(db, workspace_id, kind, attributes, None, actor_id),
        tags=_tags(tags),
        keywords=_keywords(keywords),
        palette=_palette(palette),
        lost_references=[],
    )
    db.add(entity)
    db.flush()
    db.refresh(entity)
    return entity


_UNSET: Any = object()


def update_entity(
    db: Session,
    entity: Entity,
    *,
    name: Any = _UNSET,
    description: Any = _UNSET,
    prompt: Any = _UNSET,
    attributes: Any = _UNSET,
    tags: Any = _UNSET,
    keywords: Any = _UNSET,
    palette: Any = _UNSET,
    cover_asset_id: Any = _UNSET,
    actor_id: str | None = None,
) -> Entity:
    """改一个资产。没给的字段不动;`cover_asset_id` 给空串是「不要封面了」(退回第一张参考图)。"""
    if name is not _UNSET:
        entity.name = _name(name)
    if description is not _UNSET:
        entity.description = _long_text(description, "description")
    if prompt is not _UNSET:
        entity.prompt = _long_text(prompt, "prompt")
    if attributes is not _UNSET:
        entity.attributes = _attributes(db, entity.workspace_id, entity.kind, attributes, entity.attributes, actor_id)
    if tags is not _UNSET:
        entity.tags = _tags(tags)
    if keywords is not _UNSET:
        entity.keywords = _keywords(keywords)
    if palette is not _UNSET:
        entity.palette = _palette(palette)
    if cover_asset_id is not _UNSET:
        entity.cover_asset_id = _cover(db, entity, cover_asset_id)
    entity.updated_at = now()
    db.flush()
    db.refresh(entity)
    return entity


def _cover(db: Session, entity: Entity, asset_id: Any) -> str | None:
    """封面只能是**这个资产自己的一张参考图**,而且是图片 —— 卡片上画的是一张图。"""
    wanted = str(asset_id or "").strip()
    if not wanted:
        return None
    ref = db.get(EntityReference, (entity.id, wanted))
    asset = db.get(Asset, wanted)
    if ref is None or asset is None:
        raise EntityDomainError("entityErr_coverNotAReference")
    if asset.kind != "image":
        raise EntityDomainError("entityErr_coverNotImage")
    return wanted


def _delete_references(db: Session, entity: Entity, variants: list[Entity]) -> None:
    """画板 / 工作流还指着这个资产时不让删。

    和 3D 场景同一条理由:删掉之后画布上是一个打不开的资产格,工作流节点要跑到那一步才报
    「资产不存在」。生成记录不算 —— 它是历史回执,删除后仍保留当时的名字和参考图。
    """
    ids = [entity.id, *(one.id for one in variants)]
    boards: dict[str, Board] = {}
    workflows: dict[str, Workflow] = {}
    for target_id in ids:
        for board in db.scalars(select(Board).where(
            Board.workspace_id == entity.workspace_id,
            Board.id.in_(referrers("entity", target_id, "board")),
        )):
            boards[board.id] = board
        for workflow in db.scalars(select(Workflow).where(
            Workflow.workspace_id == entity.workspace_id,
            Workflow.id.in_(referrers("entity", target_id, "workflow")),
        )):
            workflows[workflow.id] = workflow
    names = [row.name for row in boards.values()] + [row.name for row in workflows.values()]
    if names:
        raise EntityConflict("entityErr_usedByReferences", names="、".join(dict.fromkeys(names)))


def check_deletable(db: Session, entity: Entity, *, with_variants: bool = False) -> list[Entity]:
    """校验这个资产能不能删，返回会跟着删掉的变体(不删任何行)。"""
    variants = variants_of(db, entity.id)
    if variants and not with_variants:
        raise EntityConflict("entityErr_hasVariants", count=len(variants))
    _delete_references(db, entity, variants if with_variants else [])
    return variants if with_variants else []


def delete_entity(db: Session, entity: Entity, *, with_variants: bool = False) -> int:
    """删掉一个资产。**不删任何素材** —— 参考图还在素材库里。

    有变体的母体要调用方明说连变体一起删(界面在确认框里写清有几个变体)。不说就拒 ——
    一个「删除」顺手带走五个变体,而用户只看见了母体那一张卡。画板 / 工作流还指着它时也拒,
    不让删除留下一个打不开的引用。返回一共删了几个资产。
    """
    variants = check_deletable(db, entity, with_variants=with_variants)
    for variant in variants:
        db.delete(variant)
    # 先把变体删掉再删母体:同一批 DELETE 里母体的外键级联会抢先带走变体,ORM 就对不上行数。
    db.flush()
    db.delete(entity)
    return 1 + len(variants)


def clear_lost_references(db: Session, entity: Entity) -> Entity:
    """「少了哪一张」那句提示看过了。"""
    entity.lost_references = []
    db.flush()
    db.refresh(entity)
    return entity


# ---------------------------------------------------------------------------------------------
# 参考图


#: 标错角度时按种类说能标成什么(名字写在文案里,按读的人的语言;不把词表的键拼进句子)。
_ROLE_ERRORS = {kind: f"entityErr_role_{kind}" for kind in KINDS}


def _role(value: Any, entity: Entity) -> str:
    role = str(value or "").strip() or DEFAULT_ROLE[entity.kind]
    if role not in ROLES_BY_KIND[entity.kind]:
        raise EntityDomainError(_ROLE_ERRORS[entity.kind])
    return role


def _label(value: Any) -> str:
    label = str(value or "").strip()
    if len(label) > MAX_LABEL_CHARS:
        raise EntityDomainError("entityErr_labelTooLong", limit=MAX_LABEL_CHARS)
    return label


def add_reference(
    db: Session, entity: Entity, asset_id: str, role: Any = "", *, label: Any = "", cover: bool = False
) -> Entity:
    """挂一张参考图(排在最后)。同一份素材再挂一次 = 改它的角度和名字,不重复挂。

    参考图可以是视频(一段转身的视频也是参考),但封面和生成时挂的参考图只认图片。
    """
    asset = db.get(Asset, str(asset_id or "").strip())
    if asset is None or asset.workspace_id != entity.workspace_id:
        raise EntityDomainError("entityErr_assetNotInWorkspace")
    if asset.kind not in ("image", "video"):
        raise EntityDomainError("entityErr_referenceKind")
    chosen = _role(role, entity)
    name = _label(label)
    existing = db.get(EntityReference, (entity.id, asset.id))
    if existing is not None:
        existing.role = chosen
        existing.label = name
    else:
        count = db.scalar(select(func.count()).select_from(EntityReference).where(EntityReference.entity_id == entity.id))
        if (count or 0) >= MAX_REFERENCES:
            raise EntityDomainError("entityErr_tooManyReferences", limit=MAX_REFERENCES)
        last = db.scalar(select(func.max(EntityReference.position)).where(EntityReference.entity_id == entity.id))
        db.add(EntityReference(
            entity_id=entity.id, asset_id=asset.id, role=chosen, label=name, position=(last or 0) + 1,
        ))
    if cover:
        if asset.kind != "image":
            raise EntityDomainError("entityErr_coverNotImage")
        entity.cover_asset_id = asset.id
    entity.updated_at = now()
    db.flush()
    db.refresh(entity)
    return entity


def _reference(db: Session, entity: Entity, asset_id: str) -> EntityReference:
    ref = db.get(EntityReference, (entity.id, asset_id))
    if ref is None:
        raise EntityNotFound("entityErr_referenceNotFound")
    return ref


def update_reference(db: Session, entity: Entity, asset_id: str, *, role: Any = _UNSET, label: Any = _UNSET) -> Entity:
    """改一张参考图的角度(= 换到另一组)和 / 或它在组里的名字。没给的不动。"""
    ref = _reference(db, entity, asset_id)
    if role is not _UNSET:
        ref.role = _role(role, entity)
    if label is not _UNSET:
        ref.label = _label(label)
    entity.updated_at = now()
    db.flush()
    db.refresh(entity)
    return entity


def remove_reference(db: Session, entity: Entity, asset_id: str) -> Entity:
    """摘掉一张参考图。素材本身不动;它若是封面,封面退回第一张参考图。"""
    db.delete(_reference(db, entity, asset_id))
    if entity.cover_asset_id == asset_id:
        entity.cover_asset_id = None
    entity.updated_at = now()
    db.flush()
    db.refresh(entity)
    return entity


def reorder_references(db: Session, entity: Entity, asset_ids: list[str]) -> Entity:
    """按给的顺序重排。**必须是这个资产现有参考图的一个排列** —— 少一张或多一张都拒:
    拖拽排序时另一个人刚挂了一张新的,按旧清单排会把那张挤到哪儿去说不清。"""
    refs = {ref.asset_id: ref for ref, _ in references_of(db, entity.id)}
    if sorted(asset_ids) != sorted(refs) or len(set(asset_ids)) != len(asset_ids):
        raise EntityConflict("entityErr_reorderMismatch")
    for position, asset_id in enumerate(asset_ids, start=1):
        refs[asset_id].position = position
    entity.updated_at = now()
    db.flush()
    db.refresh(entity)
    return entity


def parent_names(db: Session, rows: list[Entity]) -> dict[str, str]:
    """这几个资产的上级(变体的本体)叫什么:{上级 id: 名字}。"""
    ids = {row.parent_id for row in rows if row.parent_id}
    return {parent.id: parent.name for parent in db.scalars(select(Entity).where(Entity.id.in_(ids)))} if ids else {}


def forget_asset(db: Session, asset: Asset) -> int:
    """一份素材要删了:摘掉引用它的参考图,在那几个资产上记一笔「少了哪一张」。返回影响了几个资产。

    由 domain/assets/deletion 在删素材行**之前**调(同一个事务)。外键的 CASCADE 本来也会把引用行
    带走,但那样没人知道少了什么 —— 资产详情页上就是安安静静少一张,而那张可能正是封面。
    """
    rows = list(db.scalars(select(EntityReference).where(EntityReference.asset_id == asset.id)))
    if not rows:
        return 0
    stamp = datetime.now(UTC).replace(microsecond=0).isoformat()
    for ref in rows:
        entity = db.get(Entity, ref.entity_id)
        if entity is None:
            continue
        lost = [*(entity.lost_references or []), {"name": asset.name, "role": ref.role, "at": stamp}]
        entity.lost_references = lost[-MAX_LOST:]
        if entity.cover_asset_id == asset.id:
            entity.cover_asset_id = None
        db.delete(ref)
    db.flush()
    return len(rows)


# ---------------------------------------------------------------------------------------------
# 反查


@dataclass(frozen=True)
class AssetMembership:
    entity: Entity
    role: str
    parent: Entity | None


def entities_of_asset(db: Session, asset: Asset) -> list[AssetMembership]:
    """这份素材是哪些资产的参考图(素材详情里的「属于哪些资产」)。"""
    rows = db.execute(
        select(EntityReference, Entity)
        .join(Entity, Entity.id == EntityReference.entity_id)
        .where(EntityReference.asset_id == asset.id, Entity.workspace_id == asset.workspace_id)
        .order_by(Entity.name)
    ).all()
    out: list[AssetMembership] = []
    for ref, entity in rows:
        parent = db.get(Entity, entity.parent_id) if entity.parent_id else None
        out.append(AssetMembership(entity=entity, role=ref.role, parent=parent))
    return out


@dataclass(frozen=True)
class Usage:
    #: `[(画板, 怎么用的)]`:`cell` 是板上有它的资产格,`mention` 是某一格的提示词里 @ 了它。
    boards: list[tuple[Board, str]]
    generations: list[GenerationJob]
    workflows: list[Workflow]


#: 「在哪里用过」里生成记录最多列几条(最新的在前)。
USAGE_GENERATION_LIMIT = 50


def entity_usage(db: Session, entity: Entity, *, visible_sessions: Any = None) -> Usage:
    """这个资产在哪里用过:画板(资产格 / 提示词里 @)、生成记录(请求里点名了它)、工作流(生成节点点名了它)。

    `visible_sessions`:调用方看得见的生成会话(一条 SQL 子查询)。私有会话里的记录不该在这里露出来 ——
    和生成记录列表同一个判据。按引用表反查(见 db/references),不再把整列 JSON 转成字符串去粗筛。
    """
    cells = set(db.scalars(referrers("entity", entity.id, "board", how="cell")))
    boards = [
        (board, "cell" if board.id in cells else "mention")
        for board in db.scalars(
            select(Board).where(Board.workspace_id == entity.workspace_id, Board.id.in_(referrers("entity", entity.id, "board")))
            .order_by(Board.updated_at.desc())
        )
    ]
    stmt = select(GenerationJob).where(
        GenerationJob.workspace_id == entity.workspace_id,
        GenerationJob.id.in_(referrers("entity", entity.id, "generation")),
    )
    if visible_sessions is not None:
        stmt = stmt.where(GenerationJob.session_id.is_(None) | GenerationJob.session_id.in_(visible_sessions))
    generations = list(db.scalars(stmt.order_by(GenerationJob.created_at.desc()).limit(USAGE_GENERATION_LIMIT)))
    workflows = list(
        db.scalars(
            select(Workflow).where(
                Workflow.workspace_id == entity.workspace_id, Workflow.id.in_(referrers("entity", entity.id, "workflow"))
            ).order_by(Workflow.updated_at.desc())
        )
    )
    return Usage(boards=boards, generations=generations, workflows=workflows)


