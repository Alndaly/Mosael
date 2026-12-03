"""从链接导入素材:一个任务下若干条,逐条下完就入库。

**为什么是一个任务而不是每条一个**:用户勾的是「这几条」,他关心的是这一批什么时候好。拆成
N 个任务的话,任务中心会被一次勾选刷屏,而"还剩几条"要自己数。

**一条失败不拖垮整批**:已经下好的留在素材库里,失败的条数最后报出来。半小时的下载因为第七条
被下架而全部作废,是最不该发生的事。

入库走 `register_file_asset` —— 上传、本机注册、渲染产出、配音产出用的都是它(见 assets/importer
的说明)。这里只是第四个"字节从哪来",后面的探测、缩略图、波形、建记录完全一样。

**从内嵌浏览器的页面里下的**(顶栏「下载页面里的视频」)条目还带着所在页面(`page_url` / `page_title`):
直链下载时带上 Referer(防盗链),入库后出处与截图同一套字段(见 assets/web_capture)。

**取消要真的停**:任务被取消时,正在下的那一条在下一次进度回调就中止(见 ytdlp.download 的 should_stop),
任务保持「已取消」—— 不再在收尾时写回「成功」、把取消前没下完的那一条塞进库里。
"""
from __future__ import annotations

import logging
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
from sqlalchemy.orm import Session

from app.media.scratch import URL_IMPORT, WEB_DOWNLOAD, scratch_dir
from app.core import outbound_guard
from app.core.http_retry import RetryingClient
from app.core.outbound_guard import Origin
from app.core.i18n import LocalizedError
from app.core.unit_of_work import unit_of_work
from app.db.models import Job
from app.domain.assets import web_capture, web_download, importer
from app.domain.assets.importer import register_file_asset, AssetFileTypeError
from app.domain.assets.source_url import remember_asset_source
from app.domain.assets.web_capture import PAGE_VIDEO, WebCaptureError, WebSource, remember_web_source
from app.domain.jobs import (
    create_job,
    detach_job_child,
    dispatch_job,
    emit_job_event,
    finish_job,
    register_job_child,
    say,
    start_job,
)
from app.media import resolvers, ytdlp

logger = logging.getLogger(__name__)

#: 一次最多勾多少条。播放列表能有几百条 —— 真要全下,分几次比一个跑三小时、中途失败说不清
#: 进度的任务好。
MAX_ITEMS = 50


class UrlImportError(LocalizedError, RuntimeError):
    """从链接导入被拒。带文案 key(`urlImportErr_*`),按请求方的语言翻。"""


def start_url_import(
    db: Session,
    *,
    workspace_id: str,
    project_id: str | None,
    items: list[dict[str, Any]],
    kind: str,
    created_by: str | None,
    profile_id: str | None = None,
    max_height: int = 0,
) -> Job:
    """给这些链接排一次下载。`items` 是 `[{url, title}]` —— 标题是用户勾选时看到的那个名字
    (来自探测),任务消息和入库后的素材名都用它。"""
    chosen = [_item(item) for item in items if str(item.get("url") or "").strip()]
    if not chosen:
        raise UrlImportError("urlImportErr_noneSelected")
    if len(chosen) > MAX_ITEMS:
        raise UrlImportError("urlImportErr_tooMany", max=MAX_ITEMS)
    if kind not in ("video", "audio", "image"):
        raise UrlImportError("urlImportErr_badKind")
    for item in chosen:
        ensure_public_link(str(item["url"]))
    if profile_id:
        # 借登录态就是在用那个人的身份:别人的私有档案**建任务时**就拒(见 browser.usable_profile),
        # 不让一个注定借不到 cookie 的任务排进队列、再悄悄按公开内容下。跑的时候经 open_session 再查一次。
        from app.domain import browser

        browser.usable_profile(db, workspace_id, profile_id, actor=created_by)

    job = create_job(
        db,
        workspace_id=workspace_id,
        kind="url_import",
        created_by=created_by,
        payload={
            "project_id": project_id,
            #: 完整标题:任务卡/任务中心用 `Truncate` 收窄,源头不再切 80 字。
            "subject": str(chosen[0].get("title") or chosen[0].get("url") or "")
            + (f" 等 {len(chosen)} 条" if len(chosen) > 1 else ""),
            "items": chosen,
            "kind": kind,
            "profile_id": profile_id or "",
            "max_height": max_height,
        },
        message="jobMsg_urlImportRunning",
        message_params={"done": 0, "total": len(chosen)},
    )
    job_id = job.id
    dispatch_job(db, job, lambda: _run(job_id))
    return job


