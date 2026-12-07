# -*- coding: utf-8 -*-
import os
import sys
import tempfile
from pathlib import Path

import django
from django.db import connection

PROJECT_DIR = Path(__file__).resolve().parents[1]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "yuzme_projesi.settings")

import pytest
from django.conf import settings


@pytest.fixture(scope="module", autouse=True)
def isolated_test_db():
    """Production DB'ye dokunmadan geçici bir SQLite test veritabanı kurar."""
    tmp_db = tempfile.NamedTemporaryFile(suffix=".sqlite3", delete=False)
    tmp_db.close()

    if not django.apps.apps.ready:
        django.setup()

    orig_name = settings.DATABASES["default"]["NAME"]
    settings.DATABASES["default"]["NAME"] = tmp_db.name
    connection.close()
    connection.settings_dict["NAME"] = tmp_db.name

    from sonuclar.models import (
        CanliYaris,
        CanliYarisDosya,
        Event,
        Kulup,
        Sporcu,
        SporcuKulupTarihce,
        TyfBelge,
        YarisSonucu,
    )

    unmanaged = [Kulup, Sporcu, Event, SporcuKulupTarihce, CanliYaris, CanliYarisDosya, YarisSonucu, TyfBelge]
    with connection.schema_editor() as schema_editor:
        for model in unmanaged:
            was_managed = model._meta.managed
            model._meta.managed = True
            schema_editor.create_model(model)
            model._meta.managed = was_managed

    yield

    connection.close()
    settings.DATABASES["default"]["NAME"] = orig_name
    connection.settings_dict["NAME"] = orig_name
    try:
        os.unlink(tmp_db.name)
    except OSError:
        pass


@pytest.fixture(autouse=True)
def clean_tables():
    yield
    with connection.cursor() as cur:
        cur.execute("DELETE FROM yaris_sonuclari;")
        cur.execute("DELETE FROM sporcu_kulup_tarihce;")
        cur.execute("DELETE FROM events;")
        cur.execute("DELETE FROM sporcular;")
        cur.execute("DELETE FROM kulupler;")


def test_consistent_startlist_updates_club_and_history():
    from sonuclar.club_sync import sync_event_athlete_clubs
    from sonuclar.models import Event, Kulup, Sporcu, SporcuKulupTarihce, YarisSonucu

    c_old = Kulup.objects.create(kulup_adi="Eski Spor Kulübü", okul_mu=0)
    c_new = Kulup.objects.create(kulup_adi="Yeni Spor Kulübü", okul_mu=0)
    sp = Sporcu.objects.create(
        sporcu_adi="Ahmet YILMAZ",
        dogum_yili=2012,
        cinsiyet="Erkek",
        birincil_kulup=c_old,
    )
    SporcuKulupTarihce.objects.create(
        sporcu=sp,
        kulup=c_old,
        ilk_yaris_tarihi="2026-01-10",
        son_yaris_tarihi="2026-03-15",
        toplam_yaris_sayisi=4,
        donem_sirasi=1,
        aktif_kulup_mu=1,
    )
    ev = Event.objects.create(
        musabaka_adi="İlkbahar Start Listesi",
        yaris_tarihi_baslangic="2026-05-01",
    )
    YarisSonucu.objects.create(
        event=ev, sporcu=sp, kulup=c_new, mesafe=50, stil="Serbest",
        derece="Bekleniyor", kaynak_turu="CANLI_START_LISTESI",
    )
    YarisSonucu.objects.create(
        event=ev, sporcu=sp, kulup=c_new, mesafe=100, stil="Serbest",
        derece="Bekleniyor", kaynak_turu="CANLI_START_LISTESI",
    )

    stats = sync_event_athlete_clubs(ev, [sp.id])
    sp.refresh_from_db()

    assert stats["club_changed"] == 1
    assert sp.birincil_kulup_id == c_new.id
    assert sp.aktif_kulup().id == c_new.id
    assert SporcuKulupTarihce.objects.get(sporcu=sp, kulup=c_old).aktif_kulup_mu == 0
    th_new = SporcuKulupTarihce.objects.get(sporcu=sp, kulup=c_new)
    assert th_new.aktif_kulup_mu == 1
    assert th_new.toplam_yaris_sayisi == 2


