"""Faz 1 - Adım 1.2.6.a (ÖNCELİKLİ): Kulüp adlarında yarış skoru / derece kayması olan kayıtların kurtarılması.

Kapsam (232 kulüp / 293 yaris_sonuclari satırı):
- Alt Tip A1 (67 kulüp / 74 sonuç — 2005-temmuz): Kulüp adına yapışan gerçek derece (ör. 'ÜYÜK ADA DENİZ KLÜB03:11,23')
  yaris_sonuclari.derece alanındaki yanlış baraj süresinin ('2:38.00') yerine kurtarılır; baraj süresi 'baraj' alanına,
  varsa satır sonu puanı 'puan' alanına yazılır; kesik kulüp adları ve 3 kaymış sporcu soyadı düzeltilir.
- Alt Tip A2 (34 kulüp / 65 sonuç — ör. '2:08.94 614 Q', '2:40.78 586 A', '1:45.20'):
  Sporcu sütununa kulüp adı, kulüp sütununa derece+puan kaymış satırlarda ham_satir üzerinden gerçek sporcu
  (mevcut sporcularla eşleştirilerek, yoksa oluşturularak) ve gerçek kulüp kurtarılır.
- Alt Tip A3 (~68 sonuç — ör. 'Ted Mersin Koleji 1:01.369, 9, 00', 'Bafra ... 13:11.27 286'):
  ham_satir sonundaki ara geçişlerin toplamı kulüp içine gömülü bitiş derecesini doğruladığında
  (ilk 50m/100m geçişin derece yazılması veya 'l'->'1' OCR hatasıyla '3:11.27'nin '13:11.27' olması)
  gerçek bitiş derecesi, mesafe ve varsa puan kurtarılır; kulüp gerçek kulübe bağlanır.
- Alt Tip A4 (~86 sonuç — ör. 'Istanbul Itu GelistirmeVakfi Okullari2:48.82lut416'):
  yaris_sonuclari.derece doğru olup kulüp adına derece + FINA puanı yapışmış satırlarda
  kulüp gerçek kulübe bağlanır ve puan boşsa yapışık puan kurtarılır.

Varsayılan mod --dry-run (salt-okunur): veritabanını değiştirmez, ayrıntılı CSV raporları üretir.
"""
import argparse
import csv
import re
import sqlite3
from pathlib import Path

from faz1_adim1_2_1_gurultu_noktalama import merge_club

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "yuzme_work.db"
REPORT_DIR = BASE_DIR / "raporlar"

# Skor kayması olmayan ama sayı/iki nokta içeren ve 1.2.6.b'de ayrıca ele alınacak kulüp ID'leri
EXCLUDE_NON_SCORE_SHIFT_IDS = {
    11781, 11787, 11788,  # MTS baraj başlık metinleri
    26109, 26110, 26111, 26112, 26113, 26114, 26115, 26176,  # 1.00..8.00 bayrak sıra/puan
    26275,  # 1.064 istatistik PDF sayısı
}

A2_CLUB_IDS = {
    14731, 14743, 14744, 14745, 14754,
    16260, 16261, 16616, 16617, 16620, 16623, 16624, 16625,
    16641, 16642, 16643, 16645, 16648, 16649, 16675, 16687, 16692, 16713,
    23284, 23572, 23589, 23591, 23593, 23628, 23679,
    25813, 25814, 25815, 25816,
}

FOLD = str.maketrans("İIĞÜŞÖÇığüşöç", "iigusocigusoc")


def fold_norm(s: str) -> str:
    if not s:
        return ""
    s = s.replace("Ue", "Ü").replace("Oe", "Ö").replace("ue", "ü").replace("oe", "ö")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", s.translate(FOLD).lower())).strip()


def time_str_to_sec(t_str: str) -> float:
    t = t_str.strip().replace(",", ".")
    if ":" in t:
        parts = t.split(":")
        return round(int(parts[0]) * 60 + float(parts[1]), 2)
    return round(float(t), 2)


