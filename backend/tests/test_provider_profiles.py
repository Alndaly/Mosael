from __future__ import annotations

from app.core.db import SessionLocal
from app.domain.providers.selection import resolve_connection
from tests.util import add_provider, fresh_client


def test_profile_crud_with_masked_keys() -> None:
    client = fresh_client()
    client.post("/api/workspaces", json={"name": "W"})

    created = client.post(
        "/api/settings/providers",
        json={
            "name": "我的 Kimi",
            "vendor": "moonshot",
            "config": {"api_key": "sk-kimi-1234"},
        },
    ).json()
    # Preset fills base_url + default model; key never serializes, only a hint.
    assert created["base_url"] == "https://api.moonshot.cn/v1"
    # 预设不再写死默认模型(核实过的名字也会随供应商下架失效,而模型目录是实时拉的),
    # 所以新建档案不再自动落一行模型 —— 用户在模型列表里从目录挑。
    models = client.get(f"/api/settings/providers/{created['id']}/models").json()
    assert not [row for row in models if row["configured"]]
    assert "api_key" not in created
    assert created["key_hint"] == "…1234"
    assert created["config"]["api_key"] == "…1234"
    assert created["config"]["base_url"] == "https://api.moonshot.cn/v1"

    second = client.post(
        "/api/settings/providers",
        json={
            "name": "备用 Kimi",
            "vendor": "moonshot",
            "config": {"api_key": "sk-kimi-5678"},
        },
    ).json()
    listed = client.get("/api/settings/providers").json()
    assert len(listed) == 2  # multiple profiles per vendor

    updated = client.patch(
        f"/api/settings/providers/{second['id']}", json={"enabled": False}
    ).json()
    assert updated["enabled"] is False

    assert client.delete(f"/api/settings/providers/{second['id']}").status_code == 204
    assert len(client.get("/api/settings/providers").json()) == 1


def test_resolution_reads_enabled_profiles() -> None:
    client = fresh_client()
    client.post("/api/workspaces", json={"name": "W"})

    client.post(
        "/api/settings/providers",
        json={
            "name": "主力 DashScope",
            "vendor": "alibaba",
            "config": {"api_key": "profile-key"},
        },
    )
    with SessionLocal() as db:
        from app.db.models import User

        me = db.query(User).order_by(User.created_at).first().id
        # 解析要说清「为谁」—— 建连接时填的那把钥匙是建它的人的。
        assert resolve_connection(db, "alibaba", user_id=me).name == "主力 DashScope"


def test_能力挂在模型行上而不是连接上() -> None:
    """此前能力是档案级覆盖,于是同一个端点只能二选一:要么对话要么生图 —— 用户被迫为同一把
    key 建两个档案。现在能力在模型行上,一条连接可以同时提供两者。"""
    client = fresh_client()
    client.post("/api/workspaces", json={"name": "W"})
    created = client.post(
        "/api/settings/providers",
        json={
            "name": "多能力端点",
            "vendor": "openai-compatible",
            "config": {
                "base_url": "http://127.0.0.1:1/v1",
                "api_key": "k",
                "default_model": "chat-m",
            },
        },
    ).json()

    client.post(
        f"/api/settings/providers/{created['id']}/models", json={"model_id": "image-m"}
    )
    client.patch(
        f"/api/settings/providers/{created['id']}/models/chat-m",
        json={"capability_ids": ["chat"]},
    )
    client.patch(
        f"/api/settings/providers/{created['id']}/models/image-m",
        json={"capability_ids": ["image"]},
    )

    chat = [
        row["model"]
        for row in client.get("/api/settings/capability-models/chat").json()
    ]
    image = [
        row["model"]
        for row in client.get("/api/settings/capability-models/image").json()
    ]
    assert "chat-m" in chat and "image-m" not in chat
    assert "image-m" in image and "chat-m" not in image

    # 连接对外的能力 = 它下面模型能力的并集
    profile = next(
        p
        for p in client.get("/api/settings/providers").json()
        if p["id"] == created["id"]
    )
    assert set(profile["capability_ids"]) == {"chat", "image"}


