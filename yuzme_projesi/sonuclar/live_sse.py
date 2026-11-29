# -*- coding: utf-8 -*-
"""
SSE (Server-Sent Events) anlık canlı sonuç yayın uçları.
ASGI (uvicorn) altında non-blocking çalışır; Redis Pub/Sub üzerinden
local_live_engine / live_engine tarafından yayınlanan güncellemeleri
milisaniyeler içinde bağlı tarayıcı ve mobil istemcilere iter.
"""

import asyncio
import json
from typing import AsyncGenerator, Optional

from django.http import StreamingHttpResponse

from sonuclar.live_redis import (
    get_live_global_version,
    get_live_meet_version,
    get_redis_url,
    live_global_channel,
    live_meet_channel,
)


async def _sse_event_generator(meet_id: Optional[int] = None) -> AsyncGenerator[bytes, None]:
    channel_name = live_meet_channel(meet_id) if meet_id is not None else live_global_channel()
    init_ver = get_live_meet_version(meet_id) if meet_id is not None else get_live_global_version()

    init_payload = json.dumps({"meet_id": meet_id, "version": init_ver}, ensure_ascii=False)
    yield f"event: init\ndata: {init_payload}\n\n".encode("utf-8")

    try:
        import redis.asyncio as aioredis
    except ImportError:
        yield b"event: fallback\ndata: {\"reason\": \"redis_asyncio_missing\"}\n\n"
        return

    client = None
    pubsub = None
    try:
        client = aioredis.from_url(
            get_redis_url(),
            decode_responses=True,
            socket_connect_timeout=2.0,
            socket_timeout=25.0,
        )
        pubsub = client.pubsub()
        await pubsub.subscribe(channel_name)

        while True:
            try:
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=20.0)
                if msg and msg.get("type") == "message":
                    raw_data = msg.get("data") or "{}"
                    yield f"event: result_update\ndata: {raw_data}\n\n".encode("utf-8")
                else:
                    yield b": keepalive\n\n"
            except asyncio.CancelledError:
                break
            except Exception:
                yield b": keepalive\n\n"
                await asyncio.sleep(2.0)
    except Exception:
        yield b"event: fallback\ndata: {\"reason\": \"redis_unavailable\"}\n\n"
    finally:
        if pubsub is not None:
            try:
                await pubsub.unsubscribe(channel_name)
                await pubsub.close()
            except Exception:
                pass
        if client is not None:
            try:
                await client.close()
            except Exception:
                pass


def _build_sse_response(meet_id: Optional[int] = None) -> StreamingHttpResponse:
    resp = StreamingHttpResponse(
        _sse_event_generator(meet_id=meet_id),
        content_type="text/event-stream; charset=utf-8",
    )
    resp["Cache-Control"] = "no-cache, no-transform"
    resp["X-Accel-Buffering"] = "no"
    resp["Access-Control-Allow-Origin"] = "*"
    return resp


async def live_meet_stream(request, pk: Optional[int] = None, live_id: Optional[int] = None):
    """Tek bir canlı yarış (veya pk/live_id yoksa tüm canlı yarışlar) için SSE akışı."""
    target_id = pk if pk is not None else live_id
    return _build_sse_response(meet_id=target_id)