def _item(item: dict[str, Any]) -> dict[str, Any]:
    """一条要下的:地址、标题,以及(从内嵌浏览器页面里下的)所在页面。页面地址只认 http(s)。"""
    page_url = str(item.get("page_url") or "").strip()
    if page_url:
        try:
            parts = urlsplit(page_url)
        except ValueError:
            parts = None
        if parts is None or parts.scheme not in ("http", "https") or not parts.hostname:
            raise UrlImportError("urlImportErr_badPageUrl")
    chosen = {"url": str(item.get("url") or "").strip(), "title": str(item.get("title") or "")}
    if page_url:
        chosen["page_url"] = page_url
        chosen["page_title"] = str(item.get("page_title") or "")[:300]
    stock = item.get("stock")
    if isinstance(stock, dict) and stock:
        #: 只收已知字段:这个字典会原样进 `media_info.stock`,不能变成一个任意 JSON 的入口。
        chosen["stock"] = {
            key: str(stock.get(key) or "")[:2000]
            for key in (
                "provider", "item_id", "kind", "title", "creator", "creator_url",
                "page_url", "license", "license_url",
            )
            if str(stock.get(key) or "").strip()
        }
    return chosen


def _resolve(url: str) -> resolvers.ResolvedMedia | None:
    """问一次 resolver。被出站检查拦下时,把这句「为什么、怎么放行」转成导入这一侧的话。

    resolver 认不出来是正常回答(`None`),不在这里兜异常 —— 那会把守卫拦下的地址也吞成「不认识」。
    """
    try:
        return resolvers.resolve(url)
    except outbound_guard.OutboundBlocked as exc:
        raise UrlImportError.relay(exc) from exc


class _StopFlag:
    """登记成任务的「子进程」:取消任务时总线调它的 kill()(见 jobs.kill_job_child),下载在下一次进度回调停下。"""

    def __init__(self) -> None:
        self.event = threading.Event()

    def kill(self) -> None:
        self.event.set()


