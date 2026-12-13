"""WebSocket /ws/orders/{order_id}/position: положение курьера по заказу в реальном времени (ФТ-35, ВИ-6).

Подключение: wss://<хост>/ws/orders/15/position?token=<JWT>  (или заголовок Authorization: Bearer ...).
Сообщения клиенту: {"type":"position","lat":..,"lon":..,"recorded_at":".."}, {"type":"waiting"}, {"type":"ping"}.
Коды закрытия: 1008 нет доступа, 1011 сервис недоступен, 1000 заказ завершён, 4001 курьер ещё не назначен.
"""
from __future__ import annotations

import asyncio
import json
import logging
from functools import lru_cache

import httpx
from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect

from common import config
from common.security import TokenError, decode_access_token

from .core_client import CoreParticipantClient, ParticipantCheckUnavailable
from .hub import Client, Hub, to_client_message

log = logging.getLogger(__name__)

router = APIRouter()

HEARTBEAT_SECONDS = 30.0
FINISHED = {"delivered", "cancelled"}


@lru_cache(maxsize=1)
def get_hub() -> Hub:
    return Hub()


@lru_cache(maxsize=1)
def get_participants() -> CoreParticipantClient:
    return CoreParticipantClient(httpx.AsyncClient(timeout=httpx.Timeout(3.0)))


async def last_position_raw(courier_id: int) -> str | None:
    from .redis_async import get_async_redis

    try:
        return await get_async_redis().get(f"tracking:pos:{courier_id}")
    except Exception:
        log.warning("cannot read last position", exc_info=True)
        return None


def get_last_position():
    return last_position_raw


def _token_from(websocket: WebSocket, query_token: str | None) -> str | None:
    if query_token:
        return query_token
    header = websocket.headers.get("authorization", "")
    return header[7:].strip() if header.lower().startswith("bearer ") else None


@router.websocket("/ws/orders/{order_id}/position")
async def order_position(
    websocket: WebSocket,
    order_id: int,
    token: str | None = Query(default=None),
    hub: Hub = Depends(get_hub),
    participants: CoreParticipantClient = Depends(get_participants),
    last_position=Depends(get_last_position),
) -> None:
    await websocket.accept()  # сначала принимаем, чтобы клиент увидел код закрытия, а не голый 403

    raw_token = _token_from(websocket, token)
    if not raw_token:
        await websocket.close(code=1008, reason="unauthorized")
        return
    try:
        user = decode_access_token(raw_token, config.JWT_SECRET, config.JWT_ALGORITHM)
    except TokenError:
        await websocket.close(code=1008, reason="unauthorized")
        return

    try:
        info = await participants.check(order_id, user.user_id, user.role)
    except ParticipantCheckUnavailable:
        log.warning("participant check unavailable for order %s", order_id)
        await websocket.close(code=1011, reason="service unavailable")
        return
    if info is None or not info.is_participant:
        await websocket.close(code=1008, reason="forbidden")  # чужой или несуществующий заказ: причину не уточняем
        return
    if info.status in FINISHED:
        await websocket.close(code=1000, reason="order finished")
        return
    if info.courier_id is None:
        await websocket.close(code=4001, reason="no courier yet")
        return

    client = Client(websocket, user.user_id, order_id, info.courier_id)
    hub.add(client)
    try:
        first = to_client_message(await last_position(info.courier_id)) or json.dumps({"type": "waiting"})
        await websocket.send_text(first)
        while True:
            try:
                await asyncio.wait_for(websocket.receive_text(), timeout=HEARTBEAT_SECONDS)
            except asyncio.TimeoutError:
                await websocket.send_text('{"type":"ping"}')  # держим соединение живым за Nginx и мобильными сетями
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        hub.remove(client)
