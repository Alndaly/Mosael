# 发布 Mosael（Claude Code / Codex / 人工维护者共用）

用户要求发布新版本时，按本文完成安装包验证和 GitHub Release；仅推送源码、修改版本号或启动构建，不等于发布完成。运行环境需要可访问 GitHub 的 `gh` 登录、本机 Xcode 命令行工具，以及已配置的公证钥匙串。代理或执行权限不足时，明确请求所需权限。

## 1. 确认源码和版本

- 先检查 `git status --short`、当前分支、远端 main 和近期提交；保留其他工具或用户的改动，不重置工作区。
- 阅读 `CHANGELOG.md`、`package.json` 和 [macOS 签名说明](MACOS_SIGNING.md)。如果版本已准备好，沿用它，不重复升级。
- 比较最新 GitHub Release 与待发布版本，检查相同 tag/草稿是否已存在。公开版本不可覆盖或移动 tag。
- 版本号、变更说明和必要文档同步后，提交并推送用户授权发布的源码。记录待构建的完整 commit SHA。
- 版本号要改的地方不止 `package.json`。官网的测试会逐项核对，漏一处就红在 `'1.3.0' !== '1.3.1'`：
  `website/public/media/capture-manifest.json` 顶层的 `documentedVersion`、每篇
  `website/content/docs/**/*.mdx` frontmatter 的 `version`、中英下载页的「已正式发布」、
  `website/README.md` 的「当前文档对应」、`website/content/docs/*/about/project.mdx` 的
  「文档适用于」、`website/content/docs/*/guides/workflows.mdx` 正文里那处，以及
  `website/src/lib/release-copy.ts` 里这一版的中英亮点。

  **这句话曾经不是实话**：它说「逐项核对」，而测试只核对了 5 处中的 2 处（`documentedVersion`
  和 frontmatter）。这比什么都不写更危险 —— 这句话的作用正是让发版的人**不用逐个去查**，
  于是下载页正文漏改时 CI 是绿的，而用户在官网上看到「上一版已正式发布」。现在那条测试
  **扫整棵 `website/content/docs` 和 `website/README.md`**，不再维护一份「哪些文件带版本号」
  的清单：正文里出现的每个 `X.Y.Z` 都必须等于当前版本，所以上面这份地址清单是给人读的，
  漏写一处不会让测试失明。两处豁免是地址无关的 —— 代码围栏里是别的东西的数据（插件清单的
  `"version": "0.1.0"`），以及**同一行里已经出现当前版本**的那种历史段落。
