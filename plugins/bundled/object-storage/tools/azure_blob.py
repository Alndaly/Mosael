"""Azure Blob REST API。公网直链只带单对象的读取权限，上传和列举单独签短期 SAS。

https://learn.microsoft.com/rest/api/storageservices/create-service-sas
https://learn.microsoft.com/rest/api/storageservices/put-block-list
https://learn.microsoft.com/rest/api/storageservices/list-blobs
"""
from __future__ import annotations

import base64
import datetime
import hmac
import re
import secrets
import urllib.parse
import xml.etree.ElementTree as ET
from email.utils import format_datetime

import storage
from storage import StorageError, line

VERSION = "2023-11-03"
REQUEST_TTL = 600


class ServiceSAS:
    """只在本机用帐户密钥签名。固定 HTTPS 和资源范围，省略起始时间以容忍时钟偏差。"""

    @staticmethod
    def token(bucket: BlobBucket, path: str, permission: str, expires: int, now: datetime.datetime) -> dict[str, str]:
        resource = "c" if permission == "l" else "b"
        expiry = (now + datetime.timedelta(seconds=expires)).strftime("%Y-%m-%dT%H:%M:%SZ")
        # 2020-12-06 及以上有 16 行。未设置的策略、IP、快照、加密范围、五项响应头都要占行。
        canonical = f"/blob/{bucket.access_key}{path}"
        message = "\n".join([permission, "", expiry, canonical, "", "", "https", VERSION, resource, *[""] * 7])
        signature = hmac.digest(bucket.account_key, message.encode("utf-8"), "sha256")
        return {
            "sp": permission, "se": expiry, "spr": "https", "sv": VERSION, "sr": resource,
            "sig": base64.b64encode(signature).decode("ascii"),
        }

    @classmethod
    def presign(cls, bucket: BlobBucket, *, method: str, path: str, expires: int, now: datetime.datetime) -> str:
        if method != "GET" or path == bucket._path():
            raise StorageError(line(bucket.locale, "只能为单个文件签读取链接", "A read link requires a single blob"))
        return storage.query_string(cls.token(bucket, path, "r", bucket.clamp_expires(expires), now))


class BlobBucket(storage.Bucket):
    """URL 以账号为主机、容器为首段路径。只支持 Azure 公有云的标准 Blob 主机。"""

    def __init__(self, *, provider, bucket: str, region: str, endpoint: str, access_key: str,
                 secret: str, locale: str = "zh") -> None:
        account, container = access_key.strip(), bucket.strip()
        if not re.fullmatch(r"[a-z0-9]{3,24}", account):
            raise StorageError(line(locale, "请填写 Azure 存储帐户名", "Enter an Azure Storage account name"))
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", container) or "--" in container:
            raise StorageError(line(locale, "请填写有效的 Azure 容器名", "Enter a valid Azure container name"))
        host = f"{account}.blob.core.windows.net"
        if endpoint.strip().rstrip("/") not in ("", host, "https://" + host):
            raise StorageError(line(locale, "Azure 接入点请留空，由帐户名生成", "Leave the Azure endpoint blank"))
        try:
            self.account_key = base64.b64decode(secret.strip(), validate=True)
        except ValueError:
            raise StorageError(line(locale, "请填写 Azure 存储帐户密钥", "Enter an Azure Storage account key")) from None
        super().__init__(provider=provider, bucket=container, region=region or "auto", endpoint=host,
                         access_key=account, secret=secret, locale=locale)

    def _authorize(self, method: str, path: str, params: dict[str, str], headers: dict[str, str],
                   body: bytes | None) -> tuple[dict[str, str], dict[str, str]]:
        now = storage._now()
        if method == "GET" and path == self._path() and params.get("comp") == "list":
            permission = "l"
        elif method == "PUT" and path != self._path():
            permission = "w"
        else:
            raise StorageError(line(self.locale, "请求不支持", "Unsupported storage operation"))
        token = self.dialect.token(self, path, permission, REQUEST_TTL, now)
        return {**params, **token}, {**headers, "x-ms-version": VERSION, "x-ms-date": format_datetime(now, usegmt=True)}

    def _explain(self, exc: Exception) -> str:
        # 某些服务端和代理会在响应体里回显整条请求地址，包括短时写入权限。
        status = exc.status if isinstance(exc, storage._HttpFailure) else ""
        return line(self.locale, f"Azure Blob 请求失败 {status}，请检查帐户密钥和容器权限",
                    f"Azure Blob request failed {status}. Check the account key and container permissions.")

    def put(self, key: str, data: bytes, *, content_type: str = "application/octet-stream") -> None:
        self._send("PUT", self._path(key), body=data, headers={
            "x-ms-blob-type": "BlockBlob", "content-type": content_type, "content-length": str(len(data)),
        })

    def _multipart(self, key: str, path: str, size: int, *, content_type: str, reporter: storage.Reporter) -> None:
        # 每次上传有独立前缀，防止同一对象的两次并发上传混块。失败时不提交清单，不删除原对象。
        # Azure 自动回收没有提交的块。Put Block / Put Block List 都可以原样重试。
        prefix = secrets.token_bytes(12)
        block_size = max(storage.PART_BYTES, -(-size // storage.MAX_PARTS))
        blocks = ET.Element("BlockList")
        sent = 0
        for number, chunk in enumerate(storage._chunks(path, block_size)):
            if reporter.cancelled():
                raise storage.Cancelled(line(self.locale, "已取消上传", "Upload cancelled"))
            block_id = base64.b64encode(prefix + number.to_bytes(4, "big")).decode("ascii")
            self._send("PUT", self._path(key), params={"comp": "block", "blockid": block_id},
                       headers={"content-length": str(len(chunk)), "content-type": "application/octet-stream"}, body=chunk)
            ET.SubElement(blocks, "Latest").text = block_id
            sent += len(chunk)
            reporter.progress(0.99 * sent / size, line(self.locale, f"已上传 {storage._mb(sent)} / {storage._mb(size)}",
                                                       f"Uploaded {storage._mb(sent)} of {storage._mb(size)}"))
        if reporter.cancelled():
            raise storage.Cancelled(line(self.locale, "已取消上传", "Upload cancelled"))
        data = ET.tostring(blocks, encoding="utf-8")
        self._send("PUT", self._path(key), params={"comp": "blocklist"}, body=data, headers={
            "content-type": "application/xml", "content-length": str(len(data)), "x-ms-blob-content-type": content_type,
        })
        reporter.progress(1.0, line(self.locale, "已上传", "Uploaded"))

    def listing(self, prefix: str = "", limit: int = 100, cursor: str = "") -> tuple[list[dict], str]:
        params = {"restype": "container", "comp": "list", "maxresults": str(max(1, min(limit, storage.MAX_KEYS)))}
        if prefix:
            params["prefix"] = prefix
        if cursor:
            params["marker"] = cursor
        data, _ = self._send("GET", self._path(), params=params)
        try:
            page = ET.fromstring(data)
            items = []
            for blob in page.findall("Blobs/Blob"):
                name = blob.find("Name")
                if name is None or name.text is None:
                    continue
                key = urllib.parse.unquote(name.text) if name.get("Encoded") == "true" else name.text
                items.append({"key": key, "size": int(blob.findtext("Properties/Content-Length") or 0),
                              "last_modified": blob.findtext("Properties/Last-Modified") or ""})
            return items, page.findtext("NextMarker") or ""
        except (ET.ParseError, ValueError):
            raise StorageError(line(self.locale, "无法读取 Azure 容器列表", "Invalid Azure container listing")) from None
