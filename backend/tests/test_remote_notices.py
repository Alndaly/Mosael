"""通知详情(ADR 0121):封装格式跑 `contracts/push-seal-cases.json`(iOS `MosaelPushTests` 跑同一份),回复开头怎么截。"""

from __future__ import annotations

import base64
import json
import pathlib

import pytest
from cryptography.exceptions import InvalidTag

from app.core.noise import KeyPair
from app.domain.remote_access import notices, seal

CASES = json.loads((pathlib.Path(__file__).resolve().parents[2] / "contracts/push-seal-cases.json").read_text("utf-8"))["cases"]


def _raw(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


@pytest.mark.parametrize("case", CASES)
def test_封装契约__两头各算一次_DH_得到同一把钥匙__同样的_nonce_封出同一串(case) -> None:
    host_key = seal.seal_key(_raw(case["host_private"]), _raw(case["device_public"]))
    phone_key = seal.seal_key(_raw(case["device_private"]), _raw(case["host_public"]))
    assert host_key == phone_key == _raw(case["seal_key"])
    assert seal.seal(host_key, case["detail"], nonce=_raw(case["nonce"])) == case["sealed"]
    assert seal.open_sealed(phone_key, case["sealed"]) == case["detail"]


def test_封装__别的设备拆不开__一台设备一份() -> None:
    host, phone, other = KeyPair.generate(), KeyPair.generate(), KeyPair.generate()
    sealed = seal.seal_for_devices(host.private, {"phone": phone.public, "other": other.public}, {"v": 1})
    assert set(sealed) == {"phone", "other"}
    assert seal.open_sealed(seal.seal_key(phone.private, host.public), sealed["phone"]) == {"v": 1}
    with pytest.raises(InvalidTag):
        seal.open_sealed(seal.seal_key(other.private, host.public), sealed["phone"])


def test_封装__太长的不封_只发明文层() -> None:
    host, phone = KeyPair.generate(), KeyPair.generate()
    assert seal.seal_for_devices(host.private, {"phone": phone.public}, {"body": "字" * 2000}) == {}


def test_回复开头__去掉_Markdown_记号和代码块__太长带省略号() -> None:
    reply = "## 改好了\n\n- 把**配色**换成了[暖色调](https://x.y)\n- 标题字号加大\n\n```python\nprint(1)\n```\n看看 `海报.png`"
    assert notices.excerpt(reply, 140) == "改好了 把配色换成了暖色调 标题字号加大 看看 海报.png"
    assert notices.excerpt("长" * 200, 10) == "长" * 9 + "…"


def test_确认卡__没有开关的才带_decide__手机据此挂批准拒绝按钮() -> None:
    """ADR 0121 拍板 4:卡上有开关(`choices`)的要人看着拨，不能在通知上一按就替人选默认值。"""
    from app.core.db import SessionLocal
    from app.db.models import ToolConfirmation, Workspace
    from tests.util import fresh_client

    fresh_client()
    with SessionLocal() as db:
        workspace = Workspace(name="W")
        db.add(workspace)
        db.flush()
        plain = ToolConfirmation(workspace_id=workspace.id, tool="delete_assets", permission="delete", summary="删除 1 个素材")
        switches = ToolConfirmation(workspace_id=workspace.id, tool="create_skill", permission="create", summary="新建技能")
        decided = ToolConfirmation(workspace_id=workspace.id, tool="delete_assets", permission="delete", summary="删除",
                                   status="approved")
        db.add_all([plain, switches, decided])
        db.flush()

        assert notices.confirmation_detail(db, plain.id)["decide"] == {"workspace": workspace.id, "card": plain.id}
        assert "decide" not in notices.confirmation_detail(db, switches.id), "有开关的卡点开进对话里批"
        assert "decide" not in notices.confirmation_detail(db, decided.id), "已经定了的卡不再给按钮"