def test_后端直连能力列表不暴露只能由智能体使用的订阅模型() -> None:
    """画板/工作流走后端 HTTP Adapter；OAuth 订阅走 pi Adapter，没有可填写的 base_url。

    两者都叫 chat 不等于能走同一条执行通道。把订阅模型列进 direct 选择器，用户选中后
    必然得到“服务地址为空”或“只能给智能体用”，选择器本身就在承诺一个执行不了的选项。
    """
    client = fresh_client()
    with SessionLocal() as db:
        add_provider(
            db,
            name="Kimi Code",
            vendor="kimi-coding",
            base_url="",
            auth_type="oauth",
            oauth_credential={"access_token": "test"},
            model="k3",
            capability_ids=["chat"],
        )
        db.commit()

    assert [
        row["model"]
        for row in client.get("/api/settings/capability-models/chat").json()
    ] == ["k3"]
    assert (
        client.get("/api/settings/capability-models/chat?surface=direct").json() == []
    )


def test_自动化执行面同时提供直连与已登录的订阅模型() -> None:
    """画板/工作流的选择器不该关心底下走 direct 还是 gateway；它只列实际能自动执行的模型。"""
    client = fresh_client()
    with SessionLocal() as db:
        add_provider(
            db,
            name="Kimi Code",
            vendor="kimi-coding",
            base_url="",
            auth_type="oauth",
            oauth_credential={"access_token": "test"},
            model="k3",
            capability_ids=["chat"],
        )
        add_provider(
            db,
            name="本地模型",
            vendor="openai-compatible",
            base_url="http://127.0.0.1:11434/v1",
            api_key="",
            model="local-chat",
            capability_ids=["chat"],
        )
        db.commit()

    models = {
        row["model"]
        for row in client.get(
            "/api/settings/capability-models/chat?surface=automation"
        ).json()
    }
    assert models == {"k3", "local-chat"}


def test_vendor_presets_listed() -> None:
    client = fresh_client()
    presets = {
        item["vendor"]: item
        for item in client.get("/api/settings/provider-vendors").json()
    }
    assert "moonshot" in presets and "minimax" in presets
    # 预设不再写死默认模型:实测 deepseek 那个 "deepseek-chat" 在真实端点上根本不存在,
    # 而这种字符串没人会去复核。模型从供应商目录实时拉。
    assert not presets["minimax"].get("default_model")
    # 百炼是**一家五能力**,同一把 DashScope Key:对话与向量嵌入(compatible-mode)、
    # 图像(qwen-image)、视频(万相)、音乐与音效(Fun-Music / AudioGen)、语音(qwen-tts)。
    # 少写一样的代价是用户得为同一把 Key 再建一个档案 —— 早先只写 image 时就是这样。
    assert presets["alibaba"]["capability_ids"] == ["chat", "image", "video", "audio", "tts"]
    alibaba_fields = {field["key"]: field for field in presets["alibaba"]["fields"]}
    assert alibaba_fields["base_url"]["label"] == "百炼 API Endpoint"
    assert alibaba_fields["default_model"]["label"] == "初始模型(可选)"
    assert "不是默认模型" in alibaba_fields["default_model"]["hint"]
    # 火山方舟合成一家:同一把 Key 可做对话、图像(Seedream)和视频(Seedance)。
    # 拆成两个 vendor 是"一档案一能力"年代的产物,重构后只剩"同一把 Key 填两遍"的代价。
    assert presets["bytedance"]["capability_ids"] == ["chat", "image", "video"]
    # 语音合成并进 openai:openai-tts / openai-compatible-tts 两个 vendor 都退场了
    # (前者是"能力要分开"的产物,后者只为"填自定义 endpoint",而档案本来就有 base_url)。
    assert "tts" in presets["openai"]["capability_ids"]
    assert "openai-tts" not in presets and "openai-compatible-tts" not in presets
    # 预设不再写死默认模型:核实过一次的名字也会随供应商下架而失效,而模型目录是实时拉的。
    assert not presets["openai"].get("default_model")
    assert [field["key"] for field in presets["volcano-podcast"]["fields"]] == [
        "api_key",
        "appid",
    ]
    assert presets["volcano-podcast"]["fields"][0]["label"] == "Access Token"


