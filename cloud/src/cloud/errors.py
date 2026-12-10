"""给人看的失败说明:**中英两份一起回**。

官网按自己当前的语言挑一条;桌面端经本地后端转述时拿到的也是同一份。错误码是给程序看的,
文案是给人看的 —— 两者都不该只有一种。
"""

from __future__ import annotations

#: code → {语言: 模板}。模板里的 `{name}` 由抛错处填。
MESSAGES: dict[str, dict[str, str]] = {
    "invalid_request": {
        "en": "The request is missing something or has the wrong shape. Check the request and try again.",
        "zh": "请求格式不对或缺少内容，请检查请求参数后重试。",
    },
    "email_taken": {
        "en": "That email is already registered. Try signing in instead.",
        "zh": "这个邮箱已经注册过了，请直接登录。",
    },
    "invalid_credentials": {
        "en": "Email or password is incorrect.",
        "zh": "邮箱或密码不正确。",
    },
    "email_code_required": {
        "en": "Enter the 6-digit code we emailed you.",
        "zh": "请输入邮箱收到的 6 位验证码。",
    },
    "email_code_invalid": {
        "en": "That code is not correct. Check the email and try again.",
        "zh": "验证码不正确，请核对邮件后重试。",
    },
    "email_code_expired": {
        "en": "That code has expired. Request a new one.",
        "zh": "验证码已过期，请重新获取。",
    },
    "email_code_used": {
        "en": "That code has already been used. Request a new one.",
        "zh": "验证码已经用过了，请重新获取。",
    },
    "email_code_attempts_exhausted": {
        "en": "Too many wrong codes. Request a new one.",
        "zh": "验证码错误次数过多，请重新获取。",
    },
    "email_code_cooldown": {
        "en": "Wait {seconds} seconds before requesting another code.",
        "zh": "请等 {seconds} 秒后再重新发送验证码。",
    },
    "too_many_requests": {
        "en": "Too many requests from here. Try again later.",
        "zh": "操作太频繁，请稍后再试。",
    },
    "mail_not_configured": {
        "en": "Email delivery is not configured on this service yet. Contact the administrator.",
        "zh": "这台服务还没配置发信，请联系管理员。",
    },
    "email_send_failed": {
        "en": "The code could not be emailed. Try again in a moment.",
        "zh": "验证码邮件没有发出去，请稍后重试。",
    },
    "phone_invalid": {
        "en": "Enter a valid mobile number.",
        "zh": "请输入有效的手机号。",
    },
    "phone_code_required": {
        "en": "Enter the 6-digit code we texted you.",
        "zh": "请输入手机收到的 6 位验证码。",
    },
    "phone_code_invalid": {
        "en": "That code is not correct. Check the SMS and try again.",
        "zh": "验证码不正确，请核对短信后重试。",
    },
    "phone_code_expired": {
        "en": "That code has expired. Request a new one.",
        "zh": "验证码已过期，请重新获取。",
    },
    "phone_code_used": {
        "en": "That code has already been used. Request a new one.",
        "zh": "验证码已经用过了，请重新获取。",
    },
    "phone_code_attempts_exhausted": {
        "en": "Too many wrong codes. Request a new one.",
        "zh": "验证码错误次数过多，请重新获取。",
    },
    "phone_code_cooldown": {
        "en": "Wait {seconds} seconds before requesting another code.",
        "zh": "请等 {seconds} 秒后再重新发送验证码。",
    },
    "group_name_required": {
        "en": "Give the group a name.",
        "zh": "请填写用户组名称。",
    },
    "group_name_taken": {
        "en": "A group with that name already exists.",
        "zh": "已经有同名的用户组了。",
    },
    "too_many_groups": {
        "en": "An account can belong to at most 200 groups.",
        "zh": "一个账号最多属于 200 个用户组。",
    },
    "group_not_found": {
        "en": "That user group no longer exists.",
        "zh": "这个用户组已经不存在了。",
    },
    "group_too_large": {
        "en": "A group can hold at most 5000 members.",
        "zh": "一个用户组最多 5000 位成员。",
    },
    "broadcast_channel_invalid": {
        "en": "Choose email or SMS.",
        "zh": "请选择邮件或短信。",
    },
    "broadcast_body_required": {
        "en": "Write the message body.",
        "zh": "请填写群发正文。",
    },
    "broadcast_body_too_long": {
        "en": "The message body is too long.",
        "zh": "群发正文太长了。",
    },
    "broadcast_subject_required": {
        "en": "Email broadcasts need a subject.",
        "zh": "邮件群发需要填写主题。",
    },
    "broadcast_targets_required": {
        "en": "Select at least one account or user group.",
        "zh": "至少选择一个账号或用户组。",
    },
    "broadcast_too_large": {
        "en": "Too many recipients for one broadcast.",
        "zh": "一次群发的收件人太多了。",
    },
    "broadcast_not_found": {
        "en": "That broadcast no longer exists.",
        "zh": "这条群发记录已经不存在了。",
    },
    "sms_template_invalid": {
        "en": "That SMS template id is not valid.",
        "zh": "这个短信模板 ID 格式不对。",
    },
    "sms_template_name_required": {
        "en": "Give the SMS template a name.",
        "zh": "给这个短信模板起个名字。",
    },
    "sms_template_name_too_long": {
        "en": "The SMS template name is too long (max {max}).",
        "zh": "短信模板名称太长了(最多 {max} 个字符)。",
    },
    "sms_template_duplicate": {
        "en": "That Tencent SMS template id is already in the list.",
        "zh": "这个腾讯云短信模板 ID 已经在列表里了。",
    },
    "sms_template_not_found": {
        "en": "That SMS template no longer exists.",
        "zh": "这个短信模板不存在了。",
    },
    "sms_template_disabled": {
        "en": "That SMS template is disabled.",
        "zh": "这个短信模板已停用。",
    },
    "sms_template_required": {
        "en": "Choose an SMS template before sending.",
        "zh": "发送前请选择短信模板。",
    },
    "sms_template_parameter_count_invalid": {
        "en": "An SMS template can have 0 to {max} parameters.",
        "zh": "短信模板的参数个数只能是 0 到 {max}。",
    },
    "broadcast_sms_parameter_count": {
        "en": "This SMS template needs {count} parameter(s); fill them in order.",
        "zh": "这个短信模板需要 {count} 个参数，请按顺序填写。",
    },
    "broadcast_sms_parameter_required": {
        "en": "Fill every SMS template parameter.",
        "zh": "请填写每一个短信模板参数。",
    },
    "broadcast_sms_parameter_too_long": {
        "en": "An SMS parameter is too long (max {max}).",
        "zh": "某个短信模板参数太长了（最多 {max} 个字符）。",
    },
    "sms_notice_not_configured": {
        "en": "SMS notices need an approved notice template on this deployment.",
        "zh": "这台服务还没有配置已审核的短信通知模板。",
    },
    "sms_not_configured": {
        "en": "SMS delivery is not configured on this service yet. Contact the administrator.",
        "zh": "这台服务还没配置短信，请联系管理员。",
    },
    "sms_daily_limit": {
        "en": "This phone number has reached today's SMS code limit. Try again tomorrow or use another sign-in method.",
        "zh": "这个手机号今天收到的验证码已达上限，请明天再试或改用其他登录方式。",
    },
    "sms_rate_limited": {
        "en": "Too many SMS requests for this phone number. Wait a moment and try again.",
        "zh": "这个手机号的短信请求太频繁，请稍后再试。",
    },
    "sms_send_failed": {
        "en": "The code could not be sent by SMS. Try again in a moment.",
        "zh": "验证码短信没有发出去，请稍后重试。",
    },
    "oauth_not_configured": {
        "en": "This sign-in method is not enabled on this MosaelCloud deployment yet. Contact the administrator.",
        "zh": "这个登录方式还没启用，请联系管理员。",
    },
    "oauth_state_invalid": {
        "en": "This sign-in attempt is invalid or has already been used. Start again from the sign-in page.",
        "zh": "这次登录的校验信息无效或已经用过，请回到登录页重新发起。",
    },
    "oauth_callback_invalid": {
        "en": "The provider sent us back without an authorization code. Start the sign-in again.",
        "zh": "第三方回调里没有授权码，请重新发起登录。",
    },
    "oauth_denied": {
        "en": "You cancelled the authorization at {provider}. Nothing on your MosaelCloud account changed.",
        "zh": "你在 {provider} 那边取消了授权，MosaelCloud 账号没有变化。",
    },
    "oauth_code_rejected": {
        "en": "The provider rejected the authorization code or the PKCE check. Start the sign-in again.",
        "zh": "第三方拒绝了这次授权码或 PKCE 校验，请重新发起登录。",
    },
    "oauth_email_unverified": {
        "en": "The provider did not return a verified email address, so it cannot sign you in to MosaelCloud. Verify the email with {provider} and try again.",
        "zh": "第三方没有返回已验证的邮箱，所以不能用来登录 MosaelCloud。请先在 {provider} 验证邮箱后再试。",
    },
    "oauth_identity_conflict": {
        "en": "This {provider} account is already bound to a different MosaelCloud account. Sign in to that account instead.",
        "zh": "这个 {provider} 账号已经绑到另一个 MosaelCloud 账号，请改为登录那个账号。",
    },
    "oauth_provider_error": {
        "en": "The provider did not answer correctly. Try again in a moment.",
        "zh": "第三方服务暂时没有正常响应，请稍后重试。",
    },
    "admin_required": {
        "en": "This action is only available to MosaelCloud administrators.",
        "zh": "这个操作只有 MosaelCloud 管理员可以做。",
    },
    "admin_requires_browser": {
        "en": "Administration is only available from a browser session, not a desktop device token.",
        "zh": "管理端只接受浏览器会话，桌面设备令牌不能管理部署。",
    },
    "current_password_invalid": {
        "en": "That current password is not correct.",
        "zh": "当前密码不正确。",
    },
    "mfa_not_configured": {
        "en": "Two-factor authentication is not configured on this service yet.",
        "zh": "这个服务还没有配置双因素认证。",
    },
    "mfa_already_enabled": {
        "en": "Two-factor authentication is already enabled.",
        "zh": "双因素认证已经开启了。",
    },
    "mfa_not_enabled": {
        "en": "Two-factor authentication is not enabled.",
        "zh": "双因素认证还没有开启。",
    },
    "mfa_setup_required": {
        "en": "Start two-factor setup before entering a code.",
        "zh": "请先发起双因素设置，再输入验证码。",
    },
    "mfa_code_invalid": {
        "en": "That code is not valid. Check the authenticator and try again.",
        "zh": "验证码不正确，请查看认证器后重试。",
    },
    "mfa_ticket_invalid": {
        "en": "This sign-in attempt has expired. Sign in again.",
        "zh": "这次登录已经过期，请重新登录。",
    },
    "mfa_attempts_exceeded": {
        "en": "Too many incorrect codes. Sign in again.",
        "zh": "验证码错误次数过多，请重新登录。",
    },
    "password_too_short": {
        "en": "The password must be at least {min} characters.",
        "zh": "密码至少要 {min} 个字符。",
    },
    "password_too_long": {
        "en": "The password must be at most {max} characters.",
        "zh": "密码最多 {max} 个字符。",
    },
    "identity_required": {
        "en": "Pick a display name first. It is the name other people will see next to your shares and comments.",
        "zh": "先起个名字再来发布或评论。这个名字会显示在别人看到的分享和评论旁边。",
    },
    "display_name_required": {
        "en": "The display name cannot be empty.",
        "zh": "昵称不能为空。",
    },
    "display_name_too_long": {
        "en": "The display name must be at most {max} characters.",
        "zh": "昵称最多 {max} 个字符。",
    },
    "handle_invalid": {
        "en": "Handles can only use lowercase letters, digits, hyphens and underscores, up to {max} characters.",
        "zh": "短名只能用英文小写字母、数字、连字符和下划线，最多 {max} 个字符。",
    },
    "handle_reserved": {
        "en": "That handle is reserved. Choose another one.",
        "zh": "这个短名是保留字，请换一个。",
    },
    "handle_taken": {
        "en": "That handle is already taken. Choose another one.",
        "zh": "这个短名已经有人用了，请换一个。",
    },
    "title_required": {
        "en": "A share needs a title.",
        "zh": "分享需要一个标题。",
    },
    "title_too_long": {
        "en": "The title must be at most {max} characters.",
        "zh": "标题最多 {max} 个字符。",
    },
    "summary_too_long": {
        "en": "The summary must be at most {max} characters.",
        "zh": "简介最多 {max} 个字符。",
    },
    "license_too_long": {
        "en": "The license name must be at most {max} characters.",
        "zh": "许可协议名称最多 {max} 个字符。",
    },
    "invalid_kind": {
        "en": "A share must be one of: {allowed}.",
        "zh": "分享类型只能是：{allowed}。",
    },
    "invalid_locale": {
        "en": "A share's locale must be one of: {allowed}.",
        "zh": "分享的语言只能是：{allowed}。",
    },
    "invalid_payload": {
        "en": "The share payload must be a JSON value.",
        "zh": "分享内容必须是一份 JSON。",
    },
    "payload_too_large": {
        "en": "This share is too large. The payload limit is {limit}.",
        "zh": "这份分享太大了，内容上限是 {limit}。",
    },
    "share_not_found": {
        "en": "That share does not exist, or it has been removed.",
        "zh": "这个分享不存在，或者已经被删除了。",
    },
    "comment_empty": {
        "en": "A comment cannot be empty.",
        "zh": "评论不能为空。",
    },
    "comment_too_long": {
        "en": "A comment must be at most {max} characters.",
        "zh": "评论最多 {max} 个字符。",
    },
    "comment_not_found": {
        "en": "That comment does not exist.",
        "zh": "这条评论不存在。",
    },
    "model_not_found": {
        "en": "No such model in the catalog.",
        "zh": "目录里没有这个模型。",
    },
    "model_exists": {
        "en": "A model with that id already exists.",
        "zh": "这个模型 id 已经存在。",
    },
    "provider_not_found": {
        "en": "No such upstream provider.",
        "zh": "没有这个上游供应商。",
    },
    "channel_not_found": {
        "en": "No such upstream channel.",
        "zh": "没有这条上游通道。",
    },
    "channel_url_invalid": {
        "en": "The upstream URL must start with http:// or https://.",
        "zh": "上游地址必须以 http:// 或 https:// 开头。",
    },
    "model_in_use": {
        "en": "This model still has {channels} channel(s) and {jobs} generation job(s). Delete its channels or disable the model instead.",
        "zh": "这个模型还有 {channels} 条通道和 {jobs} 条生成记录；请先删除通道，或者直接停用模型。",
    },
    "provider_in_use": {
        "en": "This provider still has {channels} upstream channel(s). Delete those channels first.",
        "zh": "这个供应商还有 {channels} 条上游通道，请先删除通道。",
    },
    "plan_not_found": {
        "en": "No such plan.",
        "zh": "没有这个套餐。",
    },
    "plan_exists": {
        "en": "A plan with that slug already exists.",
        "zh": "这个套餐 slug 已经存在。",
    },
    "last_admin": {
        "en": "You cannot remove the last MosaelCloud administrator.",
        "zh": "不能撤销最后一名 MosaelCloud 管理员。",
    },
    "cannot_reset_self": {
        "en": "Change your own password under Settings → Account instead.",
        "zh": "自己的密码请在「设置 → 账户」里修改。",
    },
    "cannot_delete_self": {
        "en": "You cannot delete your own account from the admin console.",
        "zh": "不能在这里删除自己的账号。",
    },
    "ip_banned": {
        "en": "This network is blocked from using MosaelCloud.",
        "zh": "这个网络已被禁止使用 MosaelCloud。",
    },
    "no_subscription": {
        "en": "This account has no active subscription.",
        "zh": "这个账号没有有效套餐。",
    },
    "invalid_ip": {
        "en": "Enter a valid IPv4 or IPv6 address.",
        "zh": "请输入合法的 IPv4 或 IPv6 地址。",
    },
    "account_banned": {
        "en": "This account has been suspended. Contact the deployment administrator.",
        "zh": "这个账号已被封禁，请联系部署管理员。",
    },
    "cannot_ban_self": {
        "en": "You cannot suspend your own account.",
        "zh": "不能封禁自己的账号。",
    },
    "cannot_ban_official": {
        "en": "The official account cannot be suspended.",
        "zh": "官方账号不能封禁。",
    },
    "official_cannot_be_test": {
        "en": "The official account cannot be marked as a test account.",
        "zh": "官方账号不能设成测试账号。",
    },
    "test_account_cannot_post": {
        "en": "Test accounts cannot publish to the community or leave comments.",
        "zh": "测试账号不能在社区发布内容或评论。",
    },
    "test_account_cannot_pay": {
        "en": "Test accounts cannot place orders. Ask an administrator to grant credits instead.",
        "zh": "测试账号不能下单付款，需要积分请让管理员赠送。",
    },
    "official_account": {
        "en": "The official account cannot be deleted.",
        "zh": "官方账号不能删除。",
    },
    "invalid_adjustment": {
        "en": "Enter a non-zero credit adjustment; positive additions need a positive validity period.",
        "zh": "积分调整不能为 0；增加积分时有效天数必须大于 0。",
    },
    "user_not_found": {
        "en": "No MosaelCloud account uses that handle.",
        "zh": "没有这个短名对应的账号。",
    },
    "invalid_cursor": {
        "en": "The page cursor is invalid. Start from the first page.",
        "zh": "翻页游标无效，请从第一页重新开始。",
    },
    "invalid_sort": {
        "en": "Sorting must be one of: {allowed}.",
        "zh": "排序只能是：{allowed}。",
    },
    "not_authenticated": {
        "en": "You are not signed in. Sign in and try again.",
        "zh": "你还没有登录，请登录后再试。",
    },
    "cross_site_request": {
        "en": "This request came from another site. Open Mosael and try again.",
        "zh": "这个请求来自别的网站，请在 Mosael 里重试。",
    },
    "device_token_invalid": {
        "en": "This device is no longer signed in to MosaelCloud. Sign in again in Mosael.",
        "zh": "这台设备在 MosaelCloud 的登录已失效，请在 Mosael 里重新登录。",
    },
    "remote_key_invalid": {
        "en": "That public key is not a 32-byte X25519 key in base64url.",
        "zh": "公钥格式不对:应该是 base64url 编码的 32 字节 X25519 公钥。",
    },
    "remote_name_invalid": {
        "en": "The computer name must be 1 to {max} characters.",
        "zh": "电脑名称要在 1 到 {max} 个字符之间。",
    },
    "remote_punch_off": {
        "en": "This server does not do peer-to-peer connections; use the relay.",
        "zh": "这台服务器没有开点对点直连,请走中转。",
    },
    "remote_punch_timeout": {
        "en": "The computer did not answer in time; use the relay.",
        "zh": "电脑没有及时回应,请走中转。",
    },
    "remote_host_not_found": {
        "en": "That computer is not in your account, or it has stopped accepting connections.",
        "zh": "你的账号下没有这台电脑，或者它已经关闭了「允许其他设备连接」。",
    },
    "push_token_invalid": {
        "en": "That is not an APNs device token.",
        "zh": "这不是一个 APNs 设备令牌。",
    },
    "push_environment_invalid": {
        "en": "The push environment must be sandbox or production.",
        "zh": "推送环境只能是 sandbox 或 production。",
    },
    "push_seal_key_invalid": {
        "en": "That is not the device key this phone uses to connect to the computer.",
        "zh": "这不是手机连电脑用的设备公钥。",
    },
    "push_job_invalid": {
        "en": "A Live Activity token needs the id of its task.",
        "zh": "实时活动的令牌要带上它对应的任务 id。",
    },
    "remote_host_required": {
        "en": "This device has not turned on “Let my other devices connect”.",
        "zh": "这台设备还没有打开「允许我的其他设备连接」。",
    },
    "device_token_not_found": {
        "en": "That device does not exist, or it has already been removed.",
        "zh": "这台设备不存在，或者已经被移除了。",
    },
    "device_name_invalid": {
        "en": "The device name must be 1–{max} characters.",
        "zh": "设备名需要 1–{max} 个字符。",
    },
    "insufficient_credits": {
        "en": "Not enough credits: this call needs up to {needed}, you have {available}.",
        "zh": "积分不够:这次调用最多需要 {needed},你还有 {available}。",
    },
    "gateway_not_configured": {
        "en": "The MosaelCloud relay is not set up on this deployment yet.",
        "zh": "这个部署还没有配置 MosaelCloud 官方中转。",
    },
    "provider_config_invalid": {
        "en": "This provider configuration cannot be used: {detail}",
        "zh": "供应商配置用不了:{detail}",
    },
    "parameter_not_supported": {
        "en": "This model does not take “{field}”. Refresh the model list in Mosael and try again.",
        "zh": "这个模型不收「{field}」这一项。请在 Mosael 里刷新模型列表后再试。",
    },
    "parameter_value_invalid": {
        "en": "This model does not accept that value for “{field}”.",
        "zh": "这个模型的「{field}」不收这个值。",
    },
    "gateway_model_unknown": {
        "en": "MosaelCloud does not offer that model, or it is not available right now.",
        "zh": "MosaelCloud 没有这个模型,或者它暂时不可用。",
    },
    "generation_user_queue_full": {
        "en": "You already have {limit} generation tasks in progress. Wait for one to finish before starting another.",
        "zh": "你已有 {limit} 个生成任务在进行中，等其中一部分完成后再提交。",
    },
    "generation_model_queue_full": {
        "en": "This model already has {limit} generation tasks in progress. Try again after some finish.",
        "zh": "这个模型已有 {limit} 个生成任务在进行中，等一部分完成后再试。",
    },
    "generation_progress_timeout": {
        "en": "This generation task made no progress for a long time and was stopped.",
        "zh": "这次生成任务长时间没有进展，已停止。",
    },
    "generation_worker_unavailable": {
        "en": "This MosaelCloud deployment has no generation worker. No credits were used; try again after the administrator enables it.",
        "zh": "这个 MosaelCloud 部署没有开启生成 worker。这次没有扣积分,请联系管理员开启后再试。",
    },
    "gateway_model_price_incomplete": {
        "en": "This job model's price does not cover every reserved unit: {units}. Add a price for those units before using it.",
        "zh": "这个任务模型的定价没有覆盖全部计量单位:{units}。先在管理台补齐这些单位的积分单价。",
    },
    "gateway_max_tokens_too_large": {
        "en": "This model generates at most {max} tokens per call.",
        "zh": "这个模型一次最多生成 {max} 个 token。",
    },
    "upstream_unavailable": {
        "en": "The model service is busy or unreachable right now. No credits were used; try again in a moment.",
        "zh": "模型服务这会儿忙或连不上,这次没有扣积分,请稍后再试。",
    },
    "upstream_rejected": {
        "en": "The model service rejected the request: {detail}",
        "zh": "模型服务拒绝了这次请求:{detail}",
    },
    "plan_not_for_sale": {
        "en": "That plan is not available for purchase.",
        "zh": "这个套餐现在不能在线购买。",
    },
    "payment_channel_unavailable": {
        "en": "That payment method is not available right now. Try another one or try again later.",
        "zh": "这个支付方式暂时用不了,请换一种或稍后再试。",
    },
    "order_not_found": {
        "en": "That order does not exist.",
        "zh": "没有这笔订单。",
    },
    "order_not_refundable": {
        "en": "Only a paid order can be marked as refunded.",
        "zh": "只有已到账的订单才能登记退款。",
    },
    "not_found": {
        "en": "No such endpoint.",
        "zh": "没有这个接口。",
    },
    "method_not_allowed": {
        "en": "That method is not allowed here.",
        "zh": "这个接口不接受这种请求方法。",
    },
    "internal_error": {
        "en": "MosaelCloud hit an internal error. Try again in a moment.",
        "zh": "MosaelCloud 出了点内部错误，请稍后重试。",
    },
}


def message(code: str, **params: object) -> dict[str, str]:
    entries = MESSAGES.get(code) or MESSAGES["internal_error"]
    return {language: template.format(**params) for language, template in entries.items()}


class CloudError(Exception):
    """一次可以照着说的失败:HTTP 状态 + 机器码 + 中英文各一句。"""

    def __init__(self, status_code: int, code: str, *, details: dict[str, object] | None = None, **params: object) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message(code, **params)
        #: 给程序看的数(如积分不够时差多少、下一批何时发):界面要自己排版时用,不必去拆那句话。
        self.details = details or {}
        super().__init__(f"{code}: {self.message['en']}")

    def body(self) -> dict[str, object]:
        body: dict[str, object] = {"error": self.code, "message": self.message}
        if self.details:
            body["details"] = self.details
        return body
