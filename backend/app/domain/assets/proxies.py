"""预览代理的**业务侧**:什么时候该生成、算不算一次任务、素材状态怎么改。

从 `app/media/proxy.py` 搬出来的。转码本身(ffmpeg 怎么调、并发几路)留在那边 —— 那是适配器
该管的;而建任务、发任务事件、把 `asset.media_info` 改成 pending/ready/failed,是业务决策。

一份素材最多有两样代理,同一个「proxy」任务一起出:
  ・**画面代理**(`proxy_status` / `proxy_key`):视频才有,WebCodecs 合成器解它。
  ・**音频代理**(`audio_proxy_status` / `audio_proxy_key`):有声音的素材(视频、音频)都有,预览混音器
    按需解它的一小段,而不是把整份原文件下下来全解。源文件没有音轨时记 `silent` —— 那是一个答案,
    不是失败:前端据此不再去取,启动扫描也不再替它排队(审查发现无声的 AI 视频曾被每 40ms 重下一遍)。

挤在一起时,`media` 反过来 import 了 `domain.jobs`:一个只该会干活的层认识了业务。方向反了
的直接代价是 `media` 用不了 —— 想在别处只调一次转码,会把整个任务系统拖进来。
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.i18n import LocalizedError, fragment
from app.core.unit_of_work import unit_of_work
from app.db.models import Asset, Job
from app.domain.assets.media_info import patch_media_info
from app.domain.jobs import (
    blame,
    complete_job,
    create_job,
    detach_job_child,
    dispatch_job,
    emit_job_event,
    ensure_wanted,
    finish_job,
    JobCancelled,
    register_background_kind,
    register_job_child,
    say,
    start_job,
)
from app.media.paths import resolve_key
from app.media.probe import probe_has_audio
from app.media.proxy import (
    AUDIO_PROXY_NAME,
    PROXY_NAME,
    PROXY_SPEC_VERSION,
    TRANSCODE_SLOTS,
    ProxyFailed,
    ProxyTimedOut,
    audio_proxy_path,
    build_audio_proxy,
    build_proxy,
    proxy_path,
    proxy_timeout,
)
from app.media.transparency import transparent_stream

#: 这些状态下不用(再)转:已经有了、正在转。音频还多一个 silent —— 没有音轨,转不出东西。
#: 预览代理是没人在等的维护活:走派发器的后台道,一次导入或补齐几百个也压不住工作流(见 jobs.JobRunner)。
register_background_kind("proxy")

_VIDEO_SETTLED = ("ready", "pending")
_AUDIO_SETTLED = ("ready", "pending", "silent")


def proxy_key_for(asset: Asset) -> str:
    """Storage key of the proxy sibling to the asset's own file."""
    return str(Path(asset.file_key).parent / PROXY_NAME)


def proxy_status(asset: Asset) -> str:
    """pending | ready | failed | none (not a video, or proxies disabled)."""
    return str((asset.media_info or {}).get("proxy_status") or "none")


def proxy_spec_version(asset: Asset) -> int:
    """The encode recipe this asset's proxy was built with; 0 when never recorded."""
    try:
        return int((asset.media_info or {}).get("proxy_spec_version") or 0)
    except (TypeError, ValueError):
        return 0


def proxy_is_current(asset: Asset) -> bool:
    """A ready proxy built with the current encode recipe. Older files need a rebuild."""
    return proxy_status(asset) == "ready" and proxy_spec_version(asset) == PROXY_SPEC_VERSION


def audio_proxy_key_for(asset: Asset) -> str:
    return str(Path(asset.file_key).parent / AUDIO_PROXY_NAME)


def audio_proxy_status(asset: Asset) -> str:
    """pending | ready | failed | silent(源文件没有音轨) | none(没声音的种类,或代理关了,或还没排过)。"""
    return str((asset.media_info or {}).get("audio_proxy_status") or "none")


