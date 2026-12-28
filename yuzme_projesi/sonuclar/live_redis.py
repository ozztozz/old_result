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
import zlib
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

_REDIS_URL = os.environ.get("REDIS_URL", "redis://127.0.0.1:6379/0")
_CLIENT_CACHE: Dict[bool, Any] = {}
_ASYNC_CLIENT_CACHE: Dict[bool, Any] = {}
_VERSION_TTL_SECONDS = 7 * 86400  # 7 gün


def get_redis_url() -> str:
    return os.environ.get("REDIS_URL", _REDIS_URL)


def get_redis_client(decode_responses: bool = True):
    """Kısa timeout'lu, sağlık kontrollü Redis istemcisi döner; hata durumunda None döner."""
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
                health_check_interval=30,
                max_connections=32,
            )
            _CLIENT_CACHE[decode_responses] = client
        except Exception as exc:
            logger.debug("Redis istemcisi oluşturulamadı: %s", exc)
            return None
    return client


def get_async_redis_client(decode_responses: bool = True):
    """SSE (ASGI) uçları için paylaşımlı async Redis havuzu döner (istek başına yeni pool açmaz)."""
    try:
        import redis.asyncio as aioredis
    except ImportError:
        return None

    client = _ASYNC_CLIENT_CACHE.get(decode_responses)
    if client is None:
        try:
            client = aioredis.from_url(
                get_redis_url(),
                decode_responses=decode_responses,
                socket_connect_timeout=2.0,
                socket_timeout=25.0,
                health_check_interval=30,
                max_connections=64,
            )
            _ASYNC_CLIENT_CACHE[decode_responses] = client
        except Exception as exc:
            logger.debug("Async Redis istemcisi oluşturulamadı: %s", exc)
            return None
    return client


def live_meet_version_key(meet_id: int) -> str:
    return f"yuzme:live:meet:{meet_id}:ver"


def live_global_version_key() -> str:
    return "yuzme:live:global:ver"


def live_meet_snapshot_key(meet_id: int) -> str:
    return f"yuzme:live:meet:{meet_id}:snapshot"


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


def bump_live_version(meet_id: Optional[int] = None) -> Optional[int]:
    """
    Canlı yarış listesi veya tekil yarış durumu değiştiğinde (SSE olayı göndermeden)
    ilgili Redis sürüm sayaçlarını artırır ve varsa eski snapshot önbelleğini siler.
    """
    client = get_redis_client(decode_responses=True)
    if client is None:
        return None
    try:
        pipe = client.pipeline(transaction=False)
        g_ver_key = live_global_version_key()
        pipe.incr(g_ver_key)
        pipe.expire(g_ver_key, _VERSION_TTL_SECONDS)
        if meet_id is not None:
            ver_key = live_meet_version_key(meet_id)
            pipe.incr(ver_key)
            pipe.expire(ver_key, _VERSION_TTL_SECONDS)
            pipe.delete(live_meet_snapshot_key(meet_id))
        results = pipe.execute()
        if meet_id is not None and len(results) >= 3:
            return int(results[2])
        return int(results[0]) if results else None
    except Exception as exc:
        logger.debug("Redis live version artırılamadı (meet_id=%s): %s", meet_id, exc)
        return None


def set_live_meet_snapshot(meet_id: int, snapshot: Dict[str, Any], ttl: int = 1800) -> bool:
    """Canlı yarışın hazır JSON anlık görüntüsünü sıkıştırarak Redis'te saklar."""
    client = get_redis_client(decode_responses=False)
    if client is None:
        return False
    try:
        raw_bytes = json.dumps(snapshot, ensure_ascii=False).encode("utf-8")
        compressed = zlib.compress(raw_bytes, level=1)
        client.set(live_meet_snapshot_key(meet_id), compressed, ex=ttl)
        return True
    except Exception as exc:
        logger.debug("Redis live snapshot yazılamadı (meet_id=%s): %s", meet_id, exc)
        return False


