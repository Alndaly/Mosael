"""每种任务**在界面上**是什么:叫什么、做完要不要说、改动了哪些东西、在哪一页看它的记录。

任务总线(jobs.py)不认识任何具体领域;这张表是给总线之外的消费者看的 —— 任务中心、任务详情、
工作流运行历史。此前这些信息是前端的四张手写表,彼此对不上(配音合成在一处叫「配音合成」,
在另一处叫「任务」),还列着一个后端从不创建的种类。见 ADR-0018。

加一个任务种类 = 在 JOB_KINDS 里加一行,再在前端给它一个图标;漏了哪一样都有测试会红。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.domain.resources import Resource

#: 做完之后要不要告诉用户。always:弹提示、发系统通知;failures:只有失败才说
#: (没人主动要的维护活,比如预览代理);never:只在任务中心里看得到。
#: 只对**顶层**任务生效 —— 子任务由它的父任务替它说。
Announce = Literal["always", "failures", "never"]


@dataclass(frozen=True)
class JobKind:
    kind: str
    announce: Announce
    #: 做完之后可能变了的数据 —— 和需要确认的工具同一套词(domain/resources,ADR 0053),前端换成自己的缓存键。
    affects: tuple[Resource, ...]
    #: 在哪一页看这条任务的结果(前端的页面 id);None 表示没有专门的页面。
    view: str | None = None
    #: payload 里哪个字段是那一页上**那条记录**的 id。
    record_field: str | None = None

    @property
    def label_key(self) -> str:
        return f"jobKind_{self.kind}"


JOB_KINDS: dict[str, JobKind] = {
    entry.kind: entry
    for entry in (
        JobKind("workflow", "always", ("assets", "sequences", "workflows"), view="workflows", record_field="workflow_id"),
        JobKind("publish", "always", ("publish_tasks",), view="publish", record_field="task_id"),
        JobKind("render", "always", ("assets", "sequences"), view="editor"),
        JobKind("transcribe", "always", ("assets", "transcripts"), view="editor"),
        JobKind("subtitle_dub", "always", ("assets", "sequences"), view="editor"),
        #: 「前往」打开那条创作会话(ADR 0055 §9)。
        JobKind("ai_generation", "always", ("assets", "generations"), view="ai", record_field="session_id"),
        #: 创作页的语音、播客挂着生成记录(ADR 0055):落终态时生成会话、记录也要刷。
        JobKind("tts", "always", ("assets", "generations"), view="ai", record_field="session_id"),
        JobKind("podcast", "always", ("assets", "generations"), view="ai", record_field="session_id"),
        # 把配音库里的一把嗓子复刻到百炼(ADR 0037):上传、建、等它就绪,十来秒;改动的是配音库那一行显示的「在哪儿能念」。
        JobKind("voice_enroll", "always", ("voices",)),
        #: 装一个自带的家什(今天只有带 libass 的完整版 ffmpeg):改了这台机器上的工具链,
        #: 但不改任何一份工作区数据 —— `affects` 因此是空的。
        JobKind("media_tool_install", "always", ()),
        JobKind("url_import", "always", ("assets",), view="media"),
        JobKind("video_to_gif", "always", ("assets",), view="media"),
        JobKind("denoise_audio", "always", ("assets",), view="media"),
        #: 人像局部美颜(ADR 0117 §6):抽帧 + 重编码,几十秒到几分钟;产出进素材库。
        JobKind("beautify_video", "always", ("assets",), view="media"),
        JobKind("separate_audio", "always", ("assets",), view="media"),
        # 剪辑台上对片段做声音处理:产出进素材库,并直接换到时间线上(voices/clip_audio)。
        JobKind("clip_audio", "always", ("assets", "sequences"), view="editor"),
        # 文档解析(ADR 0031):导入时自动跑本地解析,是没人主动要的维护活 —— 只有失败才说;结果在素材详情里看。
        JobKind("document_parse", "failures", ("assets",), view="media"),
        JobKind("trim", "always", ("assets", "boards"), view="boards"),
        #: 压缩停顿(domain/assets/pauses):数字人模板配音之后的一步,几秒钟;产出是一份新音频。
        JobKind("tighten_pauses", "always", ("assets",), view="media"),
        # 画板上写字:结果落在那张便签(文档格)上,在跑时格子上转圈、能停,失败写在格子上 —— 不另弹通知。
        JobKind("board_write", "never", ("boards",), view="boards"),
        # 画板上一格的能力跑一个节点(插件工具、转写、分离……):可能要几分钟,用户多半已经去干别的了。
        # 产出落成画板上的新格子,插件交出的文件还会进素材库。
        #: 资产格的能力(补全多角度、生成表情)还会把画成的图挂回资产。
        JobKind("board_run", "always", ("boards", "assets", "entities"), view="boards"),
        # 资产详情页上的「补全多角度」「生成表情」:几张图一起画,要一两分钟;画成的挂回那个资产。
        JobKind("entity_draw", "always", ("entities", "assets", "generations"), view="entities",
                record_field="entity_id"),
        # 模型库里「下载模型」(ADR 0034):下到那台 ComfyUI 上,几百 MB 到几 GB,要一阵;下完告诉他能用了。
        # 改动的是那台服务器上的模型文件,不是 Mosael 里的哪种资源 —— 模型库自己轮询。
        JobKind("model_download", "always", ("models",)),
        # 工作流库里「装上」缺的节点包(ADR 0035):经 ComfyUI-Manager 装到那台机器上,要一阵;装完提醒他要重启。
        JobKind("node_install", "always", ("workflows",)),
        # 模型库里「在 Civitai 上找」「为缺预览图的模型补图」(ADR 0038 §9):那台机器要把模型文件整个读一遍算哈希,一个大的
        # 要几分钟;找完告诉他。改动的是那台服务器上的预览图和插件记的来源 —— 模型库自己重新列。
        JobKind("model_previews", "always", ("models",)),
        # 导入、导出之后顺手排的;成功了没人在等,失败了才值得一说(素材预览会不流畅)。
        JobKind("proxy", "failures", ("assets",), view="media"),
        # 素材详情页那个「拆镜头」(ADR 0061 §5):量刀口取帧几秒到几十秒,有视觉模型时还要逐批判画面 ——
        # 它是人点的那一下,做完告诉他;表在素材详情里看。改的是这份素材的镜头表(派生物),跟着素材一起刷。
        JobKind("shot_breakdown", "always", ("assets",), view="media"),
        #: 素材详情页 / 导出时勾选的「清除元数据」(ADR 0062):整份读一遍再整份写一遍,几分钟的片子
        #: 是分钟级,所以是后台任务。改动是**多出一份**派生素材(原素材一个字节不动),做完告诉他。
        JobKind("scrub_metadata", "always", ("assets",), view="media"),
        #: 不隔离的本机代码（agent 的 run_host_code 确认之后）：可能下载很久，必须有任务、进度和取消。
        JobKind("host_code", "always", ()),
        #: 后台本机命令(agent 的 host_run_command background=true,ADR 0125 决定 6):测试、构建、开发服务器,最长 30 分钟;
        #: 输出写盘,智能体用 host_command_output 读。改的是信任目录里的文件,不是哪种工作区数据。
        JobKind("host_command", "always", ()),
    )
}

#: 目录里没有的种类(外部 worker 自定义的、老数据里的)按这一条显示。
FALLBACK = JobKind("", "always", ("assets",))
FALLBACK_LABEL_KEY = "jobKind_other"


def job_kind(kind: str) -> JobKind:
    return JOB_KINDS.get(kind, FALLBACK)
