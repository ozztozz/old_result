# -*- coding: utf-8 -*-
"""
Uygulamanın gerçekten okuduğu sıcak verileri Redis'e önceden yükler (Cache Warmup):
1. Aktif canlı yarışların sıkıştırılmış snapshot önbellekleri (`yuzme:live:meet:<id>:snapshot`)
2. TYF performans motoru indeksleri (`warm_perf_engine_redis` -> `yuzme:perf:*`)
3. Oracle Cloud Free Tier RAM barajı için hedef bellek tabanı (`yuzme:warm:ram_anchor:*`)

Eski okunmayan ham tablo JSON dump'larını (`yuzme:warm:event:*`, `yuzme:warm:sporcular:*` vb.)
temizleyerek gereksiz SQLite/CPU yükünü ortadan kaldırır.
"""

import time

from django.core.management.base import BaseCommand

from sonuclar.live_redis import (
    get_live_meet_version,
    get_redis_client,
    set_live_meet_snapshot,
)
from sonuclar.models import CanliYaris


class Command(BaseCommand):
    help = "Aktif canlı yarış snapshot'larını ve performans motoru önbelleğini Redis'e önceden yükler."

    def add_arguments(self, parser):
        parser.add_argument(
            "--target-mb",
            type=int,
            default=5500,
            help="Redis içinde hedeflenen minimum bellek (MB). 0 verilirse ram_anchor atlanır. Varsayılan: 5500",
        )
        parser.add_argument(
            "--ttl",
            type=int,
            default=86400,
            help="Warmup anahtarlarının TTL süresi (saniye). Varsayılan: 86400 (24 saat)",
        )

    def handle(self, *args, **options):
        t0 = time.time()
        target_mb = max(0, int(options["target_mb"]))
        ttl = max(60, int(options["ttl"]))

        client = get_redis_client(decode_responses=False)
        if client is None:
            self.stderr.write(self.style.WARNING("Redis istemcisi oluşturulamadı, warmup atlandı."))
            return

        try:
            client.ping()
        except Exception as exc:
            self.stderr.write(self.style.WARNING(f"Redis bağlantısı kurulamadı ({exc}), warmup atlandı."))
            return

        # 1. Eski okunmayan yuzme:warm:* ham tablo dump'larını temizle (ram_anchor hariç)
        cleaned_legacy = 0
        legacy_keys = []
        for k in client.scan_iter(match=b"yuzme:warm:*", count=500):
            if not k.startswith(b"yuzme:warm:ram_anchor:"):
                legacy_keys.append(k)
            if len(legacy_keys) >= 200:
                cleaned_legacy += client.delete(*legacy_keys)
                legacy_keys.clear()
        if legacy_keys:
            cleaned_legacy += client.delete(*legacy_keys)

        # 2. Aktif canlı yarışların gerçek snapshot'larını önceden ısıt
        warmed_snapshots = 0
        try:
            from mobile_api.views_live import build_live_meet_snapshot
            active_lives = CanliYaris.objects.filter(
                durum__in=["ISLENIYOR", "BEKLEMEDE", "BEKLIYOR"]
            ).select_related("event")
            for live in active_lives:
                ver = get_live_meet_version(live.id)
                snap = build_live_meet_snapshot(live, version=ver)
                if set_live_meet_snapshot(live.id, snap, ttl=1800):
                    warmed_snapshots += 1
        except Exception as exc:
            self.stderr.write(self.style.WARNING(f"Canlı snapshot warmup uyarısı: {exc}"))

        # 3. TYF performans motoru indekslerini ısıt
        perf_counts = {}
        try:
            from tyf_perf_engine.api_bridge import warm_perf_engine_redis
            perf_counts = warm_perf_engine_redis()
        except Exception as exc:
            self.stderr.write(self.style.WARNING(f"perf_engine warmup uyarısı: {exc}"))

        # 4. Oracle Cloud Free Tier RAM tabanı için hedef bellek doluluğu
        anchor_blocks = 0
        mem_info = client.info("memory")
        used_mb = mem_info.get("used_memory", 0) / (1024 * 1024)
        if target_mb > 0 and used_mb < target_mb:
            max_mem = int(mem_info.get("maxmemory", 0) or 0)
            if max_mem > 0:
                safe_cap_mb = int((max_mem * 0.85) / (1024 * 1024))
                effective_target_mb = min(target_mb, safe_cap_mb)
            else:
                effective_target_mb = target_mb

            deficit_mb = int(effective_target_mb - used_mb)
            if deficit_mb > 0:
                block = b"0" * (16 * 1024 * 1024)
                num_blocks = max(0, deficit_mb // 16)
                for idx in range(num_blocks):
                    client.set(f"yuzme:warm:ram_anchor:{idx}", block, ex=ttl)
                anchor_blocks = num_blocks

        final_mem = client.info("memory").get("used_memory_human", "?")
        elapsed = time.time() - t0
        self.stdout.write(
            self.style.SUCCESS(
                f"Redis warmup tamamlandı ({elapsed:.2f}s): "
                f"canlı_snapshot={warmed_snapshots}, perf_engine={perf_counts}, "
                f"temizlenen_eski={cleaned_legacy}, ram_anchor={anchor_blocks}, bellek={final_mem}"
            )
        )