def test_provider_defaults_require_matching_capability() -> None:
    client = fresh_client()
    client.post("/api/workspaces", json={"name": "W"})
    kimi = client.post(
        "/api/settings/providers",
        json={"name": "Kimi", "vendor": "moonshot", "config": {"api_key": "sk-kimi"}},
    ).json()
    assert kimi["capability_ids"] == ["chat"]

    assert (
        client.put(
            "/api/settings/provider-defaults/chat",
            json={"provider_profile_id": kimi["id"], "model": "moonshot-v1-8k"},
        ).status_code
        == 200
    )
    assert (
        client.put(
            "/api/settings/provider-defaults/image",
            json={"provider_profile_id": kimi["id"], "model": "qwen-image"},
        ).status_code
        == 422
    )

    openai_tts = client.post(
        "/api/settings/providers",
        json={
            "name": "OpenAI TTS",
            "vendor": "openai",
            "config": {"api_key": "sk-tts"},
        },
    ).json()
    #: 语音合成没有「按能力的默认模型」那一格(ADR 0087 §4):模型属于选定的那把嗓子(`VoiceRef.model`)。
    assert (
        client.put(
            "/api/settings/provider-defaults/tts",
            json={"provider_profile_id": openai_tts["id"], "model": "gpt-realtime-2.1-mini"},
        ).status_code
        == 404
    )


def test_create_profile_copies_credentials_server_side() -> None:
    """同一把 Key 配到另一能力的独立档案:copy_credentials_from 服务端复制,
    密钥不经前端往返;两个档案随后各自独立(改一个不动另一个)。"""
    client = fresh_client()
    client.post("/api/workspaces", json={"name": "W"})
    video = client.post(
        "/api/settings/providers",
        json={
            "name": "火山视频",
            "vendor": "bytedance",
            "config": {"api_key": "ark-secret-9876"},
        },
    ).json()

    image = client.post(
        "/api/settings/providers",
        json={
            "name": "火山生图",
            "vendor": "bytedance",
            "config": {},
            "copy_credentials_from": video["id"],
        },
    ).json()
    assert image["vendor"] == "bytedance"
    assert image["key_hint"] == "…9876"  # 密钥拷到了,响应仍只有打码提示
    assert image["base_url"] == "https://ark.cn-beijing.volces.com/api/v3"
    # 同上:不再自动落模型行。密钥拷贝这件事本身仍然成立,那才是这条用例要测的。
    image_models = client.get(f"/api/settings/providers/{image['id']}/models").json()
    assert not [row for row in image_models if row["configured"]]

    # 独立性:改视频档案的 key 不影响生图档案
    client.patch(
        f"/api/settings/providers/{video['id']}",
        json={"config": {"api_key": "ark-new-0000"}},
    )
    listed = {p["id"]: p for p in client.get("/api/settings/providers").json()}
    assert listed[video["id"]]["key_hint"] == "…0000"
    assert listed[image["id"]]["key_hint"] == "…9876"

    # 来源不存在 → 404;显式给了 key 则不复制
    assert (
        client.post(
            "/api/settings/providers",
            json={
                "name": "x",
                "vendor": "bytedance",
                "config": {},
                "copy_credentials_from": "nope",
            },
        ).status_code
        == 404
    )


def test_连接自己的必填字段没填_回422并说出是哪一项() -> None:
    """必填只管连接自己的字段(端点一类);密钥各人带各人的,不在建连接时强求。"""
    client = fresh_client()
    client.post("/api/workspaces", json={"name": "W"})

    missing = client.post(
        "/api/settings/providers",
        json={"name": "自建网关", "vendor": "openai-compatible", "config": {"api_key": "sk-x"}},
        headers={"Accept-Language": "zh-CN"},
    )
    assert missing.status_code == 422, missing.text
    assert missing.json()["detail"].startswith("缺少必要配置")
    assert client.get("/api/settings/providers").json() == []  # 没建出半条连接

    created = client.post(
        "/api/settings/providers",
        json={"name": "自建网关", "vendor": "openai-compatible", "config": {"base_url": "http://127.0.0.1:9/v1", "default_model": "m1"}},
    )
    assert created.status_code == 200, created.text
    cleared = client.patch(f"/api/settings/providers/{created.json()['id']}", json={"config": {"base_url": ""}})
    assert cleared.status_code == 422, cleared.text
