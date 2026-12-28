"""界面上缓存着、会因为一次操作而过期的那几种数据(ADR 0053)。

一次操作改了什么,由**做这件事的那一方**声明:任务做完按 `job_catalog.JobKind.affects`,需要确认的工具批完按
`confirmable.ConfirmableTool.writes`。两边用的是同一套词;前端在 `frontend/src/api/resourceKeys.ts` 里把每一种换成
自己的缓存键 —— 后端不知道 React Query,词在这里,键在那边。

加一种:在这里加一个词,再在前端那张表里给它缓存键(漏了,前端的类型检查和 resourceKeys.test.ts 都会红)。
"""

from __future__ import annotations

from typing import Literal, get_args

Resource = Literal[
    "assets", "sequences", "transcripts", "workflows", "publish_tasks", "generations", "boards", "entities", "voices",
    "projects", "notes", "skills", "scenes", "scheduled_tasks", "jobs", "plugins",
    #: 插件那边这台服务器上的模型文件(下载下来的、装上预览图的):改它的活不在这几个页面里发起,
    #: 所以「下完了」得让别处开着的模型库跟着刷新(JobKind.affects)。
    "models",
    #: 智能体对话本身(档位、授权):批了一张改对话设置的卡(「先计划」档的计划卡,ADR 0125 决定 6),界面上的档位要跟着变。
    "agent_sessions",
]

RESOURCES: tuple[str, ...] = get_args(Resource)

__all__ = ["RESOURCES", "Resource"]