def get_live_meet_snapshot(
    meet_id: int,
    expected_version: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """Redis'te tutulan canlı yarış anlık görüntüsünü okur; sürüm uyuşmazsa None döner."""
    client = get_redis_client(decode_responses=False)
    if client is None:
        return None
    try:
        raw = client.get(live_meet_snapshot_key(meet_id))
        if not raw:
            return None
        try:
            decoded = zlib.decompress(raw).decode("utf-8")
        except zlib.error:
            decoded = raw.decode("utf-8")
        data = json.loads(decoded)
        if not isinstance(data, dict):
            return None
        if expected_version is not None and data.get("version") != expected_version:
            return None
        return data
    except Exception as exc:
        logger.debug("Redis live snapshot okunamadı (meet_id=%s): %s", meet_id, exc)
        return None


def delete_live_meet_snapshot(meet_id: int) -> None:
    """Belirtilen canlı yarışın Redis snapshot önbelleğini siler."""
    client = get_redis_client(decode_responses=False)
    if client is None:
        return
    try:
        client.delete(live_meet_snapshot_key(meet_id))
    except Exception:
        pass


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
        pipe.expire(ver_key, _VERSION_TTL_SECONDS)
        pipe.incr(g_ver_key)
        pipe.expire(g_ver_key, _VERSION_TTL_SECONDS)
        pipe.delete(live_meet_snapshot_key(meet_id))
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


def update_athlete_name_in_redis(athlete_id: int, new_name: str) -> int:
    """
    Redis'teki canlı yarış snapshot'larında geçen ilgili sporcu adını günceller
    ve etkilenen canlı yarışların versiyon sayaçlarını artırır.
    Güncellenen snapshot sayısını döner.
    """
    raw_client = get_redis_client(decode_responses=False)
    str_client = get_redis_client(decode_responses=True)
    if raw_client is None or str_client is None:
        return 0

    updated_snapshots = 0
    try:
        for key in str_client.scan_iter(match="yuzme:live:meet:*:snapshot"):
            parts = key.split(":")
            meet_id = int(parts[3]) if len(parts) >= 5 and parts[3].isdigit() else None
            raw = raw_client.get(key)
            if not raw:
                continue
            try:
                decoded = zlib.decompress(raw).decode("utf-8")
            except zlib.error:
                decoded = raw.decode("utf-8")
            data = json.loads(decoded)
            if not isinstance(data, dict):
                continue

            changed = False
            for list_key in ("data", "results"):
                rows = data.get(list_key)
                if not isinstance(rows, list):
                    continue
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    athlete_obj = row.get("athlete")
                    if isinstance(athlete_obj, dict) and athlete_obj.get("id") == athlete_id:
                        if athlete_obj.get("name") != new_name:
                            athlete_obj["name"] = new_name
                            changed = True
                    if row.get("athlete_id") == athlete_id:
                        if row.get("athlete_name") != new_name:
                            row["athlete_name"] = new_name
                            changed = True
                        if "sporcu_adi" in row and row.get("sporcu_adi") != new_name:
                            row["sporcu_adi"] = new_name
                            changed = True

            if not changed:
                continue

            updated_snapshots += 1
            if meet_id is not None:
                pipe = str_client.pipeline(transaction=False)
                ver_key = live_meet_version_key(meet_id)
                g_ver_key = live_global_version_key()
                pipe.incr(ver_key)
                pipe.expire(ver_key, _VERSION_TTL_SECONDS)
                pipe.incr(g_ver_key)
                pipe.expire(g_ver_key, _VERSION_TTL_SECONDS)
                res = pipe.execute()
                if res and "version" in data:
                    data["version"] = int(res[0])

            ttl = raw_client.ttl(key)
            effective_ttl = ttl if isinstance(ttl, int) and ttl > 0 else 1800
            new_bytes = json.dumps(data, ensure_ascii=False).encode("utf-8")
            raw_client.set(key, zlib.compress(new_bytes, level=1), ex=effective_ttl)
    except Exception as exc:
        logger.debug("Redis sporcu adı güncellenemedi (athlete_id=%s): %s", athlete_id, exc)
    return updated_snapshots
