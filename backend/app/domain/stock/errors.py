"""网络素材的领域错误。带文案 key(`stockErr_*`),由 HTTP 边界按请求语言渲染。"""

from __future__ import annotations

from app.core.i18n import LocalizedError


class StockError(LocalizedError, RuntimeError):
    """搜索或导入被拒。默认 422;子类按自己的性质改状态码。"""

    status = 422


class StockItemNotFound(StockError):
    status = 404


class StockUpstreamError(StockError):
    """平台自己出错了(网络、限流、5xx)。不是调用方的请求有问题。"""

    status = 502
