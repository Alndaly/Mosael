# 对象存储

把素材库里的文件传到**你自己的桶**里,换回一条公网直链;也能列出桶里的对象、给已有对象签直链、把对象拉回素材库。
**随应用内置**,装好就在插件页里。

一个连接对一个桶,服务商是连接的一项配置:

| 服务商 | 接入点留空时 | 签名 | 预签名最长 |
| --- | --- | --- | --- |
| 阿里云 OSS | `oss-<地域>.aliyuncs.com` | 原生 V4(`OSS4-HMAC-SHA256`) | 7 天 |
| 腾讯云 COS | `cos.<地域>.myqcloud.com` | 原生 `q-sign-algorithm=sha1` | 不限 |
| 火山引擎 TOS | `tos-<地域>.volces.com` | `TOS4-HMAC-SHA256` | 7 天 |
| Amazon S3 | `s3.<地域>.amazonaws.com` | SigV4 | 7 天 |
| Google Cloud Storage | `storage.googleapis.com` | XML API，HMAC V4 | 7 天 |
| Azure Blob Storage | `<帐户>.blob.core.windows.net` | HTTPS 服务 SAS | 插件限制为 7 天 |
| S3 兼容服务 | 必填(如 `http://localhost:9000`) | SigV4,路径式寻址 | 7 天 |

