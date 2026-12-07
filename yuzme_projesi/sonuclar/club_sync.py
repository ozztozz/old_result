# -*- coding: utf-8 -*-
"""
Sporcu Kulüp / Takım Güncelleme ve Tarihçe Senkronizasyon Modülü.

Yeni yarış (Start Listesi veya Sonuç Listesi) verisi kaydedildiğinde,
sporcunun o müsabakadaki tüm yarışları tutarlıysa ve kronolojik olarak
güncelse `sporcu_kulup_tarihce` ve `sporcular.birincil_kulup_id` alanlarını
kontrollü biçimde günceller.
"""

import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, Iterable, Optional, Set

from django.db.models import Max
from django.utils import timezone

from .models import Event, Kulup, Sporcu, SporcuKulupTarihce, YarisSonucu

logger = logging.getLogger(__name__)

_LOG_DIR = Path(__file__).resolve().parents[2] / "logs"
_CLUB_CHANGES_LOG = _LOG_DIR / "club_changes.jsonl"

_REPRESENTATIVE_TEAM_RE = re.compile(
    r"(?:milli\s*tak[ıi]m|il\s*karmas[ıi]|b[öo]lge\s*karmas[ıi]|t[üu]rkiye\s*karmas[ıi]|"
    r"karma\s*tak[ıi]m|aday\s*kadro|se[çc]me\s*tak[ıi]m)",
    re.IGNORECASE,
)

_BARE_PROVINCE_TEAMS = {
    "adana", "adıyaman", "adiyaman", "afyon", "afyonkarahisar", "ağrı", "agri",
    "aksaray", "amasya", "ankara", "antalya", "ardahan", "artvin", "aydın", "aydin",
    "balıkesir", "balikesir", "bartın", "bartin", "batman", "bayburt", "bilecik",
    "bingöl", "bingol", "bitlis", "bolu", "burdur", "bursa", "çanakkale", "canakkale",
    "çankırı", "cankiri", "çorum", "corum", "denizli", "diyarbakır", "diyarbakir",
    "düzce", "duzce", "edirne", "elazığ", "elazig", "erzincan", "erzurum",
    "eskişehir", "eskisehir", "gaziantep", "giresun", "gümüşhane", "gumushane",
    "hakkari", "hatay", "ığdır", "igdir", "ısparta", "isparta", "istanbul", "izmir",
    "kahramanmaraş", "kahramanmaras", "karabük", "karabuk", "karaman", "kars",
    "kastamonu", "kayseri", "kırıkkale", "kirikkale", "kırklareli", "kirklareli",
    "kırşehir", "kirsehir", "kilis", "kocaeli", "konya", "kütahya", "kutahya",
    "malatya", "manisa", "mardin", "mersin", "muğla", "mugla", "muş", "mus",
    "nevşehir", "nevsehir", "niğde", "nigde", "ordu", "osmaniye", "rize",
    "sakarya", "samsun", "siirt", "sinop", "sivas", "şanlıurfa", "sanliurfa",
    "şırnak", "sirnak", "tekirdağ", "tekirdag", "tokat", "trabzon", "tunceli",
    "uşak", "usak", "van", "yalova", "yozgat", "zonguldak",
}


def is_representative_team(club_name: Optional[str]) -> bool:
    """
    Milli Takım / İl Karması / Bölge Karması ve SEM-ANALİG müsabakalarındaki
    tekil il adı ('Ankara', 'İzmir' vb.) gibi geçici temsili takımları ayırır.
    Not: 'FERDİ' geçişleri kullanıcı kuralı gereği geçerli kulüp değişimi sayılır.
    """
    if not club_name:
        return False
    norm = club_name.strip().replace("\u0307", "").replace("İ", "i").replace("I", "ı").lower()
    if norm in ("türkiye", "turkiye", "milli takim", "milli takım", "karma"):
        return True
    if norm in _BARE_PROVINCE_TEAMS:
        return True
    return bool(_REPRESENTATIVE_TEAM_RE.search(norm))


def _is_eligible_athlete(athlete: Optional[Sporcu]) -> bool:
    """Maskeli sporcu ve bayrak takımı kayıtlarını güncelleme dışında tutar."""
    if not athlete:
        return False
    name = (athlete.sporcu_adi or "").strip()
    if not name or name.startswith("Maskeli sporcu"):
        return False
    if (athlete.cinsiyet or "").strip().lower() in ("takım", "takim"):
        return False
    if "(tk)" in name.lower():
        return False
    return True