def _set_proxy_meta(db: Session, asset_id: str, status: str, *, key: str | None = None, matted: bool = False) -> None:
    """只改代理自己那几个键(proxy_status / proxy_key / proxy_spec_version / proxy_matted),别的键不碰。
    `matted`:素材带透明度,代理拆成了颜色、透明度上下两半(见 media/transparency)。

    转码线程在转码**之前**就读出了这份素材,转码一跑几十秒,这期间别人往 media_info 里补写的键
    (改口型记的块、配音记的音色)它手上的那份都没有 —— 此前拿它整份写回,把那些键全抹了
    (改口型的块缓存因此从来不命中)。见 assets/media_info。
    """
    if key is not None:
        patch_media_info(
            db,
            asset_id,
            {"proxy_status": status, "proxy_key": key, "proxy_spec_version": PROXY_SPEC_VERSION, "proxy_matted": matted},
        )
    else:
        patch_media_info(db, asset_id, {"proxy_status": status}, drop=["proxy_key", "proxy_spec_version", "proxy_matted"])


def _set_audio_proxy_meta(db: Session, asset_id: str, status: str, *, key: str | None = None) -> None:
    """同 `_set_proxy_meta`,管音频代理那两个键。"""
    if key is not None:
        patch_media_info(db, asset_id, {"audio_proxy_status": status, "audio_proxy_key": key})
    else:
        patch_media_info(db, asset_id, {"audio_proxy_status": status}, drop=["audio_proxy_key"])


def proxies_possible(asset: Asset) -> bool:
    """这份素材**会不会**有代理 —— 三个条件和 `start_proxy_job` 的守卫是同一组。

    收敛成一个谓词,是因为这个答案要出现在**两个地方**:这里(建不建任务)和接口
    (`AssetOut.proxy_expected`,前端据此决定遮罩上说什么)。原先只有前者,后者靠前端猜:
    `generate_proxies` 关掉时后端不建任务、也不写 `proxy_status`,于是前端永远读到空串,
    落进「未知一律当作还在转」那一档 —— 遮罩上写着「转码中,等一会儿就好」,而那是一件
    **永远不会发生的事**,同时每 2 秒轮询一次素材。

    参数只用 `.kind` / `.file_key`,所以 ORM 行和出参模型都传得进来。
    """
    return bool(settings.generate_proxies and asset.kind == "video" and asset.file_key)


def audio_proxies_possible(asset: Asset) -> bool:
    """这份素材会不会有**音频**代理:有声音的种类(视频、音频)、有文件、代理开着。"""
    return bool(settings.generate_proxies and asset.kind in ("video", "audio") and asset.file_key)


def start_proxy_job(db: Session, asset: Asset, *, created_by: str | None, force: bool = False) -> Job | None:
    """Queue whichever proxies this asset still needs (in-process daemon thread).

    No-op (returns None) when proxies are disabled, the asset has nothing to proxy, or every
    proxy it can have is already ready/in-flight (unless `force`, which rebuilds them all).
    """
    video = proxies_possible(asset) and (force or proxy_status(asset) not in _VIDEO_SETTLED)
    audio = audio_proxies_possible(asset) and (force or audio_proxy_status(asset) not in _AUDIO_SETTLED)
    return queue_proxy_job(db, asset, created_by=created_by, video=video, audio=audio)


def _active_proxy_job(db: Session, asset: Asset) -> Job | None:
    """这个素材上**还没落终态**的代理任务,有就返回它。

    同一份素材同时只该有一个:两个任务会往同一个 `proxy.mp4` 里转(名字还是那个名字),各自写
    `pending` / `ready`,最后一个落库的说了算 —— 而先完成的那一份可能已经把「转好了」写回去,又被
    后一个的 `pending` 盖掉。启动补齐扫描和「重新生成」按钮撞在一起时,这条路真的会走到。
    """
    for job in db.scalars(
        select(Job)
        .where(
            Job.workspace_id == asset.workspace_id,
            Job.kind == "proxy",
            Job.status.in_(("queued", "running")),
        )
        .order_by(Job.created_at)
    ):
        if (job.payload or {}).get("asset_id") == asset.id:
            return job
    return None


