"""重新生成 `tests/external_tools.json`:外部应用能直接调的工具和它们的后果(见 test_external_tools_are_pinned)。

`python -m tests.freeze_external_tools`(在 backend/ 里跑)。

**它不是「让测试变绿」的按钮。** 快照变了就是外部宿主手里的东西变了:新放出去一个工具、收回一个,或者某个对外工具的档位变了。
先想清楚那意味着什么(该不该显式写 `audience="in_app"`),再跑它,并在提交信息里写清为什么。
"""

from __future__ import annotations

import json

from tests.test_external_tools_are_pinned import SNAPSHOT, external_tools


def main() -> None:
    SNAPSHOT.write_text(json.dumps(external_tools(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(SNAPSHOT)


if __name__ == "__main__":
    main()
