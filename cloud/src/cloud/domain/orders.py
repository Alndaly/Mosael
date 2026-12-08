"""订单:下单拿二维码、到账发放、过期关单(ADR 0088 第 3 步,国内二维码预付)。

**「到账」只有一个入口** `settle_paid`:渠道的回调、桌面端轮询时的主动查单都走它。它锁住订单行再判断,所以同一笔钱无论
来几次(回调重发、回调和查单撞在一起)都只发放一次。渠道报的金额必须和下单那一刻的金额一致,对不上不发放、记在 `note`
里给运营;订单关了之后才到的付款照样发放 —— 钱收到了就给。

渠道怎么签名、怎么验签在 `cloud.payments`;这里只认「已经验过签的 `PaidNotice`」。
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Mapping
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from cloud.domain import account_kinds, credits
from cloud.errors import CloudError
from cloud.models import CloudOrder, CloudPlan, CloudSubscription, CloudUser
from cloud.payments.base import ChannelUnavailable, PaidNotice, PaymentChannel

logger = logging.getLogger(__name__)

#: 渠道报的金额和订单对不上:钱收了、不发放,等运营核对(退款或手工补发)。
UNDER_REVIEW = "under_review"
#: 二维码多久有效。过了就关单(之后才到的付款照样发放)。
ORDER_TTL = timedelta(minutes=30)
#: 关了的单还主动查多久:有人扫码后拖到最后一刻才付、回调又丢了,这段时间里查单还能兜住。
LATE_QUERY_WINDOW = timedelta(days=1)
#: 同一笔单最多隔多久问一次渠道。购买框每秒读一次订单(到账后要立刻收起二维码);到账主要靠异步通知,查单只是兜底 ——
#: 每次读都同步问渠道的话,一个开着的购买框半小时要问一千多次,还占着请求线程等它回包。按进程记(Cloud 单实例部署)。
QUERY_EVERY = timedelta(seconds=5)
_last_query_lock = threading.Lock()
_last_query: dict[str, datetime] = {}


def reset_query_clock() -> None:
    """清掉「每笔上次何时问过渠道」(测试之间从空表开始)。"""
    with _last_query_lock:
        _last_query.clear()


def _query_due(order_id: str, at: datetime) -> bool:
    """这一笔现在该不该问渠道;该问就记下这一刻。顺手丢掉早已过时的记录,表不会越长越大。"""
    with _last_query_lock:
        last = _last_query.get(order_id)
        if last is not None and at - last < QUERY_EVERY:
            return False
        _last_query[order_id] = at
        if len(_last_query) > 10_000:
            for key, when in list(_last_query.items()):
                if at - when > LATE_QUERY_WINDOW:
                    _last_query.pop(key, None)
        return True


def purchasable_plans(db: Session) -> list[CloudPlan]:
    """在线能买的套餐:在售、标了价。"""
    return list(
        db.scalars(
            select(CloudPlan)
            .where(CloudPlan.deleted_at.is_(None), CloudPlan.on_sale.is_(True), CloudPlan.price_cents.is_not(None))
            .order_by(CloudPlan.price_cents, CloudPlan.slug)
        )
    )


def create_order(
    db: Session,
    *,
    user: CloudUser,
    plan_slug: str,
    channel: PaymentChannel | None,
    at: datetime,
) -> CloudOrder:
    """下一笔单并向渠道要二维码。渠道没开(`channel` 为空)或渠道一时不可用都说清楚;下单失败不留半截订单(调用方回滚)。"""
    account_kinds.ensure_may_pay(user)
    plan = db.scalar(select(CloudPlan).where(CloudPlan.slug == plan_slug, CloudPlan.deleted_at.is_(None)))
    if plan is None or not plan.on_sale or plan.price_cents is None:
        raise CloudError(404, "plan_not_for_sale")
    if channel is None:
        raise CloudError(400, "payment_channel_unavailable")
    if channel.name in {"alipay", "wechat"} and plan.currency != "CNY":
        raise CloudError(400, "invalid_request")
    #: 双击、客户端重试或多标签页同时点「支付」不应造出多笔可付款订单:同一人、同一套餐、同一渠道只复用
    #: 仍未过期的 pending 单。渠道二维码本身有 30 分钟有效期,复用不会把刚下的单换成另一张。
    #: 先锁住这一组已有单再判断:单行锁让「查不到 → 插入」在数据库里排队;没有单时仍有插入竞态,
    #: 由 `uq_cloud_orders_pending_choice` 兜住,再把唯一冲突翻成「复用对方刚插入的那笔」。
    existing = db.scalar(
        select(CloudOrder)
        .where(
            CloudOrder.user_id == user.id,
            CloudOrder.plan_id == plan.id,
            CloudOrder.channel == channel.name,
            CloudOrder.status == "pending",
        )
        .order_by(CloudOrder.created_at.desc())
        .with_for_update()
    )
    if existing is not None:
        if existing.expires_at > at:
            return existing
        #: 过期但还没被读订单关掉的 pending 仍占着唯一槽位:先关掉,下一次才插得进去。
        existing.status = "closed"
        db.flush()
    page_mode = channel.name == "alipay" and getattr(channel, "mode", "precreate") == "page"
    order = CloudOrder(
        user_id=user.id,
        plan_id=plan.id,
        amount_cents=plan.price_cents,
        currency=plan.currency,
        channel=channel.name,
        status="pending",
        created_at=at,
        expires_at=at + ORDER_TTL,
    )
    try:
        #: 唯一索引是最终判据。用 savepoint 接住冲突,不把外层事务打成 aborted。
        with db.begin_nested():
            db.add(order)
            db.flush()
    except IntegrityError:
        winner = db.scalar(
            select(CloudOrder)
            .where(
                CloudOrder.user_id == user.id,
                CloudOrder.plan_id == plan.id,
                CloudOrder.channel == channel.name,
                CloudOrder.status == "pending",
            )
            .order_by(CloudOrder.created_at.desc())
            .with_for_update()
        )
        if winner is not None and winner.expires_at > at:
            return winner
        raise
    try:
        if page_mode:
            page = channel.create_page(order_id=order.id, amount_cents=order.amount_cents,
                                       subject=f"Mosael {plan.name}", expires_at=order.expires_at)
            order.payment_form = {"action": page.action, "fields": page.fields}
        else:
            qr = channel.create_qr(order_id=order.id, amount_cents=order.amount_cents,
                                   subject=f"Mosael {plan.name}", expires_at=order.expires_at)
            order.code_url = qr.code_url
    except ChannelUnavailable as exc:
        logger.warning("下单要支付凭据失败(%s):%s", channel.name, exc)
        raise CloudError(503, "payment_channel_unavailable") from exc
    db.flush()
    return order


def settle_paid(db: Session, notice: PaidNotice, *, channel: str, at: datetime) -> CloudOrder | None:
    """渠道说这一笔付了(已验签):锁住订单行,没发放过就发放。认不出的订单号回 None(不是我们的单)。"""
    order = db.scalars(select(CloudOrder).where(CloudOrder.id == notice.order_id).with_for_update()).first()
    if order is None or order.channel != channel:
        logger.warning("渠道 %s 报了一笔不认识的订单 %s", channel, notice.order_id)
        return None
    if order.status == "paid" or order.refunded_at is not None:
        return order
    if order.status == UNDER_REVIEW:
        return order
    if notice.amount_cents != order.amount_cents:
        #: 钱收了、数对不上:不发放,转人工。此前订单一直停在「待付款」、还在给二维码,对账每分钟再报一次错。
        order.status = UNDER_REVIEW
        order.note = f"amount mismatch: channel says {notice.amount_cents}, order is {order.amount_cents}"[:300]
        logger.error("订单 %s 金额对不上:%s", order.id, order.note)
        db.flush()
        return order
    order.status = "paid"
    order.paid_at = notice.paid_at
    order.channel_trade_no = notice.channel_trade_no or order.channel_trade_no
    user = db.get(CloudUser, order.user_id) if order.user_id else None
    plan = db.get(CloudPlan, order.plan_id)
    if user is None or plan is None:
        # 付款到账时账号已经删了:钱照记,发放无从谈起 —— 留给运营退款。
        order.note = "paid after the account was deleted"
    else:
        order.subscription_id = credits.purchase(db, user, plan, at=at).id
    db.flush()
    return order


def refresh(db: Session, order: CloudOrder, channels: Mapping[str, PaymentChannel], *, at: datetime) -> CloudOrder:
    """桌面端轮询订单时:还没到账就主动问一次渠道(兜住丢了的回调,同一笔最多 `QUERY_EVERY` 问一次);过了有效期还没付就关单。"""
    if order.status in ("paid", UNDER_REVIEW) or order.refunded_at is not None:
        return order
    channel = channels.get(order.channel)
    if channel is not None and at - order.created_at <= LATE_QUERY_WINDOW and _query_due(order.id, at):
        try:
            notice = channel.query(order.id)
        except ChannelUnavailable as exc:
            logger.info("查单没问到(%s %s):%s", order.channel, order.id, exc)
            notice = None
        if notice is not None:
            settled = settle_paid(db, notice, channel=order.channel, at=at)
            if settled is not None:
                return settled
    if order.status == "pending" and at >= order.expires_at:
        order.status = "closed"
        db.flush()
    return order


def order_view(db: Session, order: CloudOrder) -> dict[str, object]:
    plan = db.get(CloudPlan, order.plan_id)
    subscription = db.get(CloudSubscription, order.subscription_id) if order.subscription_id else None
    return {
        "id": order.id,
        "status": order.status,
        "plan": {"slug": plan.slug, "name": plan.name, "period": plan.period} if plan else None,
        "amount_cents": order.amount_cents,
        "currency": order.currency,
        "channel": order.channel,
        #: 只在等付款时给二维码:付了、关了再给就是一张扫了也没用的码。
        "code_url": order.code_url if order.status == "pending" else None,
        "payment_form": order.payment_form if order.status == "pending" else None,
        "created_at": order.created_at.isoformat(),
        "expires_at": order.expires_at.isoformat(),
        "paid_at": order.paid_at.isoformat() if order.paid_at else None,
        "refunded_at": order.refunded_at.isoformat() if order.refunded_at else None,
        #: 到账后发放的那个订阅现在到哪天 —— 续费是顺延,不会当场多一批积分,界面要说的是「有效期到哪天」。
        "subscription_ends_at": subscription.ends_at.isoformat() if subscription else None,
    }


def reconcile_pending(
    db: Session, channels: Mapping[str, PaymentChannel], *, at: datetime, limit: int = 100
) -> int:
    """回调丢失 / 渠道延迟时的兜底：主动查最近一天仍 pending 的订单。"""
    since = at - LATE_QUERY_WINDOW
    rows = list(db.scalars(
        select(CloudOrder)
        .where(CloudOrder.status == "pending", CloudOrder.created_at >= since, CloudOrder.refunded_at.is_(None))
        .order_by(CloudOrder.created_at)
        .limit(limit)
    ))
    for order in rows:
        try:
            with db.begin_nested():
                refresh(db, order, channels, at=at)
        except Exception:  # noqa: BLE001 —— 单条渠道异常不能中断整轮对账
            continue
    return len(rows)
