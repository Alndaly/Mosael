"""副本用哪个镜像(ADR 0126 决定 5):按项目挑一种,镜像名是部署设置(「管理 → 引擎 → 编码沙箱」)。

只分两种:有 `package.json` 的是 node 项目,其余按 python。用官方镜像 —— 「沙箱里有什么」应该是一个能看懂、
能复现的事实,而不是藏在本仓库特有的 Dockerfile 里(和 domain/sandbox 同一个理由)。换成自己烤的镜像
(带上 git、编译工具链、公司内网的源)在设置里改名字即可。
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal, get_args

from sqlalchemy.orm import Session

from app.domain import deployment
from app.domain.coding_sandbox.errors import CodingSandboxError

Kind = Literal["python", "node"]
KINDS: tuple[Kind, ...] = get_args(Kind)
#: 没设时用的镜像。slim 而不是 alpine:pip 上大多数带编译扩展的包只发 glibc 的 wheel。
DEFAULT_IMAGES: dict[Kind, str] = {"python": "python:3.14-slim", "node": "node:24-slim"}


def images(db: Session) -> dict[Kind, str]:
    """每种项目用的镜像:部署设置里改过的用改过的,没改的用缺省。"""
    chosen = deployment.coding_sandbox_images(db)
    return {kind: (chosen.get(kind) or "").strip() or DEFAULT_IMAGES[kind] for kind in KINDS}


def detect(source: Path) -> Kind:
    return "node" if (source / "package.json").is_file() else "python"


def choose(db: Session, source: Path, kind: str = "auto") -> str:
    """`kind` 是 auto 就按项目认;也可以点名 python / node(一个仓库里两样都有时)。"""
    if kind == "auto":
        return images(db)[detect(source)]
    if kind not in KINDS:
        raise CodingSandboxError("codingSandboxErr_unknownImageKind", kind=kind, kinds=", ".join(KINDS))
    return images(db)[kind]  # type: ignore[index]


def set_images(db: Session, chosen: dict[str, str]) -> dict[Kind, str]:
    """部署管理员改镜像名(调用方已判过是管理员)。和缺省一样的、空的都不存 —— 缺省以后换了,没改过的跟着换。"""
    unknown = sorted(set(chosen) - set(KINDS))
    if unknown:
        raise CodingSandboxError("codingSandboxErr_unknownImageKind", kind=", ".join(unknown), kinds=", ".join(KINDS))
    deployment.set_coding_sandbox_images(
        db, {kind: value for kind, value in chosen.items() if value.strip() and value.strip() != DEFAULT_IMAGES[kind]},  # type: ignore[index]
    )
    return images(db)