def queue_proxy_job(db: Session, asset: Asset, *, created_by: str | None, video: bool, audio: bool) -> Job | None:
    """排一个代理任务,只做点名的那几样;两样都不要就什么都不做。

    这份素材已经在转的话,**把那个任务交回去**,不再建第二个:重复的入口是存在的(导入、启动补齐扫描、
    重新生成按钮),它们本来就可能同时问一遍。`force` 重建也一样 —— 它要的那次重建已经在路上。
    """
    if not (video or audio):
        return None
    running = _active_proxy_job(db, asset)
    if running is not None:
        return running
    job = create_job(
        db,
        workspace_id=asset.workspace_id,
        kind="proxy",
        created_by=created_by,
        payload={"asset_id": asset.id, "subject": asset.name, "video": video, "audio": audio},
        message="jobMsg_proxyQueued",
    )
    info = dict(asset.media_info or {})
    if video:
        info["proxy_status"] = "pending"
        info.pop("proxy_key", None)
        info.pop("proxy_spec_version", None)
        info.pop("proxy_matted", None)
    if audio:
        info["audio_proxy_status"] = "pending"
        info.pop("audio_proxy_key", None)
    asset.media_info = info
    # 经总线派发(它先提交再起线程,线程读得到这里刚写的 pending)。此前这里是一句裸的线程创建 ——
    # 线程没有 JOB_THREAD_NAME,`wait_for_idle_jobs()` 按名字找不到它(测试里 fresh_client() 就会在它还活着时
    # drop_all),而且这个 kind 的执行模式形同虚设:注册成 external 也照样在进程内跑。
    job_id, asset_id = job.id, asset.id
    dispatch_job(db, job, lambda: _run_proxy(job_id, asset_id))
    return job


def _run_proxy(job_id: str, asset_id: str) -> None:
    """Wait for a transcode slot BEFORE opening a database session.

    The slot used to be taken inside the session, so every queued worker sat in the semaphore
    while holding a pooled connection. The pool is 5 + 10 overflow with a 30s checkout timeout,
    so a startup backfill of 60 videos put 45 threads into that timeout — each dying with its
    job still `queued` and nothing to reconcile it. Queueing on the semaphore costs a sleeping
    thread; queueing on the connection pool costs the job.

    失败兜底由派发处套着(jobs.dispatch_job → run_job_guarded),这里只管先拿名额。
    """
    with TRANSCODE_SLOTS:
        _proxy_body(job_id, asset_id)


def _proxy_body(job_id: str, asset_id: str) -> None:
    try:
        _transcode(job_id, asset_id)
    except JobCancelled:
        # 转到一半被取消:ffmpeg 已被停下。还挂在 pending 的那几样落成「没有代理」(见 _drop_pending),
        # 再把取消交给派发处的兜底(取消通常已经落库;没落成的那种由它收成「已取消」)。
        with unit_of_work() as db:
            _drop_pending(db, job_id, asset_id)
        raise