def test_conflicting_clubs_in_same_event_blocks_update():
    from sonuclar.club_sync import sync_event_athlete_clubs
    from sonuclar.models import Event, Kulup, Sporcu, SporcuKulupTarihce, YarisSonucu

    c_old = Kulup.objects.create(kulup_adi="Mevcut Kulüp", okul_mu=0)
    c_new = Kulup.objects.create(kulup_adi="Aday Kulüp", okul_mu=0)
    sp = Sporcu.objects.create(
        sporcu_adi="Zeynep KAYA", dogum_yili=2013, cinsiyet="Kadın", birincil_kulup=c_old
    )
    SporcuKulupTarihce.objects.create(
        sporcu=sp, kulup=c_old, son_yaris_tarihi="2026-03-01", donem_sirasi=1, aktif_kulup_mu=1
    )
    ev = Event.objects.create(musabaka_adi="Çelişkili Yarış", yaris_tarihi_baslangic="2026-06-01")
    YarisSonucu.objects.create(event=ev, sporcu=sp, kulup=c_new, mesafe=50, stil="Serbest")
    YarisSonucu.objects.create(event=ev, sporcu=sp, kulup=c_old, mesafe=100, stil="Serbest")

    stats = sync_event_athlete_clubs(ev, [sp.id])
    sp.refresh_from_db()

    assert stats["skipped_conflict"] == 1
    assert stats["club_changed"] == 0
    assert sp.birincil_kulup_id == c_old.id


def test_ferdi_transition_is_allowed_and_school_does_not_override():
    from sonuclar.club_sync import sync_event_athlete_clubs
    from sonuclar.models import Event, Kulup, Sporcu, SporcuKulupTarihce, YarisSonucu

    c_club = Kulup.objects.create(kulup_adi="Deniz Spor Kulübü", okul_mu=0)
    c_school = Kulup.objects.create(kulup_adi="Atatürk Anadolu Lisesi", okul_mu=1)
    c_ferdi = Kulup.objects.create(kulup_adi="FERDİ", okul_mu=0)
    sp = Sporcu.objects.create(
        sporcu_adi="Can DEMİR", dogum_yili=2011, cinsiyet="Erkek", birincil_kulup=c_club
    )
    SporcuKulupTarihce.objects.create(
        sporcu=sp, kulup=c_club, son_yaris_tarihi="2026-02-01", donem_sirasi=1, aktif_kulup_mu=1
    )

    # 1. Okul yarışı resmi kulübü ezmemeli
    ev_school = Event.objects.create(musabaka_adi="Okul Sporları", yaris_tarihi_baslangic="2026-04-01")
    YarisSonucu.objects.create(event=ev_school, sporcu=sp, kulup=c_school, mesafe=50, stil="Sırtüstü")
    sync_event_athlete_clubs(ev_school, [sp.id])
    sp.refresh_from_db()
    assert sp.birincil_kulup_id == c_club.id
    assert sp.okul() == "Atatürk Anadolu Lisesi"

    # 2. FERDİ geçişi resmi kulübü devralmalı
    ev_ferdi = Event.objects.create(musabaka_adi="Yaz Şampiyonası", yaris_tarihi_baslangic="2026-07-01")
    YarisSonucu.objects.create(event=ev_ferdi, sporcu=sp, kulup=c_ferdi, mesafe=100, stil="Serbest")
    stats = sync_event_athlete_clubs(ev_ferdi, [sp.id])
    sp.refresh_from_db()
    assert stats["club_changed"] == 1
    assert sp.birincil_kulup_id == c_ferdi.id
    assert sp.aktif_kulup().id == c_ferdi.id


