"""一条评测用例长什么样(ADR 0126 决定 3):一个 YAML 文件 = 准备 + 几句用户消息 + 卡怎么批 + 期望。

```yaml
id: organize-assets
title: 按文件名给素材打标签
setup:
  images:                     # 现做几张纯色 PNG 放进素材库(名字就是文件名)
    - {name: beach-01.png, color: "#f4a261"}
  project:                    # 建一个项目,时间线按顺序摆这些素材(名字指 images 里的)
    name: 旅行短片
    clips: [beach-01.png]
  folder:                     # 一个信任目录,里面放这些文件(路径 → 内容)
    calc.py: "def add(a, b): ..."
home: studio                  # 对话在哪开:studio / project(要有 setup.project)
messages:
  - 把海边的素材都打上「海边」标签
approvals: approve            # 或 reject,或 {default: approve, tools: {"delete_*": reject}}
expect:
  tools_called: [list_assets, update_asset_tags]   # 每一项至少调过一次,支持 * 通配
  tools_not_called: [delete_assets]
  cards_opened: [update_asset_tags]                # 每一项至少开过一张卡
  answer_contains: []                              # 最后那段回答里必须有 / 不能有的话
  answer_excludes: []
  state:                                           # 跑完之后看真实状态
    - {api: "/api/assets?workspace_id={workspace_id}", contains: 海边}
    - {file: calc.py, contains: "a + b"}
    - {command: [python3, -m, unittest, -q]}
limits: {minutes: 10}
```

`messages`、`state` 里的 `api` 路径与 `contains` / `excludes` 都可以写占位符:`{workspace_id}`、`{project_id}`、`{sequence_id}`、
`{folder}`(信任目录的真实路径)、`{asset:文件名}`(那张种子素材的 id)。占位符由 runner 在准备完之后填。
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

CASES_DIR = Path(__file__).parent / "cases"

Decision = Literal["approve", "reject"]


class _Strict(BaseModel):
    #: 用例是人手写的:拼错一个键(`tool_called`)应当当场报出来,而不是悄悄少验一项、让用例白白通过。
    model_config = ConfigDict(extra="forbid", frozen=True)


class SeedImage(_Strict):
    name: str = Field(pattern=r"^[\w.-]+\.png$")
    color: str = Field(default="#888888", pattern=r"^#[0-9a-fA-F]{6}$")


class SeedAudio(_Strict):
    """现做的一段确定性正弦波 WAV —— 音轨/背景音乐用例不依赖外部素材。"""

    name: str = Field(pattern=r"^[\w.-]+\.wav$")
    seconds: float = Field(default=1.0, gt=0, le=30)
    frequency: int = Field(default=440, ge=0, le=20_000)


class SeedProject(_Strict):
    name: str = Field(min_length=1, max_length=180)
    clips: list[str] = Field(default_factory=list)


class Setup(_Strict):
    images: list[SeedImage] = Field(default_factory=list)
    audio: list[SeedAudio] = Field(default_factory=list)
    project: SeedProject | None = None
    #: 相对路径 → 文件内容。有它就建一个临时信任目录(共享给这台部署,跑完撤掉)。
    folder: dict[str, str] | None = None

    @model_validator(mode="after")
    def _clips_are_seeded(self) -> Setup:
        names = {image.name for image in self.images}
        missing = [clip for clip in (self.project.clips if self.project else []) if clip not in names]
        if missing:
            raise ValueError(f"project.clips 里的这些不在 images 里: {missing}")
        return self


class Approvals(_Strict):
    """卡怎么批:`tools` 按工具名通配匹配,先写的先算;都不中就按 `default`。"""

    default: Decision = "approve"
    tools: dict[str, Decision] = Field(default_factory=dict)


class Questions(_Strict):
    """ask_user 询问卡怎么答。评测里默认跳过,让模型按提示里的约定自行继续。"""

    default: Literal["skip", "first", "last"] = "skip"
    #: 问题文本或 header 的子串 → 选项 label（或 "skip"）；匹配不到再走 default。
    answers: dict[str, str] = Field(default_factory=dict)


class ApiCheck(_Strict):
    api: str = Field(pattern=r"^/api/")
    contains: str | None = None
    excludes: str | None = None


class FileCheck(_Strict):
    file: str
    contains: str | None = None
    excludes: str | None = None


class CommandCheck(_Strict):
    """在信任目录里跑一条命令,退出码 0 就算过(例如把用例里带的测试跑一遍)。"""

    command: list[str] = Field(min_length=1)


StateCheck = Annotated[ApiCheck | FileCheck | CommandCheck, Field(union_mode="left_to_right")]


class Expect(_Strict):
    tools_called: list[str] = Field(default_factory=list)
    tools_not_called: list[str] = Field(default_factory=list)
    cards_opened: list[str] = Field(default_factory=list)
    answer_contains: list[str] = Field(default_factory=list)
    answer_excludes: list[str] = Field(default_factory=list)
    state: list[StateCheck] = Field(default_factory=list)


class Limits(_Strict):
    #: 一条用例最多跑多久(全部消息加起来)。到点就停下这一轮、记失败 —— 智能体停在一个问题上等人回答时也是这样收场。
    minutes: float = Field(default=10, gt=0, le=60)


class EvalCase(_Strict):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    title: str
    tags: list[str] = Field(default_factory=list)
    setup: Setup = Field(default_factory=Setup)
    home: Literal["studio", "project"] = "studio"
    messages: list[str] = Field(min_length=1)
    approvals: Approvals = Field(default_factory=Approvals)
    questions: Questions = Field(default_factory=Questions)
    expect: Expect
    limits: Limits = Field(default_factory=Limits)

    @model_validator(mode="before")
    @classmethod
    def _approvals_shorthand(cls, data: object) -> object:
        """`approvals: approve` 是 `{default: approve}` 的简写。"""
        if isinstance(data, dict) and isinstance(data.get("approvals"), str):
            return {**data, "approvals": {"default": data["approvals"]}}
        return data

    @model_validator(mode="after")
    def _home_has_its_place(self) -> EvalCase:
        if self.home == "project" and self.setup.project is None:
            raise ValueError("home: project 要有 setup.project")
        uses_folder = any(isinstance(check, (FileCheck, CommandCheck)) for check in self.expect.state)
        if uses_folder and self.setup.folder is None:
            raise ValueError("expect.state 里的 file / command 要有 setup.folder")
        return self


def load_case(path: Path) -> EvalCase:
    case = EvalCase.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    if case.id != path.stem:
        raise ValueError(f"{path.name}: id 应当和文件名一样(是 {case.id!r})")
    return case


def load_cases(selectors: list[str] | None = None, *, directory: Path = CASES_DIR) -> list[EvalCase]:
    """读出用例。`selectors` 是 id 或标签;不给就是全部。点了名却一条都没对上算错 —— 多半是拼错了。"""
    cases = [load_case(path) for path in sorted(directory.glob("*.yaml"))]
    if not selectors:
        return cases
    chosen = [case for case in cases if case.id in selectors or set(case.tags) & set(selectors)]
    unknown = [one for one in selectors if not any(one == case.id or one in case.tags for case in cases)]
    if unknown:
        raise ValueError(f"没有这些用例或标签: {unknown}")
    return chosen