def _transcode(job_id: str, asset_id: str) -> None:
    with unit_of_work() as db:
        job = db.get(Job, job_id)
        if job is None:
            return
        # 做哪几样写在任务的 payload 里(排队时定的),worker 只认任务,不另传参数。
        video = bool(job.payload["video"])
        audio = bool(job.payload["audio"])
        # 状态经总线写:在等转码名额时被取消的,不在这里被写回「在跑」(此前直接赋值,取消被改写成「成功」)。
        if not start_job(db, job, progress=0.1):
            _drop_pending(db, job_id, asset_id)
            return
        #: 本次任务起过的 ffmpeg。取消经 register_job_child 掐得到它们;转完必须撤掉登记 ——
        #: 掐一个已经退出的 pid,极端情况下会掐到被系统复用的那一个(导出那边同样在 finally 里撤)。
        children: list[object] = []

        def track(child: object) -> None:
            children.append(child)
            register_job_child(job_id, child)

        try:
            say(job, "jobMsg_proxyRunning")
            emit_job_event(db, job.id, "job.running", {})
            # 「在跑」先落库:转码要一阵,界面要马上看得到。
            db.commit()

            asset = db.get(Asset, asset_id)
            if asset is None or not asset.file_key:
                _fail(db, job_id, asset_id, LocalizedError("proxyErr_sourceMissing"), video=video, audio=audio)
                return
            source = resolve_key(asset.file_key)
            result: dict[str, str] = {}
            #: 两样各自没转成的原因(文案片段,读的时候按读的人的语言翻,见 core/i18n.fragment)。
            failures: list[dict] = []
            # 两样各自落各自的状态:画面代理转坏了,声音照样能听;反过来也一样。
            if video:
                #: 时限按时长放宽(见 media/proxy.proxy_timeout);超时和转坏分开说 —— 超时的换个时候重试多半转得出来。
                limit = proxy_timeout((asset.media_info or {}).get("duration"))
                ffmpeg_said = ""
                transparent = transparent_stream(source)
                try:
                    # slot held by _run_proxy。`on_child` 让取消掐得掉 ffmpeg,`still_wanted` 让取消过的
                    # 转码不发布产出、也不被记成「素材转坏了」。
                    built = build_proxy(
                        source,
                        proxy_path(source.parent),
                        transparent=transparent,
                        timeout=limit,
                        on_child=track,
                        still_wanted=ensure_wanted,
                    )
                    timed_out = False
                except ProxyTimedOut:
                    built, timed_out = False, True
                except ProxyFailed as exc:
                    #: 带上 ffmpeg 说明原因的那一行:源文件坏了、编码不支持、磁盘满了,看得出是哪种(体检 UM-33)。
                    built, timed_out, ffmpeg_said = False, False, exc.reason
                if built:
                    result["proxy_key"] = proxy_key_for(asset)
                    _set_proxy_meta(db, asset_id, "ready", key=result["proxy_key"], matted=transparent is not None)
                else:
                    _set_proxy_meta(db, asset_id, "failed")
                    failures.append(
                        fragment("proxyErr_videoTimedOut", minutes=f"{limit / 60:.0f}") if timed_out
                        else fragment("proxyErr_videoFailedSaid", detail=ffmpeg_said) if ffmpeg_said
                        else fragment("proxyErr_videoFailed")
                    )
            if audio:
                if not probe_has_audio(source):
                    # 取消会把探测(ffprobe)掐断,它于是回 False:别把「没有音轨」记成终态。
                    ensure_wanted()
                    _set_audio_proxy_meta(db, asset_id, "silent")
                else:
                    built = build_audio_proxy(
                        source,
                        audio_proxy_path(source.parent),
                        on_child=track,
                        still_wanted=ensure_wanted,
                    )
                    if built:
                        result["audio_proxy_key"] = audio_proxy_key_for(asset)
                        _set_audio_proxy_meta(db, asset_id, "ready", key=result["audio_proxy_key"])
                    else:
                        _set_audio_proxy_meta(db, asset_id, "failed")
                        failures.append(fragment("proxyErr_audioFailed"))
            job = db.get(Job, job_id)
            if failures:
                _fail_job(db, job, LocalizedError("proxyErr_failed", reasons=failures))
                return
            complete_job(db, job, result, "jobMsg_proxyDone")
        except JobCancelled:
            raise
        except Exception as exc:  # a worker thread must record failure, never die silently
            db.rollback()
            _fail(db, job_id, asset_id, exc, video=video, audio=audio)
        finally:
            for child in children:
                detach_job_child(job_id, child)


def _drop_pending(db: Session, job_id: str, asset_id: str) -> None:
    """这次代理不做了(排队时或转到一半被取消):点名要做、还挂在 pending 的那几样记成 failed —— 「没有代理、
    可以手动重试」,而不是停在 pending:那样启动补齐扫描会把它当成「重启害死的」再排一次,用户的取消在下次启动时被撤销。"""
    job = db.get(Job, job_id)
    asset = db.get(Asset, asset_id)
    if job is None or asset is None:
        return
    video, audio = bool(job.payload.get("video")), bool(job.payload.get("audio"))
    if video and proxy_status(asset) == "pending":
        _set_proxy_meta(db, asset_id, "failed")
    if audio and audio_proxy_status(asset) == "pending":
        _set_audio_proxy_meta(db, asset_id, "failed")