def _append_audit_log(payload: Dict[str, Any]) -> None:
    """Kulüp değişikliklerini denetim amacıyla JSONL dosyasına yazar."""
    try:
        _LOG_DIR.mkdir(parents=True, exist_ok=True)
        with _CLUB_CHANGES_LOG.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception as exc:
        logger.warning(f"Kulüp değişiklik logu yazılamadı: {exc}")


def _upsert_club_history(
    athlete: Sporcu,
    club: Kulup,
    event_date: str,
    make_active: bool,
) -> SporcuKulupTarihce:
    """(sporcu, kulup) için SporcuKulupTarihce kaydını oluşturur veya günceller."""
    race_count = YarisSonucu.objects.filter(sporcu=athlete, kulup=club).count()
    th = SporcuKulupTarihce.objects.filter(sporcu=athlete, kulup=club).first()

    if th:
        update_fields = []
        if event_date:
            if not th.ilk_yaris_tarihi or event_date < th.ilk_yaris_tarihi:
                th.ilk_yaris_tarihi = event_date
                update_fields.append("ilk_yaris_tarihi")
            if not th.son_yaris_tarihi or event_date > th.son_yaris_tarihi:
                th.son_yaris_tarihi = event_date
                update_fields.append("son_yaris_tarihi")
        if th.toplam_yaris_sayisi != race_count:
            th.toplam_yaris_sayisi = race_count
            update_fields.append("toplam_yaris_sayisi")
        if make_active and th.aktif_kulup_mu != 1:
            th.aktif_kulup_mu = 1
            update_fields.append("aktif_kulup_mu")
        if update_fields:
            th.save(update_fields=update_fields)
        return th

    max_order = (
        SporcuKulupTarihce.objects.filter(sporcu=athlete).aggregate(m=Max("donem_sirasi")).get("m") or 0
    )
    return SporcuKulupTarihce.objects.create(
        sporcu=athlete,
        kulup=club,
        ilk_yaris_tarihi=event_date or None,
        son_yaris_tarihi=event_date or None,
        toplam_yaris_sayisi=race_count,
        donem_sirasi=max_order + 1,
        aktif_kulup_mu=1 if make_active else 0,
    )


