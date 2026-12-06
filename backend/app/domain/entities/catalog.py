"""资产的词表:几种资产、参考图的几种角度 / 用途、设定卡上的分组、授权声明的几种说法,以及每种资产的专有字段。

**词表在这里,名字在出口翻。** 角度的中英文名是文案 `entityRole_<角度>`(core/i18n),界面从
`GET /api/entities/catalog` 拿翻好的那一份,不另存一张表;生成时挑参考图的先后也写在这里,
界面上说「会先挂哪几张」读的是同一份顺序。
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from app.db.references import split_ids
from app.domain.consent import CONSENT_KINDS
from app.domain.entities.shot_angles import SHOT_ANGLES
from app.domain.voices.voice_ref import VoiceRef, VoiceRefInvalid

#: 几种资产。人物 / 场景 / 道具是「一个有名字的东西」(ADR 0027);姿势 / 服装是「能套在任何人物身上的参考」
#: (ADR 0091 §2):一个体态、一套衣服,张三能用,李四也能用。「风格」那一种先不做(ADR 0027「以后再议」)。
KINDS: tuple[str, ...] = ("character", "location", "prop", "pose", "costume")

#: 参考图的角度 / 用途,全部的。每一种资产用得上的是其中几种(ROLES_BY_KIND)。
ROLES: tuple[str, ...] = (
    "front",
    "side",
    "back",
    "turnaround",
    "design_sheet",
    "closeup",
    "full_body",
    "expression",
    "outfit",
    "wide",
    "reverse",
    "overhead",
    "three_quarter",
    "high_angle",
    "low_angle",
    "mood",
    "concept",
    "detail",
    "scene",
)

#: 每一种资产的参考图能标成什么,顺序就是界面上下拉里的顺序。**三种不是一个模板**:人物有全身、表情,
#: 道具没有;场景没有「正面 / 侧面 / 背面」,它的角度是机位 —— 全景、反打、俯视。
ROLES_BY_KIND: dict[str, tuple[str, ...]] = {
    "character": ("front", "three_quarter", "side", "back", "turnaround", "full_body", "closeup", "concept",
                  "expression", "outfit", "detail", "scene"),
    "location": ("design_sheet", "wide", "reverse", "overhead", "concept", "mood", "detail"),
    "prop": ("front", "three_quarter", "side", "back", "turnaround", "closeup", "concept", "detail", "scene"),
    #: 姿势的角度是**机位**:同一个体态从正面、斜侧、侧面、背面、俯拍、仰拍看(ADR 0091 §2,词表见 shot_angles)。
    "pose": (*SHOT_ANGLES, "detail"),
    "costume": ("front", "back", "side", "detail", "concept"),
}

#: 设定卡上的分组(ADR 0058 §2):每组包含哪几种角度 / 用途,第一种是往这一组里新添图时的缺省。
#: **分组不存库**,由角度推出来 —— 一张图属于哪组,看它的 role 落在哪一组里。每种资产的分组恰好把它的
#: ROLES_BY_KIND 分完,不重不漏(tests/test_entity_character_sheet.py 守着)。
SECTIONS_BY_KIND: dict[str, tuple[tuple[str, tuple[str, ...]], ...]] = {
    "character": (
        ("views", ("front", "three_quarter", "side", "back", "turnaround", "full_body", "closeup", "concept")),
        ("expressions", ("expression",)),
        ("outfits", ("outfit",)),
        ("details", ("detail",)),
        ("scenes", ("scene",)),
    ),
    "location": (
        ("views", ("design_sheet", "wide", "reverse", "overhead", "concept")),
        ("moods", ("mood",)),
        ("details", ("detail",)),
    ),
    "prop": (
        ("views", ("front", "three_quarter", "side", "back", "turnaround", "closeup", "concept")),
        ("details", ("detail",)),
        ("scenes", ("scene",)),
    ),
    "pose": (
        ("views", SHOT_ANGLES),
        ("details", ("detail",)),
    ),
    "costume": (
        ("views", ("front", "back", "side", "concept")),
        ("details", ("detail",)),
    ),
}

#: 多角度那一组里固定摆出来的几个格子(空着也画一个占位),其余角度的图排在它们后面。
VIEW_SLOTS: dict[str, tuple[str, ...]] = {
    "character": ("front", "three_quarter", "side", "back"),
    "location": ("wide", "reverse", "overhead"),
    "prop": ("front", "three_quarter", "side", "back"),
    "pose": SHOT_ANGLES,
    "costume": ("front", "back"),
}

#: 生成时可以点名「这次用哪一套」的用途(ADR 0058 §4):人物的造型、表情,场景的氛围。
#: 点名的那一套(同名的几张)先挂;没点名的不挂。姿势、服装、道具没有可点名的组。
FOCUS_ROLES: dict[str, tuple[str, ...]] = {
    "character": ("outfit", "expression"),
    "location": ("mood",),
    "prop": (),
    "pose": (),
    "costume": (),
}

#: 生成时**从不自动挂**的用途:场景参考说的是「在哪」,挂上会把背景带进成图。
NEVER_ATTACHED: tuple[str, ...] = ("scene",)


def section_of(kind: str, role: str) -> str:
    """一种角度在这种资产里落在哪一组。词表外的角度(不该出现)落进第一组。"""
    sections = SECTIONS_BY_KIND.get(kind, ())
    for section, roles in sections:
        if role in roles:
            return section
    return sections[0][0] if sections else ""

#: 生成时从参考图里挑的先后(ADR 0027 §3),按种类;其余按资产里排的顺序。
#:
#: **单张视图在前,拼版图在后**(ADR 0097 修订六):人物正面 > 侧面 > 背面 > 全身 > 三视图,道具同理,场景俯视 > 反打
#: > 细节 > 设计稿 > 全景 > 设定图。三视图、设计稿是一张图里排着几格,交给出图模型时它会把版式一起照搬,画出几宫格;
#: 同一张拼版图拆成的单张视图(entities.sheet_views)信息一样多,却没有版式可以照搬。全景设定图排在设计稿后面:
#: 单张全景会让模型照搬它的构图,白模的机位压不过它(修订四)。
ATTACH_PRIORITY: dict[str, tuple[str, ...]] = {
    "character": ("front", "side", "back", "three_quarter", "full_body", "turnaround"),
    "location": ("overhead", "reverse", "detail", "design_sheet", "wide", "concept"),
    "prop": ("front", "side", "back", "three_quarter", "turnaround"),
    "costume": ("front", "back"),
}

#: 场景的设计稿标成这个角度(和人物的三视图对应):整片 / 系列设定模板画的就是它,「取资产」按它认 ——
#: 老场景只有全景图时取出来为空,模板补画一张加进同一个资产里(ADR 0097 修订四)。
LOCATION_SHEET_ROLE = "design_sheet"

#: 新挂一张参考图、没说角度时按种类给的缺省:人物和道具先当正面,场景先当设定图。
DEFAULT_ROLE: dict[str, str] = {
    "character": "front", "location": "concept", "prop": "front", "pose": "front", "costume": "front",
}

#: 姿势的专有字段可以取的值:体位、人数(ADR 0091 §2)。名字是文案 `entityChoice_<字段>_<值>`。
ATTRIBUTE_CHOICES: dict[str, dict[str, tuple[str, ...]]] = {
    "pose": {
        "posture": ("standing", "sitting", "kneeling", "lying"),
        "people": ("single", "couple"),
    },
}

#: 一个资产最多挂几张参考图。参考图墙是一面墙,不是一个素材库;再多就该拆成变体。
MAX_REFERENCES = 60
MAX_TAGS = 20
MAX_TAG_CHARS = 40
MAX_NAME_CHARS = 160
MAX_TEXT_CHARS = 8000
#: 一张参考图在它那一组里的名字(「微笑」「冬装」「雨夜」)。
MAX_LABEL_CHARS = 40
#: 关键词:生成时作为一行注入,所以收得比标签紧。
MAX_KEYWORDS = 24
MAX_KEYWORD_CHARS = 40
#: 配色:一排色块,每块一个 hex 和可空的名字。
MAX_PALETTE = 12
MAX_PALETTE_NAME_CHARS = 24
#: `lost_references` 只留最近这么多条 —— 它是一句提示,不是审计日志。
MAX_LOST = 20

_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


class AttributeProblem(ValueError):
    """专有字段写得不对。`key` 是文案 key,`params` 是参数(由 library 转成领域错误)。"""

    def __init__(self, key: str, **params: object) -> None:
        super().__init__(key)
        self.key = key
        self.params = params


def _text(value: Any, field: str, limit: int) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise AttributeProblem("entityErr_attributeNotText", field=field)
    text = value.strip()
    if len(text) > limit:
        raise AttributeProblem("entityErr_attributeTooLong", field=field, limit=limit)
    return text


def _consent(value: Any, stored: Any, actor_id: str | None) -> dict[str, str] | None:
    """授权声明。**谁声明的、什么时候声明的由服务端记**,客户端只说选了哪一种。

    选的和已存的一样就原样留着(不因为重存一次表单就把声明时间刷新);换了一种就重新记一笔。
    """
    if value is None:
        return None
    kind = value.get("kind") if isinstance(value, dict) else value
    if kind in (None, ""):
        return None
    if kind not in CONSENT_KINDS:
        raise AttributeProblem("entityErr_consentKind", kinds=" / ".join(CONSENT_KINDS))
    if isinstance(stored, dict) and stored.get("kind") == kind and stored.get("declared_at"):
        return {"kind": kind, "declared_by": str(stored.get("declared_by") or ""), "declared_at": str(stored["declared_at"])}
    return {
        "kind": str(kind),
        "declared_by": actor_id or "",
        "declared_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
    }


def normalize_attributes(
    kind: str, raw: Any, stored: dict[str, Any] | None = None, *, actor_id: str | None = None
) -> dict[str, Any]:
    """一个资产的专有字段 → 存得下的形状。**只收这种资产有的那几项**,写错的键当场拒(不静默丢)。

    引用的东西(音色、3D 场景、3D 模型)在不在这个工作区,由 library 在落库前查,这里只管形状。
    """
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise AttributeProblem("entityErr_attributesNotObject")
    stored = stored or {}
    allowed = ATTRIBUTE_KEYS[kind]
    unknown = sorted(set(raw) - set(allowed))
    if unknown:
        raise AttributeProblem("entityErr_attributeUnknown", keys=", ".join(unknown), allowed=", ".join(allowed))
    out: dict[str, Any] = {}
    if kind == "character":
        # 音色是一个音色选择(`VoiceRef`,ADR 0087),和配音、智能体朗读同一个形状:本地克隆(配音库)只是其中一个引擎。
        # 空 / null = 没选。形状在这里查;嗓子在不在、属不属于那个引擎由 library 在落库前问音色目录。
        if raw.get("voice"):
            try:
                out["voice"] = VoiceRef.of(raw["voice"]).to_json()
            except VoiceRefInvalid as exc:
                raise AttributeProblem(exc.key, **exc.params) from exc
        color = _text(raw.get("blockout_color"), "blockout_color", 7)
        if color:
            if not _COLOR.match(color):
                raise AttributeProblem("entityErr_colorFormat")
            out["blockout_color"] = color.lower()
        real = raw.get("real_person")
        if real is not None and not isinstance(real, bool):
            raise AttributeProblem("entityErr_attributeNotBool", field="real_person")
        out["real_person"] = bool(real)
        consent = _consent(raw.get("consent"), stored.get("consent"), actor_id)
        if consent is not None:
            # 虚构人物声明「虚构」;真人的声明只能是本人或已获授权 —— 真人配「虚构」是自相矛盾。
            if out["real_person"] and consent["kind"] == "fictional":
                raise AttributeProblem("entityErr_realPersonNotFictional")
            if not out["real_person"] and consent["kind"] != "fictional":
                raise AttributeProblem("entityErr_fictionalConsent")
            out["consent"] = consent
    elif kind == "location":
        scene = _text(raw.get("scene_id"), "scene_id", 64)
        if scene:
            out["scene_id"] = scene
        time_of_day = _text(raw.get("time_of_day"), "time_of_day", 200)
        if time_of_day:
            out["time_of_day"] = time_of_day
    elif kind == "prop":
        model = _text(raw.get("model_asset_id"), "model_asset_id", 64)
        if model:
            out["model_asset_id"] = model
    for key, choices in ATTRIBUTE_CHOICES.get(kind, {}).items():
        value = _text(raw.get(key), key, 32)
        if not value:
            continue
        if value not in choices:
            raise AttributeProblem("entityErr_attributeChoice", field=key, allowed=" / ".join(choices))
        out[key] = value
    return out


#: 每种资产的专有字段(ADR 0027 §2)。
ATTRIBUTE_KEYS: dict[str, tuple[str, ...]] = {
    "character": ("voice", "blockout_color", "real_person", "consent"),
    "location": ("scene_id", "time_of_day"),
    "prop": ("model_asset_id",),
    "pose": ("posture", "people"),
    #: 服装没有专有字段:颜色、材质、版型写在提示词描述里,生成时随 `@服装` 拼进去。
    "costume": (),
}


def normalize_keywords(raw: Any) -> list[str]:
    """关键词 → 去空白、去重(不分大小写)保序的一串短词。超了个数或长度当场拒。"""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise AttributeProblem("entityErr_keywordsNotList")
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            raise AttributeProblem("entityErr_keywordsNotList")
        word = item.strip()
        if not word or word.casefold() in seen:
            continue
        if len(word) > MAX_KEYWORD_CHARS:
            raise AttributeProblem("entityErr_keywordTooLong", limit=MAX_KEYWORD_CHARS)
        seen.add(word.casefold())
        out.append(word)
    if len(out) > MAX_KEYWORDS:
        raise AttributeProblem("entityErr_tooManyKeywords", limit=MAX_KEYWORDS)
    return out


def normalize_palette(raw: Any) -> list[dict[str, str]]:
    """配色 → `[{hex: "#rrggbb", name}]`。hex 归一成小写,名字可空;同一个颜色只留第一块。"""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise AttributeProblem("entityErr_paletteNotList")
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            raise AttributeProblem("entityErr_paletteNotList")
        color = item.get("hex")
        if not isinstance(color, str) or not _COLOR.match(color.strip()):
            raise AttributeProblem("entityErr_paletteColorFormat")
        color = color.strip().lower()
        name = item.get("name") or ""
        if not isinstance(name, str):
            raise AttributeProblem("entityErr_paletteNotList")
        name = name.strip()
        if len(name) > MAX_PALETTE_NAME_CHARS:
            raise AttributeProblem("entityErr_paletteNameTooLong", limit=MAX_PALETTE_NAME_CHARS)
        if color in seen:
            continue
        seen.add(color)
        out.append({"hex": color, "name": name})
    if len(out) > MAX_PALETTE:
        raise AttributeProblem("entityErr_paletteTooLong", limit=MAX_PALETTE)
    return out


def usable_for_digital_human(attributes: dict[str, Any]) -> bool:
    """这个人物能不能用于数字人功能(ADR 0027 §4、数字人方案「合规」):真人要有本人或已获授权的声明。

    阶段 5 才有用它的功能;判据先写在这里,和授权声明同一处。
    """
    consent = attributes.get("consent") if isinstance(attributes.get("consent"), dict) else None
    if not attributes.get("real_person"):
        return True
    return bool(consent) and consent.get("kind") in ("self", "authorized")


def attach_order(kind: str, roles: list[tuple[str, str]]) -> list[str]:
    """`[(素材 id, 角度)]`(已按资产里的顺序排好)→ 生成时挑图的先后(按这种资产的 ATTACH_PRIORITY,其余照原顺序)。"""
    rank = {role: index for index, role in enumerate(ATTACH_PRIORITY.get(kind, ()))}
    ordered = sorted(enumerate(roles), key=lambda pair: (rank.get(pair[1][1], len(rank)), pair[0]))
    return [asset_id for _, (asset_id, _) in ordered]


def parse_entity_ids(value: Any) -> list[str]:
    """点名的资产:一串 id,或者逗号 / 换行分隔的一段字(工作流的模板字段插值之后就是这样)。去重保序。

    和引用表抽取工作流节点时同一条拆法(db/references.split_ids)—— 两处拆得不一样,「在哪里用过」就会漏。"""
    return split_ids(value)
