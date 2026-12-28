"""后端文案 · 领域层的报错(分区 B1)。

key → {语言: 文案}。规矩见 core/i18n 与 tests/test_backend_i18n.py。
"""

from __future__ import annotations

MESSAGES: dict[str, dict[str, str]] = {
    # ---- B1 · 05_domain ----
    "collabErr_unknownSubjectType": {
        "zh": "不支持的协作对象类型:{kind}",
        "en": "Unsupported collaboration subject type: {kind}",
    },
    "collabErr_subjectNotFound": {
        "zh": "协作对象不存在",
        "en": "The item being discussed doesn't exist.",
    },
    "collabErr_commentEmpty": {
        "zh": "评论不能为空",
        "en": "The comment can't be empty.",
    },
    "collabErr_commentTooLong": {
        "zh": "评论最多 5000 字",
        "en": "A comment can be at most 5000 characters.",
    },
    "collabErr_moveOwnOnly": {
        "zh": "只能移动自己发布的评论",
        "en": "You can only move your own comments.",
    },
    "collabErr_moveCanvasOnly": {
        "zh": "只有画布评论支持移动",
        "en": "Only canvas comments can be moved.",
    },
    "collabErr_editOwnOnly": {
        "zh": "只能编辑自己发布的评论",
        "en": "You can only edit your own comments.",
    },
    "collabErr_commentLength": {
        "zh": "评论需要包含 1 至 5000 字",
        "en": "A comment must be 1 to 5000 characters.",
    },
    "collabErr_commentMalformed": {
        "zh": "评论格式不合法",
        "en": "The comment is malformed.",
    },
    "collabErr_deleteOwnOnly": {
        "zh": "只能删除自己发布的评论",
        "en": "You can only delete your own comments.",
    },
    "fontErr_badType": {
        "zh": "只支持 .ttf / .otf / .ttc / .woff / .woff2 字体文件",
        "en": "Only .ttf, .otf, .ttc, .woff, or .woff2 font files are supported.",
    },
    "fontErr_tooLarge": {
        "zh": "字体文件过大(上限 32MB)",
        "en": "The font file is too large (limit 32 MB).",
    },
    "fontErr_empty": {
        "zh": "字体文件为空",
        "en": "The font file is empty.",
    },
    "fontErr_unreadable": {
        "zh": "无法解析该字体文件,请确认它没有损坏",
        "en": "The font file couldn't be read. Make sure it isn't corrupted.",
    },
    "hostCodeErr_localOnly": {
        "zh": "不隔离执行只在本机桌面版可用 —— 远程部署上「这台电脑」是服务器,不是你的电脑。",
        "en": "Running code without isolation is only available in the local desktop app — on a remote deployment, \"this computer\" is the server, not yours.",
    },
    "hostCodeErr_noPython": {
        "zh": "找不到可用的 Python 解释器。",
        "en": "No usable Python interpreter was found.",
    },
    "hostCodeErr_timeout": {
        "zh": "代码执行超时({seconds}s)",
        "en": "The code timed out after {seconds}s.",
    },
    "hostCodeErr_outputTooLarge": {
        "zh": "代码输出超过上限({limit} KiB)",
        "en": "The code output exceeds the limit ({limit} KiB).",
    },
    "hostCodeErr_failed": {
        "zh": "代码执行出错:{detail}",
        "en": "The code failed: {detail}",
    },
    "hostCodeErr_failedNoReason": {
        "zh": "代码执行出错:子进程没有留下原因",
        "en": "The code failed without giving a reason.",
    },
    "hostCodeErr_badOutput": {
        "zh": "代码输出无法解析(请把结果赋给 output 变量)",
        "en": "The code output couldn't be parsed (assign the result to the output variable).",
    },
    "jobErr_parentFinished": {
        "zh": "父任务已结束,不能再派生任务",
        "en": "The parent job has finished, so it can't start new jobs.",
    },
    "jobErr_alreadyFinished": {
        "zh": "任务已结束,无法取消",
        "en": "The job has already finished and can't be canceled.",
    },
    "jobErr_badReportStatus": {
        "zh": "未知回报状态: {status}",
        "en": "Unknown report status: {status}",
    },
    "jobErr_badLease": {
        "zh": "执行器租约无效,请使用认领返回的 lease_token",
        "en": "Invalid worker lease. Use the lease_token returned when the job was claimed.",
    },
    "lutErr_oneD": {
        "zh": "这是 1D LUT,导出仅支持 3D LUT(.cube)",
        "en": "This is a 1D LUT; export only supports 3D LUTs (.cube).",
    },
    "lutErr_badSize": {
        "zh": ".cube 的 LUT_3D_SIZE 无效",
        "en": "The .cube file has an invalid LUT_3D_SIZE.",
    },
    "lutErr_noSize": {
        "zh": "不是有效的 .cube 文件(缺少 LUT_3D_SIZE)",
        "en": "Not a valid .cube file (LUT_3D_SIZE is missing).",
    },
    "lutErr_sizeOutOfRange": {
        "zh": "LUT_3D_SIZE={size} 超出支持范围 [2, 256]",
        "en": "LUT_3D_SIZE={size} is outside the supported range [2, 256].",
    },
    "lutErr_tooFewRows": {
        "zh": "数据行不足:期望 {expected} 行,实际 {actual} 行",
        "en": "Not enough data rows: expected {expected}, found {actual}.",
    },
    "lutErr_badType": {
        "zh": "只支持 .cube 3D LUT 文件",
        "en": "Only .cube 3D LUT files are supported.",
    },
    "lutErr_tooLarge": {
        "zh": "LUT 文件过大(上限 32MB)",
        "en": "The LUT file is too large (limit 32 MB).",
    },
    "lutErr_notUtf8": {
        "zh": ".cube 必须是 UTF-8 文本",
        "en": "A .cube file must be UTF-8 text.",
    },
    "memberErr_userNotFound": {
        "zh": "没有这个用户名。对方要先有这台 Mosael 的账号:开放注册时他在登录页自己注册;仅限邀请时请部署管理员给他一个邀请码",
        "en": "No such username. They need an account on this Mosael first: with open sign-up they register on the login page; if it's invite-only, ask a deployment admin for an invite code for them.",
    },
    "memberErr_inviteSelf": {
        "zh": "不能邀请自己",
        "en": "You can't invite yourself.",
    },
    "memberErr_alreadyMember": {
        "zh": "对方已是本工作区成员",
        "en": "They're already a member of this workspace.",
    },
    "memberErr_invitePending": {
        "zh": "已经邀请过了,等对方在通知里接受;要换角色,先撤回下面那条邀请",
        "en": "Already invited — waiting for them to accept in their notifications. To change the role, revoke that invitation below first.",
    },
    "memberErr_inviteNotFound": {
        "zh": "邀请不存在",
        "en": "Invitation not found.",
    },
    # 邀请链接(ADR 0054)。
    "memberErr_linkRole": {
        "zh": "邀请链接只能给这几种角色:{roles}。所有者要由所有者在成员列表里当面授予",
        "en": "An invite link can only grant one of these roles: {roles}. Ownership is granted by an owner in the member list.",
    },
    "memberErr_linkUnknown": {
        "zh": "没有这个邀请链接 —— 可能抄错了,或者已经撤回",
        "en": "There's no such invite link — it may be mistyped or already revoked.",
    },
    "memberErr_linkUsed": {
        "zh": "这个邀请链接已经有人用过了(每张只能用一次)。请向发链接的人要一张新的",
        "en": "Someone has already used this invite link (each one works once). Ask whoever sent it for a new one.",
    },
    "memberErr_linkRevoked": {
        "zh": "这个邀请链接已经撤回了。请向发链接的人要一张新的",
        "en": "This invite link has been revoked. Ask whoever sent it for a new one.",
    },
    "memberErr_linkExpired": {
        "zh": "这个邀请链接过了 7 天有效期。请向发链接的人要一张新的",
        "en": "This invite link is past its 7-day validity. Ask whoever sent it for a new one.",
    },
    "memberErr_linkIsForSignup": {
        "zh": "这是一张注册用的邀请(不带工作区),你已经有账号了,用不着它",
        "en": "This invite is for signing up (it doesn't include a workspace), and you already have an account.",
    },
    "memberNotice_joinedByLink": {
        "zh": "{name} 通过邀请链接加入了「{workspace}」",
        "en": "{name} joined “{workspace}” with an invite link",
    },
    "memberNotice_signupRequested": {
        "zh": "{name} 请你放行「{workspace}」的一张邀请链接:让还没账号的人也能凭它注册",
        "en": "{name} asks you to let an invite link for “{workspace}” also sign up people who don't have an account yet",
    },
    "memberErr_inviteHandled": {
        "zh": "邀请已处理过",
        "en": "This invitation has already been handled.",
    },
    "memberErr_notMember": {
        "zh": "不是本工作区成员",
        "en": "Not a member.",
    },
    "memberErr_lastOwnerDemote": {
        "zh": "不能降级最后一个所有者",
        "en": "Can't demote the last owner.",
    },
    "memberErr_onlyOwnerTouchesOwner": {
        "zh": "只有所有者能授予、修改或移除所有者",
        "en": "Only an owner can grant, change or remove the owner role.",
    },
    "memberErr_lastOwnerRemove": {
        "zh": "不能移除最后一个所有者",
        "en": "Can't remove the last owner.",
    },
    "memberErr_lastDeploymentAdmin": {
        "zh": "这是最后一个部署管理员 —— 先把管理员给别人,再删这个账号。",
        "en": "This is the last deployment administrator — make someone else an administrator before deleting this account.",
    },
    "memberErr_usernameTaken": {
        "zh": "这个用户名已经有人用了。",
        "en": "That username is already taken.",
    },
    "memberErr_sharedWorkspaces": {
        "zh": "这些工作区里还有别人,不能跟着账号一起删:{names}。先转让或把他移出去。",
        "en": "Other people are still in these workspaces, so they can't be deleted with the account: {names}. Transfer them or remove those people first.",
    },
    "noteErr_notFound": {
        "zh": "笔记不存在",
        "en": "Note not found.",
    },
    "noteErr_tagTooLong": {
        "zh": "标签或专题名称不能超过 80 字",
        "en": "Tag and topic names can be at most 80 characters.",
    },
    "noteErr_projectNotFound": {
        "zh": "项目不存在",
        "en": "Project not found.",
    },
    "noteErr_sourceNotInWorkspace": {
        "zh": "引用来源不存在于当前工作区",
        "en": "The referenced source isn't in this workspace.",
    },
    "noteErr_referencedTrashed": {
        "zh": "引用的笔记已在回收站",
        "en": "The referenced note is in the trash.",
    },
    "noteErr_versionNotFound": {
        "zh": "引用版本不存在",
        "en": "The referenced version doesn't exist.",
    },
    "noteErr_changedElsewhere": {
        "zh": "笔记已被其他操作更新，请保留草稿并重新载入",
        "en": "The note was changed elsewhere. Keep your draft and reload.",
    },
    "noteErr_restoreFirst": {
        "zh": "请先从回收站恢复笔记",
        "en": "Restore the note from the trash first.",
    },
    "noteErr_referencedTrashedRestore": {
        "zh": "引用的笔记已在回收站，请先恢复笔记",
        "en": "The referenced note is in the trash. Restore it first.",
    },
    "noteErr_rangeOrder": {
        "zh": "结束时间必须晚于开始时间",
        "en": "The end time must be after the start time.",
    },
    "noteErr_badUrl": {
        "zh": "来源链接必须是有效网址",
        "en": "The source link must be a valid URL.",
    },
    "noteErr_urlScheme": {
        "zh": "来源链接必须是 http 或 https 地址",
        "en": "The source link must be an http or https URL.",
    },
    "noteErr_sourceIdEmpty": {
        "zh": "来源 ID 不能为空",
        "en": "The source ID can't be empty.",
    },
    # ---- 按段改笔记(domain/notes/passages,智能体的 edit_note):读的人多半是模型,说清怎么改对 ----
    "noteErr_passageNoOps": {
        "zh": "edit_note 需要一个非空的 operations 列表",
        "en": "edit_note needs a non-empty operations list.",
    },
    "noteErr_passageOpUnknown": {
        "zh": "第 {index} 条的 kind 只能是 replace 或 insert,收到的是 {kind}",
        "en": "Operation #{index}: kind must be replace or insert, got {kind}.",
    },
    "noteErr_passageTextMissing": {
        "zh": "第 {index} 条缺 text(新内容;要删掉一段就给空字符串)",
        "en": "Operation #{index} is missing text (the new content; use an empty string to delete a passage).",
    },
    "noteErr_passageInsertWhere": {
        "zh": "第 {index} 条 insert 要在 after(插在这段原文后面)和 before(插在前面)里恰好给一个",
        "en": "Operation #{index}: an insert needs exactly one of after (insert after this text) or before (insert before it).",
    },
    "noteErr_passageAnchorEmpty": {
        "zh": "第 {index} 条的 {field} 是空的:要给笔记里现有的一段原文",
        "en": "Operation #{index}: {field} is empty; give a passage that is in the note now.",
    },
    "noteErr_passageNotFound": {
        "zh": "第 {index} 条的 {field} 在笔记里找不到:「{excerpt}」。原文要逐字一致(含标点、空格和 Markdown 符号),先用 read_note 读出来再照抄",
        "en": "Operation #{index}: {field} is not in the note: “{excerpt}”. It must match exactly (punctuation, spaces and Markdown marks included); read_note first and copy it.",
    },
    "noteErr_passageAmbiguous": {
        "zh": "第 {index} 条的 {field} 在笔记里出现了 {count} 次,改哪一处说不清:把原文取长一点,带上前后文,让它只出现一次",
        "en": "Operation #{index}: {field} appears {count} times in the note, so which one is meant is unclear. Quote a longer passage with its surroundings so it appears only once.",
    },
    "permErr_needsEditor": {
        "zh": "你在这个工作区是「只读」,这一步要「编辑」或以上的角色。请工作区的管理员在「设置 → 团队与成员」里调整",
        "en": "You're a Viewer in this workspace; this needs Editor or above. Ask a workspace admin to change your role in Settings → Team & members.",
    },
    "permErr_needsAdmin": {
        "zh": "这一步要这个工作区的「管理员」或「所有者」来做。请找他们,或请他们在「设置 → 团队与成员」里调整你的角色",
        "en": "This needs a workspace Admin or Owner. Ask one of them, or ask them to change your role in Settings → Team & members.",
    },
    "permErr_needsOwner": {
        "zh": "这一步只有这个工作区的「所有者」能做",
        "en": "Only the workspace Owner can do this.",
    },
    "permErr_deploymentAdminOnly": {
        "zh": "这项设置属于整个部署,只有部署管理员能改",
        "en": "This setting applies to the whole deployment; only a deployment administrator can change it.",
    },
    "permErr_providerNotFound": {
        "zh": "供应商不存在",
        "en": "Provider not found.",
    },
    "permErr_providerManagedByPlugin": {
        "zh": "这条连接由插件管理,请到插件页修改",
        "en": "This connection is managed by a plugin. Change it from the Plugins page.",
    },
    "poemErr_noToken": {
        "zh": "今日诗词没有返回 token",
        "en": "The daily poem service returned no token.",
    },
    "poemErr_empty": {
        "zh": "今日诗词返回了空句子",
        "en": "The daily poem service returned an empty line.",
    },
    "poemErr_requestFailed": {
        "zh": "请求失败:{detail}",
        "en": "Request failed: {detail}",
    },
    "poemErr_unreachable": {
        "zh": "今日诗词不可达",
        "en": "The daily poem service is unreachable.",
    },
    "credLeaseErr_busy": {
        "zh": "凭据正被另一次刷新占用,请重试",
        "en": "The credential is being refreshed by another request. Try again.",
    },
    "credLeaseErr_superseded": {
        "zh": "租约已被顶替,本次刷新结果不予写入",
        "en": "The lease was taken over, so this refresh result wasn't saved.",
    },
    "credLeaseErr_expired": {
        "zh": "租约已超时,本次刷新结果不予写入",
        "en": "The lease expired, so this refresh result wasn't saved.",
    },
    "credLeaseErr_providerNotFound": {
        "zh": "供应商不存在",
        "en": "Provider not found.",
    },
    "credLeaseErr_badCredential": {
        "zh": "凭据格式无法识别(缺少 type)",
        "en": "Unrecognized credential format (missing \"type\").",
    },
    "providerHealth_credentialRejected": {
        "zh": "凭据被拒",
        "en": "Credentials rejected",
    },
    "providerErr_modelIdRequired": {
        "zh": "模型 id 不能为空",
        "en": "Model id can't be empty.",
    },
    "quotaErr_noUsageWindow": {
        "zh": "响应里没有可识别的用量窗口",
        "en": "The response has no recognizable usage window.",
    },
    "quotaErr_noQuotaWindow": {
        "zh": "响应里没有可识别的额度窗口",
        "en": "The response has no recognizable quota window.",
    },
    "quotaErr_missingField": {
        "zh": "响应缺少 {field}",
        "en": "The response is missing \"{field}\".",
    },
    "quotaErr_noQuota": {
        "zh": "响应里没有可识别的额度",
        "en": "The response has no recognizable quota.",
    },
    "quotaErr_credentialExpired": {
        "zh": "凭据已过期。在对话里发一条消息会自动刷新;仍失败请重新授权登录。",
        "en": "The credential has expired. Sending a chat message refreshes it automatically; if that still fails, sign in again.",
    },
    "quotaErr_forbidden": {
        "zh": "该账号没有访问这个额度接口的权限",
        "en": "This account isn't allowed to access this quota endpoint.",
    },
    "quotaErr_rateLimited": {
        "zh": "对方限流,稍后再试",
        "en": "Rate limited by the provider. Try again later.",
    },
    "quotaErr_notObject": {
        "zh": "响应不是对象",
        "en": "The response isn't a JSON object.",
    },
    "quotaErr_unsupported": {
        "zh": "该供应商不提供额度查询",
        "en": "This provider doesn't offer quota lookup.",
    },
    "quotaErr_notSignedIn": {
        "zh": "尚未授权登录",
        "en": "Not signed in yet.",
    },
    "quotaErr_requestFailed": {
        "zh": "查询失败:{detail}",
        "en": "Lookup failed: {detail}",
    },
    "quotaErr_unparseable": {
        "zh": "响应无法解析:{detail}",
        "en": "The response couldn't be parsed: {detail}",
    },
    "sceneErr_tooLargeGlb": {
        "zh": "模型超出上限 {limit} MB。把贴图换成 KTX2、几何用 Draco 压一下(Mosael 都能解),或者在 Blender 里隐藏用不到的物体、把贴图降到 2K。",
        "en": "The model exceeds the {limit} MB limit. Convert textures to KTX2 and compress geometry with Draco (Mosael can decode both), or hide unused objects in Blender and reduce textures to 2K.",
    },
    "sceneErr_tooLargeGlbSized": {
        "zh": "模型超出上限 {limit} MB（这份 {actual} MB）。把贴图换成 KTX2、几何用 Draco 压一下(Mosael 都能解),或者在 Blender 里隐藏用不到的物体、把贴图降到 2K。",
        "en": "The model exceeds the {limit} MB limit (this one is {actual} MB). Convert textures to KTX2 and compress geometry with Draco (Mosael can decode both), or hide unused objects in Blender and reduce textures to 2K.",
    },
    "sceneErr_tooLargeGltf": {
        "zh": "模型超出上限 {limit} MB。改导出 GLB —— 内嵌 glTF 要整份解析，所以它的上限低得多。GLB 可以到 {glbLimit} MB。也可以在 Blender 里隐藏用不到的物体、把贴图降到 2K。",
        "en": "The model exceeds the {limit} MB limit. Export GLB instead — embedded glTF has to be parsed whole, so its limit is much lower; GLB can go up to {glbLimit} MB. You can also hide unused objects in Blender and reduce textures to 2K.",
    },
    "sceneErr_tooLargeGltfSized": {
        "zh": "模型超出上限 {limit} MB（这份 {actual} MB）。改导出 GLB —— 内嵌 glTF 要整份解析，所以它的上限低得多。GLB 可以到 {glbLimit} MB。也可以在 Blender 里隐藏用不到的物体、把贴图降到 2K。",
        "en": "The model exceeds the {limit} MB limit (this one is {actual} MB). Export GLB instead — embedded glTF has to be parsed whole, so its limit is much lower; GLB can go up to {glbLimit} MB. You can also hide unused objects in Blender and reduce textures to 2K.",
    },
    "sceneErr_needsGltf2": {
        "zh": "需要 glTF 2.0 格式的模型。",
        "en": "The model must be in glTF 2.0 format.",
    },
    "sceneErr_tooDeep": {
        "zh": "模型的结构嵌套太深，无法导入。",
        "en": "The model is nested too deeply to import.",
    },
    "sceneErr_externalRefs": {
        "zh": "请导出自包含的 GLB（或把资源内嵌进 glTF）—— 模型里引用的外部文件和网址不会被读取。",
        "en": "Export a self-contained GLB (or embed resources in the glTF) — external files and URLs referenced by the model aren't read.",
    },
    "sceneErr_tooComplex": {
        "zh": "模型有 {nodes} 个节点、{meshes} 个网格，超出实时编辑的上限（5000 / 2000）。请在 Blender 里合并物体或减少细分后重试。",
        "en": "The model has {nodes} nodes and {meshes} meshes, over the real-time editing limit (5000 / 2000). Merge objects or reduce subdivision in Blender and try again.",
    },
    "sceneErr_badGlb": {
        "zh": "这不是一个有效的 GLB 文件（文件头读不通）。",
        "en": "This isn't a valid GLB file (its header can't be read).",
    },
    "sceneErr_unreadableModel": {
        "zh": "无法读取这份模型:{detail}",
        "en": "Couldn't read this model: {detail}",
    },
    "sceneErr_sceneNotFound": {
        "zh": "3D 场景不存在",
        "en": "3D scene not found.",
    },
    "sceneErr_modelNotInWorkspace": {
        "zh": "导入的模型不属于这个工作区",
        "en": "The imported model doesn't belong to this workspace.",
    },
    "sceneErr_changedKeepDraft": {
        "zh": "场景已在别处被修改。请保留草稿并重新载入后再保存。",
        "en": "Scene changed elsewhere. Keep your draft and reload before saving.",
    },
    "sceneErr_changed": {
        "zh": "场景已在别处被修改",
        "en": "Scene changed elsewhere.",
    },
    "sceneErr_usedByBoards": {
        "zh": "还有画板在用这个场景:{names}。先把它们里面的这个 3D 节点删掉。",
        "en": "Boards still use this scene: {names}. Delete the 3D node from them first.",
    },
    "sceneErr_usedByEntities": {
        "zh": "还有场景资产关联着这个 3D 场景:{names}。先把它们的「3D 场景」换掉或清空。",
        "en": "Location assets still point at this 3D scene: {names}. Change or clear their 3D scene first.",
    },
    "sceneErr_modelNotFound": {
        "zh": "模型不存在",
        "en": "Model not found.",
    },
    "sceneErr_usedByScenes": {
        "zh": "还有场景在用这份模型:{names}。先把它们里面的这件物体删掉。",
        "en": "Scenes still use this model: {names}. Delete the object from them first.",
    },
    "sceneErr_modelUsedByEntities": {
        "zh": "还有道具资产关联着这份模型:{names}。先把它们的「3D 模型」换掉或清空。",
        "en": "Prop assets still point at this model: {names}. Change or clear their 3D model first.",
    },
    "sceneErr_objectOpNeedsId": {
        "zh": "每个物体操作都需要一个 id",
        "en": "Every object operation needs an id.",
    },
    "sceneErr_unknownViews": {
        "zh": "不认识的视角 {views};可选 shot、{choices}",
        "en": "Unknown view {views}; choose shot or one of {choices}",
    },
    "sceneErr_badRender": {
        "zh": "render 只能是 {choices}",
        "en": "render must be one of {choices}.",
    },
    "sceneErr_badReferenceUse": {
        "zh": "3D 参考的用法只能是 {choices}",
        "en": "A 3D reference is used as one of: {choices}.",
    },
    "sceneErr_referenceUseVideoOnly": {
        "zh": "首尾帧和运镜参考只给视频用;图片用构图参考",
        "en": "First/last frames and camera-move references are for video; images use the composition reference.",
    },
    "sceneErr_referenceRoleUnsupported": {
        "zh": "这个模型不收 {role},换一种 3D 参考的用法,或换一个收它的模型",
        "en": "This model does not accept {role}. Pick another way to use the 3D reference, or a model that accepts it.",
    },
    "sceneRef_image": {
        "zh": "参考图是 3D 场景「{name}」的白模渲染:只沿用它的构图、机位视角、人物站位和光的方向。",
        "en": "The reference image is a blockout render of the 3D scene \"{name}\": take only its composition, camera angle, where the people stand and where the light comes from.",
    },
    "sceneRef_frames": {
        "zh": "首帧和尾帧是 3D 场景「{name}」的白模渲染:只沿用构图、机位、人物站位和光的方向。",
        "en": "The first and last frames are blockout renders of the 3D scene \"{name}\": take only the composition, camera, where the people stand and where the light comes from.",
    },
    "sceneRef_video": {
        "zh": "参考视频是 3D 场景「{name}」的白模预演:只沿用它的运镜、机位节奏、构图和人物走位。",
        "en": "The reference video is a blockout previs of the 3D scene \"{name}\": take only its camera moves, pacing, composition and how the people move.",
    },
    "sceneRef_realism": {
        "zh": "白模的纯色、无材质外观只是占位 —— 成品要完整写实,每样东西都换成真实的材质、纹理与细节,不要出现灰模或未上材质的表面。",
        "en": "The flat, untextured blockout look is only a placeholder. The result must be fully realistic, with real materials, textures and detail everywhere; no grey models or untextured surfaces.",
    },
    "sceneRef_figure": {
        "zh": "白模里颜色为 {color} 的人偶是「{name}」。",
        "en": "The figure coloured {color} in the blockout is \"{name}\".",
    },
    "sceneRef_cameraMove": {"zh": "运镜:{move}。", "en": "Camera: {move}."},
    "sceneErr_pickShot": {
        "zh": "这个场景有好几个镜头({shots}),要指定渲哪一个",
        "en": "This scene has several shots ({shots}); pick the one to render.",
    },
    "sceneErr_projectNotInWorkspace": {
        "zh": "要归档到的项目不在这个 3D 场景所在的工作区里",
        "en": "The project to file the renders under isn't in this 3D scene's workspace.",
    },
    "schedErr_workflowMissing": {
        "zh": "任务绑定的工作流不存在",
        "en": "The workflow bound to this task doesn't exist.",
    },
    "schedErr_workflowNotRunnable": {
        "zh": "绑定的工作流「{name}」带着这个任务的参数跑不起来:{reason}",
        "en": "The bound workflow “{name}” can't run with this task's parameters: {reason}",
    },
    "schedNotice_runFailed": {"zh": "定时任务没跑起来:{name}", "en": "Scheduled task didn't start: {name}"},
    # 有人改了被你的定时任务绑着的工作流(ADR 0047 D10):只提醒,不拦。
    "schedNotice_awaitingApproval": {
        "zh": "定时任务「{name}」等你确认工作流的新版本",
        "en": "Scheduled task “{name}” is waiting for you to approve a workflow change",
    },
    "schedNotice_awaitingApprovalBody": {
        "zh": "{saver} 改了工作流「{workflow}」(v{revision})。你认可这一版之前,这个任务到点会停下,不花你的 AI 连接和插件连接。去定时任务页看改了什么、点「认可这一版」",
        "en": "{saver} changed the workflow “{workflow}” (v{revision}). Until you approve this version, the task will stop when it's due instead of spending your AI and plugin connections. Open Scheduled tasks to review the change and click “Approve this version”.",
    },
    "schedNotice_disabled": {
        "zh": "定时任务跑不起来,已停用:{name}",
        "en": "Scheduled task can't run and was turned off: {name}",
    },
    "schedErr_workflowGone": {
        "zh": "绑定的工作流已删除,这个任务不能启用或运行。删掉它,或新建一个绑到现有工作流上的任务",
        "en": "The workflow bound to this task was deleted, so it can't be enabled or run. Delete it, or create a new task bound to an existing workflow.",
    },
    "schedErr_notWebhook": {
        "zh": "只有 Webhook 触发的任务才有触发密钥",
        "en": "Only webhook-triggered tasks have a trigger secret.",
    },
    "hookErr_taskNotFound": {
        "zh": "任务不存在",
        "en": "Task not found.",
    },
    "hookErr_badSecret": {
        "zh": "触发密钥不对(可能已经重置过)",
        "en": "Invalid trigger secret (it may have been reset).",
    },
    "hookErr_runNotFound": {
        "zh": "这个任务没有这次运行",
        "en": "This task has no such run.",
    },
    "schedErr_unsupportedKind": {
        "zh": "定时任务不支持这种任务:{kind}",
        "en": "Scheduled tasks don't support this kind of task: {kind}",
    },
    "schedErr_badKind": {
        "zh": "定时任务只能是:{kinds}",
        "en": "A scheduled task must be one of: {kinds}",
    },
    "schedErr_busy": {
        "zh": "这个任务上一次还没跑完",
        "en": "The previous run of this task hasn't finished yet.",
    },
    "schedErr_disabled": {
        "zh": "定时任务已停用",
        "en": "The scheduled task is disabled.",
    },
    "schedErr_onceNeedsRunAt": {
        "zh": "单次执行需要 run_at",
        "en": "A one-time schedule needs run_at.",
    },
    "schedErr_intervalNeedsSeconds": {
        "zh": "按间隔执行需要一个正的秒数",
        "en": "An interval schedule needs a positive number of seconds.",
    },
    "schedErr_weeklyNeedsWeekday": {
        "zh": "每周执行需要 weekday 0-6(周一为 0)",
        "en": "A weekly schedule needs weekday 0-6 (Monday = 0).",
    },
    "schedErr_unsupportedTrigger": {
        "zh": "不支持的触发方式:{trigger}",
        "en": "Unsupported trigger type: {trigger}",
    },
    "schedErr_badTime": {
        "zh": "time 必须是 HH:MM",
        "en": "time must be HH:MM.",
    },
    "schedErr_badRunAt": {
        "zh": "run_at 必须是 ISO 日期时间",
        "en": "run_at must be an ISO datetime.",
    },
    # ---- 工作流触发器:飞书消息叫起一次运行(ADR 0065)----
    # 存进库里的失败原因(运行记录、通知正文)与接口的 422 说同一句话。
    "triggerErr_noMessageTypes": {
        "zh": "至少要认一种消息类型",
        "en": "Pick at least one kind of message to accept.",
    },
    "triggerErr_badMessageType": {
        "zh": "认不了这种消息类型:{kinds}。只能是:{allowed}",
        "en": "Unsupported message type(s): {kinds}. Allowed: {allowed}",
    },
    "triggerErr_badPlaceholder": {
        "zh": "入参映射里用了认不出的占位符:{names}。能用的是:{allowed}",
        "en": "The parameter mapping uses unknown placeholder(s): {names}. Available: {allowed}",
    },
    "triggerErr_badLimit": {
        "zh": "每分钟最多跑几次要在 1 到 {max} 之间",
        "en": "Runs per minute must be between 1 and {max}.",
    },
    "triggerErr_badParam": {
        "zh": "入参映射里的参数名不能为空",
        "en": "A parameter name in the mapping can't be empty.",
    },
    "triggerErr_badName": {
        "zh": "触发器要有个名字",
        "en": "A trigger needs a name.",
    },
    "triggerErr_botNotInWorkspace": {
        "zh": "这个机器人不在这个工作区里",
        "en": "That bot isn't in this workspace.",
    },
    "triggerErr_workflowNotFound": {
        "zh": "工作流不在这个工作区里",
        "en": "That workflow isn't in this workspace.",
    },
    # 起跑成功时回群里的那一句(ADR 0065 §3:用户据此看出「这次是触发器起的」)。
    "triggerReceipt": {
        "zh": "已按触发器「{trigger}」开始运行「{workflow}」",
        "en": "Trigger “{trigger}” started a run of “{workflow}”",
    },
    "triggerRefused_workflowGone": {
        "zh": "工作流已删除,触发器已停用",
        "en": "The workflow was deleted, so this trigger was turned off.",
    },
    "triggerRefused_notRunnable": {
        "zh": "工作流「{workflow}」跑不起来:{reason}",
        "en": "The workflow “{workflow}” can't run: {reason}",
    },
    "triggerRefused_failed": {
        "zh": "起运行的时候出错了:{reason}",
        "en": "Starting the run failed: {reason}",
    },
    # 站内通知:拒绝 / 失败时喊主人(群里不喊配置错误,见 ADR 0065 §5)。
    "triggerNotice_refusedTitle": {
        "zh": "触发器「{trigger}」没能起运行",
        "en": "Trigger “{trigger}” couldn't start a run",
    },
    "triggerNotice_refusedBody": {
        "zh": "「{workflow}」:{reason}",
        "en": "“{workflow}”: {reason}",
    },
    # 跑完把结果发回群里的那几句(可关,见 WorkflowTrigger.reply_in_chat)。
    "triggerResult_done": {
        "zh": "「{workflow}」跑完了(触发器「{trigger}」)",
        "en": "“{workflow}” finished (trigger “{trigger}”)",
    },
    "triggerResult_noOutput": {
        "zh": "「{workflow}」跑完了,这次没有文字产出(产出在 Mosael 的运行历史里)",
        "en": "“{workflow}” finished with no text output (see the run history in Mosael)",
    },
    "triggerResult_failed": {
        "zh": "「{workflow}」这次运行失败了:{reason}",
        "en": "The run of “{workflow}” failed: {reason}",
    },
    "triggerResult_cancelled": {
        "zh": "「{workflow}」这次运行被停下了",
        "en": "The run of “{workflow}” was stopped.",
    },
    # 这台电脑上的文件是部署主人的私有资源(见 domain/host_files)。说的是怎么办。
    "hostErr_notAbsolute": {
        "zh": "本机文件路径必须是绝对路径",
        "en": "A file path on this computer must be absolute.",
    },
    "hostErr_notAFile": {
        "zh": "这个路径不是一个存在的文件",
        "en": "That path isn't an existing file.",
    },
    "hostErr_notReadable": {
        "zh": "这台电脑上的文件属于部署管理员,只有管理员能直接读。请改用素材库里的素材,或请管理员把所在文件夹加进「共享给成员的本机文件夹」",
        "en": "Files on this computer belong to the deployment admin, and only admins can read them directly. Use an asset from the library instead, or ask an admin to add the folder to “Folders shared with members”.",
    },
    # 往网页上传框塞的文件(见 host_files.upload_source):素材和本机路径只能给一个。
    "hostCmdErr_notAllowed": {
        "zh": "本机命令 {command} 不在允许列表里",
        "en": "The local command {command} is not allowed.",
    },
    "hostCmdErr_argsTooLarge": {
        "zh": "本机命令参数太多(最多 {limit} 个)",
        "en": "Too many local command arguments (max {limit}).",
    },
    "hostCmdErr_timeoutRange": {
        "zh": "本机命令超时必须在 1–{max} 秒之间",
        "en": "The local command timeout must be between 1 and {max} seconds.",
    },
    "hostCmdErr_missing": {
        "zh": "这台电脑上找不到命令 {command}",
        "en": "The command {command} isn't available on this computer.",
    },
    "hostCmdErr_exitCode": {
        "zh": "命令退出码 {code}",
        "en": "The command exited with code {code}.",
    },
    "hostCmdErr_logTooLarge": {
        "zh": "后台命令的输出超过 {limit} KiB,已停下",
        "en": "The background command wrote more than {limit} KiB of output and was stopped.",
    },
    "hostCmdErr_notCommandJob": {
        "zh": "这个任务不是后台本机命令,没有可读的输出",
        "en": "This job isn't a background local command, so there is no output to read.",
    },
    "hostCmdErr_readRange": {
        "zh": "offset 不能为负,length 要在 1–{max} 之间",
        "en": "offset can't be negative and length must be between 1 and {max}.",
    },
    "scriptErr_notAbsolute": {
        "zh": "脚本路径必须是绝对路径:{script}",
        "en": "The script path must be absolute: {script}",
    },
    "scriptErr_notFound": {
        "zh": "找不到这个脚本文件:{script}",
        "en": "Script file not found: {script}",
    },
    "scriptErr_noInterpreter": {
        "zh": "无法判断脚本 {script} 用什么解释器执行,请在 interpreter 里指定(例如 python3、node、/bin/bash)",
        "en": "Could not determine an interpreter for {script}; pass one explicitly (for example python3, node, /bin/bash).",
    },
    "scriptErr_badFrom": {
        "zh": "from 参数只支持 skill:<技能名> 或 path（或留空）,收到:{value}",
        "en": "The from argument must be skill:<skill-name> or path (or empty); got: {value}",
    },
    # 「先计划」权限档(domain/agent/plan_mode,ADR 0125 决定 6)。头一句是给模型看的:它据此改走 propose_plan。
    "planErr_toolNeedsPlan": {
        "zh": "这段对话在「先计划」档:{tool} 会改东西,先用只读工具把情况查清楚,再用 propose_plan 交一份计划,人批了才能动手。",
        "en": "This conversation is in Plan-first mode: {tool} changes things. Investigate with read-only tools, then submit a plan with propose_plan; you can act once it is approved.",
    },
    "planErr_notPlanning": {
        "zh": "这段对话不在「先计划」档,不用提计划,直接做就行。",
        "en": "This conversation isn't in Plan-first mode, so there is no plan to submit. Go ahead.",
    },
    "planErr_empty": {
        "zh": "计划是空的",
        "en": "The plan is empty.",
    },
    "planErr_tooLong": {
        "zh": "计划太长了(最多 {limit} 字),拆成几步分别提",
        "en": "The plan is too long (max {limit} characters). Split it and propose the parts separately.",
    },
    "planErr_noSession": {
        "zh": "这张计划卡不属于哪段对话了,批不了",
        "en": "This plan card no longer belongs to a conversation, so it can't be approved.",
    },
    # 按内容搜(domain/host_grep,ADR 0125 决定 6)。
    "hostGrepErr_emptyPattern": {
        "zh": "搜索模式不能为空",
        "en": "The search pattern can't be empty.",
    },
    "hostGrepErr_badPattern": {
        "zh": "搜索模式不是合法的正则:{detail}",
        "en": "The search pattern isn't a valid regular expression: {detail}",
    },
    "hostGrepErr_contextRange": {
        "zh": "上下文行数必须在 0–{max} 之间",
        "en": "Context lines must be between 0 and {max}.",
    },
    "hostGrepErr_timeout": {
        "zh": "搜索超过 {seconds} 秒没有结束,请缩小目录或加上 glob",
        "en": "The search didn't finish within {seconds} seconds. Narrow the folder or add a glob.",
    },
    "hostGrepErr_missing": {
        "zh": "这个路径不存在",
        "en": "That path doesn't exist.",
    },
    # 局部改(domain/host_edits):任何一条都表示「一个字都没有写」。
    "hostEditErr_noEdits": {
        "zh": "没有给出要改的内容(edits 至少一段)",
        "en": "No edits were given (edits needs at least one entry).",
    },
    "hostEditErr_tooMany": {
        "zh": "一次最多改 {max} 段",
        "en": "At most {max} edits per call.",
    },
    "hostEditErr_shape": {
        "zh": "第 {index} 段要写成 {{\"old\": \"…\", \"new\": \"…\"}},两个都是字符串",
        "en": "Edit {index} must be {{\"old\": \"…\", \"new\": \"…\"}} with both as strings.",
    },
    "hostEditErr_emptyOld": {
        "zh": "第 {index} 段的 old 是空的;要在文件末尾加内容,把最后几行写进 old 再在 new 里接上",
        "en": "Edit {index} has an empty old. To append, put the last lines in old and extend them in new.",
    },
    "hostEditErr_noop": {
        "zh": "第 {index} 段的 old 和 new 一样,什么都不会改",
        "en": "Edit {index} has the same old and new, so it changes nothing.",
    },
    "hostEditErr_notFound": {
        "zh": "第 {index} 段的 old 在文件里找不到(前面几段改完之后);没有写入任何内容,请重读文件再改",
        "en": "Edit {index}: old wasn't found (after the earlier edits). Nothing was written; re-read the file and retry.",
    },
    "hostEditErr_ambiguous": {
        "zh": "第 {index} 段的 old 在文件里出现了 {count} 次;没有写入任何内容,请多带几行上下文让它只出现一次",
        "en": "Edit {index}: old occurs {count} times. Nothing was written; include more surrounding lines so it is unique.",
    },
    "hostEditErr_tooLarge": {
        "zh": "文件超过 {limit} MiB,不能局部改",
        "en": "The file is larger than {limit} MiB and can't be edited.",
    },
    "hostEditErr_binary": {
        "zh": "这是二进制文件,不能按文字改",
        "en": "This is a binary file and can't be edited as text.",
    },
    "hostEditErr_notUtf8": {
        "zh": "文件不是 UTF-8 编码的文字,不能局部改",
        "en": "The file isn't UTF-8 text and can't be edited.",
    },
    "hostEditErr_resultTooLarge": {
        "zh": "改完的文件会超过 {limit} KiB,没有写入",
        "en": "The edited file would exceed {limit} KiB, so nothing was written.",
    },
    "hostErr_notTrusted": {
        "zh": "这个路径不在信任目录里。请让管理员把文件夹加到共享目录,或改用信任目录里的文件",
        "en": "That path isn't in a trusted folder. Ask an admin to share the folder, or use a file inside a trusted folder.",
    },
    "hostErr_notADirectory": {
        "zh": "这个路径不是一个存在的文件夹",
        "en": "That path isn't an existing folder.",
    },
    "hostErr_uploadBothSources": {
        "zh": "素材和本机路径只能填一个:请清空其中一个",
        "en": "Fill in either an asset or a path on this computer, not both. Clear one of them.",
    },
    "hostErr_uploadNeedsSource": {
        "zh": "没有要上传的文件:请选一个素材,或填一个本机路径",
        "en": "There's nothing to upload. Choose an asset or enter a path on this computer.",
    },
    "hostErr_uploadAssetMissing": {
        "zh": "要上传的素材不存在,或不在这个工作区里",
        "en": "The asset to upload doesn't exist or isn't in this workspace.",
    },
    "hostErr_uploadAssetNoFile": {
        "zh": "这份素材没有文件,传不了",
        "en": "This asset has no file to upload.",
    },
    "hostErr_codeNeedsAdmin": {
        "zh": "在这台电脑上直接运行代码能读写它的任何文件,只有部署管理员能批准",
        "en": "Running code directly on this computer can read and write any of its files, so only a deployment admin can approve it.",
    },
    "hostErr_folderNotAbsolute": {
        "zh": "共享文件夹必须是绝对路径:{path}",
        "en": "A shared folder must be an absolute path: {path}",
    },
    "hostErr_folderMissing": {
        "zh": "这台电脑上没有这个文件夹:{path}",
        "en": "There's no such folder on this computer: {path}",
    },
    "hostErr_folderIsRoot": {
        "zh": "不能共享根目录 —— 那等于把整台电脑交出去。请选具体的文件夹",
        "en": "The root directory can't be shared — that would hand over the whole computer. Pick a specific folder.",
    },
    # 跑的人用得了,但被执行的那一版是别人改的(见 domain/authority)。说的是怎么办:请主人认可这一版。
    "shareErr_notVouched": {
        "zh": "工作流「{workflow}」的 v{revision} 是别人改的,它要用的这份资源不归改它的人用。请资源的主人打开这个工作流,确认改动后点「认可这一版」",
        "en": "Version v{revision} of the workflow “{workflow}” was changed by someone else, and they can't use what it needs here. Ask the owner to open the workflow, review the change and click “Approve this version”.",
    },
    "shareErr_notVouched_publishAccount": {
        "zh": "工作流「{workflow}」的 v{revision} 是别人改的,而它要用一个改它的人用不了的私有发布账号。请账号主人打开这个工作流,确认改动后点「认可这一版」",
        "en": "Version v{revision} of the workflow “{workflow}” was changed by someone else, and it publishes with a private account they can't use. Ask the account's owner to open the workflow, review the change and click “Approve this version”.",
    },
    "shareErr_notVouched_browserProfile": {
        "zh": "工作流「{workflow}」的 v{revision} 是别人改的,而它要用一个改它的人用不了的私有浏览器档案。请档案主人打开这个工作流,确认改动后点「认可这一版」",
        "en": "Version v{revision} of the workflow “{workflow}” was changed by someone else, and it uses a private browser profile they can't use. Ask the profile's owner to open the workflow, review the change and click “Approve this version”.",
    },
    "hostErr_notVouched": {
        "zh": "工作流「{workflow}」的 v{revision} 是别人改的,而它要读这台电脑上的文件。请部署管理员打开这个工作流,确认改动后点「认可这一版」",
        "en": "Version v{revision} of the workflow “{workflow}” was changed by someone else, and it reads files on this computer. Ask a deployment admin to open the workflow, review the change and click “Approve this version”.",
    },
    # 花某人的 AI 连接 / 插件连接(钥匙和额度)也要那一版有他担保(ADR 0047,见 domain/authority.ensure_vouched_to_spend)。
    "spendErr_notVouched": {
        "zh": "工作流「{workflow}」的 v{revision} 是别人改的,而它要用连接「{connection}」—— 花的是连接主人的钥匙和额度。请连接的主人打开这个工作流,确认改动后点「认可这一版」",
        "en": "Version v{revision} of the workflow “{workflow}” was changed by someone else, and it uses the connection “{connection}” — spending its owner's key and quota. Ask the connection's owner to open the workflow, review the change and click “Approve this version”.",
    },
    # 管私有身份只认主人(见 domain/sharing.ensure_manageable)。共享是借出去用,不是交出去管。
    "shareErr_notManageable": {
        "zh": "这份资源属于别人,只有主人能改、停用或删除它",
        "en": "This belongs to someone else, so only its owner can change, disable or delete it.",
    },
    "shareErr_notManageable_publishAccount": {
        "zh": "这个发布账号属于别人。共享给你只是可以用它发布 —— 改名、停用、改代理、复检、退出登录和删除只有主人能做",
        "en": "This publishing account belongs to someone else. Sharing it lets you publish with it — only its owner can rename, disable, change the proxy, recheck, sign out or delete it.",
    },
    "shareErr_notManageable_browserProfile": {
        "zh": "这个浏览器档案属于别人。共享给你只是可以用它 —— 改名、停用、改代理、清除登录数据和删除只有主人能做",
        "en": "This browser profile belongs to someone else. Sharing it lets you use it — only its owner can rename, disable, change the proxy, clear its sign-in data or delete it.",
    },
    "shareErr_notManageable_agentSession": {
        "zh": "这条对话是同事共享给你看的。在里面发消息、答选择卡、批确认卡,以及改名、删除、收进分组、改模型和权限只有主人能做",
        "en": "This conversation was shared with you to view. Only its owner can message in it, answer or approve its cards, rename, delete or group it, or change its model and permissions.",
    },
    "shareErr_notManageable_generationSession": {
        "zh": "这条生成会话是同事共享给你看的。改名、删除、收进分组、换模型和在里面继续生成只有主人能做",
        "en": "This generation session was shared with you to view. Only its owner can rename, delete, group, change its model or keep generating in it.",
    },
    "shareErr_notManageable_scheduledTask": {
        "zh": "这个定时任务属于别人:它到点替主人跑、用的是主人的钥匙和额度。改、停用、删除、重置触发密钥和立即运行只有主人能做",
        "en": "This scheduled task belongs to someone else: it runs as its owner, on the owner's keys and quota. Only its owner can change, disable, delete, reset its trigger secret or run it now.",
    },
    "shareErr_unknownKind": {
        "zh": "未知的资源类型:{kind}",
        "en": "Unknown resource type: {kind}",
    },
    # 用的那一刻被归属挡下(见 domain/sharing.ensure_usable)。说的是怎么办,不点名那一份叫什么。
    "shareErr_notUsable": {
        "zh": "这份资源属于别人且没有共享出来,只有主人和被共享到的人能用",
        "en": "This belongs to someone else and hasn't been shared, so only its owner and the people it's shared with can use it.",
    },
    "shareErr_notUsable_publishAccount": {
        "zh": "这个发布账号属于别人且没有共享出来,只有主人和被共享到的人能用它发布。请主人在发布页把它共享到这个工作区,或换一个自己的账号",
        "en": "This publishing account belongs to someone else and hasn't been shared, so only its owner and the people it's shared with can publish with it. Ask the owner to share it to this workspace on the Publish page, or pick an account of your own.",
    },
    "shareErr_notUsable_browserProfile": {
        "zh": "这个浏览器档案属于别人且没有共享出来,只有主人和被共享到的人能用它的登录态。请主人在浏览器池里把它共享到这个工作区,或换一个自己的档案",
        "en": "This browser profile belongs to someone else and hasn't been shared, so only its owner and the people it's shared with can use its sign-ins. Ask the owner to share it to this workspace in the Browser pool, or pick a profile of your own.",
    },
    # ---- 网络素材(ADR 0117 §4) ----
    "stockErr_emptyQuery": {
        "zh": "搜索词不能为空",
        "en": "The search query can't be empty.",
    },
    "stockErr_missingKey": {
        "zh": "{provider} 需要一把 API Key。请到「设置 → 网络素材」里填上,申请地址:{url}",
        "en": "{provider} needs an API key. Add it under Settings → Stock media; apply here: {url}",
    },
    "stockErr_emptyKey": {
        "zh": "API Key 不能为空",
        "en": "The API key can't be empty.",
    },
    "stockErr_keyTooLong": {
        "zh": "API Key 太长了(最多 300 个字符)",
        "en": "That API key is too long (300 characters at most).",
    },
    "stockErr_noKeyNeeded": {
        "zh": "{provider} 不需要 API Key",
        "en": "{provider} doesn't need an API key.",
    },
    "stockErr_unknownProvider": {
        "zh": "没有这家网络素材平台:{provider}",
        "en": "Unknown stock media provider: {provider}",
    },
    "stockErr_badKind": {
        "zh": "网络素材种类只能是 image、video 或 audio(收到 {kind})",
        "en": "Stock media kind must be image, video or audio (got {kind}).",
    },
    "stockErr_badOrientation": {
        "zh": "横竖筛选只能是 landscape、portrait、square 或留空(收到 {orientation})",
        "en": "Orientation must be landscape, portrait, square or empty (got {orientation}).",
    },
    "stockErr_kindUnsupported": {
        "zh": "{provider} 不支持搜索这种素材:{kind}",
        "en": "{provider} doesn't support searching this kind of media: {kind}.",
    },
    "stockErr_itemNotFound": {
        "zh": "{provider} 上找不到这条素材",
        "en": "That item no longer exists on {provider}.",
    },
    "stockErr_network": {
        "zh": "连不上 {provider},请稍后再试",
        "en": "Couldn't reach {provider}; please try again.",
    },
    "stockErr_keyRejected": {
        "zh": "{provider} 不认这把 API Key,请到「设置 → 网络素材」里换一把",
        "en": "{provider} rejected this API key. Replace it under Settings → Stock media.",
    },
    "stockErr_rateLimited": {
        "zh": "{provider} 的请求太频繁了,请稍后再搜",
        "en": "{provider} is rate-limiting requests; please try again shortly.",
    },
    "stockErr_provider": {
        "zh": "{provider} 这次没有正常回答({detail}),请稍后再试",
        "en": "{provider} didn't answer properly ({detail}); please try again.",
    },
    "capability_webSearch": {"zh": "网页搜索", "en": "Web search"},
    "capability_webSearch_desc": {
        "zh": "智能体会把公开检索词交给所选服务。DuckDuckGo 无需密钥，其他服务可能消耗个人额度。保存密钥后请选择要使用的服务。",
        "en": "The agent sends public search terms to the selected service. DuckDuckGo needs no key. Other services may use your credits. Choose a provider after saving its key.",
    },
    "webProvider_duckduckgo": {"zh": "DuckDuckGo", "en": "DuckDuckGo"},
    "webProvider_brave": {"zh": "Brave Search", "en": "Brave Search"},
    "webProvider_tavily": {"zh": "Tavily", "en": "Tavily"},
    "webErr_missingKey": {"zh": "请填写个人 API 密钥", "en": "Enter your personal API key"},
    "webErr_invalidResult": {"zh": "搜索服务返回的结果无效", "en": "The search service returned invalid results."},
    "webErr_emptyQuery": {
        "zh": "query 不能为空",
        "en": "query can't be empty.",
    },
    "webErr_searchFailed": {
        "zh": "搜索请求失败: {detail}",
        "en": "Search request failed: {detail}",
    },
    "webErr_tooManyRedirects": {
        "zh": "跳转次数过多",
        "en": "Too many redirects.",
    },
    "webErr_fetchFailed": {
        "zh": "抓取失败: {detail}",
        "en": "Fetch failed: {detail}",
    },
    # ---- 内网守卫(core/outbound_guard):用户给的地址只许去公网 ----
    "outboundErr_private": {
        "zh": "不能访问 {host}:它解析到 {address},是{reason}。用户、模板或智能体给的地址默认只许去公网,"
              "免得借这台服务器摸进本机和内网的服务(包括云服务器的元数据接口)。确实需要的话,请部署管理员在"
              "「管理 → 部署设置 → 内网访问」里把「{entry}」加进允许名单(也可以写主机名、IP 或 CIDR 网段)。",
        "en": "Can't reach {host}: it resolves to {address}, which is {reason}. Addresses given by users, templates "
              "or the agent may only go to the public internet by default, so nobody can use this server to reach "
              "services on this machine or the internal network (including a cloud server's metadata endpoint). "
              "If this is intended, ask a deployment admin to add “{entry}” to the allowlist under "
              "Admin → Deployment → Internal network access (a host name, an IP or a CIDR range also works).",
    },
    "outboundErr_privateConfigured": {
        "zh": "不能访问 {host}:它解析到 {address},是{reason}。这是多人共用的部署,连接里填的地址和别处给的一样只许去公网,"
              "免得借这台服务器摸进本机和内网的服务。确实需要的话(比如同一台服务器上的模型服务),请部署管理员在"
              "「管理 → 部署设置 → 内网访问」里把「{entry}」加进允许名单(也可以写主机名、IP 或 CIDR 网段)。",
        "en": "Can't reach {host}: it resolves to {address}, which is {reason}. This deployment is shared, so addresses "
              "entered in connections may only go to the public internet, like any other address, so nobody can use "
              "this server to reach services on this machine or the internal network. If this is intended (say, a "
              "model server on the same machine), ask a deployment admin to add “{entry}” to the allowlist under "
              "Admin → Deployment → Internal network access (a host name, an IP or a CIDR range also works).",
    },
    "outboundErr_badUrl": {
        "zh": "不是可以访问的网址:{url}(只支持 http:// 或 https:// 开头的地址)",
        "en": "Not a reachable web address: {url} (only http:// and https:// addresses are supported).",
    },
    "outboundErr_tooLarge": {
        "zh": "{host} 回来的东西超过 {limit_mb} MB,没有收完就停了",
        "en": "What {host} sent back is over {limit_mb} MB, so it was not read to the end.",
    },
    "outboundErr_badEntry": {
        "zh": "允许名单里这一项写不对:{entry}。每一项写一个主机名、IP 或 CIDR 网段,主机名和 IP 可以带端口,"
              "例如 127.0.0.1:11434、nas.local、10.0.0.0/8",
        "en": "This allowlist entry isn't valid: {entry}. Write one host name, IP or CIDR range per entry; host "
              "names and IPs may carry a port, e.g. 127.0.0.1:11434, nas.local, 10.0.0.0/8.",
    },
    "outboundReason_loopback": {"zh": "本机回环地址", "en": "a loopback address on this machine"},
    "outboundReason_private": {"zh": "局域网地址", "en": "a private network address"},
    "outboundReason_linkLocal": {"zh": "链路本地地址", "en": "a link-local address"},
    "outboundReason_metadata": {"zh": "云服务器的元数据地址", "en": "a cloud metadata address"},
    "outboundReason_unspecified": {"zh": "未指定地址(等于本机)", "en": "the unspecified address (this machine)"},
    "outboundReason_special": {"zh": "保留或特殊用途的地址", "en": "a reserved or special-purpose address"},
    # ADR 0125 决定 1:建外部应用时填的东西说不通。
    "agentAppErr_name": {
        "zh": "给这个应用起个名字(不超过 {limit} 个字)。",
        "en": "Give the app a name (up to {limit} characters).",
    },
    "agentAppErr_noScope": {
        "zh": "至少勾一项这个应用能做的事。",
        "en": "Pick at least one thing this app may do.",
    },
    "agentAppErr_approvesNeedScope": {
        "zh": "勾了「替我确认」就要至少选一档能确认的卡;没勾就不要带档位。",
        "en": "Allowing the app to confirm cards needs at least one tier, and tiers only apply when that's allowed.",
    },
    # 跑一个登记过的工具(app/agent_tools/invocation;HTTP 与 MCP 两条通道共用)。
    "toolErr_noPendingCard": {
        "zh": "工具 {name} 声明了会开确认卡,却没有开出一张待批的卡。它的实现要调 open_card() 并返回 confirmation_reply()。",
        "en": "Tool {name} declares effect=confirms but returned without a pending confirmation card. Its body must call open_card() and return confirmation_reply().",
    },
    "toolErr_argsNone": {
        "zh": "(无)",
        "en": "(none)",
    },
    "toolErr_badArgs": {
        "zh": "{detail};该工具接受的参数:{accepted}",
        "en": "{detail}; this tool accepts: {accepted}",
    },
    # ADR 0125 决定 2:外部应用直接调工具,只认对外清单(domain/agent/tools/exposure)。
    "toolErr_appNoToolsScope": {
        "zh": "这个外部应用没有「直接调工具」的权限。请在「设置 → 外部应用」里重建一个勾上它的应用。",
        "en": "This app isn't allowed to call tools directly. Create an app with that permission in Settings → External apps.",
    },
    "toolErr_inAppOnly": {
        "zh": "{name} 只给 Mosael 自己的智能体用,外部应用不能直接调。可以用「交给智能体办事」把这件事交给 Mosael。",
        "en": "{name} is only available to Mosael's own agent; external apps can't call it directly. Hand the task to Mosael's agent instead.",
    },
    "codingSandboxErr_missing": {
        "zh": "这段对话里没有副本「{sandbox_id}」(拼错了,或者已经关了)。用 sandbox_open 开一个。",
        "en": "There is no sandbox copy “{sandbox_id}” in this conversation (a typo, or it was closed). Open one with sandbox_open.",
    },
    "codingSandboxErr_noSession": {
        "zh": "编码沙箱只在 Mosael 的对话里用得上。",
        "en": "The coding sandbox only works inside a Mosael conversation.",
    },
    "codingSandboxErr_tooLarge": {
        "zh": "这个目录放不进沙箱(上限 {gib} GB、{files} 个文件;依赖目录和 .gitignore 里的已经跳过)。请选项目里更小的一个子目录。",
        "en": "This folder is too large for the sandbox (limit {gib} GB and {files} files; dependency folders and .gitignore entries are already skipped). Pick a smaller subfolder of the project.",
    },
    "codingSandboxErr_unchangedPaths": {
        "zh": "这几个文件在副本里没有改动:{paths}",
        "en": "These files have no changes in the sandbox copy: {paths}",
    },
    "codingSandboxErr_escapes": {
        "zh": "要写的位置 {path} 经符号链接跑到了项目目录外面,不写。",
        "en": "{path} leads outside the project folder through a symbolic link, so it was not written.",
    },
    "codingSandboxErr_noRuntime": {
        "zh": "这台机器上没有可用的 Docker,编码沙箱用不了。请直接在信任目录里改,或者先装好并启动 Docker。",
        "en": "Docker isn't available on this machine, so the coding sandbox can't run. Edit in the trusted folder directly, or install and start Docker first.",
    },
    "codingSandboxErr_pullSlow": {
        "zh": "镜像 {image} 还没拉下来,而且拉得太久。请先在终端里跑一次 docker pull {image},再开沙箱。",
        "en": "The image {image} isn't downloaded yet and pulling it is taking too long. Run docker pull {image} in a terminal once, then open the sandbox.",
    },
    "codingSandboxErr_pullFailed": {
        "zh": "拉镜像 {image} 失败:{detail}",
        "en": "Pulling the image {image} failed: {detail}",
    },
    "codingSandboxErr_containerFailed": {
        "zh": "容器没建起来(镜像 {image}):{detail}",
        "en": "The container couldn't be created (image {image}): {detail}",
    },
    "codingSandboxErr_unknownImageKind": {
        "zh": "没有「{kind}」这种镜像,可选:{kinds}",
        "en": "There is no “{kind}” image; choose one of: {kinds}",
    },
    "codingSandboxErr_networkAlready": {
        "zh": "这个副本已经可以联网了,直接用 sandbox_run(network=true)。",
        "en": "This sandbox can already use the network; call sandbox_run with network=true.",
    },
    "codingSandboxErr_networkNotAllowed": {
        "zh": "这个副本还不能联网。先调 sandbox_allow_network 说明为什么要联网,等人批准。",
        "en": "This sandbox can't use the network yet. Call sandbox_allow_network with the reason and wait for approval.",
    },
    "codingSandboxErr_nothingToApply": {
        "zh": "副本里没有要落回的改动。",
        "en": "There are no changes in the sandbox copy to apply.",
    },
    "codingSandboxErr_diffTooLarge": {
        "zh": "改动太多,一张卡放不下({chars} 字,上限 {limit} 字)。用 paths 分几次落回。",
        "en": "The changes are too large for one card ({chars} characters, limit {limit}). Apply them in parts with paths.",
    },
    "codingSandboxErr_unappliedChanges": {
        "zh": "副本里还有没落回的改动:{paths}。要留就先 sandbox_apply;确定不要了再 sandbox_close(discard_changes=true)。",
        "en": "The sandbox copy still has changes that weren't applied: {paths}. Use sandbox_apply to keep them, or sandbox_close with discard_changes=true to drop them.",
    },
}
