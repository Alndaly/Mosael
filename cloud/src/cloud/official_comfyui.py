"""官方 ComfyUI 工作流:随 Cloud 发布的音频 / 图片 / 视频任务,以及把它们补进上游通道的种子。

**图在 `official_comfyui/*.json` 里,清单在 `manifest.json` 里。** 这些不是 Mosael 本机工作台的
DAG(`app/domain/workflows`),而是 Cloud 的 ComfyUI 适配器直接提交给 `/prompt` 的 API 图:
节点路径(如 `105:104`)和绑定的写法见 `cloud/generation/comfyui_bindings.py`:绑定同时就是这张图的参数面 ——
桌面端能调哪几项、各收什么值,都由它推出来(ADR 0116)。清单顶层的 `choices` 是几张图共用的枚举表,加载时展开。

种子命令是幂等的:
- 供应商按 `--provider` / 名称 / `--base-url` 找已有的那一行,更新地址与 `workflows`,**不删**别的几段;
- 模型 ID 由 slug 确定性生成(同一份清单在哪个部署都是同一个 ID);
- 价格只在当前生效价与清单不一致时加一行(调价不覆盖旧价);
- 通道按「模型 + 供应商 + 上游模型名」对齐,重复跑不新增。
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from cloud.config import CloudConfig
from cloud.domain import catalog as catalog_domain
from cloud.generation import comfyui_bindings
from cloud.generation.validation import MAX_DURATION_SECONDS, MAX_IMAGES
from cloud.models import CloudGatewayModel, CloudUpstreamChannel, CloudUpstreamProvider, now

CATALOG_DIR = Path(__file__).with_name("official_comfyui")
MANIFEST = "manifest.json"
KINDS = {"audio", "image", "video"}
#: 官方工作流**只能有一个成品输出节点**。Cloud 的任务结果是一个 `artifact_ids` 列表,桌面端会把它当成
#: 这一条生成的多个结果;一张图里多放一个 `SaveImage` / `PreviewImage`,用户那边就会多出一份文件。
MEDIA_OUTPUT_TYPES = frozenset({
    "SaveImage", "SaveImageAdvanced", "PreviewImage", "Image Save", "SaveImageWebsocket",
    "SaveVideo", "SaveWEBM", "SaveAnimatedWEBP", "SaveAnimatedPNG", "VHS_VideoCombine",
    "SaveAudio", "SaveAudioMP3", "SaveAudioOpus", "SaveAudioAdvanced", "PreviewAudio",
})
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")
#: 模型 ID 的命名空间:同一份清单在 SQLite 测试库和生产 Postgres 里生成同一个 UUID。
MODEL_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "https://mosael.com/cloud/official-comfyui")


class SeedError(Exception):
    """清单或部署输入不成立;命令以 2 退出,不落半份配置。"""


@dataclass(frozen=True)
class OfficialWorkflow:
    key: str
    prompt: dict[str, object]
    bindings: dict[str, object]
    seconds: int | None

    def provider_entry(self) -> dict[str, object]:
        entry: dict[str, object] = {"prompt": self.prompt, "bindings": self.bindings}
        if self.seconds is not None:
            entry["seconds"] = self.seconds
        return entry


@dataclass(frozen=True)
class OfficialModel:
    slug: str
    label: str
    kind: str
    workflow: OfficialWorkflow
    capability: dict[str, object]
    price: dict[str, int]
    priority: int
    note: str

    @property
    def model_id(self) -> str:
        return str(uuid.uuid5(MODEL_NAMESPACE, self.slug))


@dataclass(frozen=True)
class Catalog:
    provider_note: str
    workflows: dict[str, OfficialWorkflow]
    models: tuple[OfficialModel, ...]


@dataclass(frozen=True)
class SeedReport:
    provider_id: str
    provider_created: bool
    models_created: int
    models_updated: int
    prices_added: int
    channels_added: int

    def summary(self) -> str:
        provider = "新建" if self.provider_created else "复用"
        return (
            f"ComfyUI 供应商 {self.provider_id}({provider});"
            f"模型 +{self.models_created} / 更新 {self.models_updated};"
            f"价格 +{self.prices_added};通道 +{self.channels_added}"
        )


def _require(mapping: dict[str, object], key: str, kind: type, *, what: str):
    value = mapping.get(key)
    if not isinstance(value, kind) or isinstance(value, bool):
        raise SeedError(f"{what}: `{key}` 类型不对")
    return value


def _expand_choices(bindings: dict[str, object], shared: dict[str, object], key: str) -> dict[str, object]:
    """`"choices": "<名字>"` → 清单顶层 `choices` 里那张表。存进供应商配置的绑定因此是自包含的,适配器不认识清单。"""
    expanded: dict[str, object] = {}
    for name, binding in bindings.items():
        if isinstance(binding, dict) and isinstance(binding.get("choices"), str):
            table = shared.get(binding["choices"])
            if not isinstance(table, dict):
                raise SeedError(f"workflow {key}: 清单顶层没有 choices「{binding['choices']}」")
            binding = {**binding, "choices": dict(table)}
        expanded[name] = binding
    return expanded


def _workflow(key: str, raw: object, base: Path, shared: dict[str, object]) -> OfficialWorkflow:
    if not isinstance(raw, dict):
        raise SeedError(f"workflow {key}: 必须是一个对象")
    filename = _require(raw, "file", str, what=f"workflow {key}")
    if Path(filename).name != filename or not filename.endswith(".json"):
        raise SeedError(f"workflow {key}: `file` 只能是当前目录里的 .json")
    path = base / filename
    try:
        prompt = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SeedError(f"workflow {key}: 读不了 {filename}: {exc}") from exc
    if not isinstance(prompt, dict) or not prompt:
        raise SeedError(f"workflow {key}: `{filename}` 不是非空的 API 图")
    if not all(isinstance(node, dict) and isinstance(node.get("class_type"), str)
               and isinstance(node.get("inputs"), dict) for node in prompt.values()):
        raise SeedError(f"workflow {key}: `{filename}` 的节点必须是 class_type + inputs")
    outputs = [
        (node_id, node["class_type"])
        for node_id, node in prompt.items()
        if node["class_type"] in MEDIA_OUTPUT_TYPES
    ]
    if len(outputs) != 1:
        names = "、".join(f"{node_id}:{kind}" for node_id, kind in outputs) or "没有"
        raise SeedError(
            f"workflow {key}: 必须恰好有一个媒体输出节点,用户那边才只收到一个文件;现在有 {len(outputs)} 个({names})"
        )
    bindings = _expand_choices(_require(raw, "bindings", dict, what=f"workflow {key}"), shared, key)
    try:
        parsed = comfyui_bindings.parse(bindings)
        parsed.check_graph(prompt)
    except comfyui_bindings.BindingError as exc:
        raise SeedError(f"workflow {key}: {exc}") from exc
    #: 参数面许诺的值网关必须收得下,否则桌面端选得出、网关却拒(ADR 0116)。
    for binding in parsed.items.values():
        cap = {"n": MAX_IMAGES, "duration_seconds": MAX_DURATION_SECONDS}.get(binding.key)
        if cap is not None and (binding.maximum is None or binding.maximum > cap):
            raise SeedError(f"workflow {key}: `{binding.key}` 必须声明 max,且不超过网关上限 {cap}")
    seconds = raw.get("seconds")
    if seconds is not None and (
        isinstance(seconds, bool) or not isinstance(seconds, int) or not 1 <= seconds <= 3600
    ):
        raise SeedError(f"workflow {key}: `seconds` 必须是 1–3600 的整数")
    return OfficialWorkflow(key=key, prompt=prompt, bindings=dict(bindings), seconds=seconds)


def load_catalog(directory: Path = CATALOG_DIR, manifest: str = MANIFEST) -> Catalog:
    """读并整份校验清单。**先校验后落库**:坏清单不会留下半个供应商。"""
    if Path(manifest).name != manifest or not manifest.endswith(".json"):
        raise SeedError("清单名只能是当前目录里的 .json")
    try:
        raw = json.loads((directory / manifest).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SeedError(f"读不了官方工作流清单: {exc}") from exc
    if not isinstance(raw, dict):
        raise SeedError("官方工作流清单必须是对象")
    provider = raw.get("provider")
    if not isinstance(provider, dict) or not isinstance(provider.get("note"), str):
        raise SeedError("清单缺少 provider.note")
    raw_workflows = raw.get("workflows")
    if not isinstance(raw_workflows, dict) or not raw_workflows:
        raise SeedError("清单没有 workflows")
    shared = raw.get("choices", {})
    if not isinstance(shared, dict):
        raise SeedError("清单顶层 choices 必须是对象")
    workflows = {
        key: _workflow(key, value, directory, shared)
        for key, value in raw_workflows.items()
        if isinstance(key, str) and key
    }
    raw_models = raw.get("models")
    if not isinstance(raw_models, list) or not raw_models:
        raise SeedError("清单没有 models")
    models: list[OfficialModel] = []
    seen: set[str] = set()
    for item in raw_models:
        if not isinstance(item, dict):
            raise SeedError("models 的每一项必须是对象")
        slug = item.get("slug")
        if not isinstance(slug, str) or not SLUG.fullmatch(slug):
            raise SeedError(f"model slug 不合法: {slug!r}")
        if slug in seen:
            raise SeedError(f"model slug 重复: {slug}")
        seen.add(slug)
        label = item.get("label")
        if not isinstance(label, str) or not label.strip():
            raise SeedError(f"model {slug}: label 不能为空")
        kind = item.get("kind")
        if kind not in KINDS:
            raise SeedError(f"model {slug}: kind 必须是 {', '.join(sorted(KINDS))}")
        workflow_key = item.get("workflow")
        workflow = workflows.get(workflow_key) if isinstance(workflow_key, str) else None
        if workflow is None:
            raise SeedError(f"model {slug}: 没有这个 workflow: {workflow_key!r}")
        capability = _require(item, "capability", dict, what=f"model {slug}")
        reservation = capability.get("reservation")
        if not isinstance(reservation, dict) or not reservation or not all(
            isinstance(unit, str) and isinstance(value, int) and not isinstance(value, bool) and value > 0
            for unit, value in reservation.items()
        ):
            raise SeedError(f"model {slug}: capability.reservation 必须是正整数的单位表")
        price = _require(item, "price", dict, what=f"model {slug}")
        if not price or not all(
            isinstance(unit, str) and isinstance(value, int) and not isinstance(value, bool) and value >= 0
            for unit, value in price.items()
        ):
            raise SeedError(f"model {slug}: price 必须是非负整数的单位表")
        missing = sorted(set(reservation) - set(price))
        if missing:
            raise SeedError(f"model {slug}: 价格缺少预占单位 {', '.join(missing)}")
        models.append(OfficialModel(
            slug=slug,
            label=label.strip(),
            kind=kind,
            workflow=workflow,
            capability={"kind": kind, **capability},
            price={str(unit): int(value) for unit, value in price.items()},
            priority=int(item.get("priority") or 0),
            note=str(item.get("note") or "")[:200],
        ))
    return Catalog(provider_note=provider["note"], workflows=workflows, models=tuple(models))


def _provider(db: Session, *, provider_id: str, name: str, base_url: str) -> CloudUpstreamProvider | None:
    if provider_id:
        provider = db.get(CloudUpstreamProvider, provider_id)
        if provider is None:
            raise SeedError(f"没有这个供应商: {provider_id}")
        return provider
    provider = db.scalars(
        select(CloudUpstreamProvider)
        .where(CloudUpstreamProvider.adapter == "comfyui", CloudUpstreamProvider.name == name)
        .order_by(CloudUpstreamProvider.created_at)
    ).first()
    if provider is None and base_url:
        provider = db.scalars(
            select(CloudUpstreamProvider)
            .where(CloudUpstreamProvider.adapter == "comfyui", CloudUpstreamProvider.base_url == base_url.rstrip("/"))
            .order_by(CloudUpstreamProvider.created_at)
        ).first()
    return provider


def seed(
    db: Session,
    config: CloudConfig,
    *,
    name: str = "ComfyUI",
    base_url: str = "",
    api_key: str = "",
    provider_id: str = "",
    manifest: str = MANIFEST,
) -> SeedReport:
    """把清单补进数据库。调用方负责事务提交;清单在读库之前已整份校验。"""
    catalog = load_catalog(manifest=manifest)
    provider = _provider(db, provider_id=provider_id, name=name, base_url=base_url)
    created = provider is None
    if provider is None:
        if not base_url:
            raise SeedError("还没有 ComfyUI 供应商;第一次运行要带 --base-url")
        if api_key and not config.channel_key:
            raise SeedError("要保存 API Key 就得先配置 CLOUD_CHANNEL_KEY")
        provider = catalog_domain.add_provider(
            db,
            config,
            name=name,
            base_url=base_url,
            api_key=api_key,
            note=catalog.provider_note,
            adapter="comfyui",
            adapter_config={"workflows": {}},
        )
    else:
        if api_key:
            if not config.channel_key:
                raise SeedError("要保存 API Key 就得先配置 CLOUD_CHANNEL_KEY")
            catalog_domain.replace_provider_key(db, config, provider, api_key)
        if base_url:
            provider.base_url = base_url.rstrip("/")
        provider.name = name
        provider.adapter = "comfyui"
        provider.enabled = True
        if not provider.note:
            provider.note = catalog.provider_note

    workflows = dict((provider.config or {}).get("workflows") or {})
    for workflow in catalog.workflows.values():
        workflows[workflow.key] = workflow.provider_entry()
    provider.config = {**(provider.config or {}), "workflows": workflows}
    db.flush()

    models_created = models_updated = prices_added = channels_added = 0
    for entry in catalog.models:
        existed = db.get(CloudGatewayModel, entry.model_id) is not None
        catalog_domain.upsert_model(
            db,
            model_id=entry.model_id,
            label=entry.label,
            interaction="job",
            capability=dict(entry.capability),
            enabled=True,
            sort_order=0,
        )
        models_updated += int(existed)
        models_created += int(not existed)

        current = catalog_domain.current_price(db, entry.model_id, at=now())
        if current is None or catalog_domain.price_components(db, current.id) != entry.price:
            catalog_domain.add_price_components(
                db, model_id=entry.model_id, components=entry.price, effective_from=now()
            )
            prices_added += 1

        channel = db.scalar(
            select(CloudUpstreamChannel).where(
                CloudUpstreamChannel.model_id == entry.model_id,
                CloudUpstreamChannel.provider_id == provider.id,
                CloudUpstreamChannel.upstream_model == entry.workflow.key,
            )
        )
        if channel is None:
            channel = catalog_domain.add_channel(
                db,
                model_id=entry.model_id,
                provider_id=provider.id,
                upstream_model=entry.workflow.key,
                priority=entry.priority,
                note=entry.note,
            )
            channels_added += 1
        else:
            channel.priority = entry.priority
            channel.note = entry.note
            channel.enabled = True
        db.flush()

    return SeedReport(
        provider_id=provider.id,
        provider_created=created,
        models_created=models_created,
        models_updated=models_updated,
        prices_added=prices_added,
        channels_added=channels_added,
    )