def test_older_event_does_not_revert_active_club():
    from sonuclar.club_sync import sync_event_athlete_clubs
    from sonuclar.models import Event, Kulup, Sporcu, SporcuKulupTarihce, YarisSonucu

    c_old = Kulup.objects.create(kulup_adi="Eski Kulüp", okul_mu=0)
    c_new = Kulup.objects.create(kulup_adi="Güncel Kulüp", okul_mu=0)
    sp = Sporcu.objects.create(
        sporcu_adi="Elif ÇELİK", dogum_yili=2014, cinsiyet="Kadın", birincil_kulup=c_new
    )
    SporcuKulupTarihce.objects.create(
        sporcu=sp, kulup=c_new, son_yaris_tarihi="2026-08-01", donem_sirasi=1, aktif_kulup_mu=1
    )

    ev_past = Event.objects.create(musabaka_adi="Geçmiş Yarış", yaris_tarihi_baslangic="2025-11-10")
    YarisSonucu.objects.create(event=ev_past, sporcu=sp, kulup=c_old, mesafe=50, stil="Kelebek")
    stats = sync_event_athlete_clubs(ev_past, [sp.id])
    sp.refresh_from_db()

    assert stats["skipped_older"] == 1
    assert stats["club_changed"] == 0
    assert sp.birincil_kulup_id == c_new.id
    assert SporcuKulupTarihce.objects.get(sporcu=sp, kulup=c_old).aktif_kulup_mu == 0


def test_representative_team_and_masked_athlete_ignored():
    from sonuclar.club_sync import sync_event_athlete_clubs
    from sonuclar.models import Event, Kulup, Sporcu, SporcuKulupTarihce, YarisSonucu

    c_club = Kulup.objects.create(kulup_adi="Yüzme İhtisas S.K.", okul_mu=0)
    c_nat = Kulup.objects.create(kulup_adi="MİLLİ TAKIM", okul_mu=0)
    sp = Sporcu.objects.create(
        sporcu_adi="Mert ARSLAN", dogum_yili=2010, cinsiyet="Erkek", birincil_kulup=c_club
    )
    SporcuKulupTarihce.objects.create(
        sporcu=sp, kulup=c_club, son_yaris_tarihi="2026-01-01", donem_sirasi=1, aktif_kulup_mu=1
    )
    sp_masked = Sporcu.objects.create(
        sporcu_adi="Maskeli sporcu (M*** A***)", dogum_yili=2010, cinsiyet="Erkek", birincil_kulup=c_club
    )

    ev = Event.objects.create(musabaka_adi="Uluslararası Yarış", yaris_tarihi_baslangic="2026-09-01")
    YarisSonucu.objects.create(event=ev, sporcu=sp, kulup=c_nat, mesafe=200, stil="Karışık")
    YarisSonucu.objects.create(event=ev, sporcu=sp_masked, kulup=c_nat, mesafe=200, stil="Karışık")

    stats = sync_event_athlete_clubs(ev, [sp.id, sp_masked.id])
    sp.refresh_from_db()

    assert stats["checked"] == 1
    assert stats["club_changed"] == 0
    assert sp.birincil_kulup_id == c_club.id


def test_bare_province_team_does_not_override_real_club():
    from sonuclar.club_sync import sync_event_athlete_clubs
    from sonuclar.models import Event, Kulup, Sporcu, SporcuKulupTarihce, YarisSonucu

    c_club = Kulup.objects.create(kulup_adi="Ankara Gordion Spor Kulübü", okul_mu=0)
    c_prov = Kulup.objects.create(kulup_adi="Ankara", okul_mu=0)
    sp = Sporcu.objects.create(
        sporcu_adi="Defne YILMAZ", dogum_yili=2012, cinsiyet="Kadın", birincil_kulup=c_club
    )
    SporcuKulupTarihce.objects.create(
        sporcu=sp, kulup=c_club, son_yaris_tarihi="2026-05-01", donem_sirasi=1, aktif_kulup_mu=1
    )

    ev_sem = Event.objects.create(
        musabaka_adi="SPORCU EĞİTİM MERKEZLERİ TÜRKİYE FİNALİ",
        yaris_tarihi_baslangic="2026-07-28",
    )
    YarisSonucu.objects.create(event=ev_sem, sporcu=sp, kulup=c_prov, mesafe=100, stil="Serbest")

    stats = sync_event_athlete_clubs(ev_sem, [sp.id])
    sp.refresh_from_db()

    assert stats["club_changed"] == 0
    assert sp.birincil_kulup_id == c_club.id
    assert sp.aktif_kulup().id == c_club.id
