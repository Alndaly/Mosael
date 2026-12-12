"""提交的 `cloud/openapi.json` 必须是 app 此刻的真实形状。

桌面反代和 iOS 都拿它当契约(见 `backend/tests/test_cloud_contract_reaches_every_client.py`);
如果它可以悄悄落后于路由,那两个客户端的对照就成了一纸空文。判据和
`scripts/export_openapi.py --check` 一模一样 —— 这里不复制它的逻辑,直接调它。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_openapi_快照跟得上路由() -> None:
    proc = subprocess.run(
        [sys.executable, "scripts/export_openapi.py", "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, (
        proc.stdout
        + proc.stderr
        + "\n(在 cloud/ 里跑 `python scripts/export_openapi.py`,再提交 cloud/openapi.json)"
    )
