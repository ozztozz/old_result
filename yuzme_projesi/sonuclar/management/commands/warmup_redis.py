# -*- coding: utf-8 -*-
"""
Veritabanındaki sık kullanılan yüzme verilerini Redis'e önceden yükler (Cache Warmup).
Hem ilk isteklerin RAM'den milisaniyede yanıtlanmasını sağlar hem de Oracle Cloud
Free Tier RAM kullanımını idle barajının (%20) üzerinde güvenli bir tabanda tutar.
"""

import json
import time
from typing import Any, Dict, List

from django.core.management.base import BaseCommand
from django.forms.models import model_to_dict

from sonuclar.live_redis import get_redis_client
from sonuclar.models import BarajKurali, CanliYaris, Event, Kulup, Sporcu, YarisSonucu


class Command(BaseCommand):
    help = "Sık kullanılan veritabanı verilerini Redis önbelleğine yükler ve RAM tabanını hazırlar."

    def add_arguments(self, parser):
        parser.add_argument(
            "--target-mb",
            type=int,
            default=5500,
            help="Redis içinde hedeflenen minimum bellek (MB). 0 verilirse sadece DB verisi yüklenir. Varsayılan: 5500",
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

        pipe = client.pipeline(transaction=False)
        loaded_keys = 0

        # 1. Kulüpler
        kulupler = list(Kulup.objects.values())
        pipe.set("yuzme:warm:kulupler", json.dumps(kulupler, ensure_ascii=False, default=str).encode("utf-8"), ex=ttl)
        loaded_keys += 1

        # 2. Müsabakalar (Event)
        events = list(Event.objects.values())
        pipe.set("yuzme:warm:events", json.dumps(events, ensure_ascii=False, default=str).encode("utf-8"), ex=ttl)
        loaded_keys += 1

        # 3. Baraj Kuralları
        barajlar = [model_to_dict(b) for b in BarajKurali.objects.all()]
        pipe.set("yuzme:warm:baraj_kurallari", json.dumps(barajlar, ensure_ascii=False, default=str).encode("utf-8"), ex=ttl)
        loaded_keys += 1

        # 4. Canlı Yarışlar
        canli_list = list(CanliYaris.objects.values())
        pipe.set("yuzme:warm:canli_yarislar", json.dumps(canli_list, ensure_ascii=False, default=str).encode("utf-8"), ex=ttl)
        loaded_keys += 1
        pipe.execute()

        # 5. Sporcular (chunked)
        sporcu_batch: List[Dict[str, Any]] = []
        sporcu_count = 0
        for sp in Sporcu.objects.values().iterator(chunk_size=2000):
            sporcu_batch.append(sp)
            sporcu_count += 1
            if len(sporcu_batch) >= 500:
                chunk_idx = sporcu_count // 500
                pipe.set(
                    f"yuzme:warm:sporcular:chunk:{chunk_idx}",
                    json.dumps(sporcu_batch, ensure_ascii=False, default=str).encode("utf-8"),
                    ex=ttl,
                )
                loaded_keys += 1
                sporcu_batch = []
                if loaded_keys % 20 == 0:
                    pipe.execute()
        if sporcu_batch:
            pipe.set(
                "yuzme:warm:sporcular:chunk:last",
                json.dumps(sporcu_batch, ensure_ascii=False, default=str).encode("utf-8"),
                ex=ttl,
            )
            loaded_keys += 1
        pipe.execute()

        # 6. Son 150 Müsabakanın Yarış Sonuçları
        recent_event_ids = list(
            Event.objects.order_by("-yaris_tarihi_baslangic", "-id").values_list("id", flat=True)[:150]
        )
        for ev_id in recent_event_ids:
            rows = list(YarisSonucu.objects.filter(event_id=ev_id).values())
            if rows:
                pipe.set(
                    f"yuzme:warm:event:{ev_id}:sonuclar",
                    json.dumps(rows, ensure_ascii=False, default=str).encode("utf-8"),
                    ex=ttl,
                )
                loaded_keys += 1
                if loaded_keys % 25 == 0:
                    pipe.execute()
        pipe.execute()

        # 7. Oracle Cloud Free Tier RAM barajı için hedef bellek doluluğu
        mem_info = client.info("memory")
        used_mb = mem_info.get("used_memory", 0) / (1024 * 1024)
        if target_mb > 0 and used_mb < target_mb:
            # maxmemory'nin %85'ini aşmayacak şekilde sınırla
            max_mem = int(mem_info.get("maxmemory", 0) or 0)
            if max_mem > 0:
                safe_cap_mb = int((max_mem * 0.85) / (1024 * 1024))
                effective_target_mb = min(target_mb, safe_cap_mb)
            else:
                effective_target_mb = target_mb

            deficit_mb = int(effective_target_mb - used_mb)
            if deficit_mb > 0:
                # 16 MB'lık bloklar halinde RAM tabanı oluştur (TTL ile güvenli, allkeys-lru ile ezilebilir)
                block = b"0" * (16 * 1024 * 1024)
                num_blocks = max(0, deficit_mb // 16)
                for idx in range(num_blocks):
                    client.set(f"yuzme:warm:ram_anchor:{idx}", block, ex=ttl)
                loaded_keys += num_blocks

        final_mem = client.info("memory").get("used_memory_human", "?")
        perf_counts = {}
        try:
            from tyf_perf_engine.api_bridge import warm_perf_engine_redis
            perf_counts = warm_perf_engine_redis()
        except Exception:
            pass
        elapsed = time.time() - t0
        self.stdout.write(
            self.style.SUCCESS(
                f"Redis warmup tamamlandı: {loaded_keys} anahtar, {sporcu_count} sporcu, "
                f"perf_engine={perf_counts}, Redis bellek={final_mem}, süre={elapsed:.2f}s"
            )
        )
