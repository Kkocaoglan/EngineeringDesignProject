"""Kullanıcıya özel canlı SSE bildirim mekanizması (K3 · görev 3.8 & Issue #126).

Uygulama tek işçi süreçle (uvicorn --workers 1) çalıştığı için kullanıcı başına
açık SSE bağlantılarını bellekteki abonelik nesneleriyle uyandırmak yeterlidir.
Her olay (portfolio_updated, alert_triggered, order_updated) yalnızca ilgili `user_id`
aboneliklerine iletilir; başka kullanıcıların akışına asla gitmez.
"""

import asyncio
import contextlib
import uuid
from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

MAX_QUEUED_USER_EVENTS = 100


@dataclass(eq=False)
class UserStreamSubscription:
    """Tek bir açık SSE bağlantısının kullanıcıya özel olay kuyruğu ve uyandırma olayı."""

    wakeup: asyncio.Event = field(default_factory=asyncio.Event)
    events: deque[tuple[str, dict[str, Any]]] = field(
        default_factory=lambda: deque(maxlen=MAX_QUEUED_USER_EVENTS)
    )
    portfolio_dirty: bool = False

    def drain_events(self) -> list[tuple[str, dict[str, Any]]]:
        items = list(self.events)
        self.events.clear()
        return items


_user_subscribers: dict[uuid.UUID, set[UserStreamSubscription]] = {}
_portfolio_subscribers: dict[uuid.UUID, set[asyncio.Event]] = {}


@contextlib.contextmanager
def subscribe_user_events(
    user_id: uuid.UUID | None,
) -> Iterator[UserStreamSubscription | None]:
    """Kullanıcının canlı SSE bildirimlerine (portföy, alarm, emir) abone olur."""
    if user_id is None:
        yield None
        return
    sub = UserStreamSubscription()
    subs = _user_subscribers.setdefault(user_id, set())
    subs.add(sub)
    try:
        yield sub
    finally:
        subs.discard(sub)
        if not subs:
            _user_subscribers.pop(user_id, None)


@contextlib.contextmanager
def subscribe_portfolio(user_id: uuid.UUID | None) -> Iterator[asyncio.Event | None]:
    """Geriye dönük uyumlu portföy uyandırma aboneliği."""
    if user_id is None:
        yield None
        return
    event = asyncio.Event()
    subs = _portfolio_subscribers.setdefault(user_id, set())
    subs.add(event)
    try:
        yield event
    finally:
        subs.discard(event)
        if not subs:
            _portfolio_subscribers.pop(user_id, None)


def notify_portfolio_updated(user_id: uuid.UUID) -> None:
    """İşlem veya transfer tamamlandığında o kullanıcının açık tüm SSE akışlarını uyandırır."""
    for sub in list(_user_subscribers.get(user_id, ())):
        sub.portfolio_dirty = True
        sub.wakeup.set()
    for event in list(_portfolio_subscribers.get(user_id, ())):
        event.set()


def notify_alert_triggered(user_id: uuid.UUID, alert_payload: dict[str, Any]) -> None:
    """Tetiklenen fiyat alarmını yalnızca sahibinin açık SSE akışlarına kuyruklar."""
    for sub in list(_user_subscribers.get(user_id, ())):
        sub.events.append(("alert_triggered", alert_payload))
        sub.wakeup.set()


def notify_order_updated(user_id: uuid.UUID, order_payload: dict[str, Any]) -> None:
    """FILLED/REJECTED/CANCELLED emir güncellemesini yalnızca sahibinin SSE akışlarına kuyruklar."""
    for sub in list(_user_subscribers.get(user_id, ())):
        sub.events.append(("order_updated", order_payload))
        sub.wakeup.set()
