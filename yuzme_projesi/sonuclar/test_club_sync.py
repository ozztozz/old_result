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


def test_get_or_resolve_canonical_club_never_creates_all_caps_and_matches_existing():
    from sonuclar.live_helpers import get_or_resolve_canonical_club
    from sonuclar.models import Kulup
    from sonuclar.sqlite_tr import format_club_display_name

    # 1. Doğrudan format_club_display_name kontrolleri
    assert format_club_display_name("TRABZONSPOR YÜZME KULÜBÜ DERNEĞİ") == "Trabzonspor Yüzme Kulübü Derneği"
    assert format_club_display_name("12 HAZİRAN ANADOLU LİSESİ") == "12 Haziran Anadolu Lisesi"
    assert format_club_display_name("AMASYA LISESI") == "Amasya Lisesi"
    assert format_club_display_name("IST. FMV IŞIK SPOR KULÜBÜ") == "İst. FMV Işık Spor Kulübü"
    assert format_club_display_name("ISPARTA YÜZME İHTİSAS") == "Isparta Yüzme İhtisas"
    assert format_club_display_name("ANKARA GSİM") == "Ankara GSİM"
    assert format_club_display_name("FB") == "FB"
    assert format_club_display_name("TDİ") == "TDİ"
    assert format_club_display_name("*e i*su *E*") == "*e i*su *E*"

    # 2. Mevcut Title Case kulübe BÜYÜK harf geldiğinde yeni açmadan eşleşmeli
    existing = Kulup.objects.create(kulup_adi="Denizli Büyükşehir Belediyespor Kulübü", il="Denizli", okul_mu=0)
    matched, created = get_or_resolve_canonical_club("DENİZLİ BÜYÜKŞEHİR BELEDİYESİ S.K.", il="Denizli")
    assert created is False
    assert matched.id == existing.id

    # 3. Yeni açılan okul/kulüp kayıtları Title Case olmalı, kısaltmalar korunmalı
    new_school, cr_sch = get_or_resolve_canonical_club("12 HAZİRAN ANADOLU LİSESİ", is_school=True, il="Amasya")
    assert cr_sch is True
    assert new_school.kulup_adi == "12 Haziran Anadolu Lisesi"

    new_club, cr_cl = get_or_resolve_canonical_club("TED ANKARA KOLEJİ S.K.", il="Ankara")
    assert cr_cl is True
    assert new_club.kulup_adi == "TED Ankara Koleji Spor Kulübü"

    new_gsim, cr_gs = get_or_resolve_canonical_club("ANKARA GSİM", il="Ankara")
    assert cr_gs is True
    assert new_gsim.kulup_adi == "Ankara GSİM"

    new_ferdi, cr_fr = get_or_resolve_canonical_club("", il="Ankara")
    assert cr_fr is True
    assert new_ferdi.kulup_adi == "Ferdi"
    assert new_ferdi.il is None

    # Mevcut 'Ferdi' varken 'FERDİ' veya 'FERDI' gelirse yeni açmamalı
    again_ferdi, cr_fr2 = get_or_resolve_canonical_club("FERDİ", il="İstanbul")
    assert cr_fr2 is False
    assert again_ferdi.id == new_ferdi.id

    # 4. 1.2.3.c il eki/kısaltması eşleştirmesi ('İst. Enka', 'Enka Spor - İstanbul')
    enka = Kulup.objects.create(kulup_adi="ENKA Spor Kulübü", il="İstanbul", okul_mu=0)
    m_ist_enka, cr_ie = get_or_resolve_canonical_club("İst. Enka", il="Samsun")
    assert cr_ie is False
    assert m_ist_enka.id == enka.id

    m_sep_enka, cr_se = get_or_resolve_canonical_club("Enka Spor - İstanbul", il="İstanbul")
    assert cr_se is False
    assert m_sep_enka.id == enka.id

    # İl kurumu veya resmi il unvanlı jenerik kulüpler yanlışlıkla kırpılmamalı
    adana_yz, cr_ay = get_or_resolve_canonical_club("Adana Yüzme Spor Kulübü", il="Adana")
    assert cr_ay is True
    assert adana_yz.kulup_adi == "Adana Yüzme Spor Kulübü"

    # 5. 1.2.3.d noktalı/noktasız kısaltma eşleştirmesi (V.A.M.O.S. <-> Vamos, K.K.T.C. <-> KKTC, U.A.E)
    from sonuclar.sqlite_tr import safe_club_stem
    from sonuclar.live_helpers import clean_and_expand_club_name

    assert safe_club_stem("V.A.M.O.S.") == "vamos"
    assert safe_club_stem("K.K.T.C.") == "kktc"
    assert clean_and_expand_club_name("V.A.M.O.S.") == "Vamos"
    assert clean_and_expand_club_name("U.A.E") == "UAE"
    assert clean_and_expand_club_name("Trabzon Yeşilovaspor Köyü G.S. Kulübü") == "Trabzon Yeşilovaspor Köyü Gençlik Spor Kulübü"

    vamos = Kulup.objects.create(kulup_adi="Vamos", okul_mu=0)
    m_vamos, cr_vm = get_or_resolve_canonical_club("V.A.M.O.S.")
    assert cr_vm is False
    assert m_vamos.id == vamos.id

    # 6. 1.2.5 maskeli veya kırık harfli kulüp adları yeni kulüp açmamalı ('Ferdi'ye yönlenmeli)
    from sonuclar.live_helpers import _is_masked_or_invalid_club

    assert _is_masked_or_invalid_club("*e i*su *E*") is True
    assert _is_masked_or_invalid_club("t *") is True
    assert _is_masked_or_invalid_club("s y") is True
    assert _is_masked_or_invalid_club("*") is True
    assert _is_masked_or_invalid_club("FB") is False

    for bad_club in ("*e i*su *E*", "t *", "* ky", "s y", "*"):
        m_bad, cr_bad = get_or_resolve_canonical_club(bad_club, il="Samsun")
        assert cr_bad is False
        assert m_bad.id == new_ferdi.id

    # 7. Maskeli sporcu eşleştirmesi (OCR bölünmüş token, maskeli kulüp daraltma, DB maske yeniden kullanımı)
    from sonuclar.live_helpers import _masked_token_overlap
    from sonuclar.athlete_matcher import match_masked_athlete_exact
    from sonuclar.models import Sporcu

    assert _masked_token_overlap("Şaan *l *a*da", "Ş*an *l *a*da") >= 2
    assert _masked_token_overlap("Şaan *l *a*da", "Şban *l *a*da") == 0

    sp_real_1 = Sporcu.objects.create(
        sporcu_adi="Deniz Yılmaz",
        dogum_yili=2013,
        cinsiyet="ERKEK",
        birincil_kulup=vamos,
    )
    other_club = Kulup.objects.create(kulup_adi="Atlas Yüzme Kulübü", okul_mu=0)
    Sporcu.objects.create(
        sporcu_adi="Deniz Yılmaz",
        dogum_yili=2013,
        cinsiyet="ERKEK",
        birincil_kulup=other_club,
    )
    # Maskeli kulüp adı ('*am*s') ile iki aday arasından doğru adayı seçebilmeli
    res_m = match_masked_athlete_exact("De*iz Yıl**z", birth_year=2013, gender="ERKEK", club="*am*s")
    assert res_m["bulunan_id"] == sp_real_1.id

    # OCR birleşik/bölünmüş token (len(m_tokens) == len(c_tokens) + 1)
    sp_split = Sporcu.objects.create(
        sporcu_adi="Şaban Aladağ",
        dogum_yili=2014,
        cinsiyet="ERKEK",
        birincil_kulup=vamos,
    )
    res_split = match_masked_athlete_exact("Şa*an *la da*", birth_year=2014, gender="ERKEK", club="Vamos")
    assert res_split["bulunan_id"] == sp_split.id