腾讯云的桶名要填**带 APPID 的全名**,如 `examplebucket-1250000000`。S3 兼容服务(MinIO、Cloudflare R2……)
走路径式寻址(`<接入点>/<桶>/<对象>`)—— 自建服务多半没给每个桶配泛域名;接入点可以写 `http://`。
[Cloudflare R2](https://developers.cloudflare.com/r2/api/s3/presigned-urls/) 的地域填 `auto`，端点填 `<帐户>.r2.cloudflarestorage.com`。MinIO 的地域通常为 `us-east-1`，以实际配置为准。

## Google Cloud Storage 与 Azure Blob

两者的地域都可填 `auto`，接入点留空。插件使用官方 HTTPS 主机。默认签发 1 小时的读取链接，最长 7 天。链接到期前，拿到链接的人都能读取该文件。

- **Google Cloud Storage** 需要服务帐号的 [HMAC 访问 ID 和密钥](https://cloud.google.com/storage/docs/authentication/hmackeys)，桶名栏填实际的桶名。请仅为该桶授予上传、读取和列举所需的权限。插件调用 [XML API](https://cloud.google.com/storage/docs/authentication/signatures)，使用 [V4 的 X-Amz 扩展](https://cloud.google.com/storage/docs/authentication/canonical-requests)，支持分片上传和分页列举。服务帐号 JSON 文件无法用作 HMAC 密钥。
- **Azure Blob Storage** 在桶名栏填容器名，在访问密钥 ID 栏填存储帐户名，密钥栏填该帐户的 Base64 帐户密钥。要求公有云标准终结点和已启用的共享密钥授权。请使用专用存储帐户，密钥可访问整个帐户。插件在本机生成[服务 SAS](https://learn.microsoft.com/zh-cn/rest/api/storageservices/create-service-sas)。对外只返回单个 Blob 的只读权限，内部写入和列举权限单独签发，每次有效 10 分钟。此方式不接受预先生成的 SAS 或 Microsoft Entra 令牌。

## 它解决的那个具体问题

Mosael 是**本地优先**的:素材库里的文件在你自己的盘上,没有公网地址。而有些供应商只收链接 ——
火山方舟 Seedance 的参考视频就是一例。官方文档写得很清楚:

> 请确保 URL 是公网可公开访问的链接(建议存放在 TOS 对象存储服务中,并配置为公共读)

而且它**明确不收 Base64**:参考**图**可以走 data URL,参考**视频**不行。

`storage_upload` 就是那座桥:把素材传上去,交回一条**限时直链**。签名在查询串里,所以
**桶不必设成公共读** —— 那条地址谁拿到谁能下,但过期就失效。它在清单里声明了 `public_url`,
生成时遇到只收链接的那一格而你给的是本地素材,宿主会**自动**调它(配了几个桶就在「设置 → 能力提供方 → 素材外链」里
选默认用哪一个),同一份素材在链接过期之前复用,不重复上传。

## 四个工具

| 工具 | 名字 | 干什么 |
| --- | --- | --- |
| `storage_upload` | 上传到对象存储 | 传一份素材上去,交回限时直链 + 公共读地址。**流式**:大文件分片上传、边传边报进度,可以在分片之间取消 |
| `storage_presign` | 签一条限时直链 | 给桶里已有的对象签一条限时直链 |
| `storage_fetch` | 从对象存储取回 | 把桶里的对象拉回素材库(**交地址,由宿主搬字节** —— 进度、取消、重试都归它)。对象路径声明成 `format: "external_id"`:按桶里的地址取回是导入,不是内容变换,工作流和对话里用,不上画板 |
| `storage_list` | 列出桶里的对象 | 列出某个前缀下的对象,一页最多 1000 条,还有下一页时交回 `next_cursor` |

默认对象键是 `mosael/<内容指纹>/<原文件名>`:两份都叫 `image.png` 的素材不会互相覆盖,
同样的内容重传落在同一个键上。

超过 64 MiB 的文件分片上传，每片可重试。S3 类服务取消后会中止此次分片上传。Azure Blob 用 [Put Block](https://learn.microsoft.com/zh-cn/rest/api/storageservices/put-block) 上传分块，只在全部完成后提交清单。取消时保留已有文件，未提交的分块由 Azure 回收。

失败按原因说人话:桶在别的地域时点名该填哪个地域、密钥不对、没权限、时钟偏差、桶不存在……并带上原始错误码。

## 为什么不用官方 SDK

插件进程是按 stdio 协议跑的短命脚本。装一整个 SDK 只为签几种请求,代价是安装体积、版本冲突,
以及一条我们控制不了的供应链。签名本身是一页纸的算法,纯 `hmac` + `hashlib`:

- `tools/sigv4.py` —— SigV4 系列(S3 / GCS / TOS / OSS)**同源但不同字**:算法名、日期头、scope 结尾、
  密钥派生链的第一步、预签名的参数名各不相同;阿里云 V4 的结构也不同(只签默认那几类头、
  `AdditionalHeaders` 那一行、没有值的查询参数只写名字)。
- `tools/qsign.py` —— 腾讯云 COS 的原生签名,和 SigV4 不是一系。
- `tools/azure_blob.py` 负责 Azure Blob 的服务 SAS、分块提交和容器分页。

`backend/tests/test_object_storage_plugin.py` 核对 Azure SDK 与 Botocore 生成的签名向量，覆盖 Azure、GCS、R2 和 MinIO。其他签名测试见
(`backend/tests/test_*_signature_matches_the_sdk.py`、`test_object_storage_multipart_matches_the_sdk.py`)。

## 扩展方式

`tools/providers.py` 注册签名、默认主机、有效期和桶类型。`tools/storage.py` 负责 HTTP、重试、取消和进度。兼容 S3 的服务共享默认实现，其他协议可在独立模块注册自定义桶类型。

从还带着四个老插件的版本升级时,一次性迁移 `merge-object-storage-plugins` 会把它们原地合进来:连接 id
不变,配置、密钥(不解密,只改键名)、授权、工具开关、「素材外链」的默认、直链缓存、工作流和画板上的节点
都跟着搬,老包的文件夹删掉。这条迁移现已随八版本支持窗口退休;仍停在那些老版本的环境要先升到带它的版本。

## 权限与密钥

支持桶级授权的服务请使用仅限目标桶的子用户或服务帐号。Azure 共享密钥的权限范围见上方说明。插件读得到的只有这个连接的
配置和那一对密钥 —— 它没有数据库、没有 API 令牌、没有媒体目录(那是隔离边界的一部分)。