def _fail(db: Session, job_id: str, asset_id: str, reason: Exception, *, video: bool, audio: bool) -> None:
    """整次任务没跑完:点名要转、而此刻还挂在 pending 的那几样记成 failed(已经落了终态的不动)。"""
    asset = db.get(Asset, asset_id)
    if video and (asset is None or proxy_status(asset) == "pending"):
        _set_proxy_meta(db, asset_id, "failed")
    if audio and (asset is None or audio_proxy_status(asset) == "pending"):
        _set_audio_proxy_meta(db, asset_id, "failed")
    _fail_job(db, db.get(Job, job_id), reason)


def _fail_job(db: Session, job: Job | None, reason: Exception) -> None:
    """落失败。原因经 `blame`:带文案 key 的(proxyErr_*)按读的人的语言翻,别的异常留它自己的那句话。"""
    if job is not None and finish_job(db, job, status="failed", **blame(reason)):
        say(job, "jobMsg_proxyFailed")
        emit_job_event(db, job.id, "job.failed", {"reason": job.error})


def reconcile_missing_proxies(db: Session) -> int:
    """Startup: (re)queue the proxies (picture and audio) that are missing on disk.

    A backend restart orphans the daemon thread, leaving media_info stuck at
    "pending"; here we re-drive anything whose proxy file is actually missing,
    repair the status of proxies that exist on disk but lost their flag, and
    rebuild a ready proxy whose recorded encode recipe is older than
    `PROXY_SPEC_VERSION` (e.g. the 720p → 1080p change). The version doubles as
    the migration marker, so old rows need no separate schema migration.

    透明度同理:`proxy_matted` 没记过的代理看一次原片带不带透明度,带的重转一份(旧代理把它压成了不透明),
    不带的记下来,以后不再看。

    这也是**音频代理的补建流程**:音频代理是后来加的,之前入库的素材一份都没有,启动扫描替它们
    各排一次(和画面代理当初上线时一样)。字段是新增的、旧素材上没有就是「还没排过」,不需要迁移。
    """
    if not settings.generate_proxies:
        return 0
    queued = 0
    for asset in db.scalars(select(Asset).where(Asset.kind.in_(("video", "audio")))):
        if not asset.file_key:
            continue
        directory = resolve_key(asset.file_key).parent
        video = False
        if proxies_possible(asset):
            #: 现成的、当前规格的代理:只补记丢了的路径,**不重转**。此前「路径也记对了」这种最平常的情况
            #: 掉进了下面要重转的那一支,每次重启把库里所有视频重转一遍(一次两三百个任务压住队列)。
            if proxy_path(directory).is_file() and proxy_is_current(asset):
                info = asset.media_info or {}
                if "proxy_matted" not in info and transparent_stream(resolve_key(asset.file_key)) is not None:
                    video = True
                elif "proxy_matted" not in info or proxy_key_for(asset) != info.get("proxy_key"):
                    _set_proxy_meta(db, asset.id, "ready", key=proxy_key_for(asset), matted=bool(info.get("proxy_matted")))
            # failed 是**判定过的终态**,不是"还没跑":源文件坏的素材每次转必败,启动扫描再替它
            # 排队只会无限重试 —— dev 模式每次热重启跑一轮,两个坏素材曾这样滚出上千条失败任务。
            # 这里只救 pending 孤儿(重启害死的)、从没跑过的,以及规格过期的旧代理。
            # 想再试坏素材走手动重试(那是人的判断)。
            elif proxy_status(asset) != "failed":
                video = True
        audio = False
        if audio_proxies_possible(asset):
            if audio_proxy_path(directory).is_file():
                if audio_proxy_status(asset) != "ready":
                    _set_audio_proxy_meta(db, asset.id, "ready", key=audio_proxy_key_for(asset))
            # silent 同理是终态:没有音轨的素材转一万次也没有声音。
            elif audio_proxy_status(asset) not in ("failed", "silent"):
                audio = True
        if queue_proxy_job(db, asset, created_by=None, video=video, audio=audio):  # 启动时的补齐扫描,没有操作人
            queued += 1
    return queued
