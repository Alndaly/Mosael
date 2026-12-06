"""后端文案 · 社区与资产库(ADR 0026 / 0027)。

key → {语言: 文案}。规矩见 core/i18n 与 tests/test_backend_i18n.py。
"""

from __future__ import annotations

MESSAGES: dict[str, dict[str, str]] = {
    # -- 社区(ADR 0026):账号、画板分享、发布到社区 --
    # ---- 资产库(ADR 0027):人物 / 场景 / 道具;姿势 / 服装(ADR 0091)----
    "entityKind_character": {"zh": "人物", "en": "Character"},
    "entityKind_location": {"zh": "场景", "en": "Location"},
    "entityKind_prop": {"zh": "道具", "en": "Prop"},
    "entityKind_pose": {"zh": "姿势", "en": "Pose"},
    "entityKind_costume": {"zh": "服装", "en": "Costume"},
    "entityRole_front": {"zh": "正面", "en": "Front"},
    "entityRole_side": {"zh": "侧面", "en": "Side"},
    "entityRole_back": {"zh": "背面", "en": "Back"},
    "entityRole_turnaround": {"zh": "三视图", "en": "Turnaround"},
    "entityRole_design_sheet": {"zh": "设计稿", "en": "Design sheet"},
    "entityRole_closeup": {"zh": "特写", "en": "Close-up"},
    "entityRole_full_body": {"zh": "全身", "en": "Full body"},
    "entityRole_expression": {"zh": "表情", "en": "Expression"},
    "entityRole_wide": {"zh": "全景", "en": "Wide shot"},
    "entityRole_reverse": {"zh": "反打", "en": "Reverse angle"},
    "entityRole_overhead": {"zh": "俯视", "en": "Overhead"},
    "entityRole_three_quarter": {"zh": "斜侧", "en": "Three-quarter"},
    "entityRole_high_angle": {"zh": "俯拍", "en": "High angle"},
    "entityRole_low_angle": {"zh": "仰拍", "en": "Low angle"},
    "entityChoice_posture_standing": {"zh": "站姿", "en": "Standing"},
    "entityChoice_posture_sitting": {"zh": "坐姿", "en": "Sitting"},
    "entityChoice_posture_kneeling": {"zh": "跪姿 / 趴姿", "en": "Kneeling / all fours"},
    "entityChoice_posture_lying": {"zh": "卧姿", "en": "Lying"},
    "entityChoice_people_single": {"zh": "单人", "en": "Single"},
    "entityChoice_people_couple": {"zh": "双人", "en": "Couple"},
    "entityRole_concept": {"zh": "设定图", "en": "Concept"},
    "entityRole_detail": {"zh": "细节", "en": "Detail"},
    "entityRole_outfit": {"zh": "造型", "en": "Outfit"},
    "entityRole_mood": {"zh": "氛围", "en": "Mood"},
    "entityRole_scene": {"zh": "场景参考", "en": "Scene reference"},
    # ---- 设定卡上的分组(ADR 0058) ----
    "entitySection_views": {"zh": "多角度", "en": "Views"},
    "entitySection_expressions": {"zh": "表情", "en": "Expressions"},
    "entitySection_outfits": {"zh": "服装造型", "en": "Outfits"},
    "entitySection_moods": {"zh": "氛围", "en": "Moods"},
    "entitySection_details": {"zh": "细节特写", "en": "Details"},
    "entitySection_scenes": {"zh": "场景参考", "en": "Scene references"},
    # 生成时拼进提示词的几段(给模型看,按发起人的语言)。
    "entityPrompt_sep": {"zh": "；", "en": "; "},
    "entityPrompt_keywords": {"zh": "关键词: {words}", "en": "Keywords: {words}"},
    "entityPrompt_palette": {"zh": "配色: {colors}", "en": "Palette: {colors}"},
    "entityPrompt_focus": {"zh": "{what}: {name}", "en": "{what}: {name}"},
    "entityConsent_self": {"zh": "这是我本人", "en": "This is me"},
    "entityConsent_self_help": {
        "zh": "肖像是你自己的。之后用在数字人(让它说话)时,记下的是你本人的声明。",
        "en": "The likeness is your own. When it is later used for a digital human, this records your own declaration.",
    },
    "entityConsent_authorized": {"zh": "已取得本人同意", "en": "The person has given consent"},
    "entityConsent_authorized_help": {
        "zh": "肖像是别人的,你已经取得本人单独同意(《深度合成管理规定》第十四条)。没有同意不要选这一项。",
        "en": "The likeness belongs to someone else and they have given you their separate consent. Don't pick this without it.",
    },
    "entityConsent_fictional": {"zh": "虚构人物", "en": "Fictional character"},
    "entityConsent_fictional_help": {
        "zh": "不是任何真实存在的人。",
        "en": "Not any real person.",
    },
    "entityErr_notFound": {"zh": "没有这个资产", "en": "No such asset."},
    "entityErr_kind": {"zh": "资产的种类只能是 {kinds}", "en": "An asset's kind must be one of {kinds}."},
    "entityErr_nameRequired": {"zh": "资产要有一个名字", "en": "An asset needs a name."},
    "entityErr_nameTooLong": {"zh": "名字最长 {limit} 字", "en": "The name can be at most {limit} characters."},
    "entityErr_textTooLong": {"zh": "{field} 最长 {limit} 字", "en": "{field} can be at most {limit} characters."},
    "entityErr_tagsNotList": {"zh": "标签要是一串字", "en": "Tags must be a list of strings."},
    "entityErr_tooManyTags": {"zh": "一个资产最多 {limit} 个标签", "en": "An asset can have at most {limit} tags."},
    "entityErr_attributesNotObject": {"zh": "专有字段要是一个对象", "en": "The attributes must be an object."},
    "entityErr_attributeUnknown": {
        "zh": "这种资产没有这些字段:{keys};可用的是 {allowed}",
        "en": "This kind of asset has no {keys}; it has {allowed}.",
    },
    "entityErr_attributeNotText": {"zh": "{field} 要是一段字", "en": "{field} must be text."},
    "entityErr_attributeNotBool": {"zh": "{field} 要是真或假", "en": "{field} must be true or false."},
    "entityErr_attributeChoice": {"zh": "{field} 只能是 {allowed} 之一", "en": "{field} must be one of {allowed}."},
    "entityErr_attributeTooLong": {"zh": "{field} 最长 {limit} 字", "en": "{field} can be at most {limit} characters."},
    "entityErr_colorFormat": {"zh": "人偶颜色要写成 #RRGGBB", "en": "The blockout color must be written as #RRGGBB."},
    "entityErr_consentKind": {"zh": "授权声明只能是 {kinds}", "en": "The consent declaration must be one of {kinds}."},
    "entityErr_realPersonNotFictional": {
        "zh": "真人不能声明成「虚构人物」:选「这是我本人」或「已取得本人同意」",
        "en": "A real person can't be declared fictional. Pick \"This is me\" or \"The person has given consent\".",
    },
    "entityErr_fictionalConsent": {
        "zh": "虚构人物的声明只能是「虚构人物」;是真人的话先标成真人",
        "en": "A fictional character can only be declared fictional. If it's a real person, mark it as one first.",
    },
    "wfErr_entityGetNeedsTarget": {
        "zh": "「取资产」要么点名一个资产,要么给出种类和名字",
        "en": "Get from asset library needs either a picked asset or a kind and a name.",
    },
    "wfErr_entityNeedsTarget": {"zh": "先点名一个资产", "en": "Pick an asset first."},
    "wfErr_talkingModelMissing": {"zh": "选的视频模型已经不在了,换一个", "en": "The chosen video model is no longer available; pick another."},
    "wfErr_talkingResolution": {
        "zh": "分辨率「{value}」{model} 不支持,它能出 {options}",
        "en": "{model} can't output “{value}”; it offers {options}",
    },
    "wfErr_talkingNoModel": {
        "zh": "还没有会「说话照片」的视频模型 —— 在设置里接一个(如百炼 wan2.2-s2v)",
        "en": "No video model can do talking photos yet — add one in Settings (e.g. Bailian wan2.2-s2v).",
    },
    "wfErr_lipsyncNoModel": {
        "zh": "还没有会「改口型」的视频模型 —— 在设置里接一个(如百炼 videoretalk)",
        "en": "No video model can do lip sync yet — add one in Settings (e.g. Bailian videoretalk).",
    },
    "wfErr_talkingNeedsText": {"zh": "要说什么?写一段稿子,或连一张便签进来", "en": "What should it say? Write a script or connect a note."},
    "wfErr_talkingNeedsVoice": {"zh": "挑一把嗓子", "en": "Pick a voice."},
    "wfErr_talkingNeedsConsent": {
        "zh": "先确认已取得画面中人物的授权 —— 本人,或已取得其单独同意",
        "en": "Confirm you have the pictured person's consent first — it's you, or they agreed separately.",
    },
    "wfErr_talkingNeedsFace": {"zh": "没有人像", "en": "There's no portrait."},
    "wfErr_talkingNeedsVideo": {"zh": "没有要改口型的视频", "en": "There's no video to lip-sync."},
    "wfErr_entitySpeakCharacterOnly": {"zh": "「{name}」不是人物 —— 只有人物能说话", "en": "“{name}” isn't a character — only characters can talk."},
    "wfErr_entitySpeakNoConsent": {
        "zh": "「{name}」是真人,还没有「这是我本人」或「已取得本人同意」的声明 —— 在它的「设定」里补上才能说话",
        "en": "“{name}” is a real person without a “This is me” or “Consent obtained” declaration — add one in its Settings before it can talk.",
    },
    "wfErr_entitySpeakNoVoice": {
        "zh": "「{name}」还没有音色 —— 在它的「设定」里挑一把嗓子",
        "en": "“{name}” has no voice yet — pick one in its Settings.",
    },
    "wfErr_entityNeedsImage": {
        "zh": "「{name}」还没有图片参考图 —— 先传一张正面图,才画得出同一个",
        "en": "“{name}” has no reference image yet — upload a front view first so the new images can match it.",
    },
    "wfErr_referenceModelMissing": {
        "zh": "选的图片模型已经不在了,换一个收参考图的模型",
        "en": "The chosen image model is no longer available; pick one that takes reference images.",
    },
    "wfErr_referenceModelNone": {
        "zh": "还没有收参考图的图片模型 —— 在设置里接一个能改图的模型(比如 Seedream 4、通义万相图像编辑)",
        "en": "No image model that takes reference images yet — connect an image-editing model in Settings (e.g. Seedream 4).",
    },
    "wfErr_referenceModelNoReferences": {
        "zh": "「{model}」不收参考图,只看文字照不着这张图画 —— 换一个收参考图的模型",
        "en": "“{model}” doesn't take reference images, so it can't work from this picture with text alone — pick a model that does.",
    },
    "wfErr_entityAnglesScope": {"zh": "补哪些角度只能是:{options}", "en": "Which angles must be one of: {options}"},
    "wfErr_entityAnglesComplete": {
        "zh": "「{name}」要补的角度都有了;要重画的话选「每个角度都重画」",
        "en": "“{name}” already has every angle; choose “Redraw every angle” to draw them again.",
    },
    "wfErr_entityExpressionsCharacterOnly": {
        "zh": "「{name}」不是人物 —— 只有人物能生成表情",
        "en": "“{name}” isn't a character — only characters have expressions.",
    },
    "wfErr_entityNotFoundByName": {"zh": "资产库里没有「{name}」", "en": "There is no “{name}” in the asset library."},
    "wfErr_entityNoSingleViews": {
        "zh": "「{name}」没有能交给出图模型的单张参考图 —— 只有三视图、设计稿这类拼版图会被模型照搬成几宫格,先补一张正面图",
        "en": "“{name}” has no single-view reference image to give an image model — composite sheets (turnarounds, design sheets) get copied as a grid. Add a front view first.",
    },
    "wfErr_entityNothingDrawn": {"zh": "一张都没画出来", "en": "No image was drawn."},
    "wfErr_entitySaveNeedsName": {"zh": "「存成资产」要一个名字", "en": "Save to asset library needs a name."},
    "wfErr_entitySaveIfExists": {"zh": "同名时怎么办只能是:{options}", "en": "When one exists, choose one of: {options}"},
    "entityErr_attributeTargetGone": {
        "zh": "{field} 指的东西不在这个工作区里",
        "en": "What {field} points at isn't in this workspace.",
    },
    "entityErr_variantOfVariant": {"zh": "变体下面不能再建变体", "en": "A variant can't have variants of its own."},
    "entityErr_variantKind": {"zh": "变体和母体是同一种资产", "en": "A variant is the same kind of asset as its parent."},
    "entityErr_coverNotAReference": {"zh": "封面要是这个资产自己的一张参考图", "en": "The cover must be one of this asset's own reference images."},
    "entityErr_coverNotImage": {"zh": "封面要是一张图片", "en": "The cover must be an image."},
    "entityErr_hasVariants": {
        "zh": "这个资产下面有 {count} 个变体,要连它们一起删",
        "en": "This asset has {count} variant(s); delete them along with it.",
    },
    "entityErr_usedByReferences": {
        "zh": "还有画板或工作流在用这个资产:{names}。先把它们里面的这个资产格 / 节点删掉或换掉。",
        "en": "Boards or workflows still use this asset: {names}. Remove or replace that cell/node first.",
    },
    "entityErr_role_character": {
        "zh": "人物的参考图只能标成正面、斜侧、侧面、背面、三视图、全身、特写、设定图、表情、造型、细节或场景参考",
        "en": "A character's reference can be front, three-quarter, side, back, turnaround, full body, close-up, concept, "
              "expression, outfit, detail or scene reference.",
    },
    "entityErr_role_location": {
        "zh": "场景的参考图只能标成设计稿、全景、反打、俯视、设定图、氛围或细节 —— 场景没有正面、侧面",
        "en": "A location's reference can be a design sheet, wide shot, reverse angle, overhead, concept, mood or detail — "
              "locations have no front or side.",
    },
    "entityErr_role_pose": {
        "zh": "姿势的参考图只能标成正面、斜侧、侧面、背面、俯拍、仰拍或细节",
        "en": "A pose's reference can be front, three-quarter, side, back, high angle, low angle or detail.",
    },
    "entityErr_role_costume": {
        "zh": "服装的参考图只能标成正面、背面、侧面、细节或设定图",
        "en": "A costume's reference can be front, back, side, detail or concept.",
    },
    "entityErr_role_prop": {
        "zh": "道具的参考图只能标成正面、斜侧、侧面、背面、三视图、特写、设定图、细节或场景参考",
        "en": "A prop's reference can be front, three-quarter, side, back, turnaround, close-up, concept, detail "
              "or scene reference.",
    },
    "entityErr_labelTooLong": {"zh": "图的名字最长 {limit} 字", "en": "An image's name can be at most {limit} characters."},
    "entityErr_keywordsNotList": {"zh": "关键词要是一串字", "en": "Keywords must be a list of strings."},
    "entityErr_keywordTooLong": {"zh": "每个关键词最长 {limit} 字", "en": "Each keyword can be at most {limit} characters."},
    "entityErr_tooManyKeywords": {"zh": "一个资产最多 {limit} 个关键词", "en": "An asset can have at most {limit} keywords."},
    "entityErr_paletteNotList": {
        "zh": "配色要是一串颜色,每个带 hex 和名字",
        "en": "The palette must be a list of colors, each with a hex and a name.",
    },
    "entityErr_paletteColorFormat": {"zh": "配色要写成 #RRGGBB", "en": "Palette colors must be written as #RRGGBB."},
    "entityErr_paletteNameTooLong": {"zh": "颜色的名字最长 {limit} 字", "en": "A color's name can be at most {limit} characters."},
    "entityErr_paletteTooLong": {"zh": "配色最多 {limit} 个颜色", "en": "A palette can have at most {limit} colors."},
    "entityErr_assetNotInWorkspace": {"zh": "这份素材不在这个工作区的素材库里", "en": "That media isn't in this workspace's library."},
    "entityErr_referenceKind": {"zh": "参考图要是图片或视频", "en": "A reference must be an image or a video."},
    "entityErr_tooManyReferences": {
        "zh": "一个资产最多挂 {limit} 张参考图;更多的角度可以拆成变体",
        "en": "An asset can hold at most {limit} references; split further looks into variants.",
    },
    "entityErr_referenceNotFound": {"zh": "这张图不是这个资产的参考图", "en": "That image isn't one of this asset's references."},
    "entityErr_reorderMismatch": {
        "zh": "参考图刚刚有人改过,刷新之后再排一次",
        "en": "The references just changed. Refresh and reorder again.",
    },
    "entityErr_tooManyMentions": {"zh": "一次最多点名 {limit} 个资产", "en": "At most {limit} assets can be mentioned at once."},
    "entityErr_mentionGone": {
        "zh": "点名的资产 {id} 不在这个工作区里(可能已经删了)",
        "en": "The mentioned asset {id} isn't in this workspace (it may have been deleted).",
    },
    "genErr_tooManySubjects": {
        "zh": "{provider}/{model} 一次最多引用 {cap} 个主体,这次给了 {count} 组参考图",
        "en": "{provider}/{model} can reference at most {cap} subjects at once; this request has {count} groups of references.",
    },
    "boardErr_entityNeedsId": {"zh": "资产格需要 entity_id", "en": "An asset item needs an entity_id."},
    "boardErr_entityNotInWorkspace": {"zh": "资产格引用的资产不在这个工作区里", "en": "The asset that item points at isn't in this workspace."},
}
