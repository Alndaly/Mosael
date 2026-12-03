# Mosael for iOS

Mosael 后端的原生 SwiftUI 客户端。为什么这样做、手机上做什么不做什么、以后怎么连到自己的桌面版,见
[ADR 0114](../docs/adr/0114-ios-client.md)。

## 环境

- Xcode 26(iOS 26 SDK)、`brew install xcodegen`
- 一个在跑的 Mosael 后端:桌面版默认就是 `127.0.0.1:8800`,模拟器能直接连

## 跑起来

```bash
cd ios
xcodegen generate            # 由 project.yml 生成 Mosael.xcodeproj(不进仓库)
open Mosael.xcodeproj
```

在 Xcode 里选 `Mosael` scheme 和一台 iPhone 模拟器运行。第一次构建会提示信任 swift-openapi-generator 的构建插件,点「Trust & Enable」。
命令行构建要带 `-skipPackagePluginValidation`:

```bash
xcodebuild -project Mosael.xcodeproj -scheme Mosael -destination 'platform=iOS Simulator,name=iPhone 17 Pro' -derivedDataPath build/dd -skipPackagePluginValidation build
```

三条路连进来:

- **用 MosaelCloud 账号连自己的电脑**(ADR 0115):电脑上「设置 → 连接手机」打开「允许我的其他设备连接」,
  手机用同一个账号登录(邮箱或手机号 + 密码,或手机 / 邮箱验证码,和桌面版「设置 → Cloud 账号」同三种)、选这台电脑,第一次在电脑上点「允许」(两边配对码一致)。之后在同一个 Wi‑Fi 里自动直连,在外面经 Cloud 中转;
  「我的」页写着此刻走的是哪条路。自托管 / 本机开发的 Cloud 在登录页「其他 Cloud 地址」里填(例如 `127.0.0.1:8000`)。
- **扫电脑上的二维码**(ADR 0115 §5,不需要 Cloud 账号):电脑上「设置 → 连接手机 → 显示二维码」,手机扫码(或用系统相机扫,
  会打开 App)。模拟器没有相机:在电脑的二维码弹窗里点「复制链接」,在扫码页「从剪贴板粘贴」;或者
  `xcrun simctl openurl booted 'mosael://pair?…'`。只能在同一个网里连。
- **填服务器地址**:模拟器里填 `127.0.0.1:8800` 直连本机桌面版,或填团队服务器地址。

经 Cloud 连电脑时,不在同一个网里也会先试**打洞直连**(ADR 0115 第 5 步:问 Cloud 的 STUN、交换候选、QUIC),打不穿才中转;
「我的」页写「点对点直连」。本机开发的 Cloud 要开 STUN 才有这条路(`CLOUD_STUN_PORT`,见 `cloud/README.md`)。
模拟器和电脑在同一台机器上,局域网总是先连上;想看打洞这条路,临时把 `HostChannel.openDirect` 里的局域网尝试去掉再跑(别提交)。

推送(ADR 0115 §7)只在用 MosaelCloud 账号连过电脑时有:第一次进 App 会问通知权限,APNs 令牌交给 Cloud;之后走局域网直连也照样收得到
(Cloud 按账号推,不看此刻走哪条路)。开发版连 APNs sandbox(`APS_ENVIRONMENT` 按构建配置给,见 `project.yml`)。

- **App ID 要先注册并开 Push**:模拟器构建不需要描述文件,所以 `dev.mosael.ios` 可能从没在开发者后台出现过 —— 这时 APNs 回
  `400 TopicDisallowed`。做一次真机构建让 Xcode 自动注册(会按授权文件打开 Push):

  ```bash
  xcodebuild -project Mosael.xcodeproj -scheme Mosael -destination 'generic/platform=iOS' -derivedDataPath build/dd-device -skipPackagePluginValidation -allowProvisioningUpdates build
  ```

- **模拟器收得到真推送**(Apple 芯片的 Mac):Cloud 配上 `CLOUD_APNS_*`(团队级 `.p8` 即可,`CLOUD_APNS_PRIVATE_KEY` 写文件路径)后,
  模拟器登记的 sandbox 令牌就能收到 Cloud 真发的通知,不用真机。
- Cloud 没配 APNs 密钥时不会真的发;想看通知长什么样,用 `xcrun simctl push booted dev.mosael.ios payload.apns`
  把 Cloud 会发的那份载荷直接投给模拟器。

## 目录

```
project.yml                  App 与 Widget 扩展两个 target
App/                         入口、四个分区的组装、App 图标
Widgets/                     实时活动 / 灵动岛
Packages/MosaelKit/          业务都在这个 Swift Package 里(分层见 ADR 0114 §4)
```

## 接口变了怎么办

App 的客户端由 `Packages/MosaelKit/Sources/MosaelAPI/openapi.json` 生成;这份文件由后端导出,别手改:

```bash
cd backend && uv run python scripts/export_openapi.py
```

它同时写 `backend/openapi.json` 和 iOS 用的规整版(可空字段规整成生成器认得的形状,见 `backend/scripts/openapi_for_swift.py`)。
App 要用新接口时,把它的 `operationId` 加进 `Sources/MosaelAPI/openapi-generator-config.yaml` 的白名单。

## 测试

```bash
cd ios/Packages/MosaelKit
xcodebuild test -scheme MosaelKit-Package -destination 'platform=iOS Simulator,name=iPhone 17 Pro' -skipPackagePluginValidation -derivedDataPath ../../build/kit
```

不用 `swift test`:它按 macOS 构建,而界面层只面向 iOS。

覆盖服务器时间解析、地址规整、任务「刚结束」的跃迁判定、回复逐字流的 SSE 切行、回复正文的 Markdown 解析(`MosaelUITests`);界面改动在模拟器里截图自查(深浅色、两种宽度)。
