"""后端文案 · 配音、转写、降噪、分离、分析(分区 B3)。

key → {语言: 文案}。规矩见 core/i18n 与 tests/test_backend_i18n.py。
"""

from __future__ import annotations

MESSAGES: dict[str, dict[str, str]] = {
    # 听音频(app/media/listening、domain/analysis/listening,ADR 0103)
    "listenErr_window": {"zh": "要听的那一段不对:start 不能小于 0,end 要大于 start。", "en": "The window to listen to is invalid: start must be ≥ 0 and end must be after start."},
    "listenErr_decode": {"zh": "这个文件解不出声音(文件损坏,或者不是音频 / 视频)。", "en": "Couldn't decode any sound from this file (it is damaged, or not audio/video)."},
    "listenErr_noAudio": {"zh": "这一段里没有声音:文件没有音轨,或者窗口超出了它的长度。", "en": "There is no sound in this window: the file has no audio track, or the window is past its end."},
    "listenErr_notAudible": {"zh": "「{name}」不是音频或视频,没有声音可听。", "en": "“{name}” is not audio or video — there is nothing to listen to."},
    "listenErr_tooMany": {"zh": "一次最多听 {max} 段。", "en": "At most {max} clips per call."},
    # 本地媒体反馈(domain/analysis/feedback、media/inspection、media/subjects)
    "subjectErr_badMethod": {
        "zh": "主体定位方法不合法:{method};可选 auto / face / motion / saliency。",
        "en": "Unknown subject localization method: {method}; use auto, face, motion, or saliency.",
    },
    "mediaFeedbackErr_notMedia": {
        "zh": "「{name}」不是可探测的媒体文件(图片、音频或视频)。",
        "en": "“{name}” is not a media file that can be probed (image, audio, or video).",
    },
    "mediaFeedbackErr_notVisual": {
        "zh": "「{name}」不是图片或视频,不能抽帧预览;音频请用 listen_to_audio。",
        "en": "“{name}” is not an image or video, so there are no frames to preview; use listen_to_audio for audio.",
    },
    "mediaFeedbackErr_missingFile": {
        "zh": "「{name}」的文件不在磁盘上,无法探测或抽帧。",
        "en": "The file for “{name}” is missing from disk, so it cannot be probed or previewed.",
    },
    "mediaFeedbackErr_probeFailed": {
        "zh": "读不出「{name}」的媒体信息。",
        "en": "Couldn't read media information for “{name}”.",
    },
    "mediaFeedbackErr_noFrames": {
        "zh": "没能从「{name}」中取出任何预览帧。",
        "en": "Couldn't extract any preview frames from “{name}”.",
    },
    "mediaFeedbackErr_badTimes": {
        "zh": "times 需要是 1–{max} 个有效的秒数,且不能超过片段时长。",
        "en": "times must be 1–{max} valid seconds, all within the clip duration.",
    },
    "mediaFeedbackErr_badCount": {
        "zh": "count 必须在 1–{max} 之间。",
        "en": "count must be between 1 and {max}.",
    },
    "mediaScriptErr_unavailable": {
        "zh": "这台机器还没有配置可用的媒体脚本沙箱镜像(MOSAEL_MEDIA_SCRIPT_IMAGE),因此不能运行媒体脚本。",
        "en": "No media-script sandbox image is configured on this machine (MOSAEL_MEDIA_SCRIPT_IMAGE), so media scripts cannot run.",
    },
    "mediaScriptErr_badScript": {
        "zh": "媒体脚本不能为空,且不能超过 {limit} 字符。",
        "en": "A media script must be non-empty and at most {limit} characters.",
    },
    "mediaScriptErr_badTimeout": {
        "zh": "timeout_seconds 必须在 1–{max} 秒之间。",
        "en": "timeout_seconds must be between 1 and {max} seconds.",
    },
    "mediaScriptErr_tooManyAssets": {
        "zh": "一次最多读取 {max} 个素材。",
        "en": "At most {max} assets may be read at once.",
    },
    "mediaScriptErr_assetMissing": {
        "zh": "素材「{id}」不在当前工作区,或文件已被删除。",
        "en": "Asset “{id}” is not in this workspace or its file is missing.",
    },
    "mediaScriptErr_sequenceMissing": {
        "zh": "时间线「{id}」不在当前工作区。",
        "en": "Timeline “{id}” is not in this workspace.",
    },
    "mediaScriptErr_inputsTooLarge": {
        "zh": "输入素材总大小超过上限({limit} GB)。",
        "en": "Input assets exceed the {limit} GB limit.",
    },
    "mediaScriptErr_badOutputNames": {
        "zh": "输出文件名不合法:{name}。只能用相对路径,不能包含 .. 或绝对路径。",
        "en": "Invalid output name: {name}. Use a relative path without .. or a leading slash.",
    },
    "mediaScriptErr_outputTooMany": {
        "zh": "输出文件超过上限({max} 个)。",
        "en": "Too many output files (limit {max}).",
    },
    "mediaScriptErr_outputTooLarge": {
        "zh": "输出文件总大小超过上限({limit} GB)。",
        "en": "Output files exceed the {limit} GB limit.",
    },
    "mediaScriptErr_imageFailed": {
        "zh": "媒体脚本镜像不可用:{image}({detail})。",
        "en": "Media-script image unavailable: {image} ({detail}).",
    },
    "mediaScriptErr_pullTimeout": {"zh": "拉取超时", "en": "pull timed out"},
    "mediaScriptErr_pullFailed": {"zh": "拉取失败", "en": "pull failed"},
    "mediaScriptErr_buildTimeout": {"zh": "构建超时", "en": "build timed out"},
    "mediaScriptErr_buildFailed": {"zh": "构建失败", "en": "build failed"},
    "mediaScriptErr_runtimeUnavailable": {
        "zh": "这台机器上没有可用的容器运行时(Docker),媒体脚本不会执行。",
        "en": "No container runtime (Docker) is available on this machine; the media script will not run.",
    },
    "mediaScriptErr_containerFailed": {
        "zh": "媒体脚本容器创建失败:{detail}。",
        "en": "Could not create the media-script container: {detail}.",
    },
    "listenFinding_silent": {"zh": "整段几乎没有声音。", "en": "The whole clip is essentially silent."},
    "listenFinding_clipping": {"zh": "削波 {count} 处:波形被削平,听起来是破音、沙沙的失真。", "en": "Clipping at {count} spots: the waveform is flattened — audible as crackly distortion."},
    "listenFinding_truePeakHot": {"zh": "真峰值 {value} dBTP,高于 −1:平台转码后容易破音,压低 1–2 dB 再用。", "en": "True peak is {value} dBTP, above −1: it will likely distort after platform transcoding. Lower it by 1–2 dB."},
    "listenFinding_tooQuiet": {"zh": "整体响度 {value} LUFS,偏轻(短视频惯例约 −14):手机上要开很大声才听得清。", "en": "Integrated loudness is {value} LUFS — quiet (short-video norm is about −14): phones will need high volume."},
    "listenFinding_tooLoud": {"zh": "整体响度 {value} LUFS,偏响:多半压限过狠,听感发扁、累耳朵。", "en": "Integrated loudness is {value} LUFS — loud: probably over-compressed, flat and fatiguing."},
    "listenFinding_clicks": {"zh": "孤立的爆音 {count} 处:贯穿高低频的一下「啪」。", "en": "{count} isolated clicks: a sharp broadband pop."},
    "listenFinding_dropouts": {"zh": "中途断了 {count} 次,最长 {longest} 秒:声音整个没了又回来。", "en": "Drops out {count} times (longest {longest} s): the sound vanishes and comes back."},
    "listenFinding_choppy": {"zh": "一卡一卡:短暂的断 {count} 次,音乐不连贯,像在跳帧。", "en": "Choppy: {count} brief cut-outs — the music stutters instead of flowing."},
    "listenFinding_choppyAny": {"zh": "短暂的断 {count} 次。若这是音乐,就是一卡一卡、不连贯;若是人声,多半只是换气和停顿。", "en": "{count} brief cut-outs. In music that is stuttering; in speech it is probably just breaths and pauses."},
    "listenFinding_hardCut": {"zh": "结尾是硬切:最后一刻还在原音量,会「啪」地断掉。加 1–2 秒淡出,或者在乐句结束处裁。", "en": "Ends with a hard cut — still at full level at the last moment. Add a 1–2 s fade or cut at a phrase end."},
    "listenFinding_headSilence": {"zh": "开头空了 {value} 秒才出声。", "en": "{value} s of silence before the sound starts."},
    "listenFinding_dcOffset": {"zh": "直流偏移 {value}:波形整体偏向一边,会吃掉动态余量、剪辑处可能有咔声。", "en": "DC offset of {value}: the waveform sits off-centre, wasting headroom and risking clicks at edits."},
    "listenFinding_phaseInverted": {"zh": "左右声道相关性 {value}:有反相,手机外放(单声道)时会互相抵消、变薄。", "en": "Channel correlation is {value}: partly phase-inverted — it thins out or cancels on mono phone speakers."},
    "listenFinding_noiseLike": {"zh": "谱平坦度 {value}:听起来更像噪声而不是乐音(生成坏了、或者是大量嘶声 / 风声)。", "en": "Spectral flatness {value}: it sounds more like noise than tone (a broken generation, or heavy hiss/wind)."},
    # -- B3·配音、转写、降噪、分离、分析 --
    # 配音 / 声音克隆(domain/voices/voices.py、engine_catalog.py、agent_voice.py)
    "voiceErr_ffmpegNoReason": {"zh": "ffmpeg 没有说明原因", "en": "ffmpeg gave no reason"},
    "voiceErr_referenceTooShort": {
        "zh": "参考音频太短(只有 {actual} 秒)。零样本克隆要听够才能学到音色,请给 {min}–{max} 秒连续清晰的人声 —— 太短的话合成出来会是一段听不懂的声音。",
        "en": "The reference audio is too short (only {actual} s). Zero-shot cloning needs enough speech to learn the voice — give it {min}–{max} seconds of continuous, clear speech, or the result will be unintelligible.",
    },
    "voiceErr_referenceTextRequired": {
        "zh": "这个音色没有填参考文本,而 {label} 不会自己识别 —— 它需要知道那段参考音频说的是什么,才能学到音色;没有的话合成出来会是一段听不懂的声音。在音色库里重建这个音色时把参考文本填上,或者改用 F5-TTS(它会自己转写参考音频)。",
        "en": "This voice has no reference text, and {label} can't work it out on its own — it needs to know what the reference audio says to learn the voice, or the result will be unintelligible. Add the reference text to this voice in the voice library, or switch to F5-TTS (it transcribes the reference audio itself).",
    },
    "voiceErr_noRuntime": {
        "zh": "{label} 还没有运行环境:没有任何 Python 解释器装了它。部署管理员在「管理 → 引擎 → 本地语音合成引擎」里点「下载」,装一次就好;想马上出声可以先在上面的引擎里选「Edge 免费在线合成」,它不需要安装。",
        "en": "{label} has no runtime yet: no Python interpreter has it installed. A deployment admin clicks Download under Admin → Engines → Speech synthesis engines — it only needs installing once. To get audio right away, pick the free Edge online engine above; it needs no install.",
    },
    "voiceErr_noWeights": {
        "zh": "{label} 的模型权重还没下好,现在合成不出声音。部署管理员在「管理 → 引擎 → 本地语音合成引擎」里点「下载」补上 —— 这里不会自动下:那是几个 GB 的事,该由管理员决定什么时候开始。",
        "en": "{label}'s model weights aren't downloaded yet, so it can't synthesise anything. A deployment admin clicks Download under Admin → Engines → Speech synthesis engines — it won't start on its own here, since it's several GB and the admin decides when.",
    },
    "voiceErr_unknownEngine": {"zh": "不认识的本地引擎:{engine}", "en": "Unknown local engine: {engine}"},
    "voiceErr_qwenUnknownVoice": {
        "zh": "Qwen3-TTS 没有这个音色:{voice}(它有 9 个预置音色,从下拉里挑一个)",
        "en": "Qwen3-TTS has no voice called {voice} — it has 9 preset voices; pick one from the list.",
    },
    "voiceErr_qwenUnsupportedLanguage": {
        "zh": "Qwen3-TTS 念不了这段文字的语言。它支持中文、英文、日语、韩语、德语、法语、俄语、葡萄牙语、西班牙语、意大利语;请换一个引擎。",
        "en": "Qwen3-TTS cannot speak this text's language. It supports Chinese, English, Japanese, Korean, German, French, Russian, Portuguese, Spanish and Italian — pick another engine.",
    },
    "voiceErr_synthNoReason": {
        "zh": "语音合成失败,而子进程没有留下原因 —— 请重试一次;若仍然如此请反馈。",
        "en": "Speech synthesis failed and the worker process left no reason. Try once more; if it keeps happening, please report it.",
    },
    "voiceErr_synthTorchcodec": {
        "zh": "语音合成失败:音频解码库(torchcodec)加载不了:它需要一份版本对得上的 FFmpeg。升级引擎依赖通常就能解决(管理 → 引擎 →「本地语音合成引擎」→ 下载,需要部署管理员);若仍然如此,装一个 Homebrew 的 ffmpeg 即可,系统那份不会被改动。",
        "en": "Speech synthesis failed: the audio decoding library (torchcodec) couldn't load — it needs a matching FFmpeg version. Upgrading the engine's dependencies usually fixes it (Admin → Engines → Speech synthesis engines → Download, deployment admins only); if not, install ffmpeg from Homebrew — the system copy is left untouched.",
    },
    "tempoErr_outOfRange": {
        "zh": "语速 {speed} 倍超出了合成之后变速的范围({low}–{high} 倍)。",
        "en": "A speed of {speed}× is outside the post-synthesis tempo range ({low}–{high}×).",
    },
    "tempoErr_failed": {
        "zh": "合成好的音频变速失败(FFmpeg 没有处理成功)。可以先用原速,或在管理 → 引擎里检查 FFmpeg。",
        "en": "Changing the speed of the synthesized audio failed (FFmpeg couldn't process it). Use the original speed, or check FFmpeg under Admin → Engines.",
    },
    "voiceErr_synthMissingModule": {
        "zh": "语音合成失败:{detail} —— 引擎的运行环境不完整。部署管理员在「管理 → 引擎 → 本地语音合成引擎」里点「下载」,它会把缺的依赖补上。",
        "en": "Speech synthesis failed: {detail} — the engine's runtime is incomplete. A deployment admin clicks Download under Admin → Engines → Speech synthesis engines to add the missing dependencies.",
    },
    "voiceErr_synthFailed": {"zh": "语音合成失败:{detail}", "en": "Speech synthesis failed: {detail}"},
    "voiceErr_synthNoAudio": {
        "zh": "语音合成失败:worker 报成功却没有产出音频",
        "en": "Speech synthesis failed: the worker reported success but produced no audio.",
    },
    "voiceErr_jaCloneNeedsWeights": {
        "zh": "这段文本是日文,而本地克隆现在装的权重念不了它。部署管理员在「管理 → 引擎 → 本地语音合成引擎」下载日文模型(约 {size} GB)后就能用你自己的音色念;不想等的话,改用 Edge TTS 的日文音色或 OpenAI TTS。",
        "en": "This text is Japanese, and the local cloning weights installed now can't read it. Once a deployment admin downloads the Japanese model (about {size} GB) under Admin → Engines → Speech synthesis engines, it reads in your own voice — or, to skip the wait, use a Japanese Edge TTS voice or OpenAI TTS.",
    },
    "voiceErr_koCloneNeedsWeights": {
        "zh": "这段文本是韩文,而本地克隆现在装的权重念不了它。部署管理员在「管理 → 引擎 → 本地语音合成引擎」下载韩文模型(约 {size} GB)后就能用你自己的音色念;不想等的话,改用 Edge TTS 的韩文音色或 OpenAI TTS。",
        "en": "This text is Korean, and the local cloning weights installed now can't read it. Once a deployment admin downloads the Korean model (about {size} GB) under Admin → Engines → Speech synthesis engines, it reads in your own voice — or, to skip the wait, use a Korean Edge TTS voice or OpenAI TTS.",
    },
    "voiceErr_jaCloneUnsupported": {
        "zh": "这段文本是日文,而本地音色克隆没有能念它的模型 —— 它不会报错,只会念出一段听不懂的声音。改用 Edge TTS 的日文音色,或 OpenAI TTS。",
        "en": "This text is Japanese, and local voice cloning has no model that can read it — it wouldn't fail, it would just produce unintelligible audio. Use a Japanese Edge TTS voice or OpenAI TTS instead.",
    },
    "voiceErr_koCloneUnsupported": {
        "zh": "这段文本是韩文,而本地音色克隆没有能念它的模型 —— 它不会报错,只会念出一段听不懂的声音。改用 Edge TTS 的韩文音色,或 OpenAI TTS。",
        "en": "This text is Korean, and local voice cloning has no model that can read it — it wouldn't fail, it would just produce unintelligible audio. Use a Korean Edge TTS voice or OpenAI TTS instead.",
    },
    "voiceErr_jaEdgeVoiceMismatch": {
        "zh": "这段文本是日文,而选中的 Edge 音色是 {voice_lang} 的 —— 请换一个 ja- 开头的音色。",
        "en": "This text is Japanese, but the selected Edge voice is {voice_lang}. Pick a voice that starts with ja-.",
    },
    "voiceErr_koEdgeVoiceMismatch": {
        "zh": "这段文本是韩文,而选中的 Edge 音色是 {voice_lang} 的 —— 请换一个 ko- 开头的音色。",
        "en": "This text is Korean, but the selected Edge voice is {voice_lang}. Pick a voice that starts with ko-.",
    },
    "voiceErr_jaVoiceMismatch": {
        "zh": "这段文本是日文,而选中的音色是 {voice_lang} 的 —— 它念出来会是一段听不懂的声音,请换一个能念日文的音色。",
        "en": "This text is Japanese, but the selected voice is {voice_lang} — it would come out unintelligible. Pick a voice that can read Japanese.",
    },
    "voiceErr_koVoiceMismatch": {
        "zh": "这段文本是韩文,而选中的音色是 {voice_lang} 的 —— 它念出来会是一段听不懂的声音,请换一个能念韩文的音色。",
        "en": "This text is Korean, but the selected voice is {voice_lang} — it would come out unintelligible. Pick a voice that can read Korean.",
    },
    "voiceErr_referenceTranscodeFailed": {"zh": "参考音频处理失败:{detail}", "en": "Couldn't process the reference audio: {detail}"},
    "voiceErr_assetNotFound": {"zh": "素材不存在", "en": "This asset doesn't exist."},
    "voiceErr_assetNoFile": {"zh": "素材没有本地文件", "en": "This asset has no local file."},
    "voiceErr_noTranscript": {"zh": "该素材还没有逐字稿,请先转写", "en": "This asset has no transcript yet — transcribe it first."},
    "voiceErr_noSpeakerSegments": {"zh": "没有找到该说话人的可用片段", "en": "No usable segments were found for this speaker."},
    "voiceErr_speakerExtractFailed": {"zh": "提取说话人音频失败:{detail}", "en": "Couldn't extract the speaker's audio: {detail}"},
    "voiceErr_referenceGoneForRecognition": {
        "zh": "这条音色的参考音频不在了,没法识别",
        "en": "This voice's reference audio is gone, so there's nothing to recognise.",
    },
    "voiceErr_nothingHeard": {
        "zh": "没听出内容 —— 参考音频可能太轻或没有人声,换一段再试",
        "en": "No speech was recognised — the reference audio may be too quiet or have no voice in it. Try a different clip.",
    },
    "voiceErr_nameEmpty": {"zh": "音色名称不能为空", "en": "Give the voice a name."},
    "voiceErr_consentKind": {
        "zh": "要选一项授权声明:这把嗓子是谁的({kinds})",
        "en": "Pick a consent declaration for whose voice this is ({kinds}).",
    },
    "exportAiLabelText": {"zh": "AI 生成", "en": "AI-generated"},
    "wfErr_voiceConsentMissing": {
        "zh": "音色「{name}」还没声明是谁的嗓子:在配音库里补上授权声明,才能用于数字人",
        "en": "The voice \"{name}\" has no declaration of whose voice it is. Add one in the voice library before using it for digital humans.",
    },
    "voiceErr_textEmpty": {"zh": "合成文本不能为空", "en": "Enter some text to synthesise."},
    "voiceErr_voiceNotFound": {"zh": "音色不存在", "en": "This voice doesn't exist."},
    "voiceErr_workspaceRequired": {"zh": "需要指定工作区", "en": "A workspace is required."},
    "voiceErr_referenceMissing": {"zh": "音色参考音频缺失", "en": "This voice's reference audio is missing."},
    "voiceErr_unknownPodcastMode": {"zh": "未知的播客模式:{mode}", "en": "Unknown podcast mode: {mode}"},
    "voiceErr_podcastWorkspaceRequired": {"zh": "播客需要指定工作区", "en": "A podcast needs a workspace."},
    "voiceErr_podcastTurnSpeaker": {"zh": "照稿念里有一段没说清是哪位发音人念", "en": "A line of the script does not say which speaker reads it"},
    #: 播客产出的素材名(ADR 0055 §7):「主题或材料开头 · 播客」。
    "podcastAssetName": {"zh": "{subject} · 播客", "en": "{subject} · Podcast"},
    "podcastAssetUntitled": {"zh": "未命名", "en": "Untitled"},
    "voiceErr_noVoiceSelected": {"zh": "没有选音色", "en": "No voice was selected."},
    #: 音色选择(VoiceRef,ADR 0087)形状不对:调用方塞错了东西。
    "voiceErr_refNotObject": {"zh": "音色选择要是一个对象", "en": "A voice choice must be an object."},
    "voiceErr_refUnknownField": {"zh": "音色选择里有认不得的字段:{fields}", "en": "Unknown fields in the voice choice: {fields}"},
    "voiceErr_refNoEngine": {"zh": "音色选择没说是哪个引擎", "en": "The voice choice doesn't name an engine."},
    "voiceErr_refOneVoice": {
        "zh": "音色选择要恰好一个:引擎自己的音色(voice)或配音库里的克隆音色(cloned_voice)",
        "en": "A voice choice needs exactly one of: the engine's own voice (voice) or a cloned voice from the library (cloned_voice).",
    },
    "voiceErr_refFieldNotText": {"zh": "音色选择的「{field}」要是文字", "en": "The voice choice's “{field}” must be text."},
    "voiceErr_refFieldTooLong": {
        "zh": "音色选择的「{field}」太长了(最多 {limit} 个字符)",
        "en": "The voice choice's “{field}” is too long (at most {limit} characters).",
    },
    "voiceErr_refBadExtra": {"zh": "音色选择的 extra 要是几项「文字 → 文字」", "en": "The voice choice's extra must be a few text-to-text entries."},
    "voiceErr_clonedVoiceOnEngine": {
        "zh": "「{engine}」念不了配音库里的克隆音色",
        "en": "“{engine}” can't speak cloned voices from the library.",
    },
    "voiceErr_voiceNotForModel": {
        "zh": "音色「{voice}」不适用模型 {model}(它只在 {models} 上能念)—— 换一个音色,或换回它的模型",
        "en": "The voice “{voice}” doesn't work on {model} (only on {models}) — pick another voice, or switch back to its model.",
    },
    "voiceErr_unknownCloneModel": {
        "zh": "本机克隆认不得「{model}」:要写成「引擎」或「引擎/权重」,比如 f5-tts、f5-tts/fr、fish-speech",
        "en": "Local cloning doesn't know “{model}”: write “engine” or “engine/weights”, e.g. f5-tts, f5-tts/fr, fish-speech.",
    },
    "voiceErr_voiceNotInWorkspace": {
        "zh": "这个工作区的配音库里没有这个音色",
        "en": "This voice isn't in this workspace's voice library.",
    },
    "voiceErr_remoteConsentRequired": {
        "zh": "「{voice}」要复刻到百炼才能用 CosyVoice 念:参考音频会上传到你在连接「{connection}」里的百炼账号,建在 {model} 上。"
              "确认一次就好 —— 在配音库里点「复刻到百炼」,或在配音时的确认框里点同意。",
        "en": "To speak with CosyVoice, “{voice}” has to be cloned on Alibaba Cloud Bailian first: its reference audio is uploaded "
              "to your Bailian account on the connection “{connection}”, on {model}. You only confirm once — click “Clone on Bailian” "
              "in the voice library, or agree in the dialog when you dub.",
    },
    "voiceErr_remoteCloneUndeclared": {
        "zh": "「{voice}」还没声明是谁的嗓子,不能上传到第三方复刻。先在配音库里补上授权声明。",
        "en": "Nobody has declared whose voice “{voice}” is, so it can't be uploaded to a third party for cloning. Add the "
              "declaration in the voice library first.",
    },
    "voiceErr_remoteCloneUnsupported": {
        "zh": "{engine} 念不了配音库里的克隆音色(只有能复刻声音的引擎可以,目前是百炼 CosyVoice)",
        "en": "{engine} can't speak cloned voices from the voice library (only engines that can clone a voice can — currently Bailian CosyVoice).",
    },
    "voiceErr_remoteNoConnection": {
        "zh": "没找到你能用的百炼连接(或它没有你的 API Key)。先在设置里配好,再复刻这把嗓子。",
        "en": "No Bailian connection you can use was found (or it has no API key of yours). Set one up in Settings, then clone this voice.",
    },
    "voiceErr_remoteEnrollTimeout": {
        "zh": "百炼两分钟还没把「{voice}」复刻好。它还在那边建,过一会儿再试一次,会接着用这一份。",
        "en": "Bailian hasn't finished cloning “{voice}” after two minutes. It's still being built there — try again in a "
              "little while and this copy will be picked up.",
    },
    "voiceErr_remoteEnrollRejected": {
        "zh": "百炼没通过这次复刻(状态 {status})。换一段更清晰的参考音频(至少 5 秒连续朗读、没有背景音)再试。",
        "en": "Bailian rejected this clone (status {status}). Try a clearer reference recording (at least 5 seconds of continuous "
              "speech with no background sound).",
    },
    "voiceErr_remoteCopyMissing": {
        "zh": "百炼上的这份副本不在了(一年没被合成用过会被自动删除),下次用到时会重建",
        "en": "This copy is gone from Bailian (copies unused for a year are deleted automatically); it will be rebuilt the next time it's used.",
    },
    "voiceErr_remoteEnrollInterrupted": {
        "zh": "复刻做到一半应用重启了,下次用到时会重新复刻",
        "en": "The app restarted halfway through cloning; it will be cloned again the next time it's used.",
    },
    "voiceErr_agentVoiceNotConfigured": {
        "zh": "还没有选语音对话的音色 —— 到设置的「语音对话」里选一个。它和配音的默认音色是分开的:配音要质量,对话要快。",
        "en": "No voice is chosen for voice chat yet — pick one under Settings → Voice chat. It's separate from the default voiceover voice: voiceovers want quality, chat wants speed.",
    },
    "voiceErr_agentVoiceDisabled": {
        "zh": "「让它出声」关着 —— 到设置的「语音对话」里打开,智能体才会念出来。",
        "en": "Speak replies is off — turn it on under Settings → Voice chat to hear the agent.",
    },
    # 字幕配音与原声处理(domain/voices/subtitle_dub.py、original_audio.py)
    "dubErr_originalAudioMode": {"zh": "原声处理方式只能是 {modes}", "en": "The original-audio mode must be one of {modes}."},
    "dubErr_separationUnavailableForMode": {
        "zh": "选择了「只去掉人声」，但音频分离引擎尚不可用；请部署管理员先在「管理 → 引擎」里安装，或明确改选「静音」",
        "en": "You chose \"Remove voice only\", but no audio separation engine is available yet. Have a deployment admin install one under Admin → Engines first, or choose \"Mute\" instead.",
    },
    "dubErr_separationPluginNotDefault": {
        "zh": "选择了「只去掉人声」,本机的分离引擎没装;你接了分离插件({names}),但还没把它定成默认 —— 到「设置 → 能力提供方」的音频分离里选它,或明确改选「静音」",
        "en": "You chose \"Remove voice only\" and the on-device separation engine isn't installed. You have a separation plugin ({names}) but haven't made it the default — pick it for audio separation under Settings → Capability providers, or choose \"Mute\" instead.",
    },
    "dubErr_separationUnavailable": {
        "zh": "音频分离引擎尚不可用；请部署管理员先在「管理 → 引擎」里安装",
        "en": "No audio separation engine is available yet — a deployment admin installs one under Admin → Engines first.",
    },
    "dubErr_sequenceNotFound": {"zh": "时间线不存在", "en": "This timeline doesn't exist."},
    "dubErr_removeVoiceFailed": {"zh": "只去掉人声失败：{detail}", "en": "Couldn't remove the voice: {detail}"},
    "dubErr_subtitleTrackNotFound": {"zh": "这条时间线上没有那条字幕轨", "en": "That subtitle track isn't on this timeline."},
    "dubErr_noSubtitleTrack": {"zh": "这条时间线上没有字幕轨", "en": "This timeline has no subtitle track."},
    "dubErr_multipleSubtitleTracks": {
        "zh": "这条时间线上有多条字幕轨,请指明配哪一条",
        "en": "This timeline has more than one subtitle track — say which one to dub.",
    },
    "dubErr_clipsAcrossSubtitleTracks": {
        "zh": "选中的字幕分在不止一条字幕轨上,一次只能配一条轨 —— 双语字幕两条轨一起配会把两种语言同时念出来",
        "en": "The selected subtitles span more than one subtitle track. Dub one track at a time — dubbing both tracks of a bilingual pair reads both languages at once.",
    },
    "dubErr_nothingToDub": {"zh": "选中的字幕里没有可配音的文本", "en": "The selected subtitles have no text to dub."},
    "dubErr_childMissing": {"zh": "合成任务不见了", "en": "The synthesis job has disappeared."},
    "dubErr_childNoAudio": {"zh": "合成任务报成功却没有产出音频", "en": "The synthesis job reported success but produced no audio."},
    "dubErr_childFailed": {"zh": "合成失败", "en": "Synthesis failed."},
    "dubErr_childTimeout": {"zh": "合成任务超时", "en": "The synthesis job timed out."},
    # 转写(domain/voices/transcription.py)
    "asrErr_unsupportedEngine": {"zh": "没有这一家转写:{name}", "en": "No such transcription provider: {name}"},
    "asrErr_providerNotReady": {"zh": "「{plugin}」还用不了:{missing}", "en": "“{plugin}” can't be used yet: {missing}"},
    "asrErr_pluginFailed": {"zh": "「{plugin}」没转成:{detail}", "en": "“{plugin}” couldn't transcribe it: {detail}"},
    "asrErr_pluginBadOutput": {
        "zh": "「{plugin}」交回的逐字稿形状不对(要有 segments,每段有 start / end / text):{detail}",
        "en": "“{plugin}” returned a transcript in the wrong shape (expected segments with start / end / text): {detail}",
    },
    "asrHint_runtimeMissing": {
        "zh": "缺的是运行环境,不是模型:模型权重已经下好的话不用再下一遍,但还没有 Python 解释器装了 {engine}。部署管理员在「管理 → 引擎 → 转写模型」里点「安装运行环境」,装一次就好。",
        "en": "What's missing is the runtime, not the model: if the weights are already downloaded there's no need to download them again, but no Python interpreter has {engine} installed yet. A deployment admin clicks Install runtime under Admin → Engines → Transcription models — it only needs doing once.",
    },
    "asrEngine_qwen3Asr": {"zh": "Qwen3-ASR(本机,高精度)", "en": "Qwen3-ASR (on device, high accuracy)"},
    "asrEngine_funasr": {"zh": "FunASR(本机)", "en": "FunASR (on device)"},
    "asrEngine_sherpaOnnx": {"zh": "sherpa-onnx(本机,轻量)", "en": "sherpa-onnx (on device, lightweight)"},
    "asrEngine_whisperx": {"zh": "WhisperX(本机)", "en": "WhisperX (on device)"},
    "asrErr_engineRuntimeMissing": {
        "zh": "所选 ASR 引擎 {engine} 的运行环境不可用,请部署管理员先在「管理 → 引擎 → 转写模型」里安装。",
        "en": "The runtime for the selected ASR engine {engine} isn't available. A deployment admin installs it first under Admin → Engines → Transcription models.",
    },
    "asrErr_noRuntime": {
        "zh": "缺的是运行环境,不是模型:模型权重已经下好的话不用再下一遍,但还没有任何 Python 解释器装了这个转写引擎(qwen-asr、funasr、sherpa-onnx 或 whisperx)。部署管理员在「管理 → 引擎 → 转写模型」里点「安装运行环境」,装一次就好。",
        "en": "What's missing is the runtime, not the model: if the weights are already downloaded there's no need to download them again, but no Python interpreter has this transcription engine (qwen-asr, funasr, sherpa-onnx or whisperx) installed. A deployment admin clicks Install runtime under Admin → Engines → Transcription models — it only needs doing once.",
    },
    "asrErr_audioExtractFailed": {"zh": "音频提取失败:{detail}", "en": "Couldn't extract the audio: {detail}"},
    "asrErr_dictationTooLong": {
        "zh": "这段录音 {seconds} 秒,超过了听写的 {limit} 秒上限 —— 长内容请作为素材导入再转写。",
        "en": "This recording is {seconds} s, over the {limit} s dictation limit. For longer content, import it as an asset and transcribe that.",
    },
    "asrErr_engineFailed": {"zh": "转写失败({engine}):{detail}", "en": "Transcription failed ({engine}): {detail}"},
    "asrErr_weightChecksum": {
        "zh": "「{name}」下载后校验不符(期望 {expected}…,实际 {actual}…):文件在传输中坏了,或这一份已经被上游换掉。重下一次;还是这样的话请看网络中间有没有改动响应的东西。",
        "en": "“{name}” failed its checksum after downloading (expected {expected}…, got {actual}…): the file was corrupted in transit, or upstream replaced it. Download it again; if it keeps happening, check whether anything on the network is rewriting responses.",
    },
    "asrErr_assetNotFound": {"zh": "素材不存在", "en": "This asset doesn't exist."},
    "asrErr_notMedia": {"zh": "只有视频或音频素材可以转写", "en": "Only video or audio assets can be transcribed."},
    "asrErr_assetNoFile": {"zh": "素材没有本地文件", "en": "This asset has no local file."},
    "asrErr_noAudioTrack": {
        "zh": "「{name}」没有音轨,没有可以转写的声音。",
        "en": "\"{name}\" has no audio track, so there's nothing to transcribe.",
    },
    "asrErr_emptyResult": {"zh": "转写结果为空", "en": "The transcription came back empty."},
    # 降噪(domain/assets/denoise.py)
    "denoiseErr_unknownEngine": {"zh": "没有这个降噪引擎:{name}", "en": "There's no noise-reduction engine called {name}."},
    "separationErr_unknownEngine": {"zh": "没有这个分离引擎:{name}", "en": "There's no vocal-separation engine called {name}."},
    "denoiseErr_noEngine": {"zh": "没有可用的降噪引擎", "en": "No noise-reduction engine is available."},
    "denoiseErr_engineNotReady": {"zh": "降噪引擎 {engine} 还没准备好", "en": "The noise-reduction engine {engine} isn't ready yet."},
    "denoiseErr_notMedia": {"zh": "只有音频或视频素材可以降噪", "en": "Only audio or video assets can be denoised."},
    "denoiseErr_fileMissing": {"zh": "这份素材的文件找不到了", "en": "This asset's file can't be found."},
    "denoiseErr_noLocalFile": {"zh": "这份素材没有本地文件", "en": "This asset has no local file."},
    # 人声与背景音分离(domain/assets/separation.py)
    "separationErr_noEngine": {"zh": "没有可用的音频分离引擎", "en": "No audio separation engine is available."},
    "separationErr_noEngineInstall": {
        "zh": "没有可用的音频分离引擎 —— 部署管理员先在「管理 → 引擎」里装一个",
        "en": "No audio separation engine is available — a deployment admin installs one under Admin → Engines first.",
    },
    "separationErr_fileMissing": {"zh": "这份素材的文件找不到了", "en": "This asset's file can't be found."},
    "separationErr_missingVocals": {"zh": "分离结果里缺少:人声", "en": "The separation result is missing the vocals."},
    "separationErr_missingBackground": {"zh": "分离结果里缺少:背景音", "en": "The separation result is missing the background."},
    "separationErr_notMedia": {"zh": "只有音频或视频素材可以分离", "en": "Only audio or video assets can be separated."},
    "separationErr_noLocalFile": {"zh": "这份素材没有本地文件", "en": "This asset has no local file."},
    # 素材分析(domain/analysis/service.py)
    "analysisErr_profileNotFound": {
        "zh": "指定的供应商配置不存在或已停用",
        "en": "The selected provider connection doesn't exist or is disabled.",
    },
    "analysisErr_noVisionProvider": {
        "zh": "没有可用的多模态供应商，请在设置中添加（如 Kimi 或 MiniMax）",
        "en": "No multimodal provider is available. Add one in Settings (for example Kimi or MiniMax).",
    },
    "analysisErr_noCredential": {
        "zh": "供应商「{name}」还没有配置你的密钥,请先在设置里填写",
        "en": "Provider \"{name}\" doesn't have your key yet. Add it in Settings first.",
    },
    "analysisErr_frameExtractFailed": {"zh": "视频抽帧失败", "en": "Couldn't extract frames from the video."},
    "analysisErr_noFrames": {"zh": "视频中没有可用画面", "en": "The video has no usable frames."},
    "analysisErr_videoTooLarge": {
        "zh": "视频超过 {mb}MB,原生直传过大,请改用抽帧模式",
        "en": "The video is over {mb} MB — too large to send natively. Switch to frame sampling.",
    },
    "analysisErr_noChatModel": {
        "zh": "供应商「{name}」没有可用的对话模型",
        "en": "Provider \"{name}\" has no usable chat model.",
    },
    "analysisErr_geminiFailed": {"zh": "Gemini 视频分析失败: {detail}", "en": "Gemini video analysis failed: {detail}"},
    "analysisErr_unsupportedKind": {"zh": "只支持分析图片或视频素材", "en": "Only image or video assets can be analysed."},
    "analysisErr_noLocalFile": {"zh": "素材没有本地文件", "en": "This asset has no local file."},
    "analysisErr_unknownMode": {"zh": "未知分析方式: {mode}", "en": "Unknown analysis mode: {mode}"},
    "analysisErr_fileMissing": {"zh": "素材文件缺失", "en": "This asset's file is missing."},
    "analysisErr_imageUnconvertible": {
        "zh": "图片无法转换成视觉模型支持的格式",
        "en": "The image couldn't be converted to a format the vision model supports.",
    },
    "analysisErr_oauthNoNativeVideo": {
        "zh": "当前 OAuth 模型的自动化 Gateway 不支持原生视频，请改用抽帧模式",
        "en": "This OAuth model's automation gateway doesn't support native video. Switch to frame sampling.",
    },
    "analysisErr_noNativeVideoProvider": {
        "zh": "没有支持原生视频理解的供应商(需 Gemini / 通义千问 Qwen-VL / Kimi),或改用抽帧模式",
        "en": "No provider supports native video understanding (it needs Gemini, Qwen-VL or Kimi). Add one, or switch to frame sampling.",
    },
    # 拆镜头(domain/shots,ADR 0061)
    "shotsErr_noDuration": {"zh": "这份视频读不出时长", "en": "This video's duration can't be read."},
    "shotsErr_noVideoStream": {"zh": "这份文件里没有视频流", "en": "This file has no video stream."},
    "shotsErr_detectFailed": {"zh": "量刀口和动静失败", "en": "Measuring the cuts and motion failed."},
    "shotsErr_noFrames": {"zh": "一帧都取不出来", "en": "Not a single frame could be grabbed."},
    "shotsErr_notVideo": {"zh": "只有视频素材可以拆镜头", "en": "Only video assets can be broken into shots."},
    "shotsErr_noLocalFile": {"zh": "这份素材没有本地文件", "en": "This asset has no local file."},
    "shotsErr_fileMissing": {"zh": "这份素材的文件找不到了", "en": "This asset's file can't be found."},
    "shotsErr_badParams": {
        "zh": "拆镜头的参数不对(阈值 0.05–0.9,最短镜头 0–5 秒)",
        "en": "Bad shot-detection parameters (threshold 0.05–0.9, minimum shot length 0–5s).",
    },
}
