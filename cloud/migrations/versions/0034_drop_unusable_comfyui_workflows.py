"""去掉 ComfyUI 供应商配置里那些新规则下不能用、也没有通道在用的工作流(ADR 0116)。

工作流从此只有一个来源 —— 后台,保存时由适配器整份核对(`JobAdapter.check_config`)。老配置里留着几张早年种子写进去、
后来换了名字的副本,其中有的**不止一个成品输出节点**(一次任务会给用户两份文件),新规则下这份配置就存不回去了:
管理员改任何一项都会被拒。

只删同时满足两条的:成品输出节点不是恰好一个,且没有任何通道(启用与否)指向它。有通道在用的若也不合规,迁移直接失败,
让人先看清楚,而不是悄悄删掉一个在卖的模型背后的图。

规则在这里**冻结**一份,不 import 适配器:迁移是历史快照,不能随以后的代码变。

Revision ID: 0034
Revises: 0033
Create Date: 2026-12-03
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0034"
down_revision: str | None = "0033"
branch_labels = None
depends_on = None

#: 2026-12-03 时 `cloud.generation.comfyui.MEDIA_OUTPUT_TYPES` 的样子。
_MEDIA_OUTPUT_TYPES = frozenset({
    "SaveImage", "SaveImageAdvanced", "PreviewImage", "Image Save", "SaveImageWebsocket",
    "SaveVideo", "SaveWEBM", "SaveAnimatedWEBP", "SaveAnimatedPNG", "VHS_VideoCombine",
    "SaveAudio", "SaveAudioMP3", "SaveAudioOpus", "SaveAudioAdvanced", "PreviewAudio",
})

_providers = sa.table(
    "cloud_upstream_providers",
    sa.column("id", sa.String),
    sa.column("adapter", sa.String),
    sa.column("config", sa.JSON),
)
_channels = sa.table(
    "cloud_upstream_channels",
    sa.column("provider_id", sa.String),
    sa.column("upstream_model", sa.String),
)


def _outputs(workflow: object) -> int:
    graph = workflow.get("prompt") if isinstance(workflow, dict) else None
    if not isinstance(graph, dict):
        return 0
    return sum(1 for node in graph.values() if isinstance(node, dict) and node.get("class_type") in _MEDIA_OUTPUT_TYPES)


def upgrade() -> None:
    bind = op.get_bind()
    providers = bind.execute(
        sa.select(_providers.c.id, _providers.c.config).where(_providers.c.adapter == "comfyui")
    ).all()
    for provider_id, config in providers:
        workflows = (config or {}).get("workflows") if isinstance(config, dict) else None
        if not isinstance(workflows, dict):
            continue
        used = set(bind.execute(
            sa.select(_channels.c.upstream_model).where(_channels.c.provider_id == provider_id)
        ).scalars())
        unusable = {key for key, workflow in workflows.items() if _outputs(workflow) != 1}
        if unusable & used:
            raise RuntimeError(
                f"供应商 {provider_id} 有通道在用的工作流不止一个成品输出:{', '.join(sorted(unusable & used))};"
                "先在后台改好图或停掉通道再迁移"
            )
        if not unusable:
            continue
        kept = {key: workflow for key, workflow in workflows.items() if key not in unusable}
        bind.execute(
            _providers.update().where(_providers.c.id == provider_id).values(config={**config, "workflows": kept})
        )


def downgrade() -> None:
    #: 删掉的是不能用的副本;要找回从迁移前的备份里取。
    pass
