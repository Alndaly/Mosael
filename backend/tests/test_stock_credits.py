"""网络素材署名清单(ADR 0117 §6):只收成片实际用到的、同一条只列一次。"""

from __future__ import annotations

from types import SimpleNamespace

from app.media.credits import stock_credits


def test_收网络素材作者来源与许可_去重() -> None:
    first = SimpleNamespace(id="a1", name="海边.mp4", media_info={"stock": {
        "provider": "pexels", "item_id": "42", "title": "Sea", "creator": "Ada",
        "creator_url": "https://pexels.com/@ada", "page_url": "https://pexels.com/video/42",
        "license": "Pexels License", "license_url": "https://pexels.com/license/",
    }})
    second = SimpleNamespace(id="a2", name="海边 2.mp4", media_info={"stock": {
        "provider": "pexels", "item_id": "42", "title": "Sea", "creator": "Ada",
        "page_url": "https://pexels.com/video/42", "license": "Pexels License",
    }})
    plain = SimpleNamespace(id="a3", name="自己的.mp4", media_info={})
    credits = stock_credits([first, second, plain])
    assert len(credits) == 1
    assert credits[0]["creator"] == "Ada"
    assert credits[0]["page_url"].startswith("https://pexels.com/")
    assert credits[0]["license"] == "Pexels License"
