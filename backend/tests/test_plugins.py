"""插件体系:包 → 实例 → 能力。

设计与取舍见 docs/PLUGIN_ARCHITECTURE.md 与 docs/adr/0005-*。这些测试钉住的是那份设计里
最容易被改回去的几条:能力默认不暴露、名字跟着配置走、配置与凭据分开、隔离边界不变。
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from app.core.config import settings
from app.core.db import SessionLocal
from app.domain.plugins import install as installer
from tests.util import fresh_client


def _first_user_id(db) -> str:
    """扫描的是**某个人** —— 自动建的默认接入归他(接入归人,见 db.models.PluginInstance)。"""
    from app.db.models import User

    me = db.query(User).order_by(User.created_at).first()
    return me.id if me is not None else ""


def plugins_root() -> Path:
    """真实的插件目录(测试数据目录下,fresh_client 保证它是一次性的)。

    **不能用 tmp_path 顶替**:卸载走的是路由,而路由读的是 settings.plugins_dir。两边不一致
    的话,「不在插件目录里的路径不跑 rmtree」那道闸会在每个用例上误触发,于是测试全绿而它测的
    东西一次都没发生。
    """
    return settings.plugins_dir


ENV_ENTRY = """
import json, os, sys
req = json.loads(sys.stdin.read())
text = str(req["input"].get("text", ""))
json.dump({"ok": True, "output": {
    "loud": text.upper(), "length": len(text), "env": dict(os.environ), "echo": req["input"],
}}, sys.stdout)
"""

#: 无配置无凭据的包 —— 装上就能用,应该自动得到一个默认实例。
SIMPLE = {
    "id": "dev.simple",
    "name": "简单工具",
    "version": "1.0.0",
    "runtime": {"kind": "process", "entry": "main.py"},
    "tools": {
        "expose": "all",
        "declare": [
            {
                "name": "shout",
                "description": "把文本变大写。",
                #: 只读不再自动免卡(ADR 0124):免卡要自己声明。
                "effects": "none",
                "read_only": True,
                "input_schema": {
                    "type": "object",
                    "properties": {"text": {"type": "string", "description": "要处理的文本"}},
                    "required": ["text"],
                },
            }
        ],
    },
}

#: 有配置 + 凭据的包,而且允许接多次 —— TikHub 那一类。
KEYED = {
    "id": "dev.keyed",
    "name": "多端点服务",
    "version": "1.0.0",
    "runtime": {"kind": "process", "entry": "main.py"},
    "permissions": ["network:demo"],
    "instance": {
        "multiple": True,
        "name_template": "多端点服务 · {platform:label}",
        "config": [
            {
                "key": "platform",
                "label": "平台",
                "type": "enum",
                "required": True,
                "options": [
                    {"value": "bilibili", "label": "哔哩哔哩"},
                    {"value": "douyin", "label": "抖音"},
                ],
            }
        ],
        "credentials": [{"key": "api_key", "label": "API Key"}],
    },
    "tools": {
        "recommended": ["shout"],
        "declare": [
            {"name": "shout", "description": "大写。", "effects": "none", "read_only": True,
             "input_schema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}},
            {"name": "noisy", "description": "另一个工具。",
             "input_schema": {"type": "object", "properties": {}}},
        ],
    },
}


def install(*manifests: dict, entry: str = ENV_ENTRY):
    """建库 + 登录 + 把这些包写进插件目录并扫描。"""
    client = fresh_client()
    client.post("/api/workspaces", json={"name": "W"})  # 插件的管理端点要求实例管理员
    shutil.rmtree(plugins_root(), ignore_errors=True)
    for manifest in manifests:
        directory = plugins_root() / manifest["id"].rsplit(".", 1)[-1]
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "mosael.plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
        (directory / "main.py").write_text(entry, encoding="utf-8")
    with SessionLocal() as db:
        # 扫描的是**某个人** —— 自动建的默认接入归他(接入归人,见 db.models.PluginInstance)。
        from app.db.models import User

        me = db.query(User).order_by(User.created_at).first()
        installer.sync(db, plugins_root(), owner_user_id=me.id if me else "")
    return client


def packages(client) -> dict[str, dict]:
    return {item["id"]: item for item in client.get("/api/plugins").json()}


# --- 包与实例 -----------------------------------------------------------

def test_通用文件名被改成规范名() -> None:
    """`plugin.json` 是个谁都在用的通用名。扫描时改成规范名 —— 一个目录一份清单,一个名字。"""
    client = fresh_client()
    client.post("/api/workspaces", json={"name": "W"})
    shutil.rmtree(plugins_root(), ignore_errors=True)
    directory = plugins_root() / "generic-name"
    directory.mkdir(parents=True)
    (directory / "plugin.json").write_text(json.dumps(LEGACY), encoding="utf-8")
    (directory / "main.py").write_text(ENV_ENTRY, encoding="utf-8")
    with SessionLocal() as db:
        installer.sync(db, plugins_root(), owner_user_id=_first_user_id(db))

    assert (directory / "mosael.plugin.json").exists()
    assert not (directory / "plugin.json").exists()
    assert "dev.legacy" in packages(client)


def test_无配置的包装上就自动有一个默认连接() -> None:
    """text-toolkit 这种装上就能用的东西,不该逼用户先去"新建一个连接"。"""
    client = install(SIMPLE)
    package = packages(client)["dev.simple"]
    assert package["multiple"] is False
    assert [i["name"] for i in package["instances"]] == ["简单工具"]
    assert package["instances"][0]["enabled"] is False  # 装上不等于启用


def test_有配置的包不自动建连接_建了名字跟着配置走() -> None:
    """回归:此前包名是常量而平台是配置,用户配了 bilibili、面板上仍然写着「抖音」。
    名字跟不上身份,比没有名字更坏。"""
    client = install(KEYED)
    assert packages(client)["dev.keyed"]["instances"] == []

    created = client.post("/api/plugins/dev.keyed/instances", json={"config": {"platform": "bilibili"}}).json()
    assert created["name"] == "多端点服务 · 哔哩哔哩"

    # 改配置,名字跟着改。
    updated = client.patch(
        f"/api/plugins/instances/{created['id']}", json={"config": {"platform": "douyin"}}
    ).json()
    assert updated["name"] == "多端点服务 · 抖音"


def test_用户改过的名字不会被配置覆盖回去() -> None:
    client = install(KEYED)
    created = client.post("/api/plugins/dev.keyed/instances", json={"config": {"platform": "bilibili"}}).json()
    client.patch(f"/api/plugins/instances/{created['id']}", json={"name": "我的B站号"})
    updated = client.patch(
        f"/api/plugins/instances/{created['id']}", json={"config": {"platform": "douyin"}}
    ).json()
    assert updated["name"] == "我的B站号"


def test_一个包可以接多次_各有各的凭据() -> None:
    """要同时用 bilibili 和 douyin,以前得把目录复制一份、手改 id —— 于是同一个包变成两份
    各自升级的副本。"""
    client = install(KEYED)
    a = client.post("/api/plugins/dev.keyed/instances", json={"config": {"platform": "bilibili"}}).json()
    b = client.post("/api/plugins/dev.keyed/instances", json={"config": {"platform": "douyin"}}).json()
    assert a["id"] != b["id"]
    assert len(packages(client)["dev.keyed"]["instances"]) == 2

    client.patch(f"/api/plugins/instances/{a['id']}/credentials", json={"values": {"api_key": "key-a"}})
    client.patch(f"/api/plugins/instances/{b['id']}/credentials", json={"values": {"api_key": "key-b"}})
    for instance_id, expected in ((a["id"], "key-a"), (b["id"], "key-b")):
        client.patch(f"/api/plugins/instances/{instance_id}/permissions", json={"grants": {"network:demo": True}})
        client.patch(f"/api/plugins/instances/{instance_id}", json={"enabled": True})
        out = client.post(
            f"/api/plugins/instances/{instance_id}/tools/shout/invoke", json={"input": {"text": "hi"}}
        ).json()
        assert out["output"]["env"]["API_KEY"] == expected


def test_只能有一个连接的包拒绝第二个() -> None:
    client = install(SIMPLE)
    res = client.post("/api/plugins/dev.simple/instances", json={})
    assert res.status_code == 422 and "只能有一个" in res.json()["detail"]


# --- 配置 / 凭据 ---------------------------------------------------------

def test_配置有类型有选项_凭据才是密码框() -> None:
    """`platform` 本质是个枚举,以前和 API Key 挤在同一张表、同一个密码框旁边 ——
    没有选项、没有校验,改了也不会改名字。"""
    client = install(KEYED)
    package = packages(client)["dev.keyed"]
    config_field = package["config_fields"][0]
    assert config_field["type"] == "enum" and config_field["secret"] is False
    assert [o["label"] for o in config_field["options"]] == ["哔哩哔哩", "抖音"]
    assert package["credential_fields"][0]["secret"] is True


def test_枚举收到不认识的值退回空_而不是静默连到不存在的端点() -> None:
    client = install(KEYED)
    created = client.post("/api/plugins/dev.keyed/instances", json={"config": {"platform": "weibo"}}).json()
    assert created["config"]["platform"] == ""
    enabled = client.patch(f"/api/plugins/instances/{created['id']}", json={"enabled": True}).json()
    assert "缺少配置" in enabled["blocked_reason"]


def test_密文凭据回显是掩码_原样提交不覆盖() -> None:
    from app.domain.plugins.instances import MASK

    client = install(KEYED)
    created = client.post("/api/plugins/dev.keyed/instances", json={"config": {"platform": "bilibili"}}).json()
    client.patch(f"/api/plugins/instances/{created['id']}/credentials", json={"values": {"api_key": "k-123"}})

    listed = client.get(f"/api/plugins/instances/{created['id']}/credentials").json()
    assert listed[0]["value"] == MASK and listed[0]["filled"] is True

    # 掩码原样回传 = 这项没改。用户改别的字段时不该把 key 洗成一串星号。
    client.patch(f"/api/plugins/instances/{created['id']}/credentials", json={"values": {"api_key": MASK}})
    client.patch(f"/api/plugins/instances/{created['id']}/permissions", json={"grants": {"network:demo": True}})
    client.patch(f"/api/plugins/instances/{created['id']}", json={"enabled": True})
    out = client.post(
        f"/api/plugins/instances/{created['id']}/tools/shout/invoke", json={"input": {"text": "x"}}
    ).json()
    assert out["output"]["env"]["API_KEY"] == "k-123"


def test_未声明的键被拒绝() -> None:
    """声明先行:这两张表不是人人可写的通用键值库。"""
    client = install(KEYED)
    created = client.post("/api/plugins/dev.keyed/instances", json={}).json()
    assert client.patch(
        f"/api/plugins/instances/{created['id']}/credentials", json={"values": {"OTHER": "x"}}
    ).status_code == 422
    assert client.patch(
        f"/api/plugins/instances/{created['id']}", json={"config": {"other": "x"}}
    ).status_code == 422


def test_插件只拿到自己的凭据_拿不到应用的(monkeypatch) -> None:
    """隔离边界。插件运行时不透传应用凭据是这套设计的地基 —— 否则"插件绕不过确认卡"
    这句话就不成立了。"""
    monkeypatch.setenv("OPENAI_API_KEY", "应用自己的密钥-不该出现在插件里")
    client = install(SIMPLE)
    instance = packages(client)["dev.simple"]["instances"][0]
    client.patch(f"/api/plugins/instances/{instance['id']}", json={"enabled": True})
    env = client.post(
        f"/api/plugins/instances/{instance['id']}/tools/shout/invoke", json={"input": {"text": "hi"}}
    ).json()["output"]["env"]
    assert "OPENAI_API_KEY" not in env
    # 我们**主动**给的就这几个;别的都是操作系统塞进子进程的(macOS 的
    # __CF_USER_TEXT_ENCODING 之类),不是我们透传的应用状态。
    assert set(env) & {"PATH", "HOME", "LANG", "MOSAEL_PLUGIN"} == {"PATH", "HOME", "LANG", "MOSAEL_PLUGIN"}
    assert not any(key.endswith("_API_KEY") or key.endswith("_TOKEN") for key in env)


# --- 能力开关 -----------------------------------------------------------

def test_能力默认不暴露_只开_manifest_推荐的() -> None:
    """一个 MCP 端点报几十个工具(TikHub 的 bilibili 报了 41 个)。全量涌进节点面板和智能体
    工具表,面板要人从四十行里找一行,而要人挑出该关的三十七个没有人会做。"""
    client = install(KEYED)
    created = client.post("/api/plugins/dev.keyed/instances", json={"config": {"platform": "bilibili"}}).json()
    client.patch(f"/api/plugins/instances/{created['id']}/credentials", json={"values": {"api_key": "k"}})
    client.patch(f"/api/plugins/instances/{created['id']}/permissions", json={"grants": {"network:demo": True}})
    enabled = client.patch(f"/api/plugins/instances/{created['id']}", json={"enabled": True}).json()

    assert {t["name"]: t["exposed"] for t in enabled["tools"]} == {"shout": True, "noisy": False}
    assert [t["name"] for t in client.get("/api/plugins/tools").json()] == ["shout"]


def test_expose_all_的包全开() -> None:
    """工具本来就少的包,让用户逐个勾是无谓的仪式。"""
    client = install(SIMPLE)
    instance = packages(client)["dev.simple"]["instances"][0]
    client.patch(f"/api/plugins/instances/{instance['id']}", json={"enabled": True})
    assert [t["name"] for t in client.get("/api/plugins/tools").json()] == ["shout"]


def test_插件工具的展示名和调用名各司其职() -> None:
    """name 是稳定协议，label 才是节点面板里给人看的名字。

    **名字从不取自说明**(见 manifest.tool_label):说明是一整句、常带 markdown,拿它当名字,
    菜单上就是一行「把桶里的一个对象拉回素材库。**交回的是地…」,底下的说明行再念一遍。
    没写名字的工具退到人性化的调用名;写了的(`label`,可以按语言分)用它。
    """
    client = install(SIMPLE)
    instance = packages(client)["dev.simple"]["instances"][0]
    client.patch(f"/api/plugins/instances/{instance['id']}", json={"enabled": True})

    tool = client.get("/api/plugins/tools").json()[0]
    assert tool["name"] == "shout"
    assert tool["label"] == "Shout", "没写名字就用调用名,不拿说明「把文本变大写。」顶替"

    labelled = {**SIMPLE, "tools": {**SIMPLE["tools"], "declare": [
        {**SIMPLE["tools"]["declare"][0], "label": {"zh": "把文本变大写", "en": "Shout"}},
    ]}}
    client = install(labelled)
    instance = packages(client)["dev.simple"]["instances"][0]
    client.patch(f"/api/plugins/instances/{instance['id']}", json={"enabled": True})
    tool = client.get("/api/plugins/tools").json()[0]
    assert tool["label"] == "把文本变大写"

    node = next(
        item
        for item in client.get("/api/workflows/node-types").json()
        if item["type"] == "plugin.dev.simple.shout"
    )
    assert node["label"] == "把文本变大写"
    assert node["tool_name"] == "shout"
    assert node["plugin_name"] == "简单工具"


def test_能力开关可以逐个改() -> None:
    client = install(KEYED)
    created = client.post("/api/plugins/dev.keyed/instances", json={"config": {"platform": "bilibili"}}).json()
    client.patch(f"/api/plugins/instances/{created['id']}/credentials", json={"values": {"api_key": "k"}})
    client.patch(f"/api/plugins/instances/{created['id']}/permissions", json={"grants": {"network:demo": True}})
    client.patch(f"/api/plugins/instances/{created['id']}", json={"enabled": True})

    client.patch(
        f"/api/plugins/instances/{created['id']}/capabilities", json={"tools": {"noisy": True, "shout": False}}
    )
    assert [t["name"] for t in client.get("/api/plugins/tools").json()] == ["noisy"]


def test_收起的连接那一行显示哪一项配置_按名字模板里引用的那一项() -> None:
    """插件页的连接能收起(一行看清这个连接是什么):那一行除了名字,还摆一项最能代表它的配置 ——
    名字模板里引用的第一个配置项(TikHub 的平台、ComfyUI 的服务器地址);没写模板就是第一个必填的文本配置项;都没有就不摆。"""
    client = install(KEYED, SIMPLE)
    listed = packages(client)
    assert listed["dev.keyed"]["summary_field"] == "platform"
    assert listed["dev.simple"]["summary_field"] == ""


def test_插件升级后多要了权限_连接停用并说清楚多要了哪几项_授予后恢复() -> None:
    """升级后清单多声明了权限:已有的连接停用(这是有意的 —— 多出来的权限要人点头),但要说清楚为什么停、
    多要了哪几项、点哪里恢复;之前授予的那一项照旧算数,不用重授。"""
    client = install(KEYED)
    created = client.post("/api/plugins/dev.keyed/instances", json={"config": {"platform": "bilibili"}}).json()
    client.patch(f"/api/plugins/instances/{created['id']}/credentials", json={"values": {"api_key": "k"}})
    client.patch(f"/api/plugins/instances/{created['id']}/permissions", json={"grants": {"network:demo": True}})
    client.patch(f"/api/plugins/instances/{created['id']}", json={"enabled": True})
    assert packages(client)["dev.keyed"]["instances"][0]["blocked_reason"] == ""

    upgraded = {**KEYED, "version": "1.1.0", "permissions": ["network:demo", "network:extra", "filesystem:write"]}
    (plugins_root() / "keyed" / "mosael.plugin.json").write_text(json.dumps(upgraded), encoding="utf-8")
    assert client.post("/api/plugins/scan").status_code == 200

    instance = packages(client)["dev.keyed"]["instances"][0]
    assert instance["pending_permissions"] == ["network:extra", "filesystem:write"], "按清单里的先后,已授予的不算"
    assert instance["permissions_added"] is True
    assert instance["blocked_reason"] == (
        "插件更新后多要了 2 项权限:network:extra、filesystem:write。这个连接先停用了,"
        "到插件页这个连接上授予后恢复(之前授予的不受影响)"
    )
    assert client.get("/api/plugins/tools").json() == [], "停用的连接一个工具都不出"
    grants = {one["permission"]: one["granted"] for one in
              client.get(f"/api/plugins/instances/{created['id']}/permissions").json()}
    assert grants == {"network:demo": True, "network:extra": False, "filesystem:write": False}

    client.patch(f"/api/plugins/instances/{created['id']}/permissions",
                 json={"grants": {"network:extra": True, "filesystem:write": True}})
    instance = packages(client)["dev.keyed"]["instances"][0]
    assert (instance["blocked_reason"], instance["pending_permissions"], instance["permissions_added"]) == ("", [], False)


# --- 四道门 -------------------------------------------------------------

def test_不可用的原因一句话说清() -> None:
    """启用 / 配置 / 凭据 / 授权四道门收成一句话:界面和智能体报错都用它,免得同一件事在
    三处各写一句不一样的话。"""
    client = install(KEYED)
    created = client.post("/api/plugins/dev.keyed/instances", json={}).json()
    assert created["enabled"] is True and created["blocked_reason"] == "缺少配置: 平台", "亲手建的连接建好就是启用的"

    def reason() -> str:
        package = packages(client)["dev.keyed"]
        return package["instances"][0]["blocked_reason"]

    client.patch(f"/api/plugins/instances/{created['id']}", json={"enabled": False})
    assert reason() == "未启用"
    client.patch(f"/api/plugins/instances/{created['id']}", json={"enabled": True})
    assert "缺少配置: 平台" == reason()
    client.patch(f"/api/plugins/instances/{created['id']}", json={"config": {"platform": "douyin"}})
    assert "缺少凭据: API Key" == reason()
    client.patch(f"/api/plugins/instances/{created['id']}/credentials", json={"values": {"api_key": "k"}})
    assert "还没授予权限:network:demo。到插件页这个连接的「权限」里授予后才能用" == reason()
    assert packages(client)["dev.keyed"]["instances"][0]["pending_permissions"] == ["network:demo"]
    assert packages(client)["dev.keyed"]["instances"][0]["permissions_added"] is False
    client.patch(f"/api/plugins/instances/{created['id']}/permissions", json={"grants": {"network:demo": True}})
    assert "" == reason()
    assert packages(client)["dev.keyed"]["instances"][0]["pending_permissions"] == []
    # 不可用的实例一个工具都不出:让智能体去调一个必定失败的工具,只会烧掉一轮对话。
    assert client.get("/api/plugins/tools").json() != []


def test_亲手建的连接_授予缺的权限那一下就能用_不用再去拨启用() -> None:
    """PLG-8:「连一台服务器」建好的连接此前是停用的,横幅说「授予之后,它提供的模型和工具就能用了」,授予完却还是「已停用」、
    工具「已开启 0 / N」,要自己再去找右上角的开关。建它就是要用它;装插件时顺手建的默认连接照旧停用(装上不等于启用)。"""
    client = install(KEYED)
    created = client.post("/api/plugins/dev.keyed/instances", json={"config": {"platform": "bilibili"}}).json()
    client.patch(f"/api/plugins/instances/{created['id']}/credentials", json={"values": {"api_key": "k"}})
    instance = packages(client)["dev.keyed"]["instances"][0]
    assert instance["enabled"] is True and instance["pending_permissions"] == ["network:demo"]
    assert client.get("/api/plugins/tools").json() == [], "权限还没授予:一个工具都不出"
    client.patch(f"/api/plugins/instances/{created['id']}/permissions", json={"grants": {"network:demo": True}})
    instance = packages(client)["dev.keyed"]["instances"][0]
    assert (instance["enabled"], instance["blocked_reason"]) == (True, "")
    assert [one["name"] for one in client.get("/api/plugins/tools").json()] == ["shout"], "授予那一下就能用"


def test_MCP_启用时拉不到工具清单_原因记下来_改配置时重拉(monkeypatch) -> None:
    """启用时顺手拉的那一次失败不挡启用,但原因要留在连接上 —— 否则插件页只能说「没有工具」,
    说不出为什么。换了服务器(改配置)手里那份清单就是上一台的,要重拉。"""
    from app.domain.plugins import tools as tools_domain
    from app.domain.plugins.mcp_bridge import McpBridgeError

    mcp = {
        "id": "dev.mcpdemo", "name": "MCP 演示", "version": "1.0.0",
        "runtime": {"kind": "mcp", "command": "x"},
        "instance": {"config": [{"key": "server", "label": "服务器", "required": False}]},
    }
    client = install(mcp)
    created = client.post("/api/plugins/dev.mcpdemo/instances", json={"config": {"server": "a"}}).json()

    def fail(*_args, **_kwargs):
        raise McpBridgeError("pluginErr_mcpTimeout", seconds="5")

    monkeypatch.setattr(tools_domain, "discover_tools", fail)
    enabled = client.patch(f"/api/plugins/instances/{created['id']}", json={"enabled": True}).json()
    assert enabled["enabled"] is True and enabled["tools"] == [], "拉不到不挡启用"
    assert enabled["capability_status"]["tools"]["error"], "拉不到的原因记在连接上"

    reported = [{"name": "hello", "description": "打个招呼", "input_schema": {"type": "object", "properties": {}}}]
    monkeypatch.setattr(tools_domain, "discover_tools", lambda *_args, **_kwargs: reported)
    changed = client.patch(f"/api/plugins/instances/{created['id']}", json={"config": {"server": "b"}}).json()
    assert [tool["name"] for tool in changed["tools"]] == ["hello"]
    assert changed["capability_status"]["tools"]["error"] == "" and changed["capability_status"]["tools"]["tools"] == 1


# --- 智能体 -------------------------------------------------------------

def test_插件工具在智能体清单里是一等公民_且按连接区分() -> None:
    """元工具意味着模型要先"想到"可能有插件能帮忙,再花一轮列清单才知道参数长什么样 ——
    它想不到的时候,用户装的插件就等于不存在。而两个连接是两套工具,模型要能分辨。"""
    client = install(KEYED)
    ids = []
    for platform in ("bilibili", "douyin"):
        created = client.post("/api/plugins/dev.keyed/instances", json={"config": {"platform": platform}}).json()
        client.patch(f"/api/plugins/instances/{created['id']}/credentials", json={"values": {"api_key": "k"}})
        client.patch(f"/api/plugins/instances/{created['id']}/permissions", json={"grants": {"network:demo": True}})
        client.patch(f"/api/plugins/instances/{created['id']}", json={"enabled": True})
        ids.append(created["id"])

    specs = {t["name"]: t for t in client.get("/api/agent/tools").json()}
    names = [n for n in specs if n.startswith("plugin__")]
    assert len(names) == 2, "两个连接应当是两个工具"
    assert any("哔哩哔哩" in specs[n]["description"] for n in names)
    assert any("抖音" in specs[n]["description"] for n in names)
    # 元工具让位给展开后的一等公民,不再在这份清单里重复同一个能力。
    assert "invoke_plugin_tool" not in specs and "list_plugin_tools" not in specs

    result = client.post(f"/api/agent/tools/{names[0]}", json={"arguments": {"text": "hi"}})
    assert result.status_code == 200, result.text
    assert result.json()["result"]["loud"] == "HI"


def test_智能体函数名不超过_64_个字符_长名字的工具照样调得到() -> None:
    """连接 id 就占了 32 位,`plugin__<id>__` 只给工具名留 22 个字符。MCP 服务的工具名常常更长
    (TikHub 的 `fetch_one_video_by_share_url`)—— 这样的工具一勾上,整轮请求就被供应商以
    「函数名太长」拒掉(OpenAI 兼容接口、Gemini 都限 64),智能体连一句话都回不了。"""
    import re

    from app.domain.agent.tools.manifest import MAX_AGENT_TOOL_NAME, agent_tool_name

    long_tool = "fetch_one_video_by_share_url_with_extras"
    manifest = {**SIMPLE, "tools": {"expose": "all", "declare": [
        {**SIMPLE["tools"]["declare"][0], "name": long_tool},
        {**SIMPLE["tools"]["declare"][0], "name": long_tool + "_v2"},
    ]}}
    client = install(manifest)
    instance = packages(client)["dev.simple"]["instances"][0]
    client.patch(f"/api/plugins/instances/{instance['id']}", json={"enabled": True})
    names = [t["name"] for t in client.get("/api/agent/tools").json() if t["name"].startswith("plugin__")]
    assert len(names) == 2 and len(set(names)) == 2, "两个工具缩短之后撞成了一个名字"
    for name in names:
        assert len(name) <= MAX_AGENT_TOOL_NAME and re.fullmatch(r"[A-Za-z0-9_-]+", name), name
        assert "fetch_one_video" in name, "缩短之后模型得还认得出是哪个工具"
    called = client.post(f"/api/agent/tools/{agent_tool_name(instance['id'], long_tool)}", json={"arguments": {"text": "hi"}})
    assert called.status_code == 200 and called.json()["result"]["loud"] == "HI"
    # 放得下的名字一个字不变:已经存在会话里、确认卡上的名字不受影响。
    assert agent_tool_name(instance["id"], "shout") == f"plugin__{instance['id']}__shout"


def test_只给宿主调的工具哪个入口都调不到_只有宿主适配层能() -> None:
    """internal 的工具(Blender 的原始代码执行入口、生成协议)此前靠各入口自己挡:工作流判一次,
    智能体和画板靠 exposed 过滤,插件页「试一下」那条路由谁都没挡 —— 一个 POST 就能直接跑。
    现在这道门收在唯一的执行路径 invoke 里。"""
    from app.domain.plugins.tools import invoke

    manifest = {**SIMPLE, "tools": {**SIMPLE["tools"], "overrides": {"shout": {"internal": True}}}}
    client = install(manifest)
    instance = packages(client)["dev.simple"]["instances"][0]
    client.patch(f"/api/plugins/instances/{instance['id']}", json={"enabled": True})
    tried = client.post(f"/api/plugins/instances/{instance['id']}/tools/shout/invoke", json={"input": {"text": "x"}})
    assert tried.status_code == 422 and "shout" in tried.json()["detail"]
    with SessionLocal() as db:
        assert invoke(db, instance["id"], "shout", {"text": "hi"}, host=True).output["loud"] == "HI"


def test_停用后智能体那条路径立刻关上() -> None:
    client = install(SIMPLE)
    instance = packages(client)["dev.simple"]["instances"][0]
    client.patch(f"/api/plugins/instances/{instance['id']}", json={"enabled": True})
    name = next(t["name"] for t in client.get("/api/agent/tools").json() if t["name"].startswith("plugin__"))
    assert client.post(f"/api/agent/tools/{name}", json={"arguments": {"text": "x"}}).status_code == 200

    client.patch(f"/api/plugins/instances/{instance['id']}", json={"enabled": False})
    blocked = client.post(f"/api/agent/tools/{name}", json={"arguments": {"text": "x"}})
    assert blocked.status_code == 404 and "未启用" in blocked.json()["detail"]


def test_插件工具一律不进子智能体() -> None:
    """插件工具没有确认门也照样能发请求、写文件;`read_only` 是作者自报,不能当子智能体的通行证。"""
    client = install(KEYED)
    created = client.post("/api/plugins/dev.keyed/instances", json={"config": {"platform": "douyin"}}).json()
    client.patch(f"/api/plugins/instances/{created['id']}/credentials", json={"values": {"api_key": "k"}})
    client.patch(f"/api/plugins/instances/{created['id']}/permissions", json={"grants": {"network:demo": True}})
    client.patch(f"/api/plugins/instances/{created['id']}", json={"enabled": True})
    client.patch(f"/api/plugins/instances/{created['id']}/capabilities", json={"tools": {"noisy": True}})

    specs = {t["name"]: t for t in client.get("/api/agent/tools").json()}
    plugin_specs = {n.split("__")[-1]: s for n, s in specs.items() if n.startswith("plugin__")}
    assert plugin_specs["shout"]["read_only"] is False
    assert plugin_specs["noisy"]["read_only"] is False
    # 即使不走确认卡，可使用个人付费搜索额度的工具也不能交给只读子智能体。
    assert specs["web_search"]["read_only"] is False
    assert specs["render_sequence"]["read_only"] is False


# --- 兼容与清理 ---------------------------------------------------------

LEGACY = {
    "id": "dev.legacy",
    "name": "老写法插件",
    "version": "0.1.0",
    "entry": "main.py",
    "credentials": [{"key": "OLD_KEY", "label": "旧密钥", "required": False}],
    "tools": [{"name": "shout", "description": "大写。", "effects": "none", "read_only": True,
               "input_schema": {"type": "object", "properties": {"text": {"type": "string"}}}}],
}


def test_旧写法的清单在扫描时就地迁移成新写法() -> None:
    """兼容负担只在升级那一刻付一次:磁盘上的文件被改写成新形状,读取代码里不留分支。

    和 core/db.py 那串 _migrate_* 同一个思路 —— 读取路径里的 `if 老写法 elif 新写法` 是永久
    的税,而两条分支里总有一条平时没人走、坏了也没人发现。
    """
    from mosael_formats.plugin_manifest_upgrade import MANIFEST_VERSION

    client = install(LEGACY)
    directory = plugins_root() / "legacy"
    migrated = json.loads((directory / "mosael.plugin.json").read_text(encoding="utf-8"))

    assert migrated["manifest_version"] == MANIFEST_VERSION
    assert migrated["runtime"] == {"kind": "process", "entry": "main.py"}      # 顶层 kind/entry 收进 runtime
    assert migrated["instance"]["credentials"][0]["key"] == "OLD_KEY"          # 顶层 credentials 进 instance
    assert migrated["tools"]["expose"] == "all"                                # 数组形态此前就是全暴露
    assert [t["name"] for t in migrated["tools"]["declare"]] == ["shout"]
    assert migrated["tools"]["overrides"]["shout"]["read_only"] is True
    assert "kind" not in migrated and "credentials" not in migrated            # 老字段清干净

    # 原文件留一份备份,并且不再作为清单被认出来。
    assert (directory / "mosael.plugin.json.bak").exists()

    # 迁移完照样能用,而且工具没被悄悄关掉。
    package = packages(client)["dev.legacy"]
    assert package["credential_fields"][0]["key"] == "OLD_KEY"
    created = client.post("/api/plugins/dev.legacy/instances", json={}).json()
    client.patch(f"/api/plugins/instances/{created['id']}", json={"enabled": True})
    assert [t["name"] for t in client.get("/api/plugins/tools").json()] == ["shout"]


def test_迁移是幂等的_跑第二次不再改动() -> None:
    client = install(LEGACY)
    path = plugins_root() / "legacy" / "mosael.plugin.json"
    first = path.read_text(encoding="utf-8")
    with SessionLocal() as db:
        installer.sync(db, plugins_root(), owner_user_id=_first_user_id(db))
    assert path.read_text(encoding="utf-8") == first
    assert client is not None


def test_目录被手动删掉后_扫描顺手清掉那条记录() -> None:
    client = install(SIMPLE, KEYED)
    assert set(packages(client)) == {"dev.simple", "dev.keyed"}

    shutil.rmtree(plugins_root() / "keyed")
    with SessionLocal() as db:
        installer.sync(db, plugins_root(), owner_user_id=_first_user_id(db))
    assert set(packages(client)) == {"dev.simple"}


def test_插件目录整体不见时不做任何清理() -> None:
    """外挂盘没挂上、权限没了 —— 这时候把用户的全部配置和凭据抹掉是最糟的反应。"""
    from app.domain.plugins.packages import _prune

    client = install(SIMPLE)
    shutil.rmtree(plugins_root())
    with SessionLocal() as db:
        _prune(db, plugins_root())  # 不走 scan(它会 mkdir 把目录变出来)
        db.commit()
    assert set(packages(client)) == {"dev.simple"}


def test_卸载连目录一起删_否则下次扫描又装回来() -> None:
    client = install(SIMPLE)
    assert client.delete("/api/plugins/dev.simple").status_code == 204
    assert not (plugins_root() / "simple").exists()
    with SessionLocal() as db:
        installer.sync(db, plugins_root(), owner_user_id=_first_user_id(db))
    assert packages(client) == {}


def test_一个包的清单坏了_别的包照样登记_扫描说清是哪个() -> None:
    """此前第一个解析失败的清单就让整次扫描抛出去:目录里躺着一个坏掉的第三方包,别的包就再也
    登记不上,从市场装新插件(装完要扫一遍)也跟着报错。坏的那个**已有的记录不动** —— 作者手滑
    改坏了清单,不该连带清掉用户在它上面填过的凭据。"""
    client = install(SIMPLE)
    broken = plugins_root() / "broken"
    broken.mkdir()
    (broken / "mosael.plugin.json").write_text(json.dumps({**SIMPLE, "id": "dev.broken", "version": ""}), encoding="utf-8")
    fresh = plugins_root() / "fresh"
    fresh.mkdir()
    (fresh / "mosael.plugin.json").write_text(json.dumps({**SIMPLE, "id": "dev.fresh"}), encoding="utf-8")
    (fresh / "main.py").write_text(ENV_ENTRY, encoding="utf-8")
    # 已经登记过的包,清单被改坏了:记录原样留着,连接也在。
    simple_dir = next(path for path in plugins_root().iterdir() if path.name == "simple")
    (simple_dir / "mosael.plugin.json").write_text("{ 写坏了", encoding="utf-8")

    scanned = client.post("/api/plugins/scan")
    assert scanned.status_code == 422
    assert "broken" in scanned.json()["detail"] and "simple" in scanned.json()["detail"]
    listed = packages(client)
    assert "dev.fresh" in listed, "一个坏包挡住了别的包"
    assert "dev.broken" not in listed
    assert listed["dev.simple"]["instances"], "清单写坏了一次,连接不该跟着没了"


def test_两种插件节点对没填的入参一个说法() -> None:
    """编辑器给没填的格子种的是空串;上游引用落空插值出来也是空串。插件节点(`plugin.<包>.<工具>`)
    早就把它们当"没给",而通用的 plugin_tool 节点原样交给工具 —— 必填校验看见键在,就放行了,
    工具拿着一个空文本跑完,流程是绿的。同一个工具、两种节点,必填的意思不能是两个。"""
    import pytest

    from app.db.models import Workflow, Workspace
    from app.domain.workflows.errors import WorkflowDomainError
    from app.domain.workflows.executors.registry import get_executor
    from tests.util import acting_as

    client = install(SIMPLE)
    instance_id = packages(client)["dev.simple"]["instances"][0]["id"]
    assert client.patch(f"/api/plugins/instances/{instance_id}", json={"enabled": True}).status_code == 200

    with SessionLocal() as db:
        workflow = Workflow(workspace_id=db.query(Workspace).first().id, name="W", graph={"nodes": [], "edges": []})
        db.add(workflow)
        db.flush()
        with acting_as(db):
            for node_type, config in (
                ("plugin.dev.simple.shout", {"text": ""}),
                ("plugin_tool", {"plugin_id": "dev.simple", "tool_name": "shout", "input": {"text": ""}}),
            ):
                with pytest.raises(WorkflowDomainError) as caught:
                    get_executor(node_type)(db, workflow, config)
                assert caught.value.key == "wfErr_pluginToolFailed", node_type
                assert "text" in str(caught.value), node_type
