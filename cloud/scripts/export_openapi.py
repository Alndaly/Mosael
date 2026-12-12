"""把 MosaelCloud 的接口描述写成 `cloud/openapi.json`。

这份快照是**跨服务契约的唯一起点**:桌面后端反代 Cloud、iOS 直连 Cloud,两边测试都拿它对照
(见 `backend/tests/test_cloud_contract_reaches_every_client.py`)。Cloud 改路由或方法时先在这里重新生成,
客户端的测试才会跟着指出哪一条对不上了。

    cd cloud && python scripts/export_openapi.py           # 生成
    cd cloud && python scripts/export_openapi.py --check   # 快照过期就退出 1(CI 用)

生成时会建一个真的 app —— FastAPI 的路由表就是描述本身,不另抄一份。数据目录用临时的:
启动那串迁移落在临时库上,不碰仓库里的 `cloud-data/`。
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

OPENAPI = ROOT / "openapi.json"


def build() -> dict:
    from cloud.app import create_app
    from cloud.config import CloudConfig
    from cloud.domain import device_tokens

    with tempfile.TemporaryDirectory() as data_dir:
        app = create_app(CloudConfig(data_dir=Path(data_dir)))
        spec = app.openapi()
    #: 客户端要照着抄的常量。它不是某条路由的入参上限(那个由 OpenAPI 的 maxLength 表达),
    #: 而是 domain 里判的长度,快照里只能靠扩展位带上:仍然是这一份说了算。
    spec["x-mosael"] = {"device_name_max": device_tokens.NAME_MAX}
    return spec


def render() -> str:
    return json.dumps(build(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main(argv: list[str]) -> int:
    text = render()
    if "--check" in argv:
        current = OPENAPI.read_text(encoding="utf-8") if OPENAPI.exists() else None
        if current == text:
            print("cloud/openapi.json 跟得上路由")
            return 0
        print(
            "cloud/openapi.json 过期了:在 cloud/ 里跑 `python scripts/export_openapi.py`,再提交它。",
            file=sys.stderr,
        )
        return 1
    OPENAPI.write_text(text, encoding="utf-8")
    print(f"写入 {OPENAPI.relative_to(ROOT.parent)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