def sec_to_time_str(sec: float) -> str:
    sec = round(sec, 2)
    if sec >= 60.0:
        m = int(sec // 60)
        rem = sec - m * 60
        return f"{m}:{rem:05.2f}"
    return f"{sec:.2f}"


def normalize_raw_time(t_str: str) -> tuple[str, float]:
    sec = time_str_to_sec(t_str)
    return sec_to_time_str(sec), sec


# A3 & A4 bozuk kulüp öneklerinden temiz kulüp adına kesin eşleme tablosu
OCR_CLUB_PREFIX_RULES = [
    ("orta doguteknik universite", "Orta Doğu Teknik Üniversitesi Spor Kulübü"),
    ("sehi tmustafa erdalortaokul", "Şehit Mustafa Erdal Ortaokulu"),
    ("sehi tmustafaerdalortaoku", "Şehit Mustafa Erdal Ortaokulu"),
    ("ogretmenabdullahi lkokulu", "Öğretmen Abdullah İlkokulu"),
    ("istanbul itu gelistirmevakfi okullari", "İTÜ Geliştirme Vakfı Okulları Spor Kulübü"),
    ("istanbul itugelistirme vakfiokullari", "İTÜ Geliştirme Vakfı Okulları Spor Kulübü"),
    ("istanbul it gelistirmevakfi okullari", "İTÜ Geliştirme Vakfı Okulları Spor Kulübü"),
    ("istanbul ito gelistirmevakfi okullari", "İTÜ Geliştirme Vakfı Okulları Spor Kulübü"),
    ("itu gelistirmevakfi okullari", "İTÜ Geliştirme Vakfı Okulları Spor Kulübü"),
    ("itu gelistirme vakfi okullari", "İTÜ Geliştirme Vakfı Okulları Spor Kulübü"),
    ("ozel dr natuk birkan ilkokulu", "Özel Dr. Natuk Birkan İlkokulu"),
    ("ozel anabilim egitim", "Özel Anabilim Eğitim Kurumları"),
    ("ozel kocaeli simya ort", "Özel Kocaeli Simya Ortaokulu"),
    ("baise gazioglu bosut ortaokulu", "Baise Gazioğlu Bosut Ortaokulu"),
    ("yazir sehit osman kucukdillan", "Yazır Şehit Osman Küçükdillan İlkokulu"),
    ("bilecik genclik ve spor kulubu dernegi", "Bilecik Gençlik Ve Spor Kulübü"),
    ("feyziye mektepleri vakfi isik okullari", "Feyziye Mektepleri Vakfı Işık Okulları Spor Kulübü"),
    ("feyziye mekteplerivakfiisik okullari", "Feyziye Mektepleri Vakfı Işık Okulları Spor Kulübü"),
    ("ozel balgat ugur ilkokulu", "Özel Balgat Uğur İlkokulu/Ortaokulu/Anadolu Lisesi"),
    ("heybeliadasu sporlarispo", "Heybeliada Su Sporları Kulübü Spor Derneği"),
    ("heybeliada su sporlarispo", "Heybeliada Su Sporları Kulübü Spor Derneği"),
    ("dinamik nesillerakademis", "Dinamik Nesiller Akademisi Spor Kulübü"),
    ("burak sezginyuzme spor", "Burak Sezgin Yüzme Kulübü Derneği"),
    ("istek ozel semiha saki", "İstek Özel Semiha Şakir Anadolu Lisesi"),
    ("ozel gaziemir modern bilimler", "Özel Gaziemir Modern Bilimler Akademisi Fen Lisesi"),
    ("ted mersin kolejispor kuli", "Ted Mersin Koleji Spor Kulübü"),
    ("ted mersin koleji", "Ted Mersin Koleji"),
    ("modern bilimler akademisi", "Modern Bilimler Akademisi"),
    ("ted trabzon ozel anadolu lise", "Ted Trabzon Özel Anadolu Lisesi"),
    ("istek kemalataturk okullari", "İSTEK Özel Kemal Atatürk Anadolu Lisesi"),
    ("ozel alpaslankoleji anado", "Özel Alpaslan Koleji Anadolu Lisesi"),
    ("ozel kayseri fen bilim", "Özel Kayseri Fen Bilimleri Anadolu Lisesi"),
    ("cekmekoy sinav koleji", "Çekmeköy Sınav Koleji"),
    ("trabzon ozel sinav ko", "Trabzon Özel Sınav Koleji Anadolu Lisesi"),
    ("bahcesehir koleji atakum", "Bahçeşehir Koleji Atakum Kampüsü"),
    ("ozel tarabyaanadolu lise", "Özel Tarabya Anadolu Lisesi"),
    ("nesibe aydin yildizlar", "Nesibe Aydın Yıldızlar Kampüsü"),
    ("nesibe aydin okullari", "Nesibe Aydın Okulları"),
    ("qzel denizli bahcelievle", "Özel Denizli Bahçelievler Uğur Okulları"),
    ("ozel rota anadolu lis", "Özel Rota Anadolu Lisesi"),
    ("kktc turk maarif koleji", "KKTC Türk Maarif Koleji"),
    ("istanbul erkek lisesi", "İstanbul Erkek Lisesi"),
    ("ozel deger koleji fen lisesi", "Özel Değer Koleji Fen Lisesi"),
    ("van ataturk anadolu lisesi", "Van Atatürk Anadolu Lisesi"),
    ("ted ankara koleji vakfi ozel lisesi", "Ted Ankara Koleji Vakfı Özel Lisesi"),
    ("ozel dilek celal lisan seviye anadc", "Özel Dilek Celal Lisan Seviye Anadolu Lisesi"),
    ("kastamonu genglikve spo", "Kastamonu Gençlik Ve Spor Kulübü"),
    ("bafra altinkaya anadolu lisesi spor", "Bafra Altınkaya Anadolu Lisesi Spor Kulübü"),
    ("bafra altinkayaanadolu lisesispor", "Bafra Altınkaya Anadolu Lisesi Spor Kulübü"),
    ("bafra altinkaya anadolu lise", "Bafra Altınkaya Anadolu Lisesi Spor Kulübü"),
    ("denizli genglik ve spor il m", "Denizli Gençlik Ve Spor IL Müdürlüğü Gençlik Ve Spor Kulübü"),
    ("gebze genclik ve spor", "Gebze Gençlik Ve Spor İlçe Müdürlüğü Spor Kulübü"),
    ("gebze genclikve spor", "Gebze Gençlik Ve Spor İlçe Müdürlüğü Spor Kulübü"),
    ("kahramanmaras genglikspor kulubi", "Kahramanmaraş Gençlik Spor Kulübü"),
    ("manavgat yizme akademi", "Manavgat Yüzme Akademi Spor Kulübü"),
    ("bursa kolejliler spor kulub", "Bursa Kolejliler Spor Kulübü"),
    ("nevsehir genglik merkezi ve spor", "Nevşehir Gençlik Merkezi Ve Spor Kulübü Derneği"),
    ("bolu turgutozal anadolu lisesisp", "Bolu Turgut Özal Anadolu Lisesi Spor Kulübü"),
    ("bolu turgut ozal anadolu lisesi sp", "Bolu Turgut Özal Anadolu Lisesi Spor Kulübü"),
]

# A2 (sporcu sütununa kaymış kulüp adlarından kanonik kulüp adına özel eşleme)
A2_CLUB_OVERRIDE = {
    "v a m o s": "Vamos Spor Kulübü",
    "ist galatasaray": "Galatasaray Spor Kulübü",
    "galatasaray spor kulubu": "Galatasaray Spor Kulübü",
    "fenerbahce s k": "Fenerbahçe Spor Kulübü",
    "fenerbahce spor kulubu": "Fenerbahçe Spor Kulübü",
    "istanbul bbsk": "İstanbul Büyükşehir Belediyesi Spor Kulübü",
    "cengiz topel llkokulu": "Cengiz Topel İlkokulu",
    "atakent ilkokulu": "Atakent İlkokulu",
    "ozyurt ilkokulu": "Özyurt İlkokulu",
    "fmv isik okullari": "Feyziye Mektepleri Vakfı Işık Okulları Spor Kulübü",
    "kocaeli yildizlar": "Yildizlar Kocaeli",
    "yenimahalle belediyesi s k": "Yenimahalle Belediyesi Spor Kulübü",
    "final okullaridurusehir kampusi": "Final Okullari DurusehirKampusi",
    "inci nesilegitim kurumlari": "İnci Nesil Eğitim Kurumları",
    "selcuklu mimar sinan ilkokulu": "Selçuklu Mimar Sinan İlkokulu",
}


def resolve_club_id(target_name: str, club_fold_map: dict, bad_ids: set) -> tuple[int | None, str]:
    fn = fold_norm(target_name)
    cands = [c for c in club_fold_map.get(fn, []) if c[0] not in bad_ids]
    if cands:
        # En çok yarış sonucu olan temiz kulübü seç
        cands.sort(key=lambda x: (-x[2], x[0]))
        return cands[0][0], cands[0][1]
    return None, target_name


def parse_a1_row(row, club_fold_map, bad_ids, ath_fold_map):
    """2005-temmuz sabit sütun & baraj kayması satırını çözümler."""
    cid, kname, yid, eid, sid, sname, sdy, scins, mes, stil, ycins, der, dsec, puan, baraj, fn, ham = row

    # ham_satir örn: '200SRBBN 12 47 - HİLAL YAMAÇ  ÜYÜK ADA DENİZ KLÜB03:11,23 02:38,00 00:73,23 1993Bayan  325'
    times = re.findall(r"\d{2}:\d{2},\d{2}", ham or "")
    if len(times) >= 2:
        new_der, new_sec = normalize_raw_time(times[0])
        new_baraj, _ = normalize_raw_time(times[1])
    else:
        m_k = re.search(r"(\d{2}:\d{2},\d{2})", kname)
        new_der, new_sec = normalize_raw_time(m_k.group(1)) if m_k else (der, dsec)
        new_baraj = baraj or der

    # Puan kurtarma (satır sonunda '1994Erkek  325')
    new_puan = puan
    if new_puan is None and ham:
        m_p = re.search(r"(?:Erkek|Bayan)\s+(\d{1,4})\s*$", ham.strip())
        if m_p:
            new_puan = int(m_p.group(1))

    # Kulüp çözümleme
    k_prefix = re.sub(r"\d{2}:\d{2},\d{2}.*$", "", kname).strip()
    target_ath_id, target_ath_name, ath_note = sid, sname, ""

    if "YBELİADA" in k_prefix:
        target_club_query = "Heybeliada Su Sporları Kulübü Spor Derneği"
    elif "ÜYÜK ADA" in k_prefix:
        target_club_query = "Büyükada Deniz K."
    elif "RABZON" in k_prefix:
        target_club_query = "Trabzon Yeşilova Spor"
        if k_prefix.startswith("AKYILDIZ "):
            target_ath_name = "VAHİT CAN AKYILDIZ"
            ath_note = "SPORCU_SOYAD_DUZELT"
    elif "NA TENİS" in k_prefix:
        target_club_query = "Adana Tenis Dağ ve Su Sporları Kulübü"
        if k_prefix.startswith("EROL"):
            target_ath_name = "MUSTAFA OĞUZ EROL"
            ath_note = "SPORCU_SOYAD_DUZELT"
    elif "SPOR KLÜBÜ KOC" in k_prefix:
        target_club_query = "Kocaeli Akademi Spor Kulübü"
        if sname == "ORKAN BÜYÜKBUDAKDEMİ":
            # Mevcut temiz sporcu SP=127849 ('ORKAN BÜYÜKBUDAK', dy=1993) var mı kontrol et
            cands = [a for a in ath_fold_map.get(fold_norm("ORKAN BÜYÜKBUDAK"), []) if a[2] == 1993]
            if cands:
                target_ath_id, target_ath_name = cands[0][0], cands[0][1]
                ath_note = "MEVCUT_SPORCUYA_BAGLA"
            else:
                target_ath_name = "ORKAN BÜYÜKBUDAK"
                ath_note = "SPORCU_SOYAD_DUZELT"
    elif "ADANA GENÇLİK SPOR" in k_prefix:
        target_club_query = "Adana Gençlik Ve Spor Kulübü"
    else:
        target_club_query = k_prefix

    t_cid, t_cname = resolve_club_id(target_club_query, club_fold_map, bad_ids)
    return {
        "alt_tip": "A1_2005_BARAJ_KAYMASI",
        "ys_id": yid,
        "eski_kulup_id": cid,
        "eski_kulup_adi": kname,
        "hedef_kulup_id": t_cid,
        "hedef_kulup_adi": t_cname,
        "eski_sporcu_id": sid,
        "eski_sporcu_adi": sname,
        "hedef_sporcu_id": target_ath_id,
        "hedef_sporcu_adi": target_ath_name,
        "hedef_sporcu_dy": sdy,
        "sporcu_islem": ath_note or "AYNI_SPORCU",
        "eski_mesafe": mes,
        "yeni_mesafe": mes,
        "eski_derece": der,
        "yeni_derece": new_der,
        "yeni_saniye": new_sec,
        "eski_puan": puan,
        "yeni_puan": new_puan,
        "eski_baraj": baraj,
        "yeni_baraj": new_baraj,
        "dosya_adi": fn,
        "ham_satir": ham,
    }


def parse_a2_row(row, ev_date, club_fold_map, bad_ids, ath_fold_map):
    """Kulüp sütununa derece ('2:08.94 614 Q', '1:45.20'), sporcu sütununa kulüp kaymış satırı çözümler."""
    cid, kname, yid, eid, sid, fake_club_in_sp, sdy, scins, mes, stil, ycins, der, dsec, puan, baraj, fn, ham = row

    # 1. Hedef kulübü fake_club_in_sp üzerinden çöz
    fc_clean = re.sub(r"^\(Tk\)\s*", "", fake_club_in_sp, flags=re.I).strip()
    fc_fold = fold_norm(fc_clean)
    club_lookup_name = A2_CLUB_OVERRIDE.get(fc_fold, fc_clean)
    t_cid, t_cname = resolve_club_id(club_lookup_name, club_fold_map, bad_ids)
    if t_cid is None:
        # 'Sk' -> 'Spor Kulübü' veya 'Kulubi'/'Kulubu' -> 'Kulübü' varyasyonu dene
        alt = re.sub(r"\bSk\.?$", "Spor Kulübü", club_lookup_name, flags=re.I)
        alt = alt.replace("YuzmeSpor", "Yüzme Spor").replace("KulvarSpor", "Kulvar Spor").replace("GenclikSpor", "Gençlik Spor")
        alt = alt.replace("Egitim", "Eğitim").replace("Durusehir Kampusi", "Duruşehir Kampüsü").replace("Kulubi", "Kulübü").replace("Kulubu", "Kulübü")
        t_cid, t_cname = resolve_club_id(alt, club_fold_map, bad_ids)

    # 2. Baraj harfini ('2:08.94 614 Q' -> 'Q') kurtar
    new_baraj = baraj
    m_b = re.search(r"\b([ABCQR])\s*$", kname.strip())
    if not new_baraj and m_b:
        new_baraj = m_b.group(1)

    # 3. Gerçek sporcu adını ham_satir'dan ayıkla
    s_line = re.sub(r"^\s*\d+\.\s*", "", ham or "").strip()
    s_line = re.sub(r"^\s*\((?:Fd|Td|Tk)\)\s*", "", s_line, flags=re.I).strip()

    # ham_satir içinde kulüp adının başladığı yeri bul (ham metindeki varyasyonlarla)
    raw_ath = ""
    if der and der in s_line:
        before_time = s_line[:s_line.find(der)].strip()
    else:
        before_time = s_line
    before_time = re.sub(r"\(Tk\)\s*", " ", before_time, flags=re.I)
    before_time = re.sub(r"\s+", " ", before_time).strip()

    # Çift boşluk varsa (Splash PDF formatı: '3. Tuncay Cenk CERİTOĞLU99  Fenerbahçe S.K.')
    dbl = re.split(r"\s{2,}", re.sub(r"^\s*\d+\.\s*", "", ham or "").strip())
    dbl_first = re.sub(r"^\((?:Fd|Td|Tk)\)\s*", "", dbl[0], flags=re.I).strip() if dbl else ""
    if len(dbl) >= 2 and fold_norm(dbl_first) != fold_norm(before_time):
        raw_ath = dbl_first
    else:
        # Kulüp kelime sayısı kadar sondan düş
        fc_variants = [fc_clean, fc_clean.replace("Ilkokulu", "Illkokulu"), fc_clean.replace("ilkokulu", "Illkokulu")]
        matched_pos = -1
        low_bt = before_time.lower()
        for fv in fc_variants:
            pos = low_bt.find(fv.lower())
            if pos > 0:
                matched_pos = pos
                break
        if matched_pos > 0:
            raw_ath = before_time[:matched_pos].strip()
        else:
            bt_toks = before_time.split()
            c_toks = fc_clean.split()
            raw_ath = " ".join(bt_toks[:-len(c_toks)]) if len(bt_toks) > len(c_toks) else before_time

    m_num = re.search(r"(\d{2})$", raw_ath)
    num2 = int(m_num.group(1)) if m_num else None
    ath_name_clean = re.sub(r"\d+$", "", raw_ath).replace(",", " ").strip()
    ath_name_clean = re.sub(r"\s+", " ", ath_name_clean)

    # Doğum yılı tahmini (num2 yaş mı doğum yılı mı?)
    ev_year = int(ev_date[:4]) if (ev_date and len(ev_date) >= 4 and ev_date[:4].isdigit()) else None
    possible_dys = set()
    if num2 is not None:
        dy_as_by = (1900 + num2) if num2 >= 50 else (2000 + num2)
        possible_dys.add(dy_as_by)
        if ev_year and 7 <= num2 <= 45:
            possible_dys.add(ev_year - num2)

    fn_ath = fold_norm(ath_name_clean)
    cands = list(ath_fold_map.get(fn_ath, []))
    # 'Alper Çağatay ÜSTÜNÜNAL' <-> 'Çağatay Alper ÜSTÜNÜNAL' kelime sırası desteği
    if not cands:
        tok_sorted = " ".join(sorted(fn_ath.split()))
        for k_fold, v_list in ath_fold_map.items():
            if len(k_fold.split()) == len(fn_ath.split()) and " ".join(sorted(k_fold.split())) == tok_sorted:
                cands.extend(v_list)

    # Türkçe karakterli (GUe -> GÜ) tercih et ve doğum yılı / kulüp uyumuna göre sırala
    picked = None
    if cands:
        if len(cands) == 1:
            picked = cands[0]
        else:
            scored = []
            for cand in cands:
                csid, csname, cdy, ccins, ckid = cand
                score = 0
                if cdy and cdy in possible_dys:
                    score += 100
                elif cdy and any(abs(cdy - p) <= 1 for p in possible_dys):
                    score += 60
                if ev_year and cdy and 6 <= (ev_year - cdy) <= 40:
                    score += 20
                if t_cid and ckid == t_cid:
                    score += 40
                if "Ue" not in csname and "Oe" not in csname:
                    score += 10
                scored.append((score, -csid, cand))
            scored.sort(reverse=True)
            picked = scored[0][2]

    if picked:
        t_sid, t_sname, t_sdy = picked[0], picked[1], picked[2]
        sp_action = "MEVCUT_SPORCUYA_BAGLA"
    else:
        t_sid = None
        t_sname = ath_name_clean
        t_sdy = min(possible_dys) if len(possible_dys) == 1 else None
        sp_action = "YENI_SPORCU_OLUSTUR"

    return {
        "alt_tip": "A2_DERECE_KULUP_SUTUN_KAYMASI",
        "ys_id": yid,
        "eski_kulup_id": cid,
        "eski_kulup_adi": kname,
        "hedef_kulup_id": t_cid,
        "hedef_kulup_adi": t_cname,
        "eski_sporcu_id": sid,
        "eski_sporcu_adi": fake_club_in_sp,
        "hedef_sporcu_id": t_sid,
        "hedef_sporcu_adi": t_sname,
        "hedef_sporcu_dy": t_sdy,
        "sporcu_islem": sp_action,
        "eski_mesafe": mes,
        "yeni_mesafe": mes,
        "eski_derece": der,
        "yeni_derece": der,
        "yeni_saniye": dsec,
        "eski_puan": puan,
        "yeni_puan": puan,
        "eski_baraj": baraj,
        "yeni_baraj": new_baraj,
        "dosya_adi": fn,
        "ham_satir": ham,
    }


def parse_a3_a4_row(row, club_fold_map, bad_ids):
    """Kulüp içine derece/puan yapışmış (A3 ara geçiş kayması ve A4 derece+puan yapışması) satırı çözümler."""
    cid, kname, yid, eid, sid, sname, sdy, scins, mes, stil, ycins, der, dsec, puan, baraj, fn, ham = row

    # 1. Hedef kulübü OCR_CLUB_PREFIX_RULES üzerinden çöz
    k_clean = re.sub(r"^\(Tk\)\s*", "", kname, flags=re.I).strip()
    k_fold = fold_norm(k_clean)
    target_club_name = None
    for pref, canonical in OCR_CLUB_PREFIX_RULES:
        if k_fold.startswith(pref):
            target_club_name = canonical
            break
    if not target_club_name:
        # Gömülü süreden öncesini al
        m_t = re.search(r"\d{1,2}:\d{2}[.,]\d{2}|\d{2}[.,]\d{2}", k_clean)
        target_club_name = k_clean[:m_t.start()].strip(" /([:?-") if m_t else k_clean

    t_cid, t_cname = resolve_club_id(target_club_name, club_fold_map, bad_ids)

    # 2. ham_satir içindeki tüm süreleri ve sondaki ara geçişleri (splits) analiz et
    ham_str = (ham or "").strip()
    # Bafra 'Spor 13:11.27' / 'Spor 12:45.05' ('l' -> '1' OCR kayması) ve 'Anadol158.12' ('l' -> '1' -> '158.12' yerine '58.12') kontrolü
    all_times_in_ham = re.findall(r"\d{1,2}:\d{2}\.\d{2}|\d{2,3}\.\d{2}", ham_str)

    # Sondaki ara geçişleri çıkar (ham_satir sonundaki ardışık süreler)
    tail_splits = []
    tail_tokens = ham_str.split()
    while tail_tokens:
        tok = tail_tokens[-1]
        m_sp = re.search(r"(\d{1,2}:\d{2}\.\d{2}|\d{2}\.\d{2})$", tok)
        if m_sp and (tok == m_sp.group(1) or tok.startswith("Lises") or "lubu" in tok):
            tail_splits.append(m_sp.group(1))
            tail_tokens.pop()
            if tok != m_sp.group(1):
                break
        else:
            break
    tail_splits.reverse()

    new_der, new_sec = der, dsec
    new_mes = mes
    sub_type = "A4_KULUBE_YAPISIK_DERECE_PUAN"

    # Gövdede (tail_splits öncesinde) gömülü bitiş derecesini bul
    prefix_text = " ".join(tail_tokens)
    m_emb = re.search(r"(\d{1,2}:\d{2}\.\d{2}|\d{2,3}\.\d{2})", prefix_text)
    emb_raw = m_emb.group(1) if m_emb else None
    if emb_raw and re.match(r"^1\d{2}\.\d{2}$", emb_raw):
        # 'Anadol158.12' / 'Anado159.65' -> '1' aslında 'l' harfi -> '58.12' / '59.65'
        emb_raw = emb_raw[1:]

    if len(tail_splits) >= 2:
        split_sum = round(sum(time_str_to_sec(x) for x in tail_splits), 2)
        # Bafra '13:11.27' -> split_sum = 191.27 ('3:11.27')!
        if dsec is None or abs(split_sum - (dsec or 0)) > 0.15:
            # split_sum gömülü süreyle (veya Bafra'da başındaki '1' atılmış haliyle) uyuşuyor mu?
            emb_candidates = []
            if emb_raw:
                emb_candidates.append(time_str_to_sec(emb_raw))
                if re.match(r"^1\d:\d{2}\.\d{2}$", emb_raw):
                    emb_candidates.append(time_str_to_sec(emb_raw[1:]))
            if any(abs(split_sum - ec) <= 0.15 for ec in emb_candidates):
                matched_sec = next(ec for ec in emb_candidates if abs(split_sum - ec) <= 0.15)
                new_sec = matched_sec
                new_der = sec_to_time_str(matched_sec)
                sub_type = "A3_ARA_GECIS_DERECE_KAYMASI"
                # 2 split varken 50m yazılmışsa 100m, 4 split varken 50m/100m yazılmışsa 200m
                expected_dist = len(tail_splits) * 50
                if mes in (50, 100) and expected_dist in (100, 200) and mes < expected_dist and new_sec > 48.0:
                    new_mes = expected_dist
    elif len(tail_splits) == 1 and emb_raw:
        # Tek split var ama gömülü süre ~2 katıysa (örn. K=22814 '1:39.61 ... 2:00.91' veya K=22979 '2:30.37494 1:17.66', K=22987 '2:44.21i380 1:25.02')
        emb_sec = time_str_to_sec(emb_raw)
        sp1_sec = time_str_to_sec(tail_splits[0])
        if cid in (22979, 22987) and emb_sec > sp1_sec * 1.8:
            new_sec = emb_sec
            new_der = sec_to_time_str(emb_sec)
            new_mes = 200
            sub_type = "A3_ARA_GECIS_DERECE_KAYMASI"
        elif cid == 22814:
            # '35. (Fd) Ela AKYAR 15 Ozel Balgat Ugur Ilkokulu/Ortaokulu/1:39.61 Li190 2:00.91' -> 100m Sırtüstü 1:39.61 (190 puan; 2:00.91 giriş derecesi)
            new_sec = emb_sec
            new_der = sec_to_time_str(emb_sec)
            sub_type = "A3_ARA_GECIS_DERECE_KAYMASI"

    # 3. Yapışık FINA puanını kurtar (puan IS NULL ise ve ', 00' bitiş sırası formatında değilse;
    #    ', 00' satırlarında bitiş sırasından yanlış parse edilmiş puanları da NULL olarak temizle)
    new_puan = None if ", 00" in ham_str else puan
    if new_puan is None and emb_raw and ", 00" not in ham_str:
        after_emb = prefix_text[prefix_text.find(emb_raw) + len(emb_raw):]
        # Örn: 'lut416', 'ul0418' -> 418 ('ul0' = 'ulu' OCR!), 'ul:213', 'i339', '/295', '384', ' 350'
        m_ul0 = re.match(r"^[A-Za-z:/(\s]*ul0(\d{3})\b", after_emb)
        if m_ul0:
            cand_p = int(m_ul0.group(1))
        else:
            m_p3 = re.search(r"(?<!\d)(\d{3})(?!\d)", after_emb)
            cand_p = int(m_p3.group(1)) if m_p3 else None
        if cand_p and 50 <= cand_p <= 999:
            new_puan = cand_p

    return {
        "alt_tip": sub_type,
        "ys_id": yid,
        "eski_kulup_id": cid,
        "eski_kulup_adi": kname,
        "hedef_kulup_id": t_cid,
        "hedef_kulup_adi": t_cname,
        "eski_sporcu_id": sid,
        "eski_sporcu_adi": sname,
        "hedef_sporcu_id": sid,
        "hedef_sporcu_adi": sname,
        "hedef_sporcu_dy": sdy,
        "sporcu_islem": "AYNI_SPORCU",
        "eski_mesafe": mes,
        "yeni_mesafe": new_mes,
        "eski_derece": der,
        "yeni_derece": new_der,
        "yeni_saniye": new_sec,
        "eski_puan": puan,
        "yeni_puan": new_puan,
        "eski_baraj": baraj,
        "yeni_baraj": baraj,
        "dosya_adi": fn,
        "ham_satir": ham,
    }


def analyze(cur):
    all_clubs = cur.execute("""
        SELECT k.id, k.kulup_adi, k.il,
               (SELECT COUNT(*) FROM yaris_sonuclari y WHERE y.kulup_id = k.id) AS ys_cnt
        FROM kulupler k
        ORDER BY k.id
    """).fetchall()

    bad_ids = set()
    for cid, name, il, ys_cnt in all_clubs:
        if "*" in name or cid in EXCLUDE_NON_SCORE_SHIFT_IDS:
            continue
        if re.search(r"\d{1,2}:\d{2}", name) or re.search(r"\d{2}[.,]\d{2}", name):
            bad_ids.add(cid)

    club_fold_map = {}
    for cid, name, il, ys_cnt in all_clubs:
        club_fold_map.setdefault(fold_norm(name), []).append((cid, name, ys_cnt))

    ath_fold_map = {}
    for sid, sname, dy, cins, bkid in cur.execute(
        "SELECT id, sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id FROM sporcular"
    ).fetchall():
        ath_fold_map.setdefault(fold_norm(sname), []).append((sid, sname, dy, cins, bkid))

    ph = ",".join("?" * len(bad_ids))
    ys_rows = cur.execute(f"""
        SELECT y.kulup_id, k.kulup_adi, y.id, y.event_id, y.sporcu_id, s.sporcu_adi, s.dogum_yili, s.cinsiyet,
               y.mesafe, y.stil, y.cinsiyet, y.derece, y.derece_saniye, y.puan, y.baraj, y.dosya_adi, y.ham_satir,
               e.yaris_tarihi_baslangic
        FROM yaris_sonuclari y
        JOIN kulupler k ON k.id = y.kulup_id
        JOIN sporcular s ON s.id = y.sporcu_id
        LEFT JOIN events e ON e.id = y.event_id
        WHERE y.kulup_id IN ({ph})
        ORDER BY y.kulup_id, y.id
    """, sorted(bad_ids)).fetchall()

    plan_rows = []
    for r in ys_rows:
        base_row = r[:17]
        ev_date = r[17]
        cid, kname = r[0], r[1]
        fn = r[15] or ""
        if fn == "2005-temmuz-101112yas-toplu-yarissonucu-50m.pdf":
            item = parse_a1_row(base_row, club_fold_map, bad_ids, ath_fold_map)
        elif cid in A2_CLUB_IDS:
            item = parse_a2_row(base_row, ev_date, club_fold_map, bad_ids, ath_fold_map)
        else:
            item = parse_a3_a4_row(base_row, club_fold_map, bad_ids)
        plan_rows.append(item)

    return bad_ids, plan_rows


CSV_COLUMNS = [
    "alt_tip", "ys_id",
    "eski_kulup_id", "eski_kulup_adi", "hedef_kulup_id", "hedef_kulup_adi",
    "eski_sporcu_id", "eski_sporcu_adi", "hedef_sporcu_id", "hedef_sporcu_adi", "hedef_sporcu_dy", "sporcu_islem",
    "eski_mesafe", "yeni_mesafe", "eski_derece", "yeni_derece", "yeni_saniye",
    "eski_puan", "yeni_puan", "eski_baraj", "yeni_baraj",
    "dosya_adi", "ham_satir",
]


def main():
    parser = argparse.ArgumentParser(description="Adım 1.2.6.a: Skor kaymalı kulüplerin ve sonuçların kurtarılması.")
    parser.add_argument("--apply", action="store_true", help="Değişikliği uygula (varsayılan: dry-run)")
    args = parser.parse_args()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    if not args.apply:
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        cur = conn.cursor()
        bad_ids, plan_rows = analyze(cur)
        conn.close()

        out_csv = REPORT_DIR / "faz1_adim1_2_6_a_skor_kaymasi_dry_run.csv"
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
            writer.writeheader()
            writer.writerows(plan_rows)

        by_type = {}
        new_clubs_needed = set()
        derece_fixed = 0
        sporcu_fixed = 0
        puan_fixed = 0
        mesafe_fixed = 0

        for p in plan_rows:
            by_type[p["alt_tip"]] = by_type.get(p["alt_tip"], 0) + 1
            if p["hedef_kulup_id"] is None:
                new_clubs_needed.add(p["hedef_kulup_adi"])
            if p["eski_derece"] != p["yeni_derece"]:
                derece_fixed += 1
            if p["sporcu_islem"] != "AYNI_SPORCU":
                sporcu_fixed += 1
            if p["eski_puan"] != p["yeni_puan"]:
                puan_fixed += 1
            if p["eski_mesafe"] != p["yeni_mesafe"]:
                mesafe_fixed += 1

        print("[DRY-RUN] Veritabanında değişiklik yapılmadı.")
        print(f"[DRY-RUN] Temizlenecek skor kaymalı kulüp sayısı: {len(bad_ids)}")
        print(f"[DRY-RUN] Kurtarılacak yaris_sonuclari satırı: {len(plan_rows)}")
        for k, v in sorted(by_type.items()):
            print(f"  - {k}: {v} sonuç satırı")
        print(f"[DRY-RUN] Gerçek derecesi düzeltilecek sonuç sayısı: {derece_fixed}")
        print(f"[DRY-RUN] Sporcu bağlantısı/soyadı kurtarılacak sonuç sayısı: {sporcu_fixed}")
        print(f"[DRY-RUN] FINA puanı kurtarılacak sonuç sayısı: {puan_fixed}")
        print(f"[DRY-RUN] Mesafesi (50/100->100/200) düzeltilecek sonuç sayısı: {mesafe_fixed}")
        print(f"[DRY-RUN] DB'de temiz karşılığı henüz olmayıp temiz adla güncellenecek kulüp adları ({len(new_clubs_needed)}):")
        for nc in sorted(new_clubs_needed):
            print(f"    * {nc!r}")
        print(f"\n[DRY-RUN] Rapor dosyası: {out_csv}")
    else:
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        bad_ids, plan_rows = analyze(cur)

        created_club_cache = {}
        created_ath_cache = {}
        touched_fake_athletes = set()

        for p in plan_rows:
            # 1. Hedef kulüp yoksa temiz kulüp kaydını oluştur
            t_cid = p["hedef_kulup_id"]
            if t_cid is None:
                cname = p["hedef_kulup_adi"]
                if cname in created_club_cache:
                    t_cid = created_club_cache[cname]
                else:
                    is_sch = 1 if re.search(r"(?i)(okul|lise|kolej|akademi)", cname) and "spor kulübü" not in cname.lower() else 0
                    cur.execute(
                        "INSERT INTO kulupler (kulup_adi, okul_mu, toplam_sporcu_sayisi, toplam_yaris_sayisi) VALUES (?, ?, 0, 0)",
                        (cname, is_sch),
                    )
                    t_cid = cur.lastrowid
                    created_club_cache[cname] = t_cid
                p["hedef_kulup_id"] = t_cid

            # 2. Sporcu düzeltme / bağlama / oluşturma
            t_sid = p["hedef_sporcu_id"]
            if p["sporcu_islem"] == "SPORCU_SOYAD_DUZELT":
                cur.execute("UPDATE sporcular SET sporcu_adi = ? WHERE id = ?", (p["hedef_sporcu_adi"], t_sid))
            elif p["sporcu_islem"] == "MEVCUT_SPORCUYA_BAGLA":
                touched_fake_athletes.add(p["eski_sporcu_id"])
            elif p["sporcu_islem"] == "YENI_SPORCU_OLUSTUR":
                touched_fake_athletes.add(p["eski_sporcu_id"])
                akey = (p["hedef_sporcu_adi"], p["hedef_sporcu_dy"])
                if akey in created_ath_cache:
                    t_sid = created_ath_cache[akey]
                else:
                    yc = cur.execute("SELECT cinsiyet FROM yaris_sonuclari WHERE id=?", (p["ys_id"],)).fetchone()[0] or ""
                    sc = "KADIN" if any(x in yc.lower() for x in ("kız", "kad", "bay")) else ("ERKEK" if "erk" in yc.lower() else None)
                    cur.execute(
                        "INSERT INTO sporcular (sporcu_adi, dogum_yili, cinsiyet, birincil_kulup_id, toplam_yaris_sayisi) VALUES (?, ?, ?, ?, 0)",
                        (p["hedef_sporcu_adi"], p["hedef_sporcu_dy"], sc, t_cid),
                    )
                    t_sid = cur.lastrowid
                    created_ath_cache[akey] = t_sid
                p["hedef_sporcu_id"] = t_sid

            # 3. yaris_sonuclari satırını güncelle
            cur.execute("""
                UPDATE yaris_sonuclari
                SET kulup_id = ?, sporcu_id = ?, mesafe = ?, derece = ?, derece_saniye = ?, puan = ?, baraj = ?
                WHERE id = ?
            """, (t_cid, t_sid, p["yeni_mesafe"], p["yeni_derece"], p["yeni_saniye"], p["yeni_puan"], p["yeni_baraj"], p["ys_id"]))

        # 4. Üzerinde hiç yarış sonucu kalmayan sahte (kulüp isimli) sporcu kayıtlarını temizle
        deleted_fake_athletes = 0
        for f_sid in sorted(touched_fake_athletes):
            rem_ys = cur.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE sporcu_id = ?", (f_sid,)).fetchone()[0]
            if rem_ys == 0:
                cur.execute("DELETE FROM sporcu_kulup_tarihce WHERE sporcu_id = ?", (f_sid,))
                cur.execute("DELETE FROM sporcular WHERE id = ?", (f_sid,))
                deleted_fake_athletes += 1

        # 5. Skor kaymalı kulüplerin kalan sporcular/tarihce FK'larını hedef kulübe devret ve sil
        club_targets = {}
        for p in plan_rows:
            club_targets.setdefault(p["eski_kulup_id"], []).append(p["hedef_kulup_id"])

        for bad_cid in sorted(bad_ids):
            targets = club_targets.get(bad_cid, [])
            if len(set(targets)) == 1 and targets[0] != bad_cid:
                merge_club(cur, bad_cid, targets[0])
            else:
                # Birden fazla hedefe dağılan sahte süre-kulüplerde artık referans kalmadığında doğrudan sil
                rem_ys = cur.execute("SELECT COUNT(*) FROM yaris_sonuclari WHERE kulup_id = ?", (bad_cid,)).fetchone()[0]
                rem_sp = cur.execute("SELECT COUNT(*) FROM sporcular WHERE birincil_kulup_id = ?", (bad_cid,)).fetchone()[0]
                rem_tr = cur.execute("SELECT COUNT(*) FROM sporcu_kulup_tarihce WHERE kulup_id = ?", (bad_cid,)).fetchone()[0]
                if rem_ys == 0 and rem_sp == 0 and rem_tr == 0:
                    cur.execute("DELETE FROM kulupler WHERE id = ?", (bad_cid,))
                elif targets:
                    merge_club(cur, bad_cid, targets[0])

        conn.commit()
        out_csv = REPORT_DIR / "faz1_adim1_2_6_a_skor_kaymasi_uygulanan.csv"
        with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
            writer.writeheader()
            writer.writerows(plan_rows)

        rem_clubs = cur.execute("SELECT COUNT(*) FROM kulupler").fetchone()[0]
        conn.close()
        print(f"[APPLY] Kurtarılan yaris_sonuclari satırı: {len(plan_rows)}")
        print(f"[APPLY] Birleştirilip silinen skor kaymalı kulüp: {len(bad_ids)} (yeni açılan temiz okul/kulüp: {len(created_club_cache)})")
        print(f"[APPLY] Temizlenen referanssız sahte sporcu kaydı: {deleted_fake_athletes}")
        print(f"[APPLY] Güncel kulupler sayısı: {rem_clubs}")
        print(f"[APPLY] Rapor dosyası: {out_csv}")


if __name__ == "__main__":
    main()
