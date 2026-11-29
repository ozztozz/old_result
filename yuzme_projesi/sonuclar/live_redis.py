# -*- coding: utf-8 -*-
"""
Merkezi Redis yardımcı modülü:
- Güvenli bağlantı (failover: Redis kapalıysa None döner, sistem SQLite ile devam eder)
- Canlı yarış sürümleme (INCR) ve Pub/Sub anlık olay yayını
- Canlı motor (live_engine / local_live_engine) heartbeat takibi
"""

import json
import logging
import os
import time
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

_REDIS_URL = os.environ.get("REDIS_URL", "redis://127.0.0.1:6379/0")
_CLIENT_CACHE: Dict[bool, Any] = {}


def get_redis_url() -> str:
    return os.environ.get("REDIS_URL", _REDIS_URL)


def get_redis_client(decode_responses: bool = True):
    """Kısa timeout'lu Redis istemcisi döner; hata durumunda None döner."""
    try:
        import redis
    except ImportError:
        return None

    client = _CLIENT_CACHE.get(decode_responses)
    if client is None:
        try:
            client = redis.Redis.from_url(
                get_redis_url(),
                decode_responses=decode_responses,
                socket_connect_timeout=1.0,
                socket_timeout=1.0,
                retry_on_timeout=False,
            )
            _CLIENT_CACHE[decode_responses] = client
        except Exception as exc:
            logger.debug("Redis istemcisi oluşturulamadı: %s", exc)
            return None
    return client


def live_meet_version_key(meet_id: int) -> str:
    return f"yuzme:live:meet:{meet_id}:ver"


def live_global_version_key() -> str:
    return "yuzme:live:global:ver"


def get_live_global_version() -> int:
    """Tüm canlı yarışlar için genel sürüm sayacını döner (Redis yoksa 0)."""
    client = get_redis_client(decode_responses=True)
    if client is None:
        return 0
    try:
        val = client.get(live_global_version_key())
        return int(val) if val else 0
    except Exception:
        return 0


def live_meet_channel(meet_id: int) -> str:
    return f"yuzme:live:meet:{meet_id}"


def live_global_channel() -> str:
    return "yuzme:live:updates"


def get_live_meet_version(meet_id: int) -> int:
    """Yarışın güncel önbellek sürümünü döner (Redis yoksa 0)."""
    client = get_redis_client(decode_responses=True)
    if client is None:
        return 0
    try:
        val = client.get(live_meet_version_key(meet_id))
        return int(val) if val else 0
    except Exception:
        return 0


def publish_live_update(
    meet_id: int,
    event_type: str = "result_update",
    payload: Optional[Dict[str, Any]] = None,
) -> Optional[int]:
    """
    Canlı yarış güncellendiğinde:
    1. Yarışın Redis versiyon sayacını artırır (eski cache anında geçersiz olur),
    2. İlgili yarış kanalına ve genel canlı kanala Pub/Sub olayı yayınlar.
    Redis erişilemezse sessizce None döner (motoru bloklamaz).
    """
    client = get_redis_client(decode_responses=True)
    if client is None:
        return None

    try:
        pipe = client.pipeline(transaction=False)
        ver_key = live_meet_version_key(meet_id)
        g_ver_key = live_global_version_key()
        pipe.incr(ver_key)
        pipe.expire(ver_key, 86400)
        pipe.incr(g_ver_key)
        pipe.expire(g_ver_key, 86400)
        results = pipe.execute()
        new_version = int(results[0]) if results else int(time.time())

        message = {
            "type": event_type,
            "meet_id": meet_id,
            "version": new_version,
            "ts": int(time.time()),
        }
        if payload:
            message.update(payload)

        encoded = json.dumps(message, ensure_ascii=False)
        pub_pipe = client.pipeline(transaction=False)
        pub_pipe.publish(live_meet_channel(meet_id), encoded)
        pub_pipe.publish(live_global_channel(), encoded)
        pub_pipe.execute()
        return new_version
    except Exception as exc:
        logger.debug("Redis live update yayınlanamadı (meet_id=%s): %s", meet_id, exc)
        return None


def set_engine_heartbeat(engine_name: str, extra: Optional[Dict[str, Any]] = None, ttl: int = 35) -> None:
    """Canlı tarama motorunun hayatta olduğunu Redis'e bildirir."""
    client = get_redis_client(decode_responses=True)
    if client is None:
        return
    try:
        data = {"engine": engine_name, "ts": int(time.time())}
        if extra:
            data.update(extra)
        client.set(f"yuzme:engine:heartbeat:{engine_name}", json.dumps(data, ensure_ascii=False), ex=ttl)
    except Exception:
        pass


def get_engine_heartbeat(engine_name: str) -> Optional[Dict[str, Any]]:
    """Canlı tarama motorunun son heartbeat bilgisini döner."""
    client = get_redis_client(decode_responses=True)
    if client is None:
        return None
    try:
        raw = client.get(f"yuzme:engine:heartbeat:{engine_name}")
        return json.loads(raw) if raw else None
    except Exception:
        return None