def _run(job_id: str) -> None:
    with unit_of_work() as db:
        job = db.get(Job, job_id)
        if job is None:
            return
        payload = job.payload or {}
        workspace_id = job.workspace_id
        project_id = payload.get("project_id")
        items: list[dict[str, Any]] = list(payload.get("items") or [])
        kind = str(payload.get("kind") or "video")
        profile_id = str(payload.get("profile_id") or "")
        max_height = int(payload.get("max_height") or 0)
        actor = job.created_by
        #: 从页面里下的视频,「截取时间」就是点下载的那一刻 —— 任务建出来的时候。
        requested_at = job.created_at.replace(tzinfo=timezone.utc)
        # 状态经总线写:排队时被取消的,不在这里被写回「在跑」、照样去下。
        if not start_job(db, job):
            return
        emit_job_event(db, job.id, "job.running", {})

    stop = _StopFlag()
    register_job_child(job_id, stop)

    done = 0
    failed = 0
    failures: list[tuple[str, str]] = []
    asset_ids: list[str] = []
    total = len(items)
    workdir = scratch_dir(URL_IMPORT)
    try:
        cookie_file = _cookie_file(workspace_id, profile_id, workdir, actor=actor) if profile_id else None
        for index, item in enumerate(items):
            if stop.event.is_set():
                break
            title = str(item.get("title") or item.get("url") or "")
            page_url = str(item.get("page_url") or "")
            try:
                #: 探测时问过一次,下载这一条再问一次:链接可能是直接粘进来、没走过探测的,
                #: 而且探测到下载之间页面可以变。认不出来就退回 yt-dlp 的地址。
                resolved = _resolve(str(item["url"]))
                download_url = resolved.url if resolved is not None else str(item["url"])
                ensure_public_link(download_url)
                if kind == "image":
                    #: 网络素材的图片是普通直链,不需要 yt-dlp;走已有的图片导入,格式 / 大小 / 出站闸
                    #: 与「贴一条图片直链」完全一致。
                    with unit_of_work() as db:
                        asset = import_image_url(
                            db,
                            workspace_id=workspace_id,
                            project_id=project_id,
                            url=download_url,
                            name=title[:200],
                        )
                        remember_stock_source(asset, item)
                    asset_ids.append(asset.id)
                    done += 1
                    continue
                extra_headers: dict[str, str] = dict(resolved.headers) if resolved is not None else {}
                resolved_referer = str(extra_headers.pop("Referer", extra_headers.pop("referer", "")) or "")

                def report(fraction: float, _text: str, index: int = index, title: str = title) -> None:
                    # 整批的进度 = 已完成的条数 + 当前这条的进度。只报当前条的话,进度条会在
                    # 每条开头掉回 0;只报条数的话,一条 20 分钟的下载看起来像卡住了。
                    with unit_of_work() as progress_db:
                        live = progress_db.get(Job, job_id)
                        if live is None:
                            return
                        live.progress = (index + fraction) / max(1, total)
                        say(live, "jobMsg_urlImportItem", n=index + 1, total=total, title=title[:40])

                path = ytdlp.download(
                    download_url,
                    kind=kind,
                    target_dir=workdir,
                    on_progress=report,
                    cookie_file=cookie_file,
                    max_height=max_height,
                    # 平台页面(地址就是页面本身)交给站点解析器,不替它加请求头。
                    referer=resolved_referer or (page_url if page_url and page_url != download_url else ""),
                    headers=extra_headers or None,
                    should_stop=stop.event.is_set,
                )
            except ytdlp.YtdlpCancelled:
                break
            except (ytdlp.YtdlpError, UrlImportError, WebCaptureError) as exc:
                failed += 1
                # 原因**本来就是现成的**:ytdlp.classify 已经把「HTTP Error 403」这类翻成了
                # 「站点拒绝了匿名取流,请选择已登录的浏览器档案」。它此前只进日志,而用户看到的
                # 是一句「没有一条下载成功」—— 既不说是哪一条,也不说该怎么办。
                failures.append((title[:40] or str(item.get("url") or "")[:40], str(exc)))
                logger.warning("从链接导入:第 %s 条失败:%s", index + 1, str(exc)[:200])
                continue

            if stop.event.is_set():
                break  # 这一条下完的那一刻被取消了:不进素材库
            # 一条一个事务:下好的那些不因为后面哪一条出错而跟着没了。
            with unit_of_work() as db:
                asset = register_file_asset(
                    db,
                    workspace_id=workspace_id,
                    project_id=project_id,
                    source_path=path,
                    name=asset_name(item, path),
                    source="downloaded",
                    move=True,  # 下在这次自己的暂存目录里
                )
                remember_asset_source(asset, item["url"])
                remember_stock_source(asset, item)
                if page_url:
                    remember_web_source(asset, WebSource(
                        page_url=page_url,
                        page_title=str(item.get("page_title") or ""),
                        captured_at=requested_at,
                        capture=PAGE_VIDEO,
                    ))
            asset_ids.append(asset.id)
            path.unlink(missing_ok=True)
            done += 1

        with unit_of_work() as db:
            job = db.get(Job, job_id)
            # 被取消了:那一行已经由取消写好(已取消),这里不再改写它。
            if job is None or stop.event.is_set():
                return
            if done == 0:
                if finish_job(db, job, status="failed", error=failure_report(failures)):
                    say(job, "jobMsg_urlImportFailed")
                    emit_job_event(db, job.id, "job.failed", {})
            else:
                result = {"asset_ids": asset_ids, "done": done, "failed": failed}
                # 部分失败也是成功的一种,但**不能都说成「完成」** —— 下好的那些是真的下好了,
                # 而少掉的几条只有说出来用户才知道要去补。成功的任务也带 error:任务详情里它就显示在消息下面。
                # 「20 条成功 3 条失败」里的那 3 条,不说清是哪几条、为什么,用户只能自己一条条比对。
                extra = {"error": failure_report(failures)} if failed else {}
                if finish_job(db, job, status="succeeded", progress=1.0, result=result, **extra):
                    if failed:
                        say(job, "jobMsg_urlImportPartial", done=done, failed=failed)
                    else:
                        say(job, "jobMsg_urlImportDone", done=done)
                    emit_job_event(db, job.id, "job.succeeded", {"asset_ids": asset_ids})
    except Exception as exc:  # noqa: BLE001 — 任何意外都要落进任务行,否则它永远停在 running
        logger.exception("从链接导入任务 %s 失败", job_id)
        with unit_of_work() as db:
            job = db.get(Job, job_id)
            if job is not None and finish_job(db, job, status="failed", error=str(exc)[:600]):
                say(job, "jobMsg_urlImportFailed")
                emit_job_event(db, job.id, "job.failed", {})
    finally:
        # 只摘自己登记的这一个:派发处登记的取消开关由派发处摘(unregister 会把它一起摘掉)。
        detach_job_child(job_id, stop)
        shutil.rmtree(workdir, ignore_errors=True)