def sync_event_athlete_clubs(
    event: Optional[Event],
    athlete_ids: Iterable[int],
) -> Dict[str, int]:
    """
    Bir müsabakada (event) işlenen sporcuların kulüp tutarlılığını kontrol eder ve
    uygun olanların `sporcu_kulup_tarihce` ile `sporcular.birincil_kulup` bilgilerini günceller.

    Kurallar:
    1. Hem Start Listesi hem Sonuç Listesi satırları üzerinden çalışır.
    2. Maskeli sporcu ve Takım/Bayrak kayıtları atlanır.
    3. Okul Sporları (`okul_mu == 1`) kulüpleri tarihçeye `aktif_kulup_mu=0` olarak işlenir,
       resmi kulübü (`birincil_kulup`) asla ezmez.
    4. Milli Takım / İl Karması gibi temsili takımlar kulüp devri yapmaz.
    5. `FERDİ` geçişleri geçerli kulüp değişikliği olarak kabul edilir.
    6. Yarış (müsabaka) bazlı tutarlılık kontrolü: Sporcunun o müsabakadaki tüm
       okul-dışı yarışlarında aynı kulüp varsa geçiş onaylanır; aynı müsabaka içinde
       farklı/çelişkili kulüpler veya kulübü boş satır varsa güncelleme yapılmaz.
    7. Kronolojik koruma: Yeni müsabaka tarihi, mevcut aktif kulübün `son_yaris_tarihi`
       değerinden eskiyse aktif kulüp geri döndürülmez (yalnızca tarihçe satırı işlenir).
    """
    stats = {
        "checked": 0,
        "club_changed": 0,
        "history_updated": 0,
        "skipped_conflict": 0,
        "skipped_older": 0,
    }
    if not event:
        return stats

    unique_ids: Set[int] = {int(aid) for aid in athlete_ids if aid}
    if not unique_ids:
        return stats

    event_date = (event.yaris_tarihi_baslangic or "").strip()
    athletes = (
        Sporcu.objects.filter(id__in=unique_ids)
        .select_related("birincil_kulup")
    )

    for athlete in athletes:
        if not _is_eligible_athlete(athlete):
            continue
        stats["checked"] += 1

        event_rows = list(
            YarisSonucu.objects.filter(event=event, sporcu=athlete)
            .select_related("kulup")
        )
        if not event_rows:
            continue

        # 1. Okul kulüplerini tarihçeye pasif (aktif_kulup_mu=0) olarak işle
        school_clubs: Dict[int, Kulup] = {}
        non_school_rows = []
        for row in event_rows:
            if row.kulup and row.kulup.okul_mu == 1:
                school_clubs[row.kulup_id] = row.kulup
            else:
                non_school_rows.append(row)

        for s_club in school_clubs.values():
            th_school = _upsert_club_history(athlete, s_club, event_date, make_active=False)
            YarisSonucu.objects.filter(event=event, sporcu=athlete, kulup=s_club).update(
                sporcu_kulup_tarihce=th_school
            )
            stats["history_updated"] += 1

        if not non_school_rows:
            continue

        # 2. Müsabaka içi tutarlılık kontrolü (tüm okul-dışı satırlarda tek ve geçerli kulüp olmalı)
        if any(r.kulup_id is None for r in non_school_rows):
            stats["skipped_conflict"] += 1
            continue

        distinct_clubs: Dict[int, Kulup] = {
            r.kulup_id: r.kulup for r in non_school_rows if r.kulup is not None
        }
        if len(distinct_clubs) != 1:
            stats["skipped_conflict"] += 1
            logger.info(
                f"Kulüp tutarsızlığı nedeniyle atlandı: sporcu={athlete.id} ({athlete.sporcu_adi}), "
                f"event={event.id}, kulüpler={[c.kulup_adi for c in distinct_clubs.values()]}"
            )
            continue

        target_club = next(iter(distinct_clubs.values()))
        if is_representative_team(target_club.kulup_adi):
            continue

        # 3. Mevcut aktif resmi kulüp ve kronoloji kontrolü
        current_active = (
            SporcuKulupTarihce.objects.filter(
                sporcu=athlete, kulup__okul_mu=0, aktif_kulup_mu=1
            )
            .select_related("kulup")
            .order_by("-son_yaris_tarihi", "-id")
            .first()
        )
        if not current_active:
            current_active = (
                SporcuKulupTarihce.objects.filter(sporcu=athlete, kulup__okul_mu=0)
                .select_related("kulup")
                .order_by("-son_yaris_tarihi", "-id")
                .first()
            )

        current_last_date = (current_active.son_yaris_tarihi or "").strip() if current_active else ""
        old_club = current_active.kulup if current_active else athlete.birincil_kulup

        # Tarihçe yoksa ilk kez aktif kulüp olarak atanabilir; ancak mevcut birincil_kulup
        # ve daha yeni bir son_yaris_tarihi varsa eski tarihli yarışla geriye döndürülmez.
        if current_active is None:
            athlete_last_date = (athlete.son_yaris_tarihi or "").strip()
            if (
                athlete.birincil_kulup_id
                and athlete.birincil_kulup_id != target_club.id
                and event_date
                and athlete_last_date
                and event_date < athlete_last_date
            ):
                can_activate = False
            else:
                can_activate = True
        elif current_active.kulup_id == target_club.id:
            can_activate = True
        elif not event_date:
            can_activate = False
        elif not current_last_date or event_date >= current_last_date:
            can_activate = True
        else:
            can_activate = False

        if can_activate and (not current_active or current_active.kulup_id != target_club.id):
            SporcuKulupTarihce.objects.filter(
                sporcu=athlete, kulup__okul_mu=0, aktif_kulup_mu=1
            ).exclude(kulup=target_club).update(aktif_kulup_mu=0)

        th_target = _upsert_club_history(athlete, target_club, event_date, make_active=can_activate)
        YarisSonucu.objects.filter(event=event, sporcu=athlete, kulup=target_club).update(
            sporcu_kulup_tarihce=th_target
        )
        stats["history_updated"] += 1

        if not can_activate:
            stats["skipped_older"] += 1
            continue

        if athlete.birincil_kulup_id != target_club.id:
            old_club_id = old_club.id if old_club else None
            old_club_name = old_club.kulup_adi if old_club else None
            athlete.birincil_kulup = target_club
            athlete.save(update_fields=["birincil_kulup"])
            stats["club_changed"] += 1

            _append_audit_log({
                "ts": timezone.now().isoformat(),
                "athlete_id": athlete.id,
                "athlete_name": athlete.sporcu_adi,
                "old_club_id": old_club_id,
                "old_club_name": old_club_name,
                "new_club_id": target_club.id,
                "new_club_name": target_club.kulup_adi,
                "event_id": event.id,
                "event_name": event.musabaka_adi,
                "event_date": event_date,
                "event_race_count": len(non_school_rows),
            })

    return stats
