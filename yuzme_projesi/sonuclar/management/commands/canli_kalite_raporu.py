# -*- coding: utf-8 -*-
"""
canli_kalite_raporu.py
======================
Gunluk canli yarislarin parser kalite ve anomali denetim raporu (JSON).

Ozellikler:
- Yarış (Event) bazli ozet:
  - Yeni kaydedilen sporcu
  - Yeni kaydedilen kulup
  - Kulubu degisen sporcu
  - Eslesmeyen maskeli sporcu
  - Kulupsuz sonuc sayisi
- Hata / anomali tespiti:
  - YAS_ORT_ALTI / COCUK_YARIS_USTU (n>=6, digerleri std<=1.5, |yas-ort|>=4.0)
  - REKOR_ALTI_LT13 (yas<=12 iken TYF 13 Yas rekoru alti, tyf_rekorlar.json varsa)
  - SUPHELI_AD (tek kelimeli, sayisal/sembol/parantez, DSQ/DNF sizintisi)
  - EKSIK_BILGI (cinsiyet veya dogum_yili bos bireysel sporcular)

Cikti:
  <out_dir>/daily_YYYY-MM-DD.json
  <out_dir>/latest.json
"""
import json
import re
import statistics
from collections import defaultdict
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from sonuclar.models import CanliYarisDosya, Event, Kulup, Sporcu, YarisSonucu


def _default_out_dir() -> Path:
    prod_logs = Path("/home/ubuntu/app/logs/parser_denetim")
    if Path("/home/ubuntu/app/logs").exists():
        return prod_logs
    return Path(settings.BASE_DIR).parent / "logs" / "parser_denetim"


def _load_tyf_records() -> dict:
    candidates = [
        Path(settings.BASE_DIR).parent / "db_op" / "raporlar" / "tyf_rekorlar.json",
        Path("/home/ubuntu/app/logs/parser_denetim/tyf_rekorlar.json"),
        Path(settings.BASE_DIR) / "tyf_rekorlar.json",
    ]
    for p in candidates:
        if p.exists():
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
                return {tuple(k.split("|")): v for k, v in raw.items()}
            except Exception:
                pass
    return {}


def _is_suspicious_name(name: str, cinsiyet: str | None) -> str | None:
    if not name or cinsiyet in ("Takım", "Karma") or name.startswith("Maskeli sporcu"):
        return None
    u = name.upper()
    if any(k in u for k in ("DSQ", "DNF", "DNS", "YARIŞ TERK", "ÇEKTİĞİNDEN", "HATALI ÇIKIŞ")):
        return "DSQ/DNF metni sızıntısı"
    if re.search(r"[0-9()\[\]{}/\\:;?!@#$%^&+=_]", name):
        return "Sayısal veya sembol artığı"
    toks = name.split()
    if len(toks) < 2:
        return "Tek kelimeli sporcu adı"
    return None