def remember_stock_source(asset, item: dict[str, Any]) -> None:
    """网络素材导入后把平台、作者、来源页与许可记进素材行(ADR 0117 §4)。

    `source` 从「downloaded」改成「stock」:它回答的是这批字节从哪一类入口来 —— 素材库里据此
    和普通的从链接下载区分开。署名留在 `media_info.stock`,导出时可以据此生成署名清单。
    """
    stock = item.get("stock")
    if not isinstance(stock, dict) or not stock:
        return
    asset.source = "stock"
    asset.media_info = {**(asset.media_info or {}), "stock": stock}


def asset_name(item: dict[str, Any], path: Path) -> str:
    """入库叫什么:**用户勾的是哪个名字,素材就叫哪个名字**。

    落地文件名是 yt-dlp 按 `%(title).120B [%(id)s]` 拼的 —— 120 字节是给文件系统留的余量,
    而 B 站分 P 的标题是「合集标题 p02 分P名」,合集标题一长,截掉的恰好是区分各条的分 P 名:
    同一批九条入库后名字只差末尾的 `[BV…_p2]`。探测时给出的条目标题没有这个限制。
    调用方没给标题时(直接调接口)才退回落地文件名。
    """
    title = str(item.get("title") or "").strip()
    if not title:
        return path.name
    # 素材名列宽 240;留出扩展名的位置。
    return f"{title[:200]}{path.suffix}"


#: 失败清单最多列几条。一批 50 条全挂时,把 50 行原因糊进任务详情只会让人一行都不看;
#: 前几条加一句「还有 N 条」足够定位,而完整的那份仍在日志里。
_MAX_LISTED_FAILURES = 8


def failure_report(failures: list[tuple[str, str]]) -> str:
    """没下成的那几条各自为什么。

    yt-dlp 的原始报错混着 URL、格式 id 和 traceback,但 ytdlp.classify 已经把它翻成了一句
    能行动的话。这里只负责把那几句**带着是哪一条**交到用户面前。
    """
    if not failures:
        return "没有一条下载成功"
    reasons = {reason for _, reason in failures}
    if len(reasons) == 1 and len(failures) > 1:
        # 整批同一个原因(多半是登录态或代理),说一遍就够 —— 逐条重复同一句话只是噪音。
        return f"{len(failures)} 条都失败了:{failures[0][1]}"
    lines = [f"「{title}」:{reason}" for title, reason in failures[:_MAX_LISTED_FAILURES]]
    if len(failures) > _MAX_LISTED_FAILURES:
        lines.append(f"…… 还有 {len(failures) - _MAX_LISTED_FAILURES} 条,完整清单见日志")
    return "\n".join(lines)


def ensure_public_link(url: str) -> None:
    """链接要过内网守卫(core/outbound_guard):只许公网,或部署允许名单里的内网地址。

    下载交给 yt-dlp,它自己连网、自己跟重定向 —— 连哪个 IP、跳到哪儿我们管不着,能做的是在交出去之前按解析结果
    判一次:`http://169.254.169.254/…`、`http://127.0.0.1:…` 这种在这里就拦下,说清为什么、怎么放行。
    解析不了的不在这里拦:那是链接本身的问题,yt-dlp 会报得更准。
    """
    try:
        outbound_guard.check(url.strip())
    except outbound_guard.OutboundBlocked as exc:
        raise UrlImportError.relay(exc) from exc
    except httpx.HTTPError:
        return


