"""生成里的 `@资产`(ADR 0027 §3):点名一个资产 = 把它的提示词描述拼进提示词,再从它的参考图里挑几张挂上。

五个入口(AI 工作台、画板、工作流的生成节点、智能体、定时任务)都汇到 `create_generation_job`,
它在校验之前调这里一次 —— 所以「挂几张、挂哪几张、挂不下怎么说」只在这一个函数里决定,
测试钉在 tests/test_entity_mentions.py。

## 挑哪几张(ADR 0058 §4)

- 只挂**图片**,角色是参考图(`reference_image`)。先后:
  1. **焦点**那一套 —— 这次点名的服装 / 表情 / 氛围(`entity_focus`),同名的几张一起;
  2. 其余按种类(catalog.ATTACH_PRIORITY,单张视图在前、拼版图在后);没排上号的照资产里排的顺序。
- **没点名的服装 / 表情 / 氛围不挂**(多角度图里本来就穿着一套,混进别的会让模型不知道该照哪套);
  场景参考**从不挂**(它说的是「在哪」,会把背景带进成图)。点名的那一套找不到(名字改了、图删了)照常挂其余的,
  回执记一笔 `focus_missing`。
- 描述是「名字: 提示词描述」再接关键词、配色、这次点名的那几套(按发起人的语言)。
- 能挂几张**只听描述符**(`source_limits.reference_image`),已经手动挂上的参考图先占名额。描述符查不到、
  没声明这个角色、没写上限、或者和已经挂上的首尾帧互斥(`exclusive_source_groups`),一张都不挂 —— 不猜。
- 点名了几个资产时轮流挑(甲一张、乙一张、甲第二张……),不让第一个把名额吃光:一镜里有两个人,
  两个人都要像。
- 挂不下的照实记进回执(`request.entities[].dropped` + `notes`),界面据此说「挂了哪几张、哪几张没挂上」。

## 先建主体再引用的模型(可灵)

描述符写了 `reference_subjects` 的模型,参考图不是「这次用几张图」,而是**先用 2～4 张图建一个主体**
(ai/providers/adapters/kuaishou/kling/elements)。这时每个资产是一个主体:它挑中的几张带上同一个
`subject`,适配器按它分组、每组建一个主体(名字仍按那几张图的内容哈希算,不另存映射表);
每组的第一张是正面图(可灵要求),凑不够 `min_reference_images` 张的资产不建主体、照实说。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.ai.providers import roles_supplied_via_url
from app.core.i18n import get_current_locale, t
from app.db.models import Entity
from app.domain.entities.catalog import FOCUS_ROLES, NEVER_ATTACHED, attach_order, parse_entity_ids
from app.domain.entities.library import EntityDomainError, effective_references
from app.domain.entities.shot_angles import ShotAngle
from app.domain.generation_catalog import prompt_mode

#: 一次生成最多点名几个资产。
MAX_MENTIONS = 8

REFERENCE_ROLE = "reference_image"
POSE_ROLE = "pose_reference"

#: 回执里的几种「为什么没挂」(界面按它说一句话,见前端 entityNote_*)。
NOTE_LIMIT = "limit"
NOTE_NO_ROLE = "no_reference_role"
NOTE_UNKNOWN = "unknown_limits"
NOTE_EXCLUSIVE = "exclusive"
NOTE_SUBJECT_TOO_FEW = "subject_too_few"
NOTE_PROMPT_SKIPPED = "prompt_skipped"
NOTE_POSE_ROLE = "pose_reference_unsupported"
NOTE_POSE_ANGLE = "pose_angle_required"
NOTE_POSE_ANGLE_MISSING = "pose_angle_missing"
#: 点名的那一套在这个资产里没有图(名字改了、图删了)。它只是一句提醒,不顶替「为什么没挂」。
NOTE_FOCUS_MISSING = "focus_missing"

#: 这次用引用资产的哪一套:`{资产 id: {用途: 名字}}`,用途是人物的 outfit / expression、场景的 mood(ADR 0058 §4)。
EntityFocus = dict[str, dict[str, str]]


class PoseUse(BaseModel):
    """姿势资产这一次怎么发(ADR 0091 §5)。**每个生成入口都交这同一样东西**:AI Studio、画板的生成格、工作流的
    「AI 生成素材」节点、智能体的 generate_image / generate_video —— 少一处,那一处 `@` 姿势就发不出去。
    接口和画板的表单直接收它(和场景的值类型一样,一个形状不抄第二份)。

    - `shot_angle`:这一镜的机位(词表见 shot_angles)。姿势参考**只发同机位的那张**;不给 = 一张都不发,
      回执写 `pose_angle_required`。从 3D 场景取参考时,没给就用那一镜标的机位(generation.operations)。
    - `as_reference`:用户明说「当普通参考图发」。模型不收姿势参考时由人决定降级,不由宿主悄悄改(ADR 0091 §5)。
    """

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    shot_angle: ShotAngle | None = None
    as_reference: bool = False

    @property
    def role(self) -> str:
        return REFERENCE_ROLE if self.as_reference else POSE_ROLE

    def record(self) -> dict[str, Any]:
        """生成记录(`request.pose`)里留的那一笔;都是缺省就不占字段。"""
        return self.model_dump(exclude_defaults=True)


#: 都是缺省的那一份(没 `@` 姿势、或没给机位)。冻结的值,当参数缺省用。
NO_POSE = PoseUse()


@dataclass
class _Mention:
    entity: Entity
    name: str
    descriptor: str
    #: 能挂的图(按挑图的先后)。
    images: list[str]
    #: 这张图是什么角度(给主体模型排正面图用)。
    roles: dict[str, str]
    #: 这次点名的那几套:`{用途: 名字}`(只收这种资产能点名的用途)。
    focus: dict[str, str] = field(default_factory=dict)
    attached: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Expansion:
    #: 点名的资产的提示词描述(`张三: 黑色短发`,一个资产一行),没有就是空串。它是**给模型的补充**,不改用户
    #: 写的那句 —— 生成漏斗把它记进请求的 `prompt_notes`,交给供应商时接在提示词后面(见 generation.operations)。
    note: str
    source_assets: list[dict[str, str]]
    #: 写进生成请求的回执:每个点名的资产挂了哪几张、哪几张没挂上、为什么。
    receipt: list[dict[str, Any]]


def _descriptor(parent: Entity | None, entity: Entity, focus: dict[str, str], locale: str) -> str:
    """给模型的那句描述:提示词描述(母体的 + 变体多出来的那句),再接关键词、配色、这次点名的那几套。

    关键词和配色变体有自己的就用自己的,没有就用母体的 —— 「张三 · 少年」可以换一套配色,也可以不管。
    """
    parts = ["，".join(part for part in ((parent.prompt if parent else ""), entity.prompt) if part.strip()).strip()]
    keywords = list(entity.keywords or []) or (list(parent.keywords or []) if parent else [])
    if keywords:
        parts.append(t("entityPrompt_keywords", locale, words=t("punct_listSep", locale).join(keywords)))
    palette = list(entity.palette or []) or (list(parent.palette or []) if parent else [])
    if palette:
        colors = ", ".join(f"{color['name']} {color['hex']}".strip() for color in palette)
        parts.append(t("entityPrompt_palette", locale, colors=colors))
    for role, label in focus.items():
        parts.append(t("entityPrompt_focus", locale, what=t(f"entityRole_{role}", locale), name=label))
    return t("entityPrompt_sep", locale).join(part for part in parts if part)


def _mention(db: Session, entity: Entity, focus: dict[str, str] | None = None) -> _Mention:
    """一个资产在生成里的样子。**变体继承母体的提示词描述**(ADR 0027 §1);参考图按角色(带名字的按角色 + 名字)合并:
    变体自己的同角色图覆盖母体,母体其余角度继续发送 —— 一张冬装图不该把母体的脸挤掉。

    `focus` 是这次点名的那几套(`{"outfit": "冬装"}`),只收这种资产能点名的用途(catalog.FOCUS_ROLES),
    别的键静静丢掉 —— 界面只会给出能点名的那几项,智能体写错一个键不该让整次生成失败。
    """
    parent = db.get(Entity, entity.parent_id) if entity.parent_id else None
    name = f"{parent.name} · {entity.name}" if parent is not None else entity.name
    focusable = FOCUS_ROLES.get(entity.kind, ())
    chosen = {
        role: str(label).strip() for role, label in (focus or {}).items() if role in focusable and str(label).strip()
    }
    refs = effective_references(db, entity)
    images = [(ref.asset_id, ref.role, ref.label) for ref, asset in refs if asset.kind == "image"]
    focused = [
        asset_id
        for role, label in chosen.items()
        for asset_id, ref_role, ref_label in images
        if ref_role == role and ref_label == label
    ]
    skipped = {*focusable, *NEVER_ATTACHED}
    rest = [(asset_id, role) for asset_id, role, _ in images if role not in skipped]
    mention = _Mention(
        entity=entity,
        name=name,
        descriptor=_descriptor(parent, entity, chosen, get_current_locale()),
        images=list(dict.fromkeys([*focused, *attach_order(entity.kind, rest)])),
        roles={asset_id: role for asset_id, role, _ in images},
        focus=chosen,
    )
    if any(not any(r == role and lab == label for _, r, lab in images) for role, label in chosen.items()):
        mention.notes.append(NOTE_FOCUS_MISSING)
    return mention


def generation_profile(db: Session, entity: Entity) -> tuple[str, str, list[str]]:
    """生成时这个资产长什么样:(显示名, 提示词描述, 按挑图先后排好的图片参考图)。和 `@资产` 同一份规矩 ——
    变体带着母体的描述、自己没图时用母体的图。工作流的「取资产」节点交出的就是它。"""
    mention = _mention(db, entity)
    return mention.name, mention.descriptor, list(mention.images)


def resolve_mentions(db: Session, workspace_id: str, entity_ids: list[str]) -> list[Entity]:
    """点名的资产必须都在这个工作区。别处的 id 当场拒 —— 不能借一次生成读到别的工作区的参考图。"""
    if len(entity_ids) > MAX_MENTIONS:
        raise EntityDomainError("entityErr_tooManyMentions", limit=MAX_MENTIONS)
    out: list[Entity] = []
    for entity_id in entity_ids:
        entity = db.get(Entity, entity_id)
        if entity is None or entity.workspace_id != workspace_id:
            raise EntityDomainError("entityErr_mentionGone", id=entity_id[:12])
        out.append(entity)
    return out


def _budget(
    capabilities: dict[str, Any] | None,
    source_assets: list[dict[str, str]],
    parameters: dict[str, Any],
    kind: str,
    role: str,
) -> tuple[int, str]:
    """这一次还能为这个角色挂几张,以及挂不了时的原因。参考图和姿势参考各有各的额度。"""
    if capabilities is None:
        return 0, NOTE_UNKNOWN
    if role not in (capabilities.get("parameter_keys") or ()):
        return 0, NOTE_POSE_ROLE if role == POSE_ROLE else NOTE_NO_ROLE
    cap = (capabilities.get("source_limits") or {}).get(role)
    if cap is None:
        return 0, NOTE_UNKNOWN
    via_url = roles_supplied_via_url(parameters, kind)
    used_roles = {str(entry.get("role") or "") for entry in source_assets}
    used_roles |= {role for role, count in via_url.items() if count}
    for group in capabilities.get("exclusive_source_groups") or []:
        # 已经挂上的角色落在另一组里,而这个角色不在那一组 —— 这两组不能混用(火山原话见 catalog)。
        if role not in group and used_roles & set(group):
            return 0, NOTE_EXCLUSIVE
    taken = sum(1 for entry in source_assets if entry.get("role") == role)
    taken += via_url.get(role, 0)
    return max(0, int(cap) - taken), NOTE_LIMIT


def _round_robin(mentions: list[_Mention], budget: int, skip: set[str]) -> None:
    """轮流挑:每个资产先挂一张,再各挂第二张……名额用完为止。已经在请求里的素材不再挂一次。"""
    queues = [[one for one in mention.images if one not in skip] for mention in mentions]
    taken = set(skip)
    while budget > 0 and any(queues):
        for mention, queue in zip(mentions, queues):
            while queue and queue[0] in taken:
                queue.pop(0)
            if budget <= 0 or not queue:
                continue
            asset_id = queue.pop(0)
            mention.attached.append(asset_id)
            taken.add(asset_id)
            budget -= 1


def attach_entities(
    db: Session,
    workspace_id: str,
    entity_ids: list[str],
    *,
    source_assets: list[dict[str, str]],
    parameters: dict[str, Any],
    kind: str,
    capabilities: dict[str, Any] | None,
    pose: PoseUse = NO_POSE,
    focus: EntityFocus | None = None,
) -> Expansion:
    """把点名的资产展开成提示词描述和参考素材。没点名就原样返回(回执为空)。

    `capabilities` 是这个模型的描述符;查不到时是 None —— 那就不挂任何参考图(不知道它收几张)。

    `pose`:姿势资产这一次怎么发(见 PoseUse)。姿势参考**只挂同机位的那一张**:没给机位、或这个姿势没有该机位的图,
    就不挂 —— 不拿正面图去冒充俯拍;用户明说当普通参考图发时,姿势和人物、道具一样按参考图挑。

    `focus`:`{资产 id: {用途: 名字}}`,这次用它的哪一套(服装、表情、氛围,见 `_mention`)。
    """
    ids = parse_entity_ids(entity_ids)
    if not ids:
        return Expansion(note="", source_assets=list(source_assets), receipt=[])
    focus = focus or {}
    mentions = [_mention(db, entity, focus.get(entity.id)) for entity in resolve_mentions(db, workspace_id, ids)]

    # 提示词描述。不收提示词的模型(放大、抠图)不拼 —— 拼了提交会被拒,照实记一笔。
    lines = [f"{mention.name}: {mention.descriptor}" for mention in mentions if mention.descriptor]
    if lines and capabilities is not None and prompt_mode(capabilities) == "none":
        for mention in mentions:
            if mention.descriptor:
                mention.notes.append(NOTE_PROMPT_SKIPPED)
        lines = []

    def role_of(mention: _Mention) -> str:
        return POSE_ROLE if mention.entity.kind == "pose" and pose.role == POSE_ROLE else REFERENCE_ROLE

    groups: dict[str, list[_Mention]] = {REFERENCE_ROLE: [], POSE_ROLE: []}
    for mention in mentions:
        groups[role_of(mention)].append(mention)
    budgets: dict[str, tuple[int, str]] = {
        role: _budget(capabilities, source_assets, parameters, kind, role)
        for role in (REFERENCE_ROLE, POSE_ROLE)
    }
    already = {str(entry.get("asset_id") or "") for entry in source_assets}
    added: list[dict[str, str]] = []

    # 主体模型(可灵)的建主体只适用于普通参考图;姿势参考不参与建主体。
    reference_group = groups[REFERENCE_ROLE]
    budget, _ = budgets[REFERENCE_ROLE]
    subjects = (capabilities or {}).get("reference_subjects") if budget else None
    if subjects:
        floor = int((capabilities or {}).get("min_reference_images") or 1)
        manual = sum(1 for entry in source_assets if entry.get("role") == REFERENCE_ROLE)
        room = int(subjects.get("max_subjects") or 1) - (1 if manual else 0)
        eligible: list[_Mention] = []
        for mention in reference_group:
            usable = [one for one in mention.images if one not in already]
            if 0 < len(usable) < floor:
                mention.notes.append(NOTE_SUBJECT_TOO_FEW)
            elif usable:
                eligible.append(mention)
        fits = max(0, min(room, budget // floor))
        _round_robin(eligible[:fits], budget, already)
        chosen = eligible[:fits]
    else:
        chosen = reference_group
        _round_robin(reference_group, budget, already)

    for mention in chosen:
        order = mention.attached
        if subjects:
            # 主体的第一张是正面图(可灵的 frontal_image);没有正面图就按原来的先后。
            order = sorted(order, key=lambda one: 0 if mention.roles.get(one) == "front" else 1)
        for asset_id in order:
            entry = {"asset_id": asset_id, "role": REFERENCE_ROLE}
            if subjects:
                entry["subject"] = mention.entity.id
            added.append(entry)

    pose_budget = budgets[POSE_ROLE][0]
    pose_mentions = groups[POSE_ROLE]
    if not pose.shot_angle:
        for mention in pose_mentions:
            if mention.images and not mention.notes:
                mention.notes.append(NOTE_POSE_ANGLE)
    else:
        #: 暂时把候选换成「这个机位的图」跑名额；跑完换回全量，回执才能列清哪些角度没发。
        original = {mention.entity.id: mention.images for mention in pose_mentions}
        for mention in pose_mentions:
            exact = [one for one in mention.images if mention.roles.get(one) == pose.shot_angle]
            mention.images = exact
            if not exact and original[mention.entity.id] and not mention.notes:
                mention.notes.append(NOTE_POSE_ANGLE_MISSING)
        _round_robin(pose_mentions, pose_budget, already)
        for mention in pose_mentions:
            mention.images = original[mention.entity.id]
    for mention in pose_mentions:
        added.extend({"asset_id": asset_id, "role": POSE_ROLE} for asset_id in mention.attached)

    #: 两个资产共用一张图时,它被前一个挂上了 —— 对后一个来说也不算「没挂上」。
    sent = already | {one for mention in mentions for one in mention.attached}
    receipt: list[dict[str, Any]] = []
    for mention in mentions:
        dropped = [one for one in mention.images if one not in sent]
        notes = list(mention.notes)
        if dropped and not [note for note in notes if note != NOTE_FOCUS_MISSING]:
            notes.append(budgets[role_of(mention)][1])
        receipt.append({
            "id": mention.entity.id,
            "name": mention.name,
            "kind": mention.entity.kind,
            "attached": list(mention.attached),
            "dropped": dropped,
            "notes": notes,
            "focus": dict(mention.focus),
        })
    return Expansion(note="\n".join(lines), source_assets=[*source_assets, *added], receipt=receipt)


__all__ = [
    "EntityFocus",
    "Expansion",
    "NO_POSE",
    "PoseUse",
    "MAX_MENTIONS",
    "attach_entities",
    "resolve_mentions",
]