class Command(BaseCommand):
    help = "Günlük canlı yarış parser kalite ve anomali raporunu JSON olarak üretir."

    def add_arguments(self, parser):
        parser.add_argument("--son-gun", type=int, default=1, help="Son N gün içinde güncellenen canlı yarışlar")
        parser.add_argument("--event-id", type=int, default=None, help="Belirli bir Event ID")
        parser.add_argument("--out-dir", type=str, default=None, help="JSON çıktı klasörü")

    def handle(self, *args, **options):
        son_gun = options["son_gun"]
        event_id = options["event_id"]
        out_dir = Path(options["out_dir"]) if options["out_dir"] else _default_out_dir()
        out_dir.mkdir(parents=True, exist_ok=True)

        if event_id:
            events = list(Event.objects.filter(id=event_id))
        else:
            cutoff = timezone.now() - timedelta(days=max(1, son_gun))
            ev_ids = list(
                CanliYarisDosya.objects.filter(guncellenme_tarihi__gte=cutoff, canli_yaris__event_id__isnull=False)
                .values_list("canli_yaris__event_id", flat=True)
                .distinct()
            )
            if not ev_ids:
                date_cutoff = (timezone.localdate() - timedelta(days=max(1, son_gun))).isoformat()
                events = list(
                    Event.objects.filter(yaris_tarihi_baslangic__gte=date_cutoff)
                    .order_by("-yaris_tarihi_baslangic", "-id")[:20]
                )
            else:
                events = list(Event.objects.filter(id__in=ev_ids).order_by("-yaris_tarihi_baslangic", "-id"))

        records = _load_tyf_records()
        today_str = timezone.localdate().isoformat()
        event_reports = []

        for ev in events:
            rep = self._audit_event(ev, records)
            if rep:
                event_reports.append(rep)

        payload = {
            "generated_at": timezone.localtime().isoformat(timespec="seconds"),
            "tarih": today_str,
            "son_gun": son_gun,
            "event_sayisi": len(event_reports),
            "toplam_anomali": sum(e["ozet"]["anomali_sayisi"] for e in event_reports),
            "events": event_reports,
        }

        daily_path = out_dir / f"daily_{today_str}.json"
        latest_path = out_dir / "latest.json"
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        daily_path.write_text(text, encoding="utf-8")
        latest_path.write_text(text, encoding="utf-8")

        self.stdout.write(
            f"[OK] {len(event_reports)} yaris denetlendi | Toplam anomali: {payload['toplam_anomali']} | Rapor: {daily_path}"
        )

    def _audit_event(self, ev: Event, records: dict) -> dict | None:
        qs = (
            YarisSonucu.objects.filter(event=ev)
            .select_related("sporcu", "kulup", "sporcu__birincil_kulup")
            .order_by("id")
        )
        rows = list(qs)
        if not rows:
            return None

        ev_year = None
        if ev.yaris_tarihi_baslangic and len(ev.yaris_tarihi_baslangic) >= 4 and ev.yaris_tarihi_baslangic[:4].isdigit():
            ev_year = int(ev.yaris_tarihi_baslangic[:4])

        sp_ids = {r.sporcu_id for r in rows if r.sporcu_id}
        kl_ids = {r.kulup_id for r in rows if r.kulup_id}

        # Bu event disinda sonucu olan sporcular ve kulupler
        existing_sp_ids = set(
            YarisSonucu.objects.filter(sporcu_id__in=sp_ids).exclude(event=ev).values_list("sporcu_id", flat=True).distinct()
        )
        existing_kl_ids = set(
            YarisSonucu.objects.filter(kulup_id__in=kl_ids).exclude(event=ev).values_list("kulup_id", flat=True).distinct()
        )

        yeni_sp_ids = sp_ids - existing_sp_ids
        yeni_kl_ids = kl_ids - existing_kl_ids

        yeni_sporcular = []
        maskeli_sporcular = []
        kulup_degisenler = []
        kulupsuz_sonuclar = []
        eksik_bilgi = []
        seen_sp = set()
        seen_deg = set()
        kulupsuz_cnt = 0

        # Yarislari yaş ortalama/std için grupla
        races = defaultdict(list)

        for r in rows:
            if not r.kulup_id:
                kulupsuz_cnt += 1
                kulupsuz_sonuclar.append({
                    "ys_id": r.id,
                    "sporcu_id": r.sporcu_id,
                    "sporcu_adi": r.sporcu.sporcu_adi if r.sporcu else "",
                    "mesafe_stil": f"{r.mesafe} {r.stil}",
                    "derece": r.derece or "",
                    "dosya_adi": r.dosya_adi or "",
                })
            sp = r.sporcu
            if not sp:
                continue

            if sp.id not in seen_sp:
                seen_sp.add(sp.id)
                k_adi = (r.kulup.kulup_adi if r.kulup else None) or (sp.birincil_kulup.kulup_adi if sp.birincil_kulup else "")
                if sp.id in yeni_sp_ids:
                    yeni_sporcular.append({
                        "id": sp.id,
                        "sporcu_adi": sp.sporcu_adi,
                        "dogum_yili": sp.dogum_yili,
                        "cinsiyet": sp.cinsiyet or "",
                        "kulup_adi": k_adi,
                    })
                if sp.sporcu_adi.startswith("Maskeli sporcu"):
                    maskeli_sporcular.append({
                        "id": sp.id,
                        "sporcu_adi": sp.sporcu_adi,
                        "dogum_yili": sp.dogum_yili,
                        "cinsiyet": sp.cinsiyet or "",
                        "kulup_adi": k_adi,
                    })
                else:
                    susp = _is_suspicious_name(sp.sporcu_adi, sp.cinsiyet)
                    if susp:
                        eksik_bilgi.append({
                            "tur": "SUPHELI_AD",
                            "sporcu_id": sp.id,
                            "sporcu_adi": sp.sporcu_adi,
                            "detay": susp,
                            "dosya_adi": r.dosya_adi or "",
                        })
                    elif sp.cinsiyet not in ("Takım", "Karma") and (not sp.cinsiyet or sp.dogum_yili is None):
                        eksik_bilgi.append({
                            "tur": "EKSIK_BILGI",
                            "sporcu_id": sp.id,
                            "sporcu_adi": sp.sporcu_adi,
                            "detay": f"cinsiyet={sp.cinsiyet or 'NULL'}, dy={sp.dogum_yili or 'NULL'}",
                            "dosya_adi": r.dosya_adi or "",
                        })

            # Kulup degisen sporcu (yalnizca iki gercek kulup arasindaki degisim; okul_mu=1 haric)
            if (
                r.kulup_id
                and sp.birincil_kulup_id
                and r.kulup_id != sp.birincil_kulup_id
                and not getattr(r.kulup, "okul_mu", 0)
                and not getattr(sp.birincil_kulup, "okul_mu", 0)
                and "FERD" not in (r.kulup.kulup_adi or "").upper()
                and "FERD" not in (sp.birincil_kulup.kulup_adi or "").upper()
                and sp.cinsiyet not in ("Takım", "Karma")
                and (sp.id, r.kulup_id) not in seen_deg
            ):
                seen_deg.add((sp.id, r.kulup_id))
                kulup_degisenler.append({
                    "sporcu_id": sp.id,
                    "sporcu_adi": sp.sporcu_adi,
                    "birincil_kulup": sp.birincil_kulup.kulup_adi if sp.birincil_kulup else "",
                    "yaris_kulup": r.kulup.kulup_adi if r.kulup else "",
                })

            if ev_year and sp.dogum_yili and sp.cinsiyet in ("Erkek", "Kadın"):
                ag = ev_year - sp.dogum_yili
                if 4 <= ag <= 95:
                    races[(r.yaris_no or "", r.mesafe, r.stil, r.yas_grubu or "", r.cinsiyet or "")].append((r, sp, ag))

        yeni_kulupler = [
            {"id": k.id, "kulup_adi": k.kulup_adi, "il": k.il or ""}
            for k in Kulup.objects.filter(id__in=yeni_kl_ids).order_by("id")
        ]

        # Yas ve TYF rekor anomalileri
        anomaliler = list(eksik_bilgi)
        seen_anom = set()
        for rkey, items in races.items():
            ages = [ag for _, _, ag in items]
            for idx, (r, sp, ag) in enumerate(items):
                if len(items) >= 6:
                    others = ages[:idx] + ages[idx + 1 :]
                    m = statistics.mean(others)
                    sd = statistics.stdev(others)
                    if sd <= 1.5 and abs(ag - m) >= 4.0:
                        anom_tur = "YAS_ORT_ALTI" if ag < m else "COCUK_YARIS_USTU"
                        if anom_tur == "YAS_ORT_ALTI" or m <= 12.5:
                            ak = (anom_tur, sp.id)
                            if ak not in seen_anom:
                                seen_anom.add(ak)
                                anomaliler.append({
                                    "tur": anom_tur,
                                    "sporcu_id": sp.id,
                                    "sporcu_adi": sp.sporcu_adi,
                                    "detay": f"dy={sp.dogum_yili}, yas={ag}, yaris_ort={m:.1f}, std={sd:.2f} (n={len(items)})",
                                    "dosya_adi": r.dosya_adi or "",
                                })

                if records and r.derece_saniye and r.derece_saniye > 19.0 and ag <= 12:
                    g = sp.cinsiyet.upper().replace("İ", "I")
                    hv = "25m" if ev.havuz == "25m" else ("50m" if ev.havuz == "50m" else None)
                    if hv:
                        rec_sec = records.get(("13", g, hv, str(r.mesafe), r.stil))
                    else:
                        cands = [records.get(("13", g, h, str(r.mesafe), r.stil)) for h in ("25m", "50m") if records.get(("13", g, h, str(r.mesafe), r.stil))]
                        rec_sec = min(cands) if cands else None
                    if rec_sec and r.derece_saniye < rec_sec:
                        ak = ("REKOR_ALTI_LT13", sp.id, r.mesafe, r.stil)
                        if ak not in seen_anom:
                            seen_anom.add(ak)
                            anomaliler.append({
                                "tur": "REKOR_ALTI_LT13",
                                "sporcu_id": sp.id,
                                "sporcu_adi": sp.sporcu_adi,
                                "detay": f"yas={ag}, {r.mesafe} {r.stil} {r.derece} ({r.derece_saniye:.2f}s < 13Y rekor {rec_sec:.2f}s)",
                                "dosya_adi": r.dosya_adi or "",
                            })

        return {
            "event_id": ev.id,
            "musabaka_adi": ev.musabaka_adi,
            "sehir": ev.sehir or "",
            "tarih": ev.yaris_tarihi_baslangic or "",
            "ozet": {
                "toplam_sonuc": len(rows),
                "toplam_sporcu": len(sp_ids),
                "yeni_sporcu_sayisi": len(yeni_sporcular),
                "yeni_kulup_sayisi": len(yeni_kulupler),
                "kulup_degisen_sayisi": len(kulup_degisenler),
                "maskeli_sayisi": len(maskeli_sporcular),
                "kulupsuz_sayisi": kulupsuz_cnt,
                "anomali_sayisi": len(anomaliler),
            },
            "yeni_sporcular": yeni_sporcular[:200],
            "yeni_kulupler": yeni_kulupler[:200],
            "kulup_degisenler": kulup_degisenler[:200],
            "maskeli_sporcular": maskeli_sporcular[:200],
            "kulupsuz_sonuclar": kulupsuz_sonuclar[:200],
            "anomaliler": anomaliler[:200],
        }