#: 取图片直链时用的 UA。**不能省**:Flickr 的静态图床对 python-httpx 的默认 UA 回 502,
#: 对浏览器 / curl 的 UA 回 200(Openverse 的图片大量落在 Flickr)。这不是伪装成浏览器,
#: 只是不做那一类「只认常见客户端」的拒绝。
_IMAGE_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"

#: 认得的图片格式 → 落盘扩展名(与 web_capture 那份同一组,那边是私有的 _EXTENSIONS)。
_IMAGE_EXTENSIONS = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/avif": ".avif",
}


class _ChunkReader:
    """把 httpx 的字节迭代器包成 `save_capped` 认的「有 read() 的流」——不先把整份读进内存。"""

    def __init__(self, chunks) -> None:
        self._chunks = iter(chunks)
        self._buffer = b""

    def read(self, size: int) -> bytes:
        while len(self._buffer) < size:
            try:
                self._buffer += next(self._chunks)
            except StopIteration:
                break
        chunk, self._buffer = self._buffer[:size], self._buffer[size:]
        return chunk


def import_image_url(
    db: Session,
    *,
    workspace_id: str,
    project_id: str | None,
    url: str,
    name: str | None = None,
):
    """贴一条图片直链,把那张图收进素材库(内嵌浏览器采集之外的第二个入口)。

    闸和截图那条路**一模一样**,只是字节的来源从「客户端交上来」换成「我们自己按这个地址取」:
    出站检查(每一跳)、40 MiB 上限(`web_capture.MAX_CAPTURE_BYTES`)、文件头认格式(不信后缀,
    也不全信 Content-Type)。落盘、探测、缩略图交给所有素材共用的 `importer.import_binary_asset`;
    出处记成 `source_url` —— 它确实是「从某个地址下载来的那份文件」。

    取的过程是**边收边数**:超过上限当场停并删掉半截文件,不会把一个几百 MB 的地址整个读进内存。
    """

    ensure_public_link(url)
    workdir = scratch_dir(WEB_DOWNLOAD)
    target = workdir / "image"
    try:
        with RetryingClient(origin=Origin.GIVEN, follow_redirects=True, max_retries=2, timeout=30.0) as client:
            with client.stream("GET", url, headers={"Accept": "image/*,*/*;q=0.8", "User-Agent": _IMAGE_UA}) as response:
                response.raise_for_status()
                content_type = str(response.headers.get("content-type") or "").split(";")[0].strip().lower()
                #: 明摆着是网页 / JSON 的,不用把正文下完再拒;其余交给文件头 —— 有些图床给的是
                #: `application/octet-stream`,信 Content-Type 会把它们误伤。
                if content_type in ("text/html", "application/xhtml+xml", "application/json", "text/xml", "application/xml"):
                    raise web_capture.WebCaptureError("webCaptureErr_notImage", status=415)
                try:
                    web_download.save_capped(
                        _ChunkReader(response.iter_bytes()), target, limit=web_capture.MAX_CAPTURE_BYTES,
                    )
                except web_capture.WebCaptureError as exc:
                    if exc.key == "webDownloadErr_tooLarge":
                        #: 同一个上限,说成截图那条路那句「最多 40 MB」—— 不是下载那条的 GB。
                        raise web_capture.WebCaptureError(
                            "webCaptureErr_tooLarge", status=413,
                            max_mb=max(1, web_capture.MAX_CAPTURE_BYTES // (1024 * 1024)),
                        ) from exc
                    raise
        data = target.read_bytes()
        if not data:
            raise web_capture.WebCaptureError("webDownloadErr_empty", name="image")
        mime = web_capture.sniff_image(data)
        if mime is None:
            raise web_capture.WebCaptureError("webCaptureErr_notImage", status=415)
        filename = f"image-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}{_IMAGE_EXTENSIONS[mime]}"
        try:
            asset = importer.import_binary_asset(
                db,
                workspace_id=workspace_id,
                project_id=project_id,
                data=data,
                original=filename,
                content_type=mime,
                source="downloaded",
                name=(name or "").strip()[:200] or None,
            )
        except AssetFileTypeError as exc:
            raise web_capture.WebCaptureError("webCaptureErr_notImage", status=415) from exc
        remember_asset_source(asset, url)
        return asset
    except outbound_guard.OutboundBlocked as exc:
        #: 重定向跳到私网也是这一句(GuardedTransport 每一跳都判)。
        raise UrlImportError.relay(exc) from exc
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        if status in (404, 410):
            raise UrlImportError("urlImportErr_notFound") from exc
        if status in (401, 403, 412):
            raise UrlImportError("urlImportErr_forbidden") from exc
        raise UrlImportError("urlImportErr_other", detail=f"HTTP {status}") from exc
    except httpx.HTTPError as exc:
        raise UrlImportError("urlImportErr_network") from exc
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def probe_url(url: str, *, workspace_id: str, profile_id: str = "", start: int = 0, actor: str | None):
    """这个链接后面有什么(只读元数据)。带了浏览器档案就借它的登录态去探。

    探和下是同一个 cookie 来源 —— 探得到、下不到(或反过来)的话,用户看到的列表就是假的。
    `actor` 是谁在探:借的是档案主人的登录态,别人的私有档案被拒(`sharing.NotUsableError`)。
    """
    import shutil


    ensure_public_link(url)
    resolved = _resolve(url.strip())
    if resolved is not None:
        #: 页面 → 媒体地址:命中就不问 yt-dlp 要清单了。**它只给这一条**,不是播放列表。
        ensure_public_link(resolved.url)
        return ytdlp.RemoteListing(
            title=resolved.title,
            is_playlist=False,
            entries=[ytdlp.RemoteEntry(
                id="", url=resolved.url, title=resolved.title, duration=None, uploader="", thumbnail="",
            )],
            truncated=False,
            start=1,
        )
    workdir = scratch_dir(URL_IMPORT) if profile_id else None
    try:
        cookie_file = _cookie_file(workspace_id, profile_id, workdir, actor=actor) if workdir is not None else None
        return ytdlp.probe(url.strip(), cookie_file=cookie_file, start=start)
    finally:
        if workdir is not None:
            shutil.rmtree(workdir, ignore_errors=True)


def _cookie_file(workspace_id: str, profile_id: str, workdir: Path, *, actor: str | None) -> Path | None:
    """把浏览器池档案里的登录态借出来,写成 yt-dlp 认的 cookies.txt。

    **登录态只有 Electron 那一侧有** —— 它存在档案的持久分区里,后端看不到。所以走既有的
    动作队列问它要(见 domain/browser.run_action),和 RPA 节点、发布执行器同一条桥。

    取不到就返回 None 而不是抛:没有 cookie 只是"下不了需要登录的那些",而公开内容照样能下 ——
    为了一个可能用不上的登录态让整批下载失败,是把辅助手段当成了前提。

    **唯一的例外是「这个档案不归你用」**:那不是取不到,是被拒。吞掉它的话,借别人私有档案的
    请求会悄悄降级成公开下载,用户看不出自己选的档案根本没被用上。
    """
    from app.domain import browser, sharing

    session = None
    try:
        with unit_of_work() as db:
            session = browser.open_session(
                db, workspace_id=workspace_id, profile_id=profile_id, owner_kind="workflow", owner_id=None,
                actor=actor,
            )
            session_id = session.id
        result = browser.run_action(session_id, "cookies", {})
        lines = [str(line) for line in (result.get("value") or []) if str(line).strip()]
        if not lines:
            logger.info("浏览器档案 %s 里没有 cookie,按公开内容下载", profile_id)
            return None
        target = workdir / "cookies.txt"
        target.write_text("# Netscape HTTP Cookie File\n" + "\n".join(lines) + "\n", encoding="utf-8")
        return target
    except sharing.NotUsableError:
        raise
    except Exception as exc:  # noqa: BLE001 — 借不到登录态就按公开内容下,不该让整批失败
        logger.warning("取浏览器档案 %s 的 cookie 失败:%s", profile_id, str(exc)[:200])
        return None
    finally:
        if session is not None:
            with unit_of_work() as db:
                browser.close_session(db, session.id)
