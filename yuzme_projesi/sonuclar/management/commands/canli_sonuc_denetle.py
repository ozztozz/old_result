# -*- coding: utf-8 -*-
"""
canli_sonuc_denetle.py
======================
Boş zaman / yarış sonu ikincil doğrulama ve düzeltme komutu.

Canlı 5 sn akışındaki hızlı `LocalResultListParser` (~3 ms/PDF) çıktıları ile
vektör-hücre + font-stili tabanlı `VectorResultListParser` (~19 ms/PDF) çıktılarını
ve veritabanındaki `CanliYarisDosya.kayit_sayisi` değerlerini karşılaştırır.

Varsayılan mod SALT-OKUNUR (dry-run) denetimdir; veritabanında değişiklik yapmak
için `--apply` bayrağı verilmelidir.

Örnek kullanım:
    python manage.py canli_sonuc_denetle --event-id 822
    python manage.py canli_sonuc_denetle --son-gun 2
    python manage.py canli_sonuc_denetle --live-id 96 --apply
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import timedelta
import time

from django.core.management.base import BaseCommand
from django.utils import timezone

from sonuclar.athlete_matcher import clean_athlete_name_tags, normalize_tr
from sonuclar.local_live_engine import LocalLiveEngine
from sonuclar.local_resultlist_parser import LocalResultListParser
from sonuclar.models import CanliYaris, CanliYarisDosya, YarisSonucu
from sonuclar.vector_resultlist_parser import VectorResultListParser


class Command(BaseCommand):
    help = (
        "Canlı yarış ResultList PDF'lerini VectorResultListParser ile ikincil "
        "doğrulamadan geçirir (varsayılan: dry-run, --apply ile düzeltir)."
    )

    def add_arguments(self, parser):
        parser.add_argument("--live-id", type=int, default=None, help="Belirli bir CanliYaris ID'si")
        parser.add_argument("--event-id", type=int, default=None, help="Belirli bir Event ID'si")
        parser.add_argument(
            "--son-gun",
            type=int,
            default=2,
            help="Son N gün içinde güncellenmiş canlı yarışları tara (0 = tümü, varsayılan: 2)",
        )
        parser.add_argument("--limit", type=int, default=0, help="Maksimum PDF sayısı (0 = sınırsız)")
        parser.add_argument("--workers", type=int, default=6, help="Paralel indirme/çözme iş parçacığı (varsayılan: 6)")
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Fark tespit edilen PDF'leri VectorResultListParser çıktısıyla veritabanına uygula",
        )

    def handle(self, *args, **options):
        live_id = options["live_id"]
        event_id = options["event_id"]
        son_gun = options["son_gun"]
        limit = options["limit"]
        workers = max(1, min(options["workers"], 12))
        apply_fixes = options["apply"]

        qs = (
            CanliYarisDosya.objects.filter(dosya_turu="SONUC_LISTESI")
            .exclude(canli_yaris_id__isnull=True)
            .select_related("canli_yaris", "canli_yaris__event")
        )
        if live_id:
            qs = qs.filter(canli_yaris_id=live_id)
        elif event_id:
            qs = qs.filter(canli_yaris__event_id=event_id)
        elif son_gun > 0:
            cutoff = timezone.now() - timedelta(days=son_gun)
            qs = qs.filter(guncellenme_tarihi__gte=cutoff)

        qs = qs.order_by("-canli_yaris_id", "dosya_adi")
        dosyalar = list(qs[:limit] if limit > 0 else qs)

        if not dosyalar:
            self.stdout.write(self.style.WARNING("Denetlenecek SONUC_LISTESI dosyası bulunamadı."))
            return

        mode_label = "UYGULAMA (--apply)" if apply_fixes else "SALT-OKUNUR (dry-run)"
        self.stdout.write(
            f"[*] {len(dosyalar)} ResultList PDF'i {workers} iş parçacığıyla denetleniyor | Mod: {mode_label}"
        )

        engine = LocalLiveEngine()
        t_start = time.perf_counter()

        def _audit_one(dosya: CanliYarisDosya):
            try:
                resp = engine.session.get(dosya.dosya_url, timeout=(6, 15))
                if resp.status_code != 200:
                    return dosya, {"error": f"HTTP {resp.status_code}"}
                pdf_bytes = resp.content
                if not pdf_bytes.startswith(b"%PDF"):
                    return dosya, {"error": "Geçersiz PDF içeriği"}

                leg_parsed = LocalResultListParser().parse(pdf_bytes, unmask=False)
                vec_parsed = VectorResultListParser().parse(pdf_bytes, unmask=False)

                leg_rows = leg_parsed.get("sonuclar", [])
                vec_rows = vec_parsed.get("sonuclar", [])
                srv_cnt = dosya.kayit_sayisi or 0

                leg_pts = sum(1 for r in leg_rows if r.get("puan") is not None)
                vec_pts = sum(1 for r in vec_rows if r.get("puan") is not None)

                reasons = []
                if len(vec_rows) != srv_cnt:
                    reasons.append(f"srv({srv_cnt})!=vec({len(vec_rows)})")
                if len(vec_rows) != len(leg_rows):
                    reasons.append(f"leg({len(leg_rows)})!=vec({len(vec_rows)})")
                if vec_pts > leg_pts:
                    reasons.append(f"puan(+{vec_pts - leg_pts})")

                # Veritabanında bozuk '/ActualText' kaynaklı eksik harfli Maskeli sporcu (ör. 'an **o *n' vs 'Kaan **o**n') kalmış mı kontrol et
                vec_masks_by_ks = {}
                for vr in vec_rows:
                    v_clean = clean_athlete_name_tags(vr.get("sporcu") or "")
                    if v_clean and vr.get("kulvar") is not None and vr.get("seri") is not None:
                        vec_masks_by_ks[(int(vr["seri"]), int(vr["kulvar"]))] = normalize_tr(
                            v_clean, keep_asterisks=True
                        )
                if vec_masks_by_ks:
                    broken_mask_cnt = 0
                    db_masked_rows = YarisSonucu.objects.filter(
                        canli_dosya=dosya,
                        sporcu__sporcu_adi__startswith="Maskeli sporcu (",
                    ).select_related("sporcu")
                    for dbr in db_masked_rows:
                        if dbr.kulvar is None or not dbr.seri:
                            continue
                        import re as _re
                        m_s = _re.search(r"\d+", str(dbr.seri))
                        if not m_s:
                            continue
                        exp_norm = vec_masks_by_ks.get((int(m_s.group()), int(dbr.kulvar)))
                        if not exp_norm:
                            continue
                        sp_adi = dbr.sporcu.sporcu_adi
                        inner = sp_adi[len("Maskeli sporcu ("):-1] if sp_adi.endswith(")") else sp_adi
                        cur_norm = normalize_tr(dbr.sporcu_maskeli or inner, keep_asterisks=True)
                        if cur_norm != exp_norm:
                            broken_mask_cnt += 1
                    if broken_mask_cnt:
                        reasons.append(f"maske_bozuk({broken_mask_cnt})")

                if "bayrak" in (dosya.stil or "").lower():
                    if YarisSonucu.objects.filter(canli_dosya=dosya, baraj__isnull=False).exclude(baraj="").exists():
                        reasons.append("bayrak_baraj_kirli")

                return dosya, {
                    "srv_cnt": srv_cnt,
                    "leg_cnt": len(leg_rows),
                    "vec_cnt": len(vec_rows),
                    "reasons": reasons,
                    "data_pack": {
                        "parsed": vec_parsed,
                        "file_size": len(pdf_bytes),
                        "etag": (resp.headers.get("ETag") or "").strip('"'),
                        "last_modified": (resp.headers.get("Last-Modified") or "").strip(),
                    }
                    if reasons
                    else None,
                }
            except Exception as exc:
                return dosya, {"error": str(exc)}

        audited = []
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(_audit_one, d) for d in dosyalar]
            for fut in as_completed(futs):
                audited.append(fut.result())

        # Sıralı raporlama için yeniden sırala
        audited.sort(key=lambda x: (-(x[0].canli_yaris_id or 0), x[0].dosya_adi or ""))

        total_ok = 0
        total_err = 0
        total_diff = 0
        applied_files = 0
        touched_live_ids = set()

        for dosya, info in audited:
            if "error" in info:
                total_err += 1
                self.stdout.write(
                    self.style.WARNING(
                        f"  [!] #{dosya.canli_yaris_id} {dosya.dosya_adi}: hata -> {info['error']}"
                    )
                )
                continue

            if not info["reasons"]:
                total_ok += 1
                continue

            total_diff += 1
            reason_str = ", ".join(info["reasons"])
            ev_id = dosya.canli_yaris.event_id if dosya.canli_yaris else dosya.event_id
            self.stdout.write(
                f"  [Δ] #{dosya.canli_yaris_id} (event={ev_id}) "
                f"{dosya.dosya_adi}: srv={info['srv_cnt']} leg={info['leg_cnt']} vec={info['vec_cnt']} "
                f"| {reason_str}"
            )

            if apply_fixes and info["data_pack"] and dosya.canli_yaris and dosya.canli_yaris.event:
                item = {
                    "filename": dosya.dosya_adi,
                    "url": dosya.dosya_url,
                    "yaris_no": dosya.yaris_no or "",
                    "gun": dosya.gun,
                    "tur": dosya.tur or "",
                }
                added, updated = engine._process_single_pdf(
                    dosya.canli_yaris,
                    dosya.canli_yaris.event,
                    item,
                    "sonuc_listesi",
                    prefetched=info["data_pack"],
                )
                applied_files += 1
                touched_live_ids.add(dosya.canli_yaris_id)
                self.stdout.write(
                    self.style.SUCCESS(
                        f"      [✔] Vektör parser ile uygulandı: +{added} yeni, ~{updated} güncellendi."
                    )
                )

        if apply_fixes and touched_live_ids:
            try:
                from sonuclar.live_redis import bump_live_version
                for lid in touched_live_ids:
                    bump_live_version(lid)
            except Exception:
                pass

        elapsed = time.perf_counter() - t_start
        self.stdout.write(
            self.style.SUCCESS(
                f"\n[✔] Denetim tamamlandı ({elapsed:.2f} sn): "
                f"Toplam={len(dosyalar)} | Uyumlu={total_ok} | Fark={total_diff} | Hata={total_err}"
                + (f" | Düzeltilen={applied_files}" if apply_fixes else "")
            )
        )