- 截图批次的 sourceCommit/capturedAt/**批次内的 version** 是拍摄来源，不因发版而伪造更新。
  它和上面那个 `documentedVersion` 是两回事：前者说「这批是什么时候拍的」，后者说「这份文档对应哪个版本」。
  （这两个曾被读成一个，于是整节都没改，CI 才红的。）
- 这一版改过、而截图没跟上的界面，按版本加在 [docs/media/RECAPTURE.md](media/RECAPTURE.md) 最上面 ——
  **写实际改过的那几处**，不要照抄上一版（照抄就是谎报）。这份清单只给维护者看：它此前写在官网
  「关于项目」页的正文里，每版往后接一句，九个版本下来成了一大段读者看不懂的流水账。官网那页只留一句
  「截图可能比应用旧」，发版时只改那句里的版本号。

- **智能体评测**(ADR 0126 决定 3):用这一版的源码跑一遍真模型评测,把报告里的通过率与上一版比 ——
  掉了的那几条先看明白再发。要花钱、不进 CI,所以放在这里:

  ```bash
  python3 scripts/agent-eval.py --data-dir .claude/kimi-test/data --model "Kimi Code(实测):k3"
  ```

  报告在 `backend/evals/reports/`(不进仓库),写法与用例约定见 [backend/evals/README.md](../backend/evals/README.md)。

```bash
git status --short
git log -8 --oneline
gh release list --limit 5
node -p "require('./package.json').version"
gh secret list
```

## 2. 选择当前可用的构建路径

目前实际使用的是**云端签名 + 本机钥匙串公证交接**：GitHub 已配置 `CSC_LINK`、`CSC_KEY_PASSWORD`、`MACOS_PROVISION_PROFILE`；Apple 凭据存于本机钥匙串 profile **`mosael-release`**。先核对实际配置，不假定凭据永远有效。

不需要向用户索要已有密码，不要导出钥匙串密码到聊天、脚本、日志或仓库。可以这样验证现有配置：

```bash
xcrun notarytool history --keychain-profile mosael-release --output-format json
gh workflow run release.yml --ref main -f notarization=local
gh run list --workflow release.yml --limit 5
```

记录刚触发的 run ID，使用 `gh run view RUN_ID --json headSha,status,conclusion,jobs` 验证 headSha 是待发布提交，然后等待：

```bash
gh run watch RUN_ID --interval 45 --exit-status
```

这个流程会运行完整测试、macOS/Windows 构建、签名和打包启动/数据库升级检查。手动构建不自动创建 Release，macOS artifact 是**尚未公证**的 `Mosael-VERSION-mac-signed.zip`。

若以后配置了全部五项 GitHub secrets（另含 `APPLE_ID` 和 `APPLE_APP_SPECIFIC_PASSWORD`），可按 `release.yml` 的 tag 自动发布路径操作。不要在缺少云端 Apple 凭据时先推 tag 再期待自动发布成功。不要为了让门禁通过关闭签名、时间戳或测试。

支持窗口检查要求最早支持版本恰好比本次版本落后 8 个稳定 Release。当前门槛写在 `backend/app/db/support_window.py`；推进门槛时同步重新生成 `backend/tests/schema_baseline.json` 和 `test/upgrade_db_fixture.py`。

这条闸只挂在 tag push 的 `draft` job 上，而且需要五项 secrets 齐全；本机交接（`-f notarization=local`）不会走它。发版前手工跑一次：

```bash
GITHUB_TOKEN=$(gh auth token) python3 scripts/check-support-window.py --repo Alndaly/Mosael --latest vVERSION
```

## 3. 下载、验证与公证

下面以占位符表示本次 run、版本及路径，实际执行时替换；在仓库外建立专用工作目录，避免把大包纳入 Git。

```bash
gh run download RUN_ID --dir /tmp/mosael-release-VERSION/artifacts
```

核对两个 artifact 均来自成功的同一次构建。使用 `ditto -x -k` 解压 macOS ZIP，保留符号链接和权限：

```bash
ditto -x -k /path/to/Mosael-VERSION-mac-signed.zip /path/to/unpacked
node scripts/verify-mac-signing.cjs /path/to/unpacked/Mosael.app --signature-only
/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' /path/to/unpacked/Mosael.app/Contents/Info.plist
xcrun notarytool submit /path/to/Mosael-VERSION-mac-signed.zip \
  --keychain-profile mosael-release --wait --output-format json
```

保存 submission ID。连接中断或等待超时时，先用 `notarytool info ID --keychain-profile mosael-release` 查询原提交，避免盲目重复上传。只有 `Accepted` 才继续；`Invalid` 时读取 `notarytool log` 并解决实际问题。

报 `No Keychain password item found for profile: mosael-release` 时**凭据多半还在**，先看屏幕是不是锁着
（`ioreg -n Root -d1 -a | grep -A1 IOConsoleLocked` 为 true）：锁屏时读不到这条钥匙串凭据。解锁后原命令重试即可，
不要重建凭据（那一步只能维护者自己输 App 专用密码）。1.6.0 时把它误判成和沙箱有关，1.7.0 查清是锁屏。

```bash
xcrun stapler staple /path/to/unpacked/Mosael.app
node scripts/verify-mac-signing.cjs /path/to/unpacked/Mosael.app
node test/bundle.smoke.mjs /path/to/unpacked/Mosael.app/Contents/MacOS/Mosael
```

`bundle.smoke.mjs` 还会用包里带的无头浏览器真画一帧成片(`mosael-backend check-film`)。这一步失败就不能发:那份安装包导不出片子。
浏览器由 `pnpm fetch:film-browser` 在打包前下到 `build/film-browser`,版本跟着 `backend/uv.lock` 里的 Playwright,解开约 200 MB;
它和 App 里别的可执行文件一起签名、一起公证。

将验证过的应用复制到独立的 DMG staging 目录，加入指向 `/Applications` 的符号链接。可以使用 electron-builder 的既有 DMG 配置，也可以用系统工具生成容器：

```bash
hdiutil create -volname Mosael -srcfolder /path/to/staging -format UDZO /path/to/Mosael-VERSION-arm64.dmg
codesign --sign 'Developer ID Application: Qingyong Technology (hangzhou) Co., Ltd (27W3D2ZUT9)' \
  --timestamp /path/to/Mosael-VERSION-arm64.dmg
xcrun notarytool submit /path/to/Mosael-VERSION-arm64.dmg \
  --keychain-profile mosael-release --wait --output-format json
xcrun stapler staple /path/to/Mosael-VERSION-arm64.dmg
xcrun stapler validate /path/to/Mosael-VERSION-arm64.dmg
spctl --assess --type open --context context:primary-signature --verbose=2 /path/to/Mosael-VERSION-arm64.dmg
```

只读挂载最终 DMG，再次核对内部应用版本、签名与票据。记录两个公证 ID、安装包 SHA-256 和完整启动检查结果。代理问题参见签名说明；保留 TLS 验证，不修改系统安全策略。若 `codesign` 的时间戳失败但普通 HTTP 探测正常，注意它使用系统网络代理，而终端工具可能使用另一组代理环境变量。本机实际成功的处理是保存当前网络服务的代理例外列表，临时将 Apple 域名加入直连例外、仅为签名命令清除 HTTP/HTTPS/ALL_PROXY 环境变量，并在 finally/trap 中还原例外列表。先确认活跃网络服务名称；不要假定所有设备都叫 Wi-Fi，也不要把临时网络变更永久保留。

## 4. 整理发布附件

- 公证完成的 macOS arm64 `.dmg`。
- 应用内更新产物:macOS `Mosael-VERSION-mac-signed.zip`(同一份已签名/公证的 `.app` ZIP,不是 DMG)和 Windows NSIS 安装包。`latest-mac.yml` / `latest.yml` 由 `scripts/write-update-metadata.mjs` 从**最终二进制**生成并上传;缺了它们,`electron-updater` 找不到更新。
  每个 `.app` / NSIS 包还必须内嵌 `resources/app-update.yml`（由 `build/app-update.yml` 经 `extraResources` 拷入），声明 GitHub owner/repo 和 updater 缓存目录；`test/bundle.smoke.mjs` 会在启动前检查它。只上传元数据而漏掉包内配置，会在下载开始时报 `ENOENT: …/app-update.yml`。
  差分更新还要发布 macOS `Mosael-VERSION-mac-signed.zip.blockmap` 和 Windows `Mosael-Setup-VERSION.exe.blockmap`。它们由 `write-update-metadata.mjs` 与元数据同时从最终二进制生成;工作流会检查文件存在并上传。旧版本首次升级时会同时取新旧两份 blockmap,之后更新器按 Range 下载变化块,失败才回退完整包。
  本机交接注意:artifact 里的 `latest-mac.yml` / `*.blockmap` 是**公证前** ZIP 生成的;`stapler staple` 会改变 `.app` 字节,拿到最终 ZIP 后要重跑 `scripts/write-update-metadata.mjs`,不要直接上传 artifact 里那两份。
  手动交接时:macOS ZIP 用与公证相同的 `Mosael.app` 经 `scripts/pack-mac-update.mjs` 生成,其中 `Contents/Resources/app.asar` 以 `Copy` 存储,其他成员正常压缩并保留符号链接;不要用普通 `ditto` ZIP 替代,否则压缩流变化会让差分退化成整包下载。Windows 用同一次构建的 NSIS 安装包。`write-update-metadata.mjs` 会把 sha512 写进元数据;不要手抄或从旧版复制。
  `SHA256SUMS` 也要覆盖这些 `.blockmap`,不能只核对安装包本体;`scripts/write-release-checksums.mjs` 已把它们算在内(`test/release-checksums.test.mjs` 守着)。
  本地最终发布目录 `dist/VERSION/` 也应包含 `latest-mac.yml` / `latest.yml`,Release 的下载地址才能被应用内更新读到。

### R2 主源与 GitHub 自动兜底

正式分发采用 **R2 主源 + GitHub 自动兜底 + 百度网盘人工兜底**，而且**官网的默认下载渠道也是 R2**
（2026-10-30 起：境内外一律默认 R2，GitHub 与网盘只在 R2 打不开时用；官网 `lib/download-channel.ts`
的规则与之一致，测试钉着"海外时区也走 R2"）。R2 使用自己的 HTTPS 域名，不使用 `r2.dev` 公共测试域名。`latest/` 放当前版的全部产物，`v<tag>/` 再放一份不可变副本；`update_feed_url` 与插件索引 URL 都指到 `latest/`，索引内的版本包指向 `v<tag>/`。

当前生产配置：Bucket `mosael-releases`，公开域名 `https://dl.mosael.com`，对象前缀 `mosael`。自动更新根地址是 `https://dl.mosael.com/mosael/latest/`，插件索引是 `https://dl.mosael.com/mosael/latest/registry.json`，官网人工下载页是 `https://dl.mosael.com/mosael/latest/index.html`。

在管理页「引擎 → 下载源」分别配置 R2 更新根地址和插件索引地址；留空时仍保持 GitHub-only，不改变已有部署。官网 `website/src/lib/site.ts` 的 `r2.url` 留空时也保持原有百度/GitHub 分流。

**R2 上传统一用 rclone 的分段上传**（2026-11-03 起）。`publish-r2.mjs --dry-run` 只用来核对布局；实际上传不要再用 AWS SDK 单连接 —— 本机遇到过连续 `SSL alert bad record mac`。凭据放本机 `~/.mosael-release-r2.env`，不要写进仓库或聊天。

```bash
# 先用发布脚本核对布局（不写远端）
node scripts/publish-r2.mjs --dist dist/VERSION --tag vVERSION --dry-run

# 统一入口：生成 index.html、4 路分段上传不可变 v<tag>/、server-side copy 到
# latest/，并回读 latest-mac.yml / latest.yml / index.html / SHA256SUMS。
scripts/publish-r2-rclone.sh VERSION
```

脚本使用 4 路 `--transfers` / `--s3-upload-concurrency`、`--s3-upload-cutoff 16M` / `--s3-chunk-size 16M`，并为 `latest/` 加 `--ignore-times` 和 `--checksum`：`latest-mac.yml` / `latest.yml` 改版时大小可能不变，仅比大小会把旧元数据留在 `latest/`。上传后仍要逐项回读公网对象，不能只凭 PutObject 成功就宣称镜像已发布。

**R2 上传未完成 = 这一版没发完。** `site.ts` 的 `r2.url` 非空时，官网默认下载就是 R2 的 `latest/`；镜像没跟上时用户拿到的还是上一版。

  **两条实操经验**：

- Cloudflare 单次 `PutObject` 上限 300 MB；`publish-r2-rclone.sh` 用 `--s3-upload-cutoff 16M` 让大件直接从 16MB 起走分段上传，不要改回单次 PutObject。
- Cloudflare 的 **IPv6** 在部分线路上会"接受连接但不回数据"。rclone 走系统解析；遇到大件卡死先确认解析/路由，不要用关闭 TLS 校验之类的方式绕过。

发布脚本分两阶段：先把全部文件写入不可变 `v<tag>/`，`rclone check --checksum` 核对；这一阶段全部成功后，才 server-side copy 到 `latest/` 并同样核对。任何不可变文件失败都会立即停止，不会碰 `latest/`。R2 没有目录列表，所以脚本在两处生成 `index.html`，只链接本次目录里真实存在的 DMG、Windows 安装包和浏览器扩展；官网人工下载入口指向 `latest/index.html`。插件索引不能只加 `--download-base`：那样会忽略镜像参数并覆盖 `website/public/plugins/registry.json`。R2 的索引要同时给 `--release` / `--packages`，并把 base 指到带 `mosael` 前缀的根地址：

```bash
mkdir -p dist/r2-VERSION && cp dist/plugins-VERSION/*.zip dist/r2-VERSION/
python3 scripts/sync-plugin-registry.py --release vVERSION --repo Alndaly/Mosael \
  --packages dist/r2-VERSION --download-base https://dl.mosael.com/mosael
```
- 同一构建的 Windows x64 `.exe`：tag 发布必须带 Authenticode 签名，`WIN_CSC_LINK` / `WIN_CSC_KEY_PASSWORD` / `WIN_PUBLISHER_NAME` 三项缺一不可；`SHA256SUMS` 由 `scripts/write-release-checksums.mjs` 生成并与安装包一起上传。
- `mosael-browser-extension.zip`：从同一源码提交构建 `pnpm build:extension` 后，将 `browser-extension/dist` **内部文件**打成 ZIP。
- `plugins/examples/` 下**每一个**插件各一个 ZIP（有几个目录就有几个包，别照上一次发布的数目核对）：包名取各自 `mosael.plugin.json` 的 `id`，manifest 位于 ZIP 根目录。只打 git 跟踪的文件，排除 `__pycache__`、`*.pyc`、`.DS_Store`。打完用应用自己的安装器 `app.domain.plugins.registry.install_archive` 装进一个临时目录验一遍 —— 那是用户点「从文件安装」时走的同一段代码。
- `backend/app/domain/media_tool_builds.json`：**「让 Mosael 装一个完整版 FFmpeg」装的那个构建**（每个平台一条，钉死地址和 sha256）。发版前刷新一次，让用户装到的是当版上游：

  ```bash
  python3 scripts/sync-ffmpeg-builds.py            # 重新生成清单
  python3 scripts/sync-ffmpeg-builds.py --check     # 只核对仓库里那份和上游是否一致
  ```

  上游是哪两个见脚本开头的说明（macOS / Linux 与 Windows 不是同一个来源，归档形状也不同）。清单里换了版本就要重新跑测试（`backend/tests/test_media_tool_install.py`）并提交。

- `registry.json`：**应用里插件市场读的索引**，见下面「插件市场索引」。插件 ZIP 先单独放在一个只装它们的目录里（比如 `dist/plugins-VERSION/`，别和扩展包的 ZIP 混在一起），然后在同一个 checkout 里生成：

  ```bash
  python3 scripts/sync-plugin-registry.py --release vVERSION --repo Alndaly/Mosael --packages dist/plugins-VERSION
  ```

  它逐个打开那些 ZIP 核对 id 与版本，对不上（少包、多包、包里的版本不是清单里的）就失败、不写索引；成功后把 `registry.json` 写在包旁边。连同插件 ZIP 一起拷进 `dist/VERSION/`。

### 插件市场索引

应用里的插件市场默认读 `https://github.com/Alndaly/Mosael/releases/latest/download/registry.json` —— **最新一次正式发版附带的那一份**（`backend/app/domain/plugins/registry.py` 的 `DEFAULT_REGISTRY_URL`）。它是发版产物：和插件 ZIP 同一次发版、同一份源码生成，每条的下载地址钉在**这次的 tag** 上（`releases/download/vVERSION/<id>.zip`），所以许的版本就是包里的版本；读索引的那一刻恰好发了新版，拿到的也是「那一版的索引 + 那一版的包」。预发版不设为 latest，应用不会读到它的索引。tag 推上去时 `release.yml` 的 draft 任务也会打一遍插件包、生成并上传这份索引（`--clobber`，内容相同）。

`website/public/plugins/registry.json`（官网上的 `https://mosael.com/plugins/registry.json`）是**另一份**：由 main 上的清单生成（`python3 scripts/sync-plugin-registry.py`，标 `"channel": "main"`），说的是仓库里的源码现在是哪一版。新版本应用**不从它装**。它的下载地址仍是 `releases/latest/download/<id>.zip`，只因为 1.5.x 及更早的应用把它写死成了默认索引：main 上改了插件版本、还没发版时，那些应用照旧会看到「有新版」而装回旧版 —— 这正是改读发版产物的原因，它们升级之后就好了（等不及的可以在部署配置 `plugin_registry_url` 里改成上面那个地址）。

所以改了插件、想让用户在市场里拿到，**要发一版**；只合进 main 不会让任何人的市场出现「有新版」。

不要混用不同 commit 的桌面包或插件。开始打包后 main 如有新提交，用原提交的独立 checkout 打包附件，或完整重建新提交；不要让 tag 指向未被测试的代码。

**全部附件最后汇总到仓库根的 `dist/VERSION/`**（`dist/` 已被 git 忽略），连同一份 `SHA256SUMS`：

```bash
mkdir -p dist/VERSION && cp /path/to/verified/assets/* dist/VERSION/
node scripts/write-release-checksums.mjs --release dist/VERSION
```

这个目录就是这一版交付的全部东西：下面建 Release 传的是它，国内网盘传的也是它。本机留着，以后要核对某一版
发出去的到底是什么，打开对应版本号的子目录即可。

### 官方分享（社区里的官方插件 / 工作流）

社区和应用「从分享导入」里的官方插件 / 工作流是 Cloud 上官方账号的分享,**唯一来源是仓库**。每次正式发版后在线上服务器把它们
对齐到这次发版的提交(命令见 `deploy/README.md`「官方内容 bundle」):`sync-official` 会发新加的、原地更新改过的、下架仓库里删掉的。
不跑的话社区里就停在上一次同步的版本 —— 2026-12-03 查到 9 条过期、5 条从没发过,就是因为这一步没人跑、而且旧命令只补缺不更新。

### 国内下载（百度网盘）

百度网盘是**兜底**：R2 打不开、或访客手动切换时才去。`website/src/lib/site.ts` 的 `baiduPan` 指向一个文件夹的永久分享，
文件夹里**每版一个子文件夹**（`2.0.1/`，和本地的 `dist/2.0.1/` 同构，含 `SHA256SUMS`）。

**不再打整包 zip（维护者 2026-10-22）。** 以前是每版一个 `VERSION.zip` 传到分享文件夹根；现在把
`dist/VERSION/` 里的文件**原样**传进 `VERSION/` 子文件夹即可（网盘客户端支持拖文件夹），少一道打包、
也少一次「zip 里的东西和 dist 里的是不是同一份」的核对。传完在网盘里逐个核对大小，并抽一个文件核
SHA-256 与本地 `SHA256SUMS` 一致。**官网的链接不用改。**

`baiduPan.url` 为空时官网不显示国内选项、一律走 GitHub —— 所以换分享链接前先确认新链接能打开，再改
`site.ts`。

## 5. 创建草稿并正式发布

安装包验证完成后,**先在本地打 tag 并推上去**,再用那个 tag 建草稿。推 tag 在五项 secrets 齐全时会触发 `release.yml` 的 `publish` 自动转正；只有确认这版不走云端自动发布时才先推 tag，否则先建草稿再推 tag。

```bash
git tag -a vVERSION BUILD_SHA -m 'Mosael vVERSION'
git push origin vVERSION
git tag -l vVERSION && git rev-parse vVERSION   # 与 BUILD_SHA 核对
files=()
while IFS= read -r f; do files+=("$f"); done < <(find dist/VERSION -maxdepth 1 -type f ! -name SHA256SUMS -print)
gh release create vVERSION --draft --title "Mosael vVERSION" \
  --notes-file /path/to/release-notes.md "${files[@]}"
gh release view vVERSION --json isDraft,assets,targetCommitish,url
```

**为什么不让 `gh` 去建 tag。** `gh release create --target SHA` 在没有 tag 时会由 GitHub
**服务端**建一个,而 `git push` 只推本地已有的引用、不会把服务端新建的 tag 拉回来 —— 于是本地
`git tag` 里没有这一版,发完之后看着像"既没有 tag 也没有 release"(1.4.0 和 1.4.1 都是这样,
1.4.1 当场被问了)。本地先打就不存在这个落差,而且 tag 指向哪个提交由你自己确认过,不是事后
去问 GitHub。`gh release create` 见到 tag 已存在就直接用它。

tag 推上去之后**不要再移动它**:公开版本不可覆盖或移动 tag。

逐个检查附件(DMG、EXE、扩展包,加上 `plugins/examples/` 下每个插件一个 ZIP 和插件市场的 `registry.json`)的文件名、大小和 GitHub API 返回的 SHA-256 digest，与本地 `shasum -a 256` 比较。若仓库事件触发了额外自动构建，先分辨本机交接 run 和自动 run；不得绕过失败的必要验证发布其他产物。

所有检查完成后，执行用户已授权的正式发布：

```bash
gh release edit vVERSION --draft=false --prerelease=false --latest
gh release view vVERSION --json isDraft,isPrerelease,publishedAt,assets,url
```

再确认应用里的市场读到的就是这一版的索引(跟着 GitHub 的跳转):`release` 是 vVERSION,每条下载地址都在 `releases/download/vVERSION/` 下。

```bash
curl -fsSL https://github.com/Alndaly/Mosael/releases/latest/download/registry.json \
  | python3 -c "import json,sys; d=json.load(sys.stdin); print(d['release']); print({e['download'].rsplit('/',2)[1] for e in d['plugins'] if e['download']})"
```

第二行应当只有 `{'vVERSION'}` 一项(取的是下载地址里 tag 那一段)。此前这里取的是 `rsplit('/',2)[0]`,打出来恒为
`…/releases/download`,看不出 tag 对不对 —— 1.9.0 发版时才发现。

最终报告版本链接、对应 SHA、测试结果、公证情况和安装包是否齐全。将过程证据写入 `docs/validation/`；证据文档后续提交可以在 main 上，但已经发布的 tag 始终保留在原构建提交。

## 可以直接交给 Claude 的指令

> 请先读取 CLAUDE.md、docs/RELEASING.md 和 docs/MACOS_SIGNING.md，核对本地最新代码，使用已配置的 GitHub 签名 secrets 与本机 mosael-release 公证配置发布新版本。沿用已经准备好的版本号；完成完整测试、双平台安装包、macOS 公证和启动验证后再公开 GitHub Release。你可以执行所需 gh 操作；不要只推代码或启动构建就结束，不要在聊天里索要或输出已有密码。
