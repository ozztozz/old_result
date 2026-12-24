# -*- coding: utf-8 -*-
import json
import difflib
import re
import threading
from collections import defaultdict, Counter
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib import messages
from datetime import timedelta
from django.utils import timezone
from django.core.paginator import Paginator
from django.core.cache import cache
from django.db import transaction
from django.db.models import Q, Count, Sum, Avg, Max, Case, When, Value, IntegerField, FloatField, BooleanField, CharField, F
from django.db.models.functions import Cast, Concat
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from .models import Kulup, Sporcu, SporcuKulupTarihce, YarisSonucu, CanliYaris, Event, CanliYarisDosya, is_school_team
from .athlete_matcher import match_athlete
from .turkish_names import standardize_turkish_athlete_name, tr_fold


def is_school_meet(meet_name: str) -> bool:
    """Yarış/müsabaka adının Okul Sporları müsabakası olup olmadığını belirler."""
    if not meet_name:
        return False
    ml = meet_name.lower()
    return bool(re.search(r'(?:okul\s*spor|okulspor|okullar|meb)', ml))


def _time_to_seconds(time_str):
    if not time_str:
        return None
    s = str(time_str).strip()
    try:
        if ':' in s:
            parts = s.split(':')
            if len(parts) == 2:
                return round(float(parts[0]) * 60 + float(parts[1]), 2)
            elif len(parts) == 3:
                return round(float(parts[0]) * 3600 + float(parts[1]) * 60 + float(parts[2]), 2)
        return round(float(s), 2)
    except Exception:
        return None


def index(request):
    """Ana sayfa - Özet istatistikler ve popüler içerikler (RAM Önbellekli - Zero CPU)."""
    cache_key = 'homepage_stats_context'
    context = cache.get(cache_key)
    if context is None:
        context = {
            'toplam_sporcu': Sporcu.objects.count(),
            'toplam_kulup': Kulup.objects.count(),
            'toplam_yaris': YarisSonucu.objects.count(),
            'toplam_transfer': SporcuKulupTarihce.objects.count(),
            'en_cok_yarisan_sporcular': list(Sporcu.objects.select_related('birincil_kulup').order_by('-toplam_yaris_sayisi')[:8]),
            'en_buyuk_kulupler': list(Kulup.objects.order_by('-toplam_sporcu_sayisi')[:8]),
            'son_yarismalar': list(Event.objects.order_by('-yaris_tarihi_baslangic')[:6]),
        }
        cache.set(cache_key, context, 900)  # 15 dakika boyunca RAM'de sakla

    return render(request, 'sonuclar/index.html', context)


def sporcu_listesi(request):
    """Sporcuların listesi, araması ve filtrelemesi (İsteğe bağlı arama - On-demand)."""
    q = request.GET.get('q', '').strip()
    cinsiyet = request.GET.get('cinsiyet', '').strip()
    kulup_adi = request.GET.get('kulup', '').strip()
    sirala = request.GET.get('sirala', 'isim')

    has_query = bool(q or cinsiyet or kulup_adi)

    if not has_query:
        page_obj = None
        total_count = 0
    else:
        qs = Sporcu.objects.select_related('birincil_kulup')

        if q:
            qs = qs.filter(sporcu_adi__icontains=q)
        if cinsiyet in ('ERKEK', 'KADIN'):
            qs = qs.filter(cinsiyet=cinsiyet)
        if kulup_adi:
            qs = qs.filter(birincil_kulup__kulup_adi__icontains=kulup_adi)

        # Sıralama
        if sirala == 'yaris':
            qs = qs.order_by('-toplam_yaris_sayisi')
        elif sirala == 'tarih':
            qs = qs.order_by('-son_yaris_tarihi')
        else:
            qs = qs.order_by('sporcu_adi')

        paginator = Paginator(qs, 30)
        page_number = request.GET.get('page')
        page_obj = paginator.get_page(page_number)
        total_count = paginator.count

    context = {
        'page_obj': page_obj,
        'has_query': has_query,
        'q': q,
        'cinsiyet': cinsiyet,
        'kulup_adi': kulup_adi,
        'sirala': sirala,
        'total_count': total_count,
    }
    if request.headers.get('HX-Request'):
        return render(request, 'sonuclar/partials/sporcu_table_partial.html', context)
    return render(request, 'sonuclar/sporcu_listesi.html', context)


def sporcu_detay(request, pk):
    """Sporcu detay sayfası: Profil, Kulüp Tarihçesi, En İyi Dereceler (PB) ve Kategori/Mesafe filtreli Yarış Sonuçları."""
    sporcu = get_object_or_404(Sporcu.objects.select_related('birincil_kulup'), pk=pk)

    # Kulüp Transfer Tarihçesi (Tarihe göre: Aktif ve en yeni kulüp en üstte)
    tarihce = sporcu.kulup_tarihcesi.select_related('kulup').order_by('-aktif_kulup_mu', '-son_yaris_tarihi', '-ilk_yaris_tarihi')

    # Kişisel En İyi Dereceler (PB)
    pbs = sporcu.en_iyi_dereceler()

    # Kategori (Stil) ve Mesafe Filtreleri
    kategori = (request.GET.get('kategori') or request.GET.get('stil') or '').strip()
    mesafe_raw = request.GET.get('mesafe', '').strip()
    sirala = request.GET.get('sirala', 'tarih_desc')

    sonuclar_qs = sporcu.yaris_sonuclari.select_related('kulup', 'event')

    if kategori:
        sonuclar_qs = sonuclar_qs.filter(stil__icontains=kategori)

    mesafe_val = None
    if mesafe_raw:
        try:
            mesafe_val = int(mesafe_raw)
            sonuclar_qs = sonuclar_qs.filter(mesafe=mesafe_val)
        except ValueError:
            pass

    if sirala == 'derece':
        sonuclar_qs = sonuclar_qs.order_by('derece_saniye', '-event__yaris_tarihi_baslangic')
    elif sirala == 'tarih_asc':
        sonuclar_qs = sonuclar_qs.order_by('event__yaris_tarihi_baslangic', 'id')
    else:
        sonuclar_qs = sonuclar_qs.order_by('-event__yaris_tarihi_baslangic', '-id')

    total_filtered_races = sonuclar_qs.count()
    paginator = Paginator(sonuclar_qs, 30)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    mevcut_stiller = ['Serbest', 'Sırtüstü', 'Kurbağalama', 'Kelebek', 'Karışık']
    mevcut_mesafeler = [50, 100, 200, 400, 800, 1500]

    son_yaris = sporcu.yaris_sonuclari.select_related('event', 'kulup').order_by('-event__yaris_tarihi_baslangic', '-id').first()

    # --- SPORCU DEĞERLENDİRME & BAŞARI METRİKLERİ ---
    tum_yarislar = list(sporcu.yaris_sonuclari.select_related('event', 'kulup').all())
    toplam_yaris = len(tum_yarislar)

    # 1. FINA Puanı ve Zirve Performans (Peak FINA)
    puanli_sonuclar = [r for r in tum_yarislar if r.puan and r.puan > 0]
    toplam_puan = sum(r.puan for r in puanli_sonuclar)
    ort_puan = round(toplam_puan / len(puanli_sonuclar), 1) if puanli_sonuclar else 0
    best_race = max(puanli_sonuclar, key=lambda r: r.puan, default=None)

    # 2. Kürsü, Madalya ve Baraj İstatistikleri
    altin_sayisi = sum(1 for r in tum_yarislar if str(r.sira).strip() == '1')
    gumus_sayisi = sum(1 for r in tum_yarislar if str(r.sira).strip() == '2')
    bronz_sayisi = sum(1 for r in tum_yarislar if str(r.sira).strip() == '3')
    toplam_kursu = altin_sayisi + gumus_sayisi + bronz_sayisi
    kursu_orani = round((toplam_kursu / toplam_yaris) * 100, 1) if toplam_yaris > 0 else 0
    baraj_sayisi = sum(1 for r in tum_yarislar if r.baraj and str(r.baraj).strip().upper() not in ('HAYIR', 'GEÇMEDİ', 'GECMEDI', 'YOK', '-'))

    # 3. Giriş Derecesi vs Çıkış Derecesi (Seed vs Finish Zaman Gelişimi)
    gelistiren_count = 0
    gerileyen_count = 0
    ayni_count = 0
    nt_count = 0
    toplam_fark = 0.0
    toplam_yuzde = 0.0
    en_buyuk_gelisim = None

    for r in tum_yarislar:
        g_raw = (r.giris_derecesi or '').strip()
        if g_raw and g_raw.upper() not in ('NT', 'NT.', 'DERECE YOK', '-') and r.derece_saniye and r.derece_saniye > 0:
            g_sn = _time_to_seconds(g_raw)
            if g_sn and g_sn > 0:
                fark = round(r.derece_saniye - g_sn, 2)
                toplam_fark += fark
                if fark < 0:
                    gelistiren_count += 1
                    if en_buyuk_gelisim is None or fark < en_buyuk_gelisim['fark']:
                        en_buyuk_gelisim = {
                            'fark': fark,
                            'fark_sn': abs(fark),
                            'brans': f"{r.mesafe}m {r.stil}",
                            'derece': r.derece,
                            'giris': r.giris_derecesi,
                            'musabaka': r.event.musabaka_adi if r.event else (r.dosya_adi or '')
                        }
                elif fark > 0:
                    gerileyen_count += 1

    karsilastirilan = gelistiren_count + gerileyen_count
    has_giris_analizi = karsilastirilan > 0
    gelisim_orani = round((gelistiren_count / karsilastirilan) * 100, 1) if karsilastirilan > 0 else 0
    ort_fark = round(toplam_fark / karsilastirilan, 2) if karsilastirilan > 0 else 0

    # 4. Branş & Stil Dağılımı ve Uzmanlık Alanı
    stil_stats = defaultdict(lambda: {'count': 0, 'fina_total': 0, 'fina_count': 0, 'best_fina': 0, 'best_race': None})
    musabaka_set = set()
    aktif_yillar = set()

    for r in tum_yarislar:
        stil = (r.stil or 'Diğer').strip()
        stil_stats[stil]['count'] += 1
        if r.puan and r.puan > 0:
            stil_stats[stil]['fina_total'] += r.puan
            stil_stats[stil]['fina_count'] += 1
            if r.puan > stil_stats[stil]['best_fina']:
                stil_stats[stil]['best_fina'] = r.puan
                stil_stats[stil]['best_race'] = r

        if r.event_id:
            musabaka_set.add(r.event_id)
        elif r.dosya_adi:
            musabaka_set.add(r.dosya_adi)

        tarih_val = (r.event.yaris_tarihi_baslangic if r.event else None) or r.dosya_adi
        if tarih_val and len(str(tarih_val)) >= 4:
            yil_c = str(tarih_val)[:4]
            if yil_c.isdigit():
                aktif_yillar.add(int(yil_c))

    style_color_map = {
        'serbest': {'accent': 'emerald', 'bg': 'bg-emerald-500/10', 'border': 'border-emerald-500/30', 'text': 'text-emerald-600 dark:text-emerald-400', 'bar': 'bg-emerald-500', 'icon': 'bi-lightning-charge-fill'},
        'sırtüstü': {'accent': 'sky', 'bg': 'bg-sky-500/10', 'border': 'border-sky-500/30', 'text': 'text-sky-600 dark:text-sky-400', 'bar': 'bg-sky-500', 'icon': 'bi-water'},
        'sirtustu': {'accent': 'sky', 'bg': 'bg-sky-500/10', 'border': 'border-sky-500/30', 'text': 'text-sky-600 dark:text-sky-400', 'bar': 'bg-sky-500', 'icon': 'bi-water'},
        'kurbağalama': {'accent': 'rose', 'bg': 'bg-rose-500/10', 'border': 'border-rose-500/30', 'text': 'text-rose-600 dark:text-rose-400', 'bar': 'bg-rose-500', 'icon': 'bi-shield-check'},
        'kurbagalama': {'accent': 'rose', 'bg': 'bg-rose-500/10', 'border': 'border-rose-500/30', 'text': 'text-rose-600 dark:text-rose-400', 'bar': 'bg-rose-500', 'icon': 'bi-shield-check'},
        'kelebek': {'accent': 'amber', 'bg': 'bg-amber-500/10', 'border': 'border-amber-500/30', 'text': 'text-amber-600 dark:text-amber-400', 'bar': 'bg-amber-500', 'icon': 'bi-fire'},
        'karışık': {'accent': 'indigo', 'bg': 'bg-indigo-500/10', 'border': 'border-indigo-500/30', 'text': 'text-indigo-600 dark:text-indigo-400', 'bar': 'bg-indigo-500', 'icon': 'bi-stars'},
        'karisik': {'accent': 'indigo', 'bg': 'bg-indigo-500/10', 'border': 'border-indigo-500/30', 'text': 'text-indigo-600 dark:text-indigo-400', 'bar': 'bg-indigo-500', 'icon': 'bi-stars'},
    }

    stil_list = []
    for stil_adi, st in stil_stats.items():
        st_ort = round(st['fina_total'] / st['fina_count'], 1) if st['fina_count'] > 0 else 0
        st_key = (stil_adi or '').strip().lower()
        st_meta = style_color_map.get(st_key, {'accent': 'slate', 'bg': 'bg-slate-500/10', 'border': 'border-slate-500/30', 'text': 'text-slate-600 dark:text-slate-400', 'bar': 'bg-slate-500', 'icon': 'bi-activity'})
        item = {
            'stil': stil_adi,
            'count': st['count'],
            'yuzde': round((st['count'] / toplam_yaris) * 100, 1) if toplam_yaris > 0 else 0,
            'ort_puan': st_ort,
            'best_fina': st['best_fina'],
            'best_race': st['best_race']
        }
        item.update(st_meta)
        stil_list.append(item)

    stil_list.sort(key=lambda x: x['count'], reverse=True)

    en_cok_yuzulen_stil = stil_list[0]['stil'] if stil_list else '-'

    # YAŞ VE CİNSİYET DİKKATE ALINARAK UZMANLIK BELİRLEME
    # TYF ve uluslararası yaş grupları elit/hedef FINA referans skalası
    AGE_BENCHMARKS = {
        'ERKEK': {10: 280, 11: 340, 12: 420, 13: 490, 14: 550, 15: 600, 16: 640, 17: 670, 18: 700, 19: 720},
        'KADIN': {10: 300, 11: 360, 12: 440, 13: 500, 14: 540, 15: 580, 16: 620, 17: 650, 18: 680, 19: 700}
    }
    gender_key = (sporcu.cinsiyet or 'ERKEK').upper()
    gender_benchmarks = AGE_BENCHMARKS.get(gender_key, AGE_BENCHMARKS['ERKEK'])

    # Sporcunun yarıştığı yaşlar ve son 2 aktif yaş dönemi (güncel uzmanlık dönemi)
    yaristigi_yaslar = sorted(set(r.hesaplanan_yas for r in tum_yarislar if r.hesaplanan_yas))
    guncel_yas_donemi = set(yaristigi_yaslar[-2:]) if len(yaristigi_yaslar) >= 2 else (set(yaristigi_yaslar) if yaristigi_yaslar else set())

    # Her stil için yaş & cinsiyet ağırlıklı skorlama
    stil_skorlari = {}
    for st_item in stil_list:
        stil_adi = st_item['stil']
        st_races = [r for r in tum_yarislar if (r.stil or '').strip() == stil_adi]
        if not st_races:
            continue

        # 1. Güncel / Olgunluk Dönemi Ortalaması (Küçük yaşlardaki çocukluk puanlarının günceli yanıltmaması için)
        recent_races = [r for r in st_races if r.hesaplanan_yas in guncel_yas_donemi] if guncel_yas_donemi else st_races
        recent_pts = [r.puan for r in recent_races if r.puan and r.puan > 0]
        recent_ort = (sum(recent_pts) / len(recent_pts)) if recent_pts else st_item['ort_puan']

        # 2. Yaş ve Cinsiyete Göre Nispi Verimlilik (O yaştaki FINA / Yaş Grubu Hedefi)
        verim_list = []
        for r in st_races:
            if r.puan and r.puan > 0:
                target_bench = gender_benchmarks.get(r.hesaplanan_yas, 500) if r.hesaplanan_yas else 500
                verim_list.append((r.puan / target_bench) * 100)
        yas_cinsiyet_verim = (sum(verim_list) / len(verim_list)) if verim_list else 100.0

        # 3. Kendi Yaş/Cinsiyet Grubunda Kürsü & Baraj Başarısı
        medals = sum(1 for r in st_races if str(r.sira).strip() in ('1', '2', '3'))
        barajlar = sum(1 for r in st_races if r.baraj and str(r.baraj).upper() not in ('HAYIR', 'GEÇMEDİ', 'GECMEDI', 'YOK', '-'))
        medal_rate = (medals / len(st_races)) * 100
        baraj_rate = (barajlar / len(st_races)) * 100

        # Birleşik Uzmanlık Skoru:
        # %40 Güncel Yaş Dönemi FINA'sı
        # %30 Yaş & Cinsiyet Hedefine Göre Nispi Verimlilik
        # %20 Yaş Grubundaki Kürsü & Baraj Oranı
        # %10 Yarış Deneyimi Hacmi
        score = (
            (recent_ort * 0.40) +
            (yas_cinsiyet_verim * 3.0) +
            ((medal_rate * 0.6 + baraj_rate * 0.4) * 1.5) +
            (min(len(st_races), 50) * 1.0)
        )
        stil_skorlari[stil_adi] = score

    if stil_skorlari:
        valid_stiller = [st for st in stil_skorlari if len([r for r in tum_yarislar if (r.stil or '').strip() == st]) >= 2]
        if valid_stiller:
            en_guclu_stil = max(valid_stiller, key=lambda s: stil_skorlari[s])
        else:
            en_guclu_stil = max(stil_skorlari, key=lambda s: stil_skorlari[s])
    else:
        en_guclu_stil = en_cok_yuzulen_stil
    aktif_yil_sayisi = (max(aktif_yillar) - min(aktif_yillar) + 1) if len(aktif_yillar) >= 2 else (1 if aktif_yillar else 0)

    # Sporcu Baş Harfleri (Avatar / Monogram)
    names = (sporcu.sporcu_adi or '').strip().split()
    initials = (names[0][0] + (names[-1][0] if len(names) > 1 else '')).upper() if names else 'S'
    guncel_yas = (timezone.now().year - sporcu.dogum_yili) if sporcu.dogum_yili else None

    # Kişiselleştirilmiş Atletizm & Performans Notu (Scout Summary)
    stil_counter = Counter(r.stil for r in tum_yarislar if r.stil)
    top_stiller = [st for st, _ in stil_counter.most_common(2)]
    top_stiller_str = " ve ".join(top_stiller) if top_stiller else "çeşitli"

    not_parts = []
    if top_stiller:
        not_parts.append(f"Ağırlıklı olarak {top_stiller_str} branşlarında yarışan {sporcu.sporcu_adi}, toplam {toplam_yaris} resmi yarışta havuza girdi.")
    else:
        not_parts.append(f"Kariyerinde toplam {toplam_yaris} resmi yarışta mücadele eden {sporcu.sporcu_adi},")

    if toplam_kursu > 0:
        not_parts.append(f"{toplam_kursu} kez kürsüye çıkarak (%{kursu_orani} podyum) istikrarlı bir madalya başarısı yakaladı.")
    
    if baraj_sayisi > 0:
        not_parts.append(f"Kariyerinde {baraj_sayisi} yarışta baraj derecesini geçmeyi başardı.")

    if best_race and best_race.puan:
        not_parts.append(f"Zirve performansını {best_race.mesafe}m {best_race.stil} branşında {best_race.derece} ({best_race.puan} FINA) ile kaydetti.")

    sporcu_notu = " ".join(not_parts) if not_parts else "Kayıtlı yarış verileri üzerinden gelişim grafiği takip edilmektedir."

    degerlendirme = {
        'initials': initials,
        'guncel_yas': guncel_yas,
        'sporcu_notu': sporcu_notu,
        'toplam_yaris': toplam_yaris,
        'toplam_puan': toplam_puan,
        'ort_puan': ort_puan,
        'best_race': best_race,
        'altin_sayisi': altin_sayisi,
        'gumus_sayisi': gumus_sayisi,
        'bronz_sayisi': bronz_sayisi,
        'toplam_kursu': toplam_kursu,
        'kursu_orani': kursu_orani,
        'baraj_sayisi': baraj_sayisi,
        'has_giris_analizi': has_giris_analizi,
        'karsilastirilan': karsilastirilan,
        'gelistiren_count': gelistiren_count,
        'gerileyen_count': gerileyen_count,
        'gelisim_orani': gelisim_orani,
        'ort_fark': ort_fark,
        'en_buyuk_gelisim': en_buyuk_gelisim,
        'stil_list': stil_list,
        'en_cok_yuzulen_stil': en_cok_yuzulen_stil,
        'en_guclu_stil': en_guclu_stil,
        'toplam_musabaka': len(musabaka_set),
        'aktif_yil_sayisi': aktif_yil_sayisi,
    }

    context = {
        'sporcu': sporcu,
        'son_yaris': son_yaris,
        'tarihce': tarihce,
        'pbs': pbs,
        'page_obj': page_obj,
        'total_races': total_filtered_races,
        'total_all_races': sporcu.toplam_yaris_sayisi,
        'secilen_kategori': kategori,
        'secilen_mesafe': mesafe_val,
        'secilen_sirala': sirala,
        'mevcut_stiller': mevcut_stiller,
        'mevcut_mesafeler': mevcut_mesafeler,
        'degerlendirme': degerlendirme,
    }
    return render(request, 'sonuclar/sporcu_detay.html', context)


def kulup_listesi(request):
    """Kulüpler listesi ve arama (İsteğe bağlı arama - On-demand)."""
    q = request.GET.get('q', '').strip()
    sirala = request.GET.get('sirala', 'yaris')

    has_query = bool(q)

    if not has_query:
        page_obj = None
        total_count = 0
    else:
        qs = Kulup.objects.all()
        if q:
            qs = qs.filter(Q(kulup_adi__icontains=q) | Q(il__icontains=q))

        if sirala == 'sporcu':
            qs = qs.order_by('-toplam_sporcu_sayisi')
        elif sirala == 'isim':
            qs = qs.order_by('kulup_adi')
        else:
            qs = qs.order_by('-toplam_yaris_sayisi')

        paginator = Paginator(qs, 30)
        page_number = request.GET.get('page')
        page_obj = paginator.get_page(page_number)
        total_count = paginator.count

    context = {
        'page_obj': page_obj,
        'has_query': has_query,
        'q': q,
        'sirala': sirala,
        'total_count': total_count,
    }
    if request.headers.get('HX-Request'):
        return render(request, 'sonuclar/partials/kulup_table_partial.html', context)
    return render(request, 'sonuclar/kulup_listesi.html', context)


def kulup_detay(request, pk):
    """Kulüp detay sayfası: Kulüp profili, iletişim/harita bilgileri ve anonim performans özeti."""
    kulup = get_object_or_404(Kulup, pk=pk)
    ozet = kulup.build_summary()

    instagram_username = ""
    instagram_handle = ""
    if kulup.instagram:
        ig_clean = kulup.instagram.strip().rstrip('/')
        ig_part = ig_clean.split('?')[0].split('/')[-1].lstrip('@')
        if ig_part and 'instagram.com' not in ig_part.lower():
            instagram_username = ig_part
            instagram_handle = f"@{ig_part}"

    context = {
        'kulup': kulup,
        'ozet': ozet,
        'instagram_username': instagram_username,
        'instagram_handle': instagram_handle,
    }
    return render(request, 'sonuclar/kulup_detay.html', context)


def yaris_sonuclari_ara(request):
    """Detaylı yarış sonuçları sorgulama ve filtreleme motoru (İsteğe bağlı arama - On-demand)."""
    q_sporcu = request.GET.get('sporcu', '').strip()
    q_kulup = request.GET.get('kulup', '').strip()
    q_musabaka = request.GET.get('musabaka', '').strip()
    stil = request.GET.get('stil', '').strip()
    mesafe = request.GET.get('mesafe', '').strip()
    cinsiyet = request.GET.get('cinsiyet', '').strip()
    yil = request.GET.get('yil', '').strip()

    has_filter = bool(q_sporcu or q_kulup or q_musabaka or stil or mesafe or cinsiyet or yil)

    if not has_filter:
        page_obj = None
        total_count = 0
    else:
        qs = YarisSonucu.objects.select_related('sporcu', 'kulup', 'event')

        if q_sporcu:
            qs = qs.filter(sporcu__sporcu_adi__icontains=q_sporcu)
        if q_kulup:
            qs = qs.filter(kulup__kulup_adi__icontains=q_kulup)
        if q_musabaka:
            qs = qs.filter(event__musabaka_adi__icontains=q_musabaka)
        if stil:
            qs = qs.filter(stil=stil)
        if mesafe and mesafe.isdigit():
            qs = qs.filter(mesafe=int(mesafe))
        if cinsiyet:
            qs = qs.filter(cinsiyet=cinsiyet)
        if yil and yil.isdigit():
            qs = qs.filter(event__yaris_tarihi_baslangic__startswith=yil)

        paginator = Paginator(qs, 30)
        page_number = request.GET.get('page')
        page_obj = paginator.get_page(page_number)
        total_count = paginator.count

    # Filtre seçenekleri
    stiller = ['Serbest', 'Sırtüstü', 'Kurbağalama', 'Kelebek', 'Karışık']
    mesafeler = [50, 100, 200, 400, 800, 1500]

    context = {
        'page_obj': page_obj,
        'has_filter': has_filter,
        'q_sporcu': q_sporcu,
        'q_kulup': q_kulup,
        'q_musabaka': q_musabaka,
        'stil': stil,
        'mesafe': mesafe,
        'cinsiyet': cinsiyet,
        'yil': yil,
        'stiller': stiller,
        'mesafeler': mesafeler,
        'total_count': total_count,
    }
    if request.headers.get('HX-Request'):
        return render(request, 'sonuclar/partials/yaris_sonuclari_table_partial.html', context)
    return render(request, 'sonuclar/yaris_sonuclari.html', context)


def api_sporcu_ara(request):
    """Canlı arama (autocomplete) için JSON endpoint (Cache + .only() optimize edilmiş)."""
    q = request.GET.get('term', '').strip() or request.GET.get('q', '').strip()
    if not q or len(q) < 2:
        return JsonResponse([], safe=False)

    cache_key = f'autocomplete_{q.lower()}'
    cached_res = cache.get(cache_key)
    if cached_res is not None:
        return JsonResponse(cached_res, safe=False)

    results = []
    sporcular = (
        Sporcu.objects.filter(sporcu_adi__icontains=q)
        .select_related('birincil_kulup')
        .only('id', 'sporcu_adi', 'yas_dogum_yili', 'birincil_kulup__kulup_adi')[:10]
    )
    for sp in sporcular:
        kulup_adi = sp.birincil_kulup.kulup_adi if sp.birincil_kulup else "Kulüpsüz"
        results.append({
            'id': sp.id,
            'label': f"{sp.sporcu_adi} ({sp.yas_dogum_yili} Yaş) - {kulup_adi}",
            'value': sp.sporcu_adi,
            'url': f"/sporcular/{sp.id}/"
        })
    cache.set(cache_key, results, 300)  # 5 dakika önbellek
    return JsonResponse(results, safe=False)


@csrf_exempt
def api_sporcu_eslestir(request):
    """
    Sporcu Eşleştirme API'si (Açık / Yetkisiz Endpoint)
    ----------------------------------------------------
    GET veya POST parametreleriyle gelen sporcu adı ve doğum tarihi/yılına göre
    veritabanındaki Sporcu kayıtlarını sorgular.

    - Tam Eşleşme varsa: Doğrudan bulunan_id ve sporcu detayını döner.
    - Tam Eşleşme yoksa: En yüksek benzerlik puanına sahip muhtemel sporcuları liste halinde döner.
    """
    name = ""
    birth_info = None
    club = None
    limit = 10

    if request.method == 'POST':
        if request.content_type and 'application/json' in request.content_type:
            try:
                data = json.loads(request.body.decode('utf-8'))
            except Exception:
                data = {}
        else:
            data = request.POST

        name = data.get('sporcu_adi') or data.get('ad_soyad') or data.get('ad') or data.get('name') or data.get('sporcu') or ''
        birth_info = data.get('dogum_yili') or data.get('dogum_tarihi') or data.get('birth_date') or data.get('yb')
        club = data.get('kulup') or data.get('club')
        gender = data.get('cinsiyet') or data.get('gender')
        if data.get('limit'):
            try:
                limit = int(data.get('limit'))
            except Exception:
                limit = 10
    else:
        name = request.GET.get('sporcu_adi') or request.GET.get('ad_soyad') or request.GET.get('ad') or request.GET.get('name') or request.GET.get('q') or ''
        birth_info = request.GET.get('dogum_yili') or request.GET.get('dogum_tarihi') or request.GET.get('birth_date') or request.GET.get('yb')
        club = request.GET.get('kulup') or request.GET.get('club')
        gender = request.GET.get('cinsiyet') or request.GET.get('gender')
        if request.GET.get('limit'):
            try:
                limit = int(request.GET.get('limit'))
            except Exception:
                limit = 10

    res = match_athlete(name=name, birth_year_or_date=birth_info, club=club, gender=gender, limit=limit)
    status_code = 200 if res.get("durum") in ["basarili", "bulunamadi"] else 400
    return JsonResponse(res, status=status_code, json_dumps_params={'ensure_ascii': False})


def sporcu_eslestir_sayfasi(request):
    """
    Sporcu Eşleştirme Test ve Arama Arayüzü (Web Arayüzü)
    """
    name = request.GET.get('ad', '').strip()
    birth_info = request.GET.get('dogum_yili', '').strip()
    club = request.GET.get('kulup', '').strip()
    cinsiyet = request.GET.get('cinsiyet', '').strip()

    sonuc = None
    en_iyi_dereceler = []
    if name:
        sonuc = match_athlete(name=name, birth_year_or_date=birth_info, club=club, gender=cinsiyet)
        if sonuc and sonuc.get("bulunan_id"):
            sp = Sporcu.objects.filter(id=sonuc["bulunan_id"]).first()
            if sp:
                en_iyi_dereceler = sp.en_iyi_dereceler()

    context = {
        'ad': name,
        'dogum_yili': birth_info,
        'kulup': club,
        'cinsiyet': cinsiyet,
        'sonuc': sonuc,
        'en_iyi_dereceler': en_iyi_dereceler,
    }
    if request.headers.get('HX-Request'):
        return render(request, 'sonuclar/partials/sporcu_eslestir_sonuc_partial.html', context)
    return render(request, 'sonuclar/sporcu_eslestir.html', context)


@csrf_exempt
def api_sporcu_sonuclari(request, sporcu_id=None, kategori=None, mesafe=None):
    """
    Sporcu ID ile Kategori ve Mesafe Bazında Sonuçlar API'si
    -------------------------------------------------------
    GET veya POST ile gelen sporcu ID'sine göre sporcunun:
    1. Belirli bir kategori (stil) ve mesafe seçilmişse o branştaki tüm sonuç listesini ve en iyi derecesini (PB)
    2. Herhangi bir kategori seçilmemişse stil ve mesafe bazındaki kişisel en iyi derecelerini (PB özeti)
    JSON formatında döner.
    """
    if request.method == 'OPTIONS':
        resp = JsonResponse({}, status=200)
        resp["Access-Control-Allow-Origin"] = "*"
        resp["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        resp["Access-Control-Allow-Headers"] = "Content-Type, X-Requested-With, Accept"
        return resp

    target_id = sporcu_id
    kategori_filter = kategori
    mesafe_filter = mesafe
    sirala = 'tarih'
    tum_yarislar = False

    if request.method == 'POST':
        if request.content_type and 'application/json' in request.content_type:
            try:
                data = json.loads(request.body.decode('utf-8'))
            except Exception:
                data = {}
        else:
            data = request.POST

        if not target_id:
            target_id = data.get('sporcu_id') or data.get('id') or data.get('bulunan_id')
        if not kategori_filter:
            kategori_filter = data.get('kategori') or data.get('stil') or data.get('brans')
        if mesafe_filter is None:
            mesafe_filter = data.get('mesafe')
        sirala = data.get('sirala') or sirala
        tum_yarislar = str(data.get('tum_yarislar', '')).lower() in ('1', 'true', 'yes') or str(data.get('tum_sonuclar', '')).lower() in ('1', 'true', 'yes')
    else:
        if not target_id:
            target_id = request.GET.get('sporcu_id') or request.GET.get('id') or request.GET.get('bulunan_id')
        if not kategori_filter:
            kategori_filter = request.GET.get('kategori') or request.GET.get('stil') or request.GET.get('brans')
        if mesafe_filter is None:
            mesafe_filter = request.GET.get('mesafe')
        sirala = request.GET.get('sirala') or sirala
        tum_yarislar = str(request.GET.get('tum_yarislar', '')).lower() in ('1', 'true', 'yes') or str(request.GET.get('tum_sonuclar', '')).lower() in ('1', 'true', 'yes')

    if not target_id:
        return JsonResponse({
            "durum": "gecersiz_istek",
            "mesaj": "Geçerli bir sporcu ID'si belirtilmelidir (örn: ?sporcu_id=441 veya /api/sporcular/441/sonuclar/).",
            "sporcu": None,
            "en_iyi_sonuclar": [],
            "sonuclar": []
        }, status=400, json_dumps_params={'ensure_ascii': False})

    try:
        target_id = int(str(target_id).strip())
    except (ValueError, TypeError):
        return JsonResponse({
            "durum": "gecersiz_istek",
            "mesaj": f"Geçersiz sporcu ID formatı: '{target_id}'. ID bir tamsayı olmalıdır.",
            "sporcu": None,
            "en_iyi_sonuclar": [],
            "sonuclar": []
        }, status=400, json_dumps_params={'ensure_ascii': False})

    try:
        sp = Sporcu.objects.select_related('birincil_kulup').get(id=target_id)
    except Sporcu.DoesNotExist:
        return JsonResponse({
            "durum": "bulunamadi",
            "mesaj": f"ID: {target_id} olan sporcu veritabanında bulunamadı.",
            "sporcu": None,
            "en_iyi_sonuclar": [],
            "sonuclar": []
        }, status=404, json_dumps_params={'ensure_ascii': False})

    aktif_k = sp.aktif_kulup()
    okul_adi = sp.okul()

    sporcu_data = {
        "id": sp.id,
        "sporcu_adi": sp.sporcu_adi,
        "dogum_yili": sp.dogum_yili,
        "yas_dogum_yili": sp.yas_dogum_yili,
        "cinsiyet": sp.cinsiyet,
        "kulup": aktif_k.kulup_adi if aktif_k else (sp.birincil_kulup.kulup_adi if sp.birincil_kulup else "Kulüpsüz / Ferdi"),
        "okul": okul_adi,
        "toplam_yaris_sayisi": sp.toplam_yaris_sayisi,
        "ilk_yaris_tarihi": sp.ilk_yaris_tarihi,
        "son_yaris_tarihi": sp.son_yaris_tarihi,
        "profil_url": f"/sporcular/{sp.id}/"
    }

    # Kulüp Tarihçesi (Tarihe göre: Aktif ve en yeni kulüp en üstte)
    tarihce_list = []
    for t in sp.kulup_tarihcesi.select_related('kulup').order_by('-aktif_kulup_mu', '-son_yaris_tarihi', '-ilk_yaris_tarihi'):
        tarihce_list.append({
            "kulup_id": t.kulup.id,
            "kulup_adi": t.kulup.kulup_adi,
            "okul_mu": t.kulup.okul_mu,
            "aktif_kulup_mu": t.aktif_kulup_mu,
            "toplam_yaris_sayisi": t.toplam_yaris_sayisi,
            "ilk_yaris_tarihi": t.ilk_yaris_tarihi,
            "son_yaris_tarihi": t.son_yaris_tarihi,
            "donem_sirasi": t.donem_sirasi
        })

    # Mesafe int dönüşümü
    mesafe_val = None
    if mesafe_filter is not None and str(mesafe_filter).strip():
        try:
            mesafe_val = int(str(mesafe_filter).strip())
        except (ValueError, TypeError):
            pass

    kategori_str = str(kategori_filter).strip() if kategori_filter else ""

    # Kişisel En İyi Dereceler (PB listesi)
    pbs = sp.en_iyi_dereceler()
    pb_list = []
    for pb in pbs:
        if kategori_str and kategori_str.lower() not in (pb.stil or '').lower():
            continue
        if mesafe_val is not None and pb.mesafe != mesafe_val:
            continue

        pb_list.append({
            "etkinlik": f"{pb.mesafe}m {pb.stil}" if pb.mesafe and pb.stil else (pb.stil or ""),
            "mesafe": pb.mesafe,
            "stil": pb.stil,
            "derece": pb.derece,
            "derece_saniye": pb.derece_saniye,
            "puan": pb.puan,
            "sira": pb.sira,
            "baraj": pb.baraj,
            "tarih": pb.yaris_tarihi_baslangic or pb.yaris_tarihi_ham,
            "musabaka_adi": pb.musabaka_adi,
            "sehir": pb.sehir,
            "kulup": pb.kulup.kulup_adi if pb.kulup else "",
            "kulup_okul_mu": pb.kulup.okul_mu if pb.kulup else 0
        })

    # Kategori veya Mesafe filtresi verilmişse (veya tum_yarislar istenmişse)
    # sporcunun o branştaki tüm sonuçlarını liste halinde dön
    if kategori_str or mesafe_val is not None:
        races_qs = sp.yaris_sonuclari.select_related('kulup', 'event')
        if kategori_str:
            races_qs = races_qs.filter(stil__icontains=kategori_str)
        if mesafe_val is not None:
            races_qs = races_qs.filter(mesafe=mesafe_val)

        # Sıralama
        if sirala == 'derece':
            races_qs = races_qs.order_by('derece_saniye', '-event__yaris_tarihi_baslangic')
        elif sirala in ('tarih_asc', 'eskiden_yeniye', 'kronolojik'):
            races_qs = races_qs.order_by('event__yaris_tarihi_baslangic', 'id')
        else:
            races_qs = races_qs.order_by('-event__yaris_tarihi_baslangic', '-id')

        # O branştaki en iyi derece (PB) tespiti
        valid_pb_race = races_qs.filter(
            derece_saniye__isnull=False,
            derece_saniye__gt=0
        ).order_by('derece_saniye').first()

        best_race_dict = None
        if valid_pb_race:
            best_race_dict = {
                "id": valid_pb_race.id,
                "etkinlik": f"{valid_pb_race.mesafe}m {valid_pb_race.stil}" if valid_pb_race.mesafe and valid_pb_race.stil else (valid_pb_race.stil or ""),
                "mesafe": valid_pb_race.mesafe,
                "stil": valid_pb_race.stil,
                "derece": valid_pb_race.derece,
                "derece_saniye": valid_pb_race.derece_saniye,
                "puan": valid_pb_race.puan,
                "sira": valid_pb_race.sira,
                "baraj": valid_pb_race.baraj,
                "tarih": valid_pb_race.yaris_tarihi_baslangic or valid_pb_race.yaris_tarihi_ham,
                "musabaka_adi": valid_pb_race.musabaka_adi,
                "sehir": valid_pb_race.sehir,
                "kulup": valid_pb_race.kulup.kulup_adi if valid_pb_race.kulup else "",
                "kulup_okul_mu": valid_pb_race.kulup.okul_mu if valid_pb_race.kulup else 0
            }

        filtered_results_list = []
        for y in races_qs:
            filtered_results_list.append({
                "id": y.id,
                "tarih": y.yaris_tarihi_baslangic or y.yaris_tarihi_ham,
                "musabaka_adi": y.musabaka_adi,
                "sehir": y.sehir,
                "mesafe": y.mesafe,
                "stil": y.stil,
                "etkinlik": f"{y.mesafe}m {y.stil}" if y.mesafe and y.stil else (y.stil or ""),
                "derece": y.derece,
                "derece_saniye": y.derece_saniye,
                "puan": y.puan,
                "sira": y.sira,
                "seri": y.seri,
                "kulvar": y.kulvar,
                "giris_derecesi": y.giris_derecesi,
                "baraj": y.baraj,
                "kulup": y.kulup.kulup_adi if y.kulup else "",
                "kulup_okul_mu": y.kulup.okul_mu if y.kulup else 0,
                "yas_grubu": y.yas_grubu,
                "sporcu_yasi": y.hesaplanan_yas or y.sporcu_yas,
                "kisisel_en_iyi_mi": bool(valid_pb_race and y.id == valid_pb_race.id)
            })

        # Sadece en_iyi_derece ve sonuclar döner
        resp = JsonResponse({
            "en_iyi_derece": best_race_dict,
            "sonuclar": filtered_results_list
        }, status=200, json_dumps_params={'ensure_ascii': False})
        resp["Access-Control-Allow-Origin"] = "*"
        resp["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        resp["Access-Control-Allow-Headers"] = "Content-Type, X-Requested-With, Accept"
        return resp

    # Kategori veya mesafe belirtilmemişse
    resp = JsonResponse({
        "en_iyi_derece": pb_list,
        "sonuclar": pb_list
    }, status=200, json_dumps_params={'ensure_ascii': False})
    resp["Access-Control-Allow-Origin"] = "*"
    resp["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    resp["Access-Control-Allow-Headers"] = "Content-Type, X-Requested-With, Accept"
    return resp


def canli_yaris_listesi(request):
    """Canlı yarışların listelendiği ve yeni linkin eklendiği panel."""
    if request.method == "POST":
        canli_url = request.POST.get("canli_url", "").strip()
        reglaman_linki = request.POST.get("reglaman_linki", "").strip()
        musabaka_adi = request.POST.get("musabaka_adi", "").strip()
        if canli_url:
            sehir_val = None
            tarih_val = None
            start_d, end_d = '', ''
            try:
                from .live_helpers import fetch_meet_pdf_urls
                title_scraped, city_scraped, date_scraped, start_d, end_d, _ = fetch_meet_pdf_urls(canli_url)
                if not musabaka_adi and title_scraped:
                    musabaka_adi = title_scraped
                sehir_val = city_scraped
                tarih_val = date_scraped or start_d
            except Exception:
                pass

            if not sehir_val:
                m_url_city = re.search(r'canli\.tyf\.gov\.tr/([a-zA-ZçğıöşüÇĞİÖŞÜ]+)/', canli_url)
                if m_url_city:
                    c_raw = m_url_city.group(1).lower()
                    if c_raw not in ('live', 'canli', 'canlı', 'results', 'sonuc', 'sonuclar', 'yaris'):
                        first_up = 'İ' if c_raw[0] == 'i' else ('I' if c_raw[0] == 'ı' else c_raw[0].upper())
                        sehir_val = first_up + c_raw[1:]

            event_obj = None
            if musabaka_adi:
                ev_qs = Event.objects.filter(musabaka_adi=musabaka_adi)
                if sehir_val:
                    ev_qs = ev_qs.filter(sehir__iexact=sehir_val)
                if start_d:
                    ev_qs = ev_qs.filter(yaris_tarihi_baslangic=start_d)
                event_obj = ev_qs.first()
                if not event_obj:
                    event_obj = Event.objects.create(
                        musabaka_adi=musabaka_adi,
                        sehir=sehir_val,
                        yaris_tarihi_baslangic=start_d,
                        yaris_tarihi_bitis=end_d,
                        yaris_tarihi_ham=tarih_val or '',
                        kaynak_turu="CANLI_TAKIP"
                    )

            parsed_barajlar = {}
            if reglaman_linki:
                try:
                    from .local_baraj_parser import fetch_and_parse_reglaman_barajlar
                    parsed_barajlar = fetch_and_parse_reglaman_barajlar(reglaman_linki, timeout=10)
                except Exception:
                    parsed_barajlar = {}

            yaris = CanliYaris.objects.create(
                event=event_obj,
                canli_url=canli_url,
                reglaman_linki=reglaman_linki or None,
                barajlar=parsed_barajlar,
                musabaka_adi=musabaka_adi or None,
                sehir=sehir_val,
                tarih=tarih_val,
                durum="BEKLIYOR"
            )
            try:
                from sonuclar.live_redis import bump_live_version
                bump_live_version(yaris.id)
            except Exception:
                pass
            baraj_sayisi = len(parsed_barajlar.get("barajlar") or []) if isinstance(parsed_barajlar, dict) else 0
            ek_bilgi = f" ({baraj_sayisi} baraj kuralı yüklendi)" if baraj_sayisi else ""
            messages.success(request, f"Canlı yarış linki eklendi: {yaris.canli_url}{ek_bilgi}")
            return redirect("sonuclar:canli_yaris_listesi")
        else:
            messages.error(request, "Lütfen geçerli bir canlı yarış linki girin.")

    from .live_helpers import parse_tr_date_range

    def _canli_yaris_sort_key(y):
        iso_date = ""
        if y.event_id and y.event and y.event.yaris_tarihi_baslangic:
            cand = str(y.event.yaris_tarihi_baslangic).strip()
            if re.match(r"^\d{4}-\d{2}-\d{2}$", cand):
                iso_date = cand
        if not iso_date:
            raw_t = (y.gosterilen_tarih or "").strip()
            if raw_t and raw_t != "-":
                m_iso = re.search(r"(\d{4}-\d{2}-\d{2})", raw_t)
                if m_iso:
                    iso_date = m_iso.group(1)
                else:
                    iso_date, _ = parse_tr_date_range(raw_t)
        ts = y.olusturulma_tarihi.timestamp() if y.olusturulma_tarihi else 0.0
        return (iso_date or "", ts, y.id)

    yarislar = sorted(
        CanliYaris.objects.all().select_related('event'),
        key=_canli_yaris_sort_key,
        reverse=True,
    )
    return render(request, "sonuclar/canli_yarislar.html", {"yarislar": yarislar})


def canli_yaris_tara(request, pk):
    """Canlı yarışı takibe alır ('ISLENIYOR') ve 2. Servisi (10 sn dinleme motoru) başlatır."""
    if request.method != "POST":
        return redirect("sonuclar:canli_yaris_listesi")

    yaris = get_object_or_404(CanliYaris, pk=pk)
    yaris.durum = "ISLENIYOR"
    yaris.hata_mesaji = None
    yaris.son_islem_tarihi = timezone.now()
    yaris.save(update_fields=["durum", "hata_mesaji", "son_islem_tarihi"])
    try:
        from sonuclar.live_redis import bump_live_version
        bump_live_version(yaris.id)
    except Exception:
        pass

    # 2. Servis arka planda değilse uyandır
    try:
        from sonuclar.local_live_engine import start_daemon_background
        start_daemon_background()
    except Exception as e:
        messages.warning(request, f"Motor başlatılırken uyarı: {e}")

    messages.success(request, f"'{yaris.musabaka_adi or yaris.canli_url}' canlı takibe alındı. Motor 10 saniyelik dinlemeye başladı.")
    return redirect("sonuclar:canli_yaris_listesi")


def canli_yaris_durdur(request, pk):
    """Yarışın canlı takibini durdurur ('BEKLIYOR')."""
    if request.method != "POST":
        return redirect("sonuclar:canli_yaris_listesi")

    yaris = get_object_or_404(CanliYaris, pk=pk)
    yaris.durum = "BEKLIYOR"
    yaris.son_islem_tarihi = timezone.now()
    yaris.save(update_fields=["durum", "son_islem_tarihi"])
    try:
        from sonuclar.live_redis import bump_live_version
        bump_live_version(yaris.id)
    except Exception:
        pass

    # Başka aktif yarış kalmadıysa daemon'ı kapat
    has_other_active = CanliYaris.objects.filter(durum="ISLENIYOR").exists()
    if not has_other_active:
        try:
            from sonuclar.local_live_engine import stop_daemon
            stop_daemon()
        except Exception:
            pass

    messages.info(request, f"'{yaris.musabaka_adi or yaris.canli_url}' canlı takibi durduruldu.")
    return redirect("sonuclar:canli_yaris_listesi")


def canli_yaris_baraj_guncelle(request, pk):
    """Reglaman linkinden barajları okuyup mevcut yarış sonuçlarına uygular (mevcut barajları korur)."""
    if request.method != "POST":
        return redirect("sonuclar:canli_yaris_listesi")

    yaris = get_object_or_404(CanliYaris, pk=pk)
    from .local_baraj_parser import fetch_and_parse_reglaman_barajlar, evaluate_baraj_for_result
    from .fina_calculator import detect_course

    if yaris.reglaman_linki and (
        not isinstance(yaris.barajlar, dict) or not yaris.barajlar.get("barajlar")
    ):
        try:
            parsed = fetch_and_parse_reglaman_barajlar(yaris.reglaman_linki)
            if parsed and parsed.get("barajlar"):
                yaris.barajlar = parsed
                yaris.save(update_fields=["barajlar"])
        except Exception as exc:
            messages.error(request, f"Reglaman barajları okunamadı: {exc}")
            return redirect("sonuclar:canli_yaris_listesi")

    if not isinstance(yaris.barajlar, dict) or not yaris.barajlar.get("barajlar"):
        messages.warning(request, "Bu yarış için tanımlı reglaman barajı bulunamadı.")
        return redirect("sonuclar:canli_yaris_listesi")

    if not yaris.event_id:
        messages.info(request, f"{len(yaris.barajlar['barajlar'])} baraj kuralı yüklü; henüz bağlı müsabaka sonucu yok.")
        return redirect("sonuclar:canli_yaris_listesi")

    course = detect_course(yaris.event.musabaka_adi or yaris.musabaka_adi or "")
    updated = 0
    for r in YarisSonucu.objects.filter(event_id=yaris.event_id).select_related("sporcu"):
        if not r.derece_saniye or (
            r.uyari_notu and any(x in r.uyari_notu for x in ("DSQ", "DNS", "DNF", "EXH"))
        ):
            continue
        if r.baraj and r.baraj.strip() and r.baraj.strip() != "-":
            continue
        by = r.sporcu.dogum_yili if r.sporcu else None
        passed = evaluate_baraj_for_result(
            yaris.barajlar,
            cinsiyet=r.cinsiyet,
            mesafe=r.mesafe,
            stil=r.stil,
            derece_saniye=r.derece_saniye,
            birth_year=by,
            yas=r.hesaplanan_yas,
            course=course,
        )
        if passed:
            r.baraj = passed[:50]
            r.save(update_fields=["baraj"])
            updated += 1

    try:
        from sonuclar.live_redis import bump_live_version, publish_live_update
        if updated > 0:
            new_ver = publish_live_update(
                yaris.id,
                event_type="baraj_update",
                payload={"updated_count": updated},
            )
            if new_ver is not None:
                from mobile_api.views_live import warm_live_meet_snapshot
                warm_live_meet_snapshot(yaris.id, version=new_ver)
        else:
            bump_live_version(yaris.id)
    except Exception:
        pass

    messages.success(
        request,
        f"'{yaris.musabaka_adi or yaris.canli_url}' için baraj kontrolü tamamlandı: {updated} yeni sonuca baraj işlendi.",
    )
    return redirect("sonuclar:canli_yaris_listesi")


def canli_yaris_sil(request, pk):
    """Canlı yarış kaydını ve buna bağlı dosya ile sonuçları siler."""
    if request.method == "POST":
        yaris = get_object_or_404(CanliYaris, pk=pk)
        yaris_adi = yaris.musabaka_adi or yaris.canli_url
        event = yaris.event

        with transaction.atomic():
            # 1. Bu canlı yarışa bağlı dosyaları belirle
            q_dosya = Q(canli_yaris=yaris)
            if event:
                q_dosya |= Q(event=event)
            dosyalar_qs = CanliYarisDosya.objects.filter(q_dosya)
            dosya_ids = list(dosyalar_qs.values_list('id', flat=True))

            # 2. Bu canlı yarışa bağlı sonuçları belirle
            q_sonuc = Q(canli_dosya_id__in=dosya_ids)
            if event:
                baska_canli_yaris = CanliYaris.objects.filter(event=event).exclude(pk=yaris.pk).exists()
                diger_kaynak_sonucu = YarisSonucu.objects.filter(event=event).exclude(
                    kaynak_turu__in=["CANLI_SONUC", "CANLI_START_LISTESI"]
                ).exists()

                if not baska_canli_yaris and not diger_kaynak_sonucu:
                    q_sonuc |= Q(event=event)
                else:
                    q_sonuc |= Q(event=event, kaynak_turu__in=["CANLI_SONUC", "CANLI_START_LISTESI"])

            sonuclar_qs = YarisSonucu.objects.filter(q_sonuc)

            # İstatistikleri güncellenecek sporcu, kulüp ve tarihçeleri topla
            affected_sporcu_ids = list(sonuclar_qs.exclude(sporcu__isnull=True).values_list('sporcu_id', flat=True).distinct())
            affected_kulup_ids = list(sonuclar_qs.exclude(kulup__isnull=True).values_list('kulup_id', flat=True).distinct())
            affected_tarihce_ids = list(sonuclar_qs.exclude(sporcu_kulup_tarihce__isnull=True).values_list('sporcu_kulup_tarihce_id', flat=True).distinct())

            # 3. Sonuçları sil
            silinen_sonuc_sayisi, _ = sonuclar_qs.delete()

            # 4. Dosyaları sil
            silinen_dosya_sayisi, _ = dosyalar_qs.delete()

            # 5. Event kaydını kontrol et
            if event:
                baska_canli_yaris = CanliYaris.objects.filter(event=event).exclude(pk=yaris.pk).exists()
                kalan_sonuc = YarisSonucu.objects.filter(event=event).exists()
                if not baska_canli_yaris and not kalan_sonuc:
                    event.delete()
                else:
                    event.toplam_yaris_sayisi = YarisSonucu.objects.filter(event=event).count()
                    event.toplam_sporcu_sayisi = YarisSonucu.objects.filter(event=event).values('sporcu_id').distinct().count()
                    event.save(update_fields=['toplam_yaris_sayisi', 'toplam_sporcu_sayisi'])

            # 6. Canlı yarış kaydını sil
            yaris.delete()

            # 7. Etkilenen sporcu ve kulüp istatistiklerini güncelle
            if affected_sporcu_ids:
                sporcular = Sporcu.objects.filter(id__in=affected_sporcu_ids).annotate(
                    toplam=Count('yaris_sonuclari')
                )
                for sp in sporcular:
                    sp.toplam_yaris_sayisi = sp.toplam
                Sporcu.objects.bulk_update(sporcular, ['toplam_yaris_sayisi'])

            if affected_kulup_ids:
                kulupler = Kulup.objects.filter(id__in=affected_kulup_ids).annotate(
                    toplam=Count('yaris_sonuclari')
                )
                for kl in kulupler:
                    kl.toplam_yaris_sayisi = kl.toplam
                Kulup.objects.bulk_update(kulupler, ['toplam_yaris_sayisi'])

            if affected_tarihce_ids:
                tarihceler = SporcuKulupTarihce.objects.filter(id__in=affected_tarihce_ids).annotate(
                    toplam=Count('yaris_sonuclari')
                )
                for th in tarihceler:
                    th.toplam_yaris_sayisi = th.toplam
                SporcuKulupTarihce.objects.bulk_update(tarihceler, ['toplam_yaris_sayisi'])

        try:
            from sonuclar.live_redis import bump_live_version
            bump_live_version(pk)
        except Exception:
            pass

        detaylar = []
        if silinen_dosya_sayisi:
            detaylar.append(f"{silinen_dosya_sayisi} dosya")
        if silinen_sonuc_sayisi:
            detaylar.append(f"{silinen_sonuc_sayisi} sonuç")

        if detaylar:
            messages.success(request, f"'{yaris_adi}' canlı yarış kaydı, bağlı {', '.join(detaylar)} ile birlikte silindi.")
        else:
            messages.success(request, f"'{yaris_adi}' canlı yarış kaydı silindi.")
    return redirect("sonuclar:canli_yaris_listesi")


def api_canli_yarislar_durum(request):
    """
    Arayüzün durumları canlı yenilemesi için JSON liste döner.
    Ayrıca çalışan 2. Servis (Daemon) durumunu ve PID'sini de bildirir.
    """
    from sonuclar.local_live_engine import get_running_daemon_pid
    daemon_pid = get_running_daemon_pid()
    yarislar = CanliYaris.objects.all().values(
        "id", "musabaka_adi", "durum", "toplam_start_listesi",
        "islenen_start_listesi", "toplam_sonuc_listesi", "islenen_sonuc_listesi",
        "eklenen_kayit_sayisi", "hata_mesaji"
    )
    return JsonResponse({
        "yarislar": list(yarislar),
        "daemon_aktif": daemon_pid is not None,
        "daemon_pid": daemon_pid,
    })


def api_canli_yaris_detay(request, pk):
    """
    Belirli bir canlı yarışın taranan dosyalarını ve son sunucu loglarını döner.
    Web modalında ilerleme ve log takibi için kullanılır.
    """
    from pathlib import Path
    yaris = get_object_or_404(CanliYaris, pk=pk)
    q_filter = Q(canli_yaris=yaris)
    if yaris.event_id:
        q_filter |= Q(event_id=yaris.event_id)

    dosyalar_qs = CanliYarisDosya.objects.filter(q_filter).order_by("-son_islem_tarihi", "dosya_adi")[:100]
    dosyalar = []
    for d in dosyalar_qs:
        dosyalar.append({
            "dosya_adi": d.dosya_adi,
            "dosya_turu": d.dosya_turu,
            "durum": d.durum,
            "kayit_sayisi": d.kayit_sayisi,
            "hata_mesaji": d.hata_mesaji or "",
            "son_islem_tarihi": d.son_islem_tarihi.strftime("%d.%m.%Y %H:%M") if d.son_islem_tarihi else "-",
        })

    log_lines = []
    log_path = Path("/home/ubuntu/app/live_runner.log")
    if log_path.exists():
        try:
            with open(log_path, "r", encoding="utf-8", errors="ignore") as f:
                all_lines = f.readlines()
                log_lines = [l.strip() for l in all_lines[-40:] if l.strip()]
        except Exception:
            pass

    return JsonResponse({
        "id": yaris.id,
        "musabaka_adi": yaris.musabaka_adi or yaris.canli_url,
        "durum": yaris.durum,
        "eklenen_kayit_sayisi": yaris.eklenen_kayit_sayisi,
        "islenen_start_listesi": yaris.islenen_start_listesi,
        "toplam_start_listesi": yaris.toplam_start_listesi,
        "islenen_sonuc_listesi": yaris.islenen_sonuc_listesi,
        "toplam_sonuc_listesi": yaris.toplam_sonuc_listesi,
        "hata_mesaji": yaris.hata_mesaji or "",
        "dosyalar": dosyalar,
        "loglar": log_lines,
    })


def musabaka_listesi(request):
    """Müsabakalar (Events) listesi ve arama sayfası (İsteğe bağlı arama - On-demand)."""
    q = request.GET.get('q', '').strip()
    sehir = request.GET.get('sehir', '').strip()
    yil = request.GET.get('yil', '').strip()

    has_query = bool(q or sehir or yil)

    if not has_query:
        page_obj = None
        total_count = 0
    else:
        qs = Event.objects.all()
        if q:
            qs = qs.filter(musabaka_adi__icontains=q)
        if sehir:
            qs = qs.filter(sehir__icontains=sehir)
        if yil and yil.isdigit():
            qs = qs.filter(yaris_tarihi_baslangic__startswith=yil)

        paginator = Paginator(qs, 30)
        page_number = request.GET.get('page')
        page_obj = paginator.get_page(page_number)
        total_count = paginator.count

    sehirler = cache.get('distinct_event_cities')
    if sehirler is None:
        sehirler = list(Event.objects.exclude(sehir__isnull=True).exclude(sehir='').values_list('sehir', flat=True).distinct().order_by('sehir'))
        cache.set('distinct_event_cities', sehirler, 3600)  # 1 saat önbellek

    context = {
        'page_obj': page_obj,
        'has_query': has_query,
        'q': q,
        'sehir': sehir,
        'yil': yil,
        'sehirler': sehirler,
        'total_count': total_count,
    }
    if request.headers.get('HX-Request'):
        return render(request, 'sonuclar/partials/musabaka_table_partial.html', context)
    return render(request, 'sonuclar/musabaka_listesi.html', context)


def heal_live_meet_records(event):
    """
    Canlı yarışlarda veya startlist kayıtlarında yaris_no eksik olan veya
    start listesi olup derece!='Bekleniyor' olan YarisSonucu kayıtlarını otomatik iyileştirir.
    """
    needs_healing = event.yaris_sonuclari.filter(
        Q(yaris_no__isnull=True) | Q(yaris_no='') | (Q(kaynak_turu='CANLI_START_LISTESI') & ~Q(derece='Bekleniyor'))
    ).exists()
    if not needs_healing:
        return

    changed = False

    # 1. Eksik yaris_no'ları bağlı CanliYarisDosya üzerinden doldur
    from .models import CanliYaris, CanliYarisDosya
    for dosya in CanliYarisDosya.objects.filter(event=event).exclude(yaris_no__isnull=True).exclude(yaris_no=""):
        if dosya.yaris_no:
            upd = event.yaris_sonuclari.filter(
                canli_dosya=dosya
            ).filter(Q(yaris_no__isnull=True) | Q(yaris_no="")).update(yaris_no=dosya.yaris_no)
            if upd:
                changed = True

    # 2. Start listesi kayıtlarında derece!='Bekleniyor' olanları tek UPDATE ile hızlıca onar
    start_dosya_ids = CanliYarisDosya.objects.filter(event=event, dosya_turu="START_LISTESI").values_list("id", flat=True)
    q_start = Q(kaynak_turu="CANLI_START_LISTESI")
    if start_dosya_ids:
        q_start |= Q(canli_dosya_id__in=start_dosya_ids)

    # Giriş derecesi boş olanlarda derece bilgisini giris_derecesi'ne aktar
    upd_entry = event.yaris_sonuclari.filter(q_start).filter(
        Q(giris_derecesi__isnull=True) | Q(giris_derecesi="")
    ).exclude(derece="Bekleniyor").exclude(derece__isnull=True).update(giris_derecesi=F("derece"))
    if upd_entry:
        changed = True

    # Bekleyen start kayıtlarını normalize et
    upd_wait = event.yaris_sonuclari.filter(q_start).exclude(derece="Bekleniyor").update(
        derece="Bekleniyor",
        derece_saniye=None,
        sira=None,
        puan=None,
        kaynak_turu="CANLI_START_LISTESI"
    )
    if upd_wait:
        changed = True

    # 3. Hala yaris_no'su boş olan sonuçlar varsa (mesafe, stil, cinsiyet) kombinasyonuna göre sıra ata
    empty_combos = list(
        event.yaris_sonuclari.filter(Q(yaris_no__isnull=True) | Q(yaris_no=""))
        .values("mesafe", "stil", "cinsiyet")
        .distinct()
    )
    if empty_combos:
        existing_max = 0
        for y in event.yaris_sonuclari.exclude(yaris_no__isnull=True).exclude(yaris_no="").values_list("yaris_no", flat=True).distinct():
            m = re.search(r'\d+', str(y))
            if m:
                existing_max = max(existing_max, int(m.group()))
        for idx, r_comb in enumerate(empty_combos, start=existing_max + 1):
            yno_str = str(idx)
            upd_yno = event.yaris_sonuclari.filter(
                mesafe=r_comb["mesafe"],
                stil=r_comb["stil"],
                cinsiyet=r_comb["cinsiyet"],
            ).filter(Q(yaris_no__isnull=True) | Q(yaris_no="")).update(yaris_no=yno_str)
            if upd_yno:
                changed = True
            CanliYarisDosya.objects.filter(
                event=event,
                mesafe=r_comb["mesafe"],
                stil=r_comb["stil"],
                cinsiyet=r_comb["cinsiyet"],
            ).filter(Q(yaris_no__isnull=True) | Q(yaris_no="")).update(yaris_no=yno_str)

    if changed:
        try:
            from .live_redis import bump_live_version
            live_ids = list(CanliYaris.objects.filter(event=event).values_list("id", flat=True))
            if live_ids:
                for lid in live_ids:
                    bump_live_version(lid)
            else:
                bump_live_version(None)
        except Exception:
            pass


def musabaka_detay(request, pk):
    """Tekil müsabaka detay sayfası ve yarış sonuçları (PythonAnywhere Optimize Edilmiş - On-demand Lazy Query)."""
    event = get_object_or_404(Event, pk=pk)

    # Canlı yarış veya startlist kayıtlarını otomatik iyileştir
    heal_live_meet_records(event)

    # Filtreleme (Yarış No, Durum, Kulüp/Takım & Sporcu)
    secili_yaris_no = request.GET.get('yaris_no', '').strip()
    secili_tur = request.GET.get('tur', '').strip()
    secili_durum = request.GET.get('durum', '').strip()
    secili_kulup = request.GET.get('kulup', '').strip()
    secili_sporcu = request.GET.get('sporcu', '').strip()
    target = request.headers.get('HX-Target') or request.GET.get('target', '')

    is_modal_request = bool(
        secili_yaris_no or 
        target in ('modalContent', '#yarisSonuclarModalContent', 'yarisSonuclarModalContent') or
        (request.headers.get('HX-Request') and target not in ('programContent', '#programContent'))
    )

    # 1. Sadece bu müsabakaya katılan kulüpler / takımlar (Index üzerinden hızlı DISTINCT)
    katilan_kulupler = list(
        event.yaris_sonuclari.exclude(kulup__isnull=True)
        .values('kulup_id', 'kulup__kulup_adi')
        .distinct()
        .order_by('kulup__kulup_adi')
    )

    # 2. Seçili kulüp istatistikleri (Yarış programı bazında)
    kulup_yaris_counts = {}
    secili_kulup_id = int(secili_kulup) if secili_kulup and secili_kulup.isdigit() else None
    secili_kulup_obj = None
    kulup_toplam_yaris_sayisi = 0
    kulup_toplam_sporcu_sayisi = 0
    kulup_katilinan_yaris_sayisi = 0

    if secili_kulup_id:
        secili_kulup_obj = Kulup.objects.filter(id=secili_kulup_id).first()
        kc_qs = (
            event.yaris_sonuclari.filter(kulup_id=secili_kulup_id)
            .exclude(yaris_no__isnull=True).exclude(yaris_no='')
            .values('yaris_no', 'tur')
            .annotate(
                kulup_toplam=Count('id'),
                kulup_tamamlanan=Count('id', filter=~Q(derece='Bekleniyor')),
                kulup_bekleyen=Count('id', filter=Q(derece='Bekleniyor')),
            )
        )
        for kc in kc_qs:
            yno_str = str(kc['yaris_no']).strip()
            tur_k = (kc.get('tur') or '').strip()
            k_key = (yno_str, tur_k)
            if k_key not in kulup_yaris_counts:
                kulup_yaris_counts[k_key] = {
                    'toplam': kc['kulup_toplam'],
                    'tamamlanan': kc['kulup_tamamlanan'],
                    'bekleyen': kc['kulup_bekleyen'],
                }
            else:
                kulup_yaris_counts[k_key]['toplam'] += kc['kulup_toplam']
                kulup_yaris_counts[k_key]['tamamlanan'] += kc['kulup_tamamlanan']
                kulup_yaris_counts[k_key]['bekleyen'] += kc['kulup_bekleyen']
            kulup_toplam_yaris_sayisi += kc['kulup_toplam']
        
        kulup_katilinan_yaris_sayisi = len(kulup_yaris_counts)
        kulup_toplam_sporcu_sayisi = (
            event.yaris_sonuclari.filter(kulup_id=secili_kulup_id)
            .values('sporcu_id').distinct().count()
        )

    # 3. Yarış programı ve anlık durum istatistikleri (Tek toplu ORM sorgusu)
    races_qs = (
        event.yaris_sonuclari.exclude(yaris_no__isnull=True).exclude(yaris_no='')
        .values('yaris_no', 'tur', 'mesafe', 'stil', 'cinsiyet', 'yas_grubu')
        .annotate(
            toplam=Count('id'),
            tamamlanan=Count('id', filter=~Q(derece='Bekleniyor')),
            bekleyen=Count('id', filter=Q(derece='Bekleniyor')),
        )
    )

    races_list = list(races_qs)
    rounds_by_yno = {}
    for r in races_list:
        yno = str(r['yaris_no']).strip()
        tur_val = (r.get('tur') or '').strip()
        if yno and tur_val:
            rounds_by_yno.setdefault(yno, set()).add(tur_val)

    yaris_dict = {}
    event_toplam_tamamlanan = 0
    event_toplam_bekleyen = 0
    event_hesaplanan_yaris_sayisi = 0

    for r in races_list:
        yno = str(r['yaris_no']).strip()
        if not yno:
            continue
        tur_str = (r.get('tur') or '').strip()
        ykey = (yno, tur_str)

        event_toplam_tamamlanan += r['tamamlanan']
        event_toplam_bekleyen += r['bekleyen']
        event_hesaplanan_yaris_sayisi += r['toplam']

        if ykey not in yaris_dict:
            yaris_dict[ykey] = {
                'no': yno,
                'yaris_no': yno,
                'tur': tur_str,
                'mesafe': r['mesafe'],
                'stil': (r['stil'] or '').strip(),
                'cinsiyet': (r['cinsiyet'] or '').strip(),
                'yas_grubu': (r['yas_grubu'] or '').strip(),
                'toplam': r['toplam'],
                'tamamlanan': r['tamamlanan'],
                'bekleyen': r['bekleyen'],
            }
        else:
            yaris_dict[ykey]['toplam'] += r['toplam']
            yaris_dict[ykey]['tamamlanan'] += r['tamamlanan']
            yaris_dict[ykey]['bekleyen'] += r['bekleyen']
            if not yaris_dict[ykey]['tur'] and tur_str:
                yaris_dict[ykey]['tur'] = tur_str
            if not yaris_dict[ykey]['mesafe'] and r['mesafe']:
                yaris_dict[ykey]['mesafe'] = r['mesafe']
            if not yaris_dict[ykey]['stil'] and r['stil']:
                yaris_dict[ykey]['stil'] = (r['stil'] or '').strip()
            if not yaris_dict[ykey]['cinsiyet'] and r['cinsiyet']:
                yaris_dict[ykey]['cinsiyet'] = (r['cinsiyet'] or '').strip()

    yaris_programi = []
    toplam_biten_yaris = 0
    toplam_bekleyen_yaris = 0
    toplam_canli_yaris = 0

    for (_, _), data in yaris_dict.items():
        yno = data['no']
        tamamlanan = data['tamamlanan']

        # Kural: Eğer en az 1 sonuç varsa 'Sonuçlandı', hiç sonuç yoksa 'Start Listesi'
        if tamamlanan > 0:
            durum_kodu = 'tamamlandi'
            durum_etiketi = 'Sonuçlandı'
            durum_renk = 'success'
            durum_ikon = 'bi-check2-circle'
            toplam_biten_yaris += 1
        else:
            durum_kodu = 'bekliyor'
            durum_etiketi = 'Start Listesi'
            durum_renk = 'warning'
            durum_ikon = 'bi-clock-history'
            toplam_bekleyen_yaris += 1

        # Kulübe ait yarış istatistikleri
        k_info = kulup_yaris_counts.get((yno, data.get('tur', '')))
        if k_info:
            kulup_sporcu_sayisi = k_info['toplam']
            kulup_tamamlanan = k_info['tamamlanan']
            kulup_bekleyen = k_info['bekleyen']
        else:
            kulup_sporcu_sayisi = 0 if secili_kulup_id else None
            kulup_tamamlanan = 0
            kulup_bekleyen = 0

        data.update({
            'durum_kodu': durum_kodu,
            'durum_etiketi': durum_etiketi,
            'durum_renk': durum_renk,
            'durum_ikon': durum_ikon,
            'kulup_sporcu_sayisi': kulup_sporcu_sayisi,
            'kulup_tamamlanan': kulup_tamamlanan,
            'kulup_bekleyen': kulup_bekleyen,
        })
        yaris_programi.append(data)

    def _sort_yaris(x):
        try:
            return int(x['no'])
        except (ValueError, TypeError):
            return 9999

    yaris_programi.sort(key=_sort_yaris)

    secili_yaris_detay = next(
        (y for y in yaris_programi if y['no'] == secili_yaris_no and (not secili_tur or y.get('tur') == secili_tur)),
        None,
    )
    canli_yaris = CanliYaris.objects.filter(event_id=event.id).first()

    event_toplam_yaris = event.toplam_yaris_sayisi or event_hesaplanan_yaris_sayisi
    event_toplam_sporcu = event.toplam_sporcu_sayisi

    page_obj = None
    completed_count = event_toplam_tamamlanan
    pending_count = event_toplam_bekleyen
    total_count = event_toplam_yaris
    start_listesi_modu = False

    # 4. Sonuçlar Tablosu (Sadece Modal açıldığında veya yarış no seçildiğinde on-demand çalışır)
    if is_modal_request:
        sonuclar_qs = event.yaris_sonuclari.select_related('sporcu', 'kulup')
        if secili_yaris_no:
            sonuclar_qs = sonuclar_qs.filter(yaris_no=secili_yaris_no)
        if secili_tur:
            sonuclar_qs = sonuclar_qs.filter(tur=secili_tur)
        elif secili_yaris_no and rounds_by_yno.get(secili_yaris_no):
            sonuclar_qs = sonuclar_qs.filter(Q(tur__isnull=True) | Q(tur=''))
        if secili_kulup_id:
            sonuclar_qs = sonuclar_qs.filter(kulup_id=secili_kulup_id)
        if secili_sporcu and secili_sporcu.isdigit():
            sonuclar_qs = sonuclar_qs.filter(sporcu_id=int(secili_sporcu))

        if secili_yaris_detay:
            completed_count = secili_yaris_detay['tamamlanan']
            pending_count = secili_yaris_detay['bekleyen']
        else:
            completed_count = sonuclar_qs.exclude(derece='Bekleniyor').count()
            pending_count = sonuclar_qs.filter(derece='Bekleniyor').count()

        if secili_durum == 'sonuc':
            sonuclar_qs = sonuclar_qs.exclude(derece='Bekleniyor')
        elif secili_durum == 'bekliyor':
            sonuclar_qs = sonuclar_qs.filter(derece='Bekleniyor')

        # Müsabaka yılı tespiti (Hesaplanan yaş için)
        event_year = None
        if event.yaris_tarihi_baslangic and len(event.yaris_tarihi_baslangic) >= 4 and event.yaris_tarihi_baslangic[:4].isdigit():
            event_year = int(event.yaris_tarihi_baslangic[:4])
        elif event.yaris_tarihi_ham:
            m = re.search(r'\b(20\d{2})\b', event.yaris_tarihi_ham)
            if m:
                event_year = int(m.group(1))
        if not event_year:
            event_year = timezone.now().year

        sonuclar_qs = sonuclar_qs.annotate(
            yaris_no_int=Cast('yaris_no', IntegerField()),
            raw_sporcu_yas_int=Cast('sporcu_yas', IntegerField()),
            raw_yas_grubu_int=Cast('yas_grubu', IntegerField()),
            raw_hesaplanan_yas_int=Case(
                When(hesaplanan_yas__isnull=False, hesaplanan_yas__gt=0, then=F('hesaplanan_yas')),
                When(sporcu__dogum_yili__isnull=False, sporcu__dogum_yili__gt=1900, then=Value(event_year) - F('sporcu__dogum_yili')),
                When(sporcu_yas__isnull=False, sporcu_yas__gt='', then='raw_sporcu_yas_int'),
                When(yas_grubu__isnull=False, yas_grubu__gt='', then='raw_yas_grubu_int'),
                default=Value(999),
                output_field=IntegerField()
            ),
            yas_int=Case(
                When(raw_hesaplanan_yas_int__gte=13, raw_hesaplanan_yas_int__lt=900, then=Value(13)),
                When(raw_hesaplanan_yas_int__lte=0, then=Value(900)),
                default='raw_hesaplanan_yas_int',
                output_field=IntegerField()
            ),
            yas_gosterim=Case(
                When(hesaplanan_yas__isnull=False, hesaplanan_yas__gt=0, then=Cast(F('hesaplanan_yas'), CharField())),
                When(sporcu__dogum_yili__isnull=False, sporcu__dogum_yili__gt=1900, then=Cast(Value(event_year) - F('sporcu__dogum_yili'), CharField())),
                When(sporcu_yas__isnull=False, sporcu_yas__gt='', then=F('sporcu_yas')),
                When(yas_grubu__isnull=False, yas_grubu__gt='', then=F('yas_grubu')),
                default=Value(''),
                output_field=CharField()
            ),
            yas_grup_adi=Case(
                When(raw_hesaplanan_yas_int__gte=13, raw_hesaplanan_yas_int__lt=900, then=Value('13+ Yaş Grubu')),
                When(Q(raw_hesaplanan_yas_int__gt=0) & Q(raw_hesaplanan_yas_int__lt=13), then=Concat(Cast('raw_hesaplanan_yas_int', CharField()), Value(' Yaş Grubu'))),
                When(yas_grubu__isnull=False, yas_grubu__gt='', then=F('yas_grubu')),
                default=Value('Genel Sıralama'),
                output_field=CharField()
            ),
            derece_kategori=Case(
                When(
                    Q(sira__icontains='disk') | Q(derece__icontains='disk') | 
                    Q(sira__icontains='dq') | Q(derece__icontains='dq') | 
                    Q(derece__startswith='SW') | Q(sira__startswith='SW') |
                    Q(derece__iexact='dnf') | Q(sira__iexact='dnf'),
                    then=Value(2)
                ),
                When(
                    Q(derece='Bekleniyor') | Q(derece__isnull=True) | Q(derece='') | Q(derece='-') |
                    Q(sira__icontains='dns') | Q(derece__icontains='dns') |
                    Q(derece_saniye__isnull=True) | Q(derece_saniye__lte=0),
                    then=Value(3)
                ),
                default=Value(1),
                output_field=IntegerField()
            ),
            is_dq=Case(
                When(
                    Q(sira__icontains='disk') | Q(derece__icontains='disk') | 
                    Q(sira__icontains='dq') | Q(derece__icontains='dq') | 
                    Q(derece__startswith='SW') | Q(sira__startswith='SW') |
                    Q(derece__iexact='dnf') | Q(sira__iexact='dnf'),
                    then=Value(True)
                ),
                default=Value(False),
                output_field=BooleanField()
            ),
            saniyesi=Case(
                When(derece_saniye__isnull=True, then=Value(999999.0)),
                When(derece_saniye__lte=0, then=Value(999999.0)),
                default=F('derece_saniye'),
                output_field=FloatField()
            ),
            sira_int=Case(
                When(sira='', then=Value(9999)),
                When(sira__isnull=True, then=Value(9999)),
                When(Q(sira__icontains='disk') | Q(sira__icontains='dq') | Q(sira__startswith='SW'), then=Value(9999)),
                default=Cast('sira', IntegerField()),
                output_field=IntegerField()
            ),
            seri_int=Case(
                When(seri__isnull=True, then=Value(9999)),
                When(seri='', then=Value(9999)),
                default=Cast('seri', IntegerField()),
                output_field=IntegerField()
            ),
            kulvar_int=Case(
                When(kulvar__isnull=True, then=Value(99)),
                default=F('kulvar'),
                output_field=IntegerField()
            )
        )

        is_completed = False
        if secili_durum == 'sonuc':
            is_completed = True
        elif secili_durum == 'bekliyor':
            is_completed = False
        elif secili_yaris_detay and secili_yaris_detay.get('durum_kodu') == 'tamamlandi':
            is_completed = True

        def _seri_no(val):
            # 'Seri 3 of 10' / '3 of 10' / '3' -> 3
            m = re.search(r'\d+', str(val or ''))
            return int(m.group()) if m else 9999

        start_listesi_modu = bool(secili_yaris_no) and not is_completed

        if is_completed:
            sonuclar_qs = sonuclar_qs.order_by('yaris_no_int', 'yas_int', 'derece_kategori', 'saniyesi', 'sira_int', 'kulvar_int')
        elif start_listesi_modu:
            # Seri metin olarak tutuluyor ('Seri 1 of 5'); sayısal sıralama Python tarafında yapılır
            sonuclar_qs = sorted(
                sonuclar_qs,
                key=lambda r: (r.yaris_no_int or 0, _seri_no(r.seri), r.kulvar if r.kulvar is not None else 99)
            )
            for r in sonuclar_qs:
                r.yas_grup_adi = 'Start Listesi (Seri / Kulvar)'
        else:
            sonuclar_qs = sonuclar_qs.order_by('yaris_no_int', 'derece_kategori', 'saniyesi', 'sira_int', 'kulvar_int')

        per_page = 250 if secili_yaris_no else 50
        paginator = Paginator(sonuclar_qs, per_page)
        page_number = request.GET.get('page')
        page_obj = paginator.get_page(page_number)
        total_count = paginator.count

        # Görüntüleme için sade seri numarası ('Seri 1 of 5' -> '1')
        page_obj.object_list = list(page_obj.object_list)
        for r in page_obj.object_list:
            n = _seri_no(r.seri)
            r.seri_no = n if n != 9999 else ''

    context = {
        'event': event,
        'event_toplam_yaris': event_toplam_yaris,
        'event_toplam_sporcu': event_toplam_sporcu,
        'page_obj': page_obj,
        'total_races': total_count,
        'completed_count': completed_count,
        'pending_count': pending_count,
        'yaris_nolari': yaris_programi,
        'yaris_programi': yaris_programi,
        'toplam_biten_yaris': toplam_biten_yaris,
        'toplam_canli_yaris': toplam_canli_yaris,
        'toplam_bekleyen_yaris': toplam_bekleyen_yaris,
        'secili_yaris_detay': secili_yaris_detay,
        'start_listesi_modu': start_listesi_modu,
        'canli_yaris': canli_yaris,
        'katilan_kulupler': katilan_kulupler,
        'katilan_sporcular': [],
        'secili_yaris_no': secili_yaris_no,
        'secili_tur': secili_tur,
        'secili_durum': secili_durum,
        'secili_kulup': int(secili_kulup) if secili_kulup.isdigit() else '',
        'secili_kulup_obj': secili_kulup_obj,
        'kulup_toplam_yaris_sayisi': kulup_toplam_yaris_sayisi,
        'kulup_toplam_sporcu_sayisi': kulup_toplam_sporcu_sayisi,
        'kulup_katilinan_yaris_sayisi': kulup_katilinan_yaris_sayisi,
        'secili_sporcu': int(secili_sporcu) if secili_sporcu.isdigit() else '',
    }

    # HTMX kısmi yanıt desteği (SPA akıcılığı)
    if request.headers.get('HX-Request'):
        if target in ('programContent', '#programContent'):
            return render(request, 'sonuclar/partials/musabaka_program_partial.html', context)
        if target in ('sonuclarContent', '#sonuclarContent'):
            return render(request, 'sonuclar/partials/musabaka_sonuclar_partial.html', context)
        return render(request, 'sonuclar/partials/musabaka_sonuclar_modal_content.html', context)

    return render(request, 'sonuclar/musabaka_detay.html', context)

def musabaka_sporcu_modal(request, event_id, sporcu_id):
    """Müsabaka detay ve analiz sayfalarında sporcuya tıklandığında HTMX ile sporcu analiz modalı getirir."""
    event = get_object_or_404(Event, pk=event_id)
    sporcu = get_object_or_404(Sporcu, pk=sporcu_id)

    # Sporcunun sadece bu müsabakadaki yarışları
    sonuclar = (
        YarisSonucu.objects.filter(event=event, sporcu=sporcu)
        .select_related('kulup')
        .annotate(
            yaris_no_int=Cast('yaris_no', IntegerField()),
            saniyesi=Case(
                When(derece_saniye__isnull=True, then=Value(999999.0)),
                When(derece_saniye__lte=0, then=Value(999999.0)),
                default=F('derece_saniye'),
                output_field=FloatField()
            )
        )
        .order_by('yaris_no_int', 'saniyesi')
    )

    sonuclar_list = list(sonuclar)
    kulup = sonuclar_list[0].kulup if sonuclar_list else None
    toplam_yaris = len(sonuclar_list)

    # Müsabaka yılı ve sporcu yaşı
    event_year = None
    if event.yaris_tarihi_baslangic and len(event.yaris_tarihi_baslangic) >= 4 and event.yaris_tarihi_baslangic[:4].isdigit():
        event_year = int(event.yaris_tarihi_baslangic[:4])
    elif event.yaris_tarihi_ham:
        m = re.search(r'\b(20\d{2})\b', event.yaris_tarihi_ham)
        if m:
            event_year = int(m.group(1))
    if not event_year:
        event_year = timezone.now().year

    sporcu_yasi = (event_year - sporcu.dogum_yili) if sporcu.dogum_yili else None

    # Sporcuya Özel Müsabaka Performans & Gelişim Analizi
    puanli_sonuclar = [r for r in sonuclar_list if r.puan and r.puan > 0]
    toplam_puan = sum(r.puan for r in puanli_sonuclar)
    ort_puan = round(toplam_puan / len(puanli_sonuclar), 1) if puanli_sonuclar else 0
    best_race = max(puanli_sonuclar, key=lambda r: r.puan, default=None)
    max_puan = best_race.puan if best_race else 0

    altin_sayisi = sum(1 for r in sonuclar_list if str(r.sira).strip() == '1')
    gumus_sayisi = sum(1 for r in sonuclar_list if str(r.sira).strip() == '2')
    bronz_sayisi = sum(1 for r in sonuclar_list if str(r.sira).strip() == '3')
    baraj_sayisi = sum(1 for r in sonuclar_list if r.baraj and str(r.baraj).strip().upper() not in ('HAYIR', 'GEÇMEDİ', 'GECMEDI', 'YOK', '-'))

    # Giriş vs Çıkış Derece Analizi
    gelistiren_count = 0
    gerileyen_count = 0
    ayni_count = 0
    nt_count = 0
    toplam_fark = 0.0
    toplam_yuzde = 0.0

    for r in sonuclar_list:
        g_raw = (r.giris_derecesi or '').strip()
        if g_raw.upper() in ('NT', 'NT.', 'DERECE YOK', '-'):
            r.fark_durum = 'nt'
            nt_count += 1
            nt_count += 1
        elif g_raw and r.derece_saniye and r.derece_saniye > 0:
            g_sn = _time_to_seconds(g_raw)
            if g_sn and g_sn > 0:
                fark = round(r.derece_saniye - g_sn, 2)
                yuzde = round(((g_sn - r.derece_saniye) / g_sn) * 100, 1)
                r.fark_saniye = fark
                r.fark_yuzde = yuzde
                toplam_fark += fark
                toplam_yuzde += yuzde
                toplam_yuzde += yuzde
                if fark < 0:
                    r.fark_durum = 'gelisti'
                    gelistiren_count += 1
                elif fark > 0:
                    r.fark_durum = 'geriledi'
                    gerileyen_count += 1
                else:
                    r.fark_durum = 'ayni'
                    ayni_count += 1
                    ayni_count += 1
            else:
                r.fark_durum = 'nt'
        else:
            r.fark_durum = 'yok'

    karsilastirilan = gelistiren_count + gerileyen_count
    gelisim_orani = round((gelistiren_count / karsilastirilan) * 100, 1) if karsilastirilan > 0 else 0
    toplam_kazanc = round(toplam_fark, 2)

    context = {
        'event': event,
        'sporcu': sporcu,
        'kulup': kulup,
        'sonuclar': sonuclar_list,
        'sporcu_yasi': sporcu_yasi,
        'toplam_yaris': toplam_yaris,
        'toplam_puan': toplam_puan,
        'ort_puan': ort_puan,
        'max_puan': max_puan,
        'best_race': best_race,
        'altin_sayisi': altin_sayisi,
        'gumus_sayisi': gumus_sayisi,
        'bronz_sayisi': bronz_sayisi,
        'baraj_sayisi': baraj_sayisi,
        'gelistiren_count': gelistiren_count,
        'gerileyen_count': gerileyen_count,
        'gelisim_orani': gelisim_orani,
        'toplam_kazanc': toplam_kazanc,
        'has_gelisim': (karsilastirilan > 0),
    }
    return render(request, 'sonuclar/partials/sporcu_musabaka_modal.html', context)


def musabaka_kulup_modal(request, event_id, kulup_id):
    """Müsabaka detay ve analiz sayfalarında kulübe tıklandığında HTMX ile o takıma özel analiz modalı getirir."""
    event = get_object_or_404(Event, pk=event_id)
    kulup = get_object_or_404(Kulup, pk=kulup_id)

    # 1. Kulübün bu müsabakadaki tüm yarış sonuçları
    qs = (
        YarisSonucu.objects.filter(event=event, kulup=kulup)
        .select_related('sporcu')
        .annotate(
            yaris_no_int=Cast('yaris_no', IntegerField()),
            saniyesi=Case(
                When(derece_saniye__isnull=True, then=Value(999999.0)),
                When(derece_saniye__lte=0, then=Value(999999.0)),
                default=F('derece_saniye'),
                output_field=FloatField()
            )
        )
        .order_by('yaris_no_int', 'saniyesi')
    )

    sonuclar_list = list(qs)
    toplam_yaris = len(sonuclar_list)

    # 2. FINA ve Madalya İstatistikleri
    puanli_sonuclar = [r for r in sonuclar_list if r.puan and r.puan > 0]
    toplam_puan = sum(r.puan for r in puanli_sonuclar)
    ort_puan = round(toplam_puan / len(puanli_sonuclar), 1) if puanli_sonuclar else 0
    max_puan = max((r.puan for r in puanli_sonuclar), default=0)

    altin_sayisi = sum(1 for r in sonuclar_list if str(r.sira).strip() == '1')
    gumus_sayisi = sum(1 for r in sonuclar_list if str(r.sira).strip() == '2')
    bronz_sayisi = sum(1 for r in sonuclar_list if str(r.sira).strip() == '3')
    baraj_sayisi = sum(1 for r in sonuclar_list if r.baraj and str(r.baraj).strip().upper() not in ('HAYIR', 'GEÇMEDİ', 'GECMEDI', 'YOK', '-'))

    # 3. Giriş vs Çıkış (Seed vs Finish) Zaman Gelişimi
    gelistiren_count = 0
    gerileyen_count = 0
    ayni_count = 0
    nt_count = 0
    toplam_fark = 0.0
    toplam_yuzde = 0.0

    for r in sonuclar_list:
        g_raw = (r.giris_derecesi or '').strip()
        if g_raw.upper() in ('NT', 'NT.', 'DERECE YOK', '-'):
            r.fark_durum = 'nt'
        elif g_raw and r.derece_saniye and r.derece_saniye > 0:
            g_sn = _time_to_seconds(g_raw)
            if g_sn and g_sn > 0:
                fark = round(r.derece_saniye - g_sn, 2)
                yuzde = round(((g_sn - r.derece_saniye) / g_sn) * 100, 1)
                r.fark_saniye = fark
                r.fark_yuzde = yuzde
                toplam_fark += fark
                toplam_yuzde += yuzde
                if fark < 0:
                    r.fark_durum = 'gelisti'
                    gelistiren_count += 1
                elif fark > 0:
                    r.fark_durum = 'geriledi'
                    gerileyen_count += 1
                else:
                    r.fark_durum = 'ayni'
            else:
                r.fark_durum = 'nt'
        else:
            r.fark_durum = 'yok'

    karsilastirilan = gelistiren_count + gerileyen_count
    gelisim_orani = round((gelistiren_count / karsilastirilan) * 100, 1) if karsilastirilan > 0 else 0
    ort_fark = round(toplam_fark / karsilastirilan, 2) if karsilastirilan > 0 else 0
    ort_gelisim_yuzdesi = round(toplam_yuzde / karsilastirilan, 2) if karsilastirilan > 0 else 0
    gelisen_sonuclar = sorted(
        [r for r in sonuclar_list if getattr(r, 'fark_durum', '') == 'gelisti'],
        key=lambda r: r.fark_saniye,
    )[:3]
    gerileyen_sonuclar = sorted(
        [r for r in sonuclar_list if getattr(r, 'fark_durum', '') == 'geriledi'],
        key=lambda r: r.fark_saniye,
        reverse=True,
    )[:3]

    # 4. Sporcu Bazlı Performans Dağılımı (Kadro Başarısı)
    sporcu_dict = {}
    for r in sonuclar_list:
        sp = r.sporcu
        if sp.id not in sporcu_dict:
            sporcu_dict[sp.id] = {
                'sporcu': sp,
                'yaris_sayisi': 0,
                'toplam_puan': 0,
                'max_puan': 0,
                'best_race': '',
                'gelistiren': 0,
                'gerileyen': 0,
                'ayni': 0,
                'altin': 0,
                'gumus': 0,
                'bronz': 0,
            }
        entry = sporcu_dict[sp.id]
        entry['yaris_sayisi'] += 1
        p = r.puan or 0
        entry['toplam_puan'] += p
        if p > entry['max_puan']:
            entry['max_puan'] = p
            entry['best_race'] = f"{r.mesafe}m {r.stil} ({r.derece})"
        if getattr(r, 'fark_durum', '') == 'gelisti':
            entry['gelistiren'] += 1
        elif getattr(r, 'fark_durum', '') == 'geriledi':
            entry['gerileyen'] += 1
        elif getattr(r, 'fark_durum', '') == 'ayni':
            entry['ayni'] += 1
        s_val = str(r.sira).strip()
        if s_val == '1':
            entry['altin'] += 1
        elif s_val == '2':
            entry['gumus'] += 1
        elif s_val == '3':
            entry['bronz'] += 1

    athletes_list = sorted(sporcu_dict.values(), key=lambda x: (x['max_puan'], x['toplam_puan']), reverse=True)
    toplam_sporcu = len(athletes_list)
    mvp_athlete = athletes_list[0] if athletes_list else None
    sporcu_basi_puan = round(toplam_puan / toplam_sporcu, 1) if toplam_sporcu else 0
    puanli_sporcu_sayisi = sum(1 for athlete in athletes_list if athlete['toplam_puan'] > 0)
    puanli_sporcu_orani = round((puanli_sporcu_sayisi / toplam_sporcu) * 100, 1) if toplam_sporcu else 0

    context = {
        'event': event,
        'kulup': kulup,
        'sonuclar': sonuclar_list,
        'toplam_yaris': toplam_yaris,
        'toplam_sporcu': toplam_sporcu,
        'toplam_puan': toplam_puan,
        'ort_puan': ort_puan,
        'max_puan': max_puan,
        'altin_sayisi': altin_sayisi,
        'gumus_sayisi': gumus_sayisi,
        'bronz_sayisi': bronz_sayisi,
        'baraj_sayisi': baraj_sayisi,
        'gelistiren_count': gelistiren_count,
        'gerileyen_count': gerileyen_count,
        'ayni_count': ayni_count,
        'nt_count': nt_count,
        'gelisim_orani': gelisim_orani,
        'ort_fark': ort_fark,
        'ort_gelisim_yuzdesi': ort_gelisim_yuzdesi,
        'karsilastirilan': karsilastirilan,
        'gelisen_sonuclar': gelisen_sonuclar,
        'gerileyen_sonuclar': gerileyen_sonuclar,
        'sporcu_basi_puan': sporcu_basi_puan,
        'puanli_sporcu_orani': puanli_sporcu_orani,
        'has_gelisim': (karsilastirilan > 0),
        'athletes_list': athletes_list,
        'mvp_athlete': mvp_athlete,
    }
    return render(request, 'sonuclar/partials/kulup_musabaka_modal.html', context)


def musabaka_analiz(request, pk):
    """Müsabaka ve yarış bazlı FINA puanı & kulüp/sporcu performans analizi."""
    event = get_object_or_404(Event, pk=pk)

    secili_yaris_no = request.GET.get('yaris_no', '').strip()
    secili_tur = request.GET.get('tur', '').strip()
    cinsiyet_filtre = request.GET.get('cinsiyet', '').strip()

    # 1. Yarış Programı (Dropdown seçimi için tek hızlı GROUP BY)
    races_qs = (
        event.yaris_sonuclari.exclude(yaris_no__isnull=True).exclude(yaris_no='')
        .values('yaris_no', 'tur', 'mesafe', 'stil', 'cinsiyet', 'yas_grubu')
        .annotate(
            toplam=Count('id'),
            puanli_sayisi=Count('id', filter=Q(puan__gt=0))
        )
    )

    yaris_dict = {}
    for r in races_qs:
        yno = str(r['yaris_no']).strip()
        if not yno:
            continue
        tur_str = (r.get('tur') or '').strip()
        ykey = (yno, tur_str)
        if ykey not in yaris_dict:
            yaris_dict[ykey] = {
                'yaris_no': yno,
                'tur': tur_str,
                'mesafe': r['mesafe'],
                'stil': (r['stil'] or '').strip(),
                'cinsiyet': (r['cinsiyet'] or '').strip(),
                'yas_grubu': (r['yas_grubu'] or '').strip(),
                'toplam': r['toplam'],
                'puanli_sayisi': r['puanli_sayisi'],
            }
        else:
            yaris_dict[ykey]['toplam'] += r['toplam']
            yaris_dict[ykey]['puanli_sayisi'] += r['puanli_sayisi']

    yaris_programi = list(yaris_dict.values())
    def _sort_yaris(x):
        try:
            return int(x['yaris_no'])
        except (ValueError, TypeError):
            return 9999
    yaris_programi.sort(key=_sort_yaris)

    secili_yaris_detay = next(
        (y for y in yaris_programi if y['yaris_no'] == secili_yaris_no and (not secili_tur or y.get('tur') == secili_tur)),
        None,
    )

    # 2. Ana Filtreleme (Base Queryset)
    base_qs = event.yaris_sonuclari.all()
    if secili_yaris_no:
        base_qs = base_qs.filter(yaris_no=secili_yaris_no)
    if secili_tur:
        base_qs = base_qs.filter(tur=secili_tur)
    if cinsiyet_filtre == 'E':
        base_qs = base_qs.filter(cinsiyet__istartswith='E')
    elif cinsiyet_filtre == 'K':
        base_qs = base_qs.filter(cinsiyet__istartswith='K')

    puan_qs = base_qs.filter(puan__gt=0)

    # 3. KPI İstatistikleri (Tek Aggregate Sorgusu - O(1) hızında)
    agg_stats = puan_qs.aggregate(
        toplam_puan=Sum('puan'),
        ort_puan=Avg('puan'),
        max_puan=Max('puan'),
        toplam_derece=Count('id'),
    )

    toplam_puan = agg_stats['toplam_puan'] or 0
    ort_puan = round(agg_stats['ort_puan'], 1) if agg_stats['ort_puan'] else 0
    max_puan = agg_stats['max_puan'] or 0
    toplam_derece = agg_stats['toplam_derece'] or 0

    toplam_sporcu = base_qs.values('sporcu_id').distinct().count()
    toplam_kulup = base_qs.exclude(kulup__isnull=True).values('kulup_id').distinct().count()

    # Baraj istatistiği
    baraj_gecenler = base_qs.exclude(
        Q(baraj__isnull=True) | Q(baraj='') | Q(baraj='-') | Q(baraj__iexact='HAYIR') | Q(baraj__iexact='GEÇMEDİ') | Q(baraj__iexact='GECMEDI') | Q(baraj__iexact='YOK')
    ).count()

    # 5. Kulüp Sıralaması (Ortalama veya Toplam FINA Puanı - Varsayılan: Ortalama, Min. 3 Sporcu)
    kulup_sirala = request.GET.get('kulup_sirala', 'ortalama').strip()
    if kulup_sirala not in ('ortalama', 'toplam'):
        kulup_sirala = 'ortalama'

    min_sporcu_param = request.GET.get('min_sporcu', '3').strip()
    try:
        min_sporcu = int(min_sporcu_param)
    except ValueError:
        min_sporcu = 3

    order_fields = ('-ort_puan', '-toplam_puan') if kulup_sirala == 'ortalama' else ('-toplam_puan', '-ort_puan')
    club_qs = (
        puan_qs.exclude(kulup__isnull=True)
        .values('kulup_id', 'kulup__kulup_adi')
        .annotate(
            toplam_puan=Sum('puan'),
            ort_puan=Avg('puan'),
            yaris_sayisi=Count('id'),
            sporcu_sayisi=Count('sporcu_id', distinct=True),
            birincilik=Count('id', filter=Q(sira='1')),
            ikincilik=Count('id', filter=Q(sira='2')),
            ucunculuk=Count('id', filter=Q(sira='3')),
        )
    )

    # 1-2 yarışçısı olan kulüpleri filtrele (En az 3 yarışçı)
    if min_sporcu > 1:
        filtered_qs = club_qs.filter(sporcu_sayisi__gte=min_sporcu)
        if filtered_qs.exists():
            club_qs = filtered_qs
        else:
            min_sporcu = 1

    club_rankings = list(club_qs.order_by(*order_fields)[:30])

    if kulup_sirala == 'ortalama':
        max_benchmark = max((c['ort_puan'] for c in club_rankings), default=1) or 1
        for i, c in enumerate(club_rankings, 1):
            c['sira'] = i
            c['ort_puan'] = round(c['ort_puan'], 1) if c['ort_puan'] else 0
            c['oran'] = round((c['ort_puan'] / max_benchmark) * 100, 1)
    else:
        max_benchmark = club_rankings[0]['toplam_puan'] if club_rankings and club_rankings[0]['toplam_puan'] else 1
        for i, c in enumerate(club_rankings, 1):
            c['sira'] = i
            c['ort_puan'] = round(c['ort_puan'], 1) if c['ort_puan'] else 0
            c['oran'] = round((c['toplam_puan'] / max_benchmark) * 100, 1)

    # Müsabaka bazlı kulüp değerlendirmesi yarış filtresinden bağımsızdır.
    # Giriş derecesi yoksa gelişim yerine tüm müsabakanın puan, katılım ve
    # kürsü katkısı değerlendirilir.
    event_puan_qs = event.yaris_sonuclari.filter(puan__gt=0)
    if cinsiyet_filtre == 'E':
        event_puan_qs = event_puan_qs.filter(cinsiyet__istartswith='E')
    elif cinsiyet_filtre == 'K':
        event_puan_qs = event_puan_qs.filter(cinsiyet__istartswith='K')

    club_event_rankings = list(
        event_puan_qs.exclude(kulup__isnull=True)
        .values('kulup_id', 'kulup__kulup_adi')
        .annotate(
            sonuc_sayisi=Count('id'),
            sporcu_sayisi=Count('sporcu_id', distinct=True),
            toplam_puan=Sum('puan'),
            ort_puan=Avg('puan'),
            en_yuksek_puan=Max('puan'),
            podium_sayisi=Count('id', filter=Q(sira__in=['1', '2', '3'])),
            birincilik=Count('id', filter=Q(sira='1')),
        )
        .order_by('-ort_puan', '-podium_sayisi', '-toplam_puan')[:30]
    )
    for i, club in enumerate(club_event_rankings, 1):
        club['sira'] = i
        club['ort_puan'] = round(club['ort_puan'] or 0, 1)
        club['en_yuksek_puan'] = club['en_yuksek_puan'] or 0

    # 6. Tekil Yarış Seçilmişse kürsü ve tam sonuçlar
    yaris_podium = []
    tekil_yaris_sonuclari = []
    if secili_yaris_no:
        yaris_podium = list(
            base_qs.filter(derece_saniye__gt=0)
            .exclude(sira__icontains='disk').exclude(sira__icontains='dq').exclude(sira__icontains='dns').exclude(sira__icontains='dnf')
            .exclude(derece__icontains='disk').exclude(derece__icontains='dq').exclude(derece__icontains='dns').exclude(derece__icontains='dnf')
            .select_related('sporcu', 'kulup')
            .order_by('derece_saniye')[:3]
        )
        tekil_yaris_sonuclari = list(
            base_qs.select_related('sporcu', 'kulup')
            .order_by(
                Case(
                    When(derece_saniye__isnull=False, derece_saniye__gt=0, then=F('derece_saniye')),
                    default=Value(99999.0),
                    output_field=FloatField()
                ),
                '-puan'
            )[:100]
        )

    # 8. Giriş Derecesi vs Çıkış Derecesi (Seed vs Finish) Karşılaştırmalı Gelişim Analizi
    giris_qs = (
        base_qs.filter(derece_saniye__gt=0)
        .exclude(giris_derecesi__isnull=True).exclude(giris_derecesi='')
        .select_related('sporcu', 'kulup')
    )

    gelistiren_count = 0
    gerileyen_count = 0
    ayni_count = 0
    nt_count = 0
    toplam_fark_sn = 0.0

    gelisen_sporcular = []
    club_gelisim_dict = defaultdict(lambda: {
        'kulup_id': None,
        'kulup_adi': '',
        'toplam': 0,
        'gelistiren': 0,
        'toplam_fark': 0.0,
        'toplam_yuzde': 0.0,
        'sporcular': set(),
        'yarislar': set(),
        'sporcu_sonuclari': defaultdict(lambda: {'toplam': 0, 'gelistiren': 0}),
    })
    race_gelisim_dict = defaultdict(lambda: {'toplam': 0, 'gelistiren': 0, 'gerileyen': 0, 'toplam_fark': 0.0, 'toplam_yuzde': 0.0})
    athlete_gelisim_dict = defaultdict(lambda: {'toplam': 0, 'gelistiren': 0, 'gerileyen': 0, 'toplam_fark': 0.0, 'toplam_yuzde': 0.0})

    for r in giris_qs:
        g_raw = (r.giris_derecesi or '').strip()
        if g_raw.upper() in ('NT', 'NT.', 'DERECE YOK', '-'):
            nt_count += 1
            continue

        g_sn = _time_to_seconds(g_raw)
        if not g_sn or g_sn <= 0:
            nt_count += 1
            continue

        d_sn = r.derece_saniye
        fark = round(d_sn - g_sn, 2)
        yuzde = round(((g_sn - d_sn) / g_sn) * 100, 1)

        toplam_fark_sn += fark

        race_entry = race_gelisim_dict[str(r.yaris_no).strip()]
        race_entry['toplam'] += 1
        race_entry['toplam_fark'] += fark
        race_entry['toplam_yuzde'] += yuzde
        athlete_entry = athlete_gelisim_dict[r.sporcu_id]
        athlete_entry['toplam'] += 1
        athlete_entry['toplam_fark'] += fark
        athlete_entry['toplam_yuzde'] += yuzde

        kid = r.kulup_id or 0
        k_adi = r.kulup.kulup_adi if r.kulup else 'Ferdi'
        c_entry = club_gelisim_dict[kid]
        c_entry['kulup_id'] = kid
        c_entry['kulup_adi'] = k_adi
        c_entry['toplam'] += 1
        c_entry['toplam_fark'] += fark
        c_entry['toplam_yuzde'] += yuzde
        c_entry['sporcular'].add(r.sporcu_id)
        if r.yaris_no:
            c_entry['yarislar'].add(str(r.yaris_no).strip())
        athlete_result = c_entry['sporcu_sonuclari'][r.sporcu_id]
        athlete_result['toplam'] += 1

        if fark < 0:
            gelistiren_count += 1
            c_entry['gelistiren'] += 1
            athlete_result['gelistiren'] += 1
            race_entry['gelistiren'] += 1
            athlete_entry['gelistiren'] += 1
            gelisen_sporcular.append({
                'sporcu': r.sporcu,
                'kulup': r.kulup,
                'mesafe': r.mesafe,
                'stil': r.stil,
                'cinsiyet': r.cinsiyet,
                'giris_derecesi': r.giris_derecesi,
                'derece': r.derece,
                'fark': fark,
                'fark_abs': abs(fark),
                'yuzde': yuzde,
                'puan': r.puan,
            })
        elif fark > 0:
            gerileyen_count += 1
            race_entry['gerileyen'] += 1
            athlete_entry['gerileyen'] += 1
        else:
            ayni_count += 1

    toplam_karsilastirilan = gelistiren_count + gerileyen_count + ayni_count
    has_giris_analizi = (toplam_karsilastirilan > 0)
    gelisim_orani = round((gelistiren_count / toplam_karsilastirilan) * 100, 1) if toplam_karsilastirilan > 0 else 0
    gerileme_orani = round((gerileyen_count / toplam_karsilastirilan) * 100, 1) if toplam_karsilastirilan > 0 else 0
    ort_fark = round(toplam_fark_sn / toplam_karsilastirilan, 2) if toplam_karsilastirilan > 0 else 0

    # En çok derece düşüren ilk 15 performans
    gelisen_sporcular.sort(key=lambda x: x['fark'])
    en_cok_gelistirenler = gelisen_sporcular[:15]

    # Kulüp gelişim sıralaması (en yüksek gelişim başarı oranı, en az min_sporcu yarışçı)
    club_gelisim_list = []
    for kid, c_data in club_gelisim_dict.items():
        if len(c_data['sporcular']) >= max(min_sporcu, 5) and c_data['toplam'] >= 10 and len(c_data['yarislar']) >= 3:
            c_data['sporcu_sayisi'] = len(c_data['sporcular'])
            c_data['oran'] = round((c_data['gelistiren'] / c_data['toplam']) * 100, 1)
            c_data['ort_fark'] = round(c_data['toplam_fark'] / c_data['toplam'], 2)
            c_data['ort_gelisim_yuzdesi'] = round(c_data['toplam_yuzde'] / c_data['toplam'], 2)
            c_data['yaris_sayisi'] = len(c_data['yarislar'])
            c_data['gelisen_sporcu_sayisi'] = sum(
                1 for result in c_data['sporcu_sonuclari'].values()
                if result['gelistiren'] > 0
            )
            c_data['sporcu_gelisim_orani'] = round(
                (c_data['gelisen_sporcu_sayisi'] / c_data['sporcu_sayisi']) * 100,
                1,
            )
            c_data['gelisim_skoru'] = round(
                (c_data['ort_gelisim_yuzdesi'] * 0.5)
                + (c_data['oran'] * 0.3)
                + (c_data['sporcu_gelisim_orani'] * 0.2),
                1,
            )
            club_gelisim_list.append(c_data)

    club_gelisim_list.sort(
        key=lambda x: (x['gelisim_skoru'], x['ort_gelisim_yuzdesi'], x['toplam']),
        reverse=True,
    )

    # 9. Analiz haritası: yarış, sporcu, yaş grubu ve stil bazında karşılaştırılabilir özetler.
    race_stats = {
        str(row['yaris_no']).strip(): row
        for row in puan_qs.values('yaris_no').annotate(
            sporcu_sayisi=Count('sporcu_id', distinct=True),
            ort_puan=Avg('puan'),
            max_puan=Max('puan'),
            baraj_sayisi=Count('id', filter=~Q(baraj__isnull=True) & ~Q(baraj='') & ~Q(baraj='-') & ~Q(baraj__iexact='HAYIR') & ~Q(baraj__iexact='GEÇMEDİ') & ~Q(baraj__iexact='GECMEDI') & ~Q(baraj__iexact='YOK')),
        )
        if row['yaris_no']
    }
    race_insights = []
    for race in yaris_programi:
        stats = race_stats.get(race['yaris_no'], {})
        growth = race_gelisim_dict.get(race['yaris_no'], {})
        growth_total = growth.get('toplam', 0)
        race_insights.append({
            **race,
            'puanli_sporcu_sayisi': stats.get('sporcu_sayisi', 0),
            'ort_puan': round(stats.get('ort_puan') or 0, 1),
            'max_puan': stats.get('max_puan') or 0,
            'baraj_sayisi': stats.get('baraj_sayisi', 0),
            'gelisim_sayisi': growth.get('gelistiren', 0),
            'gerileme_sayisi': growth.get('gerileyen', 0),
            'gelisim_orani': round((growth.get('gelistiren', 0) / growth_total) * 100, 1) if growth_total else 0,
            'ort_fark': round(growth.get('toplam_fark', 0) / growth_total, 2) if growth_total else 0,
            'ort_gelisim_yuzdesi': round(growth.get('toplam_yuzde', 0) / growth_total, 2) if growth_total else 0,
        })
    race_insights.sort(key=lambda item: (-item['ort_gelisim_yuzdesi'], -item['gelisim_orani'], item['yaris_no']))

    athlete_profiles = list(
        puan_qs.values(
            'sporcu_id', 'sporcu__sporcu_adi', 'kulup_id', 'kulup__kulup_adi'
        ).annotate(
            yaris_sayisi=Count('id'),
            toplam_puan=Sum('puan'),
            ort_puan=Avg('puan'),
            max_puan=Max('puan'),
            podium_sayisi=Count('id', filter=Q(sira__in=['1', '2', '3'])),
            birincilik=Count('id', filter=Q(sira='1')),
        ).order_by('-toplam_puan', '-ort_puan')[:30]
    )
    for athlete in athlete_profiles:
        athlete['ort_puan'] = round(athlete['ort_puan'] or 0, 1)
        growth = athlete_gelisim_dict.get(athlete['sporcu_id'], {})
        growth_total = growth.get('toplam', 0)
        athlete['gelisim_sayisi'] = growth.get('gelistiren', 0)
        athlete['gelisim_orani'] = round((growth.get('gelistiren', 0) / growth_total) * 100, 1) if growth_total else 0
        athlete['ort_fark'] = round(growth.get('toplam_fark', 0) / growth_total, 2) if growth_total else 0
        athlete['ort_gelisim_yuzdesi'] = round(growth.get('toplam_yuzde', 0) / growth_total, 2) if growth_total else 0
    athlete_profiles.sort(key=lambda item: (-item['ort_gelisim_yuzdesi'], -item['gelisim_orani'], item['ort_fark']))

    age_stats = list(
        base_qs.values('yas_grubu').annotate(
            sporcu_sayisi=Count('sporcu_id', distinct=True),
            sonuc_sayisi=Count('id'),
            ort_puan=Avg('puan', filter=Q(puan__gt=0)),
            baraj_sayisi=Count('id', filter=~Q(baraj__isnull=True) & ~Q(baraj='') & ~Q(baraj='-') & ~Q(baraj__iexact='HAYIR') & ~Q(baraj__iexact='GEÇMEDİ') & ~Q(baraj__iexact='GECMEDI') & ~Q(baraj__iexact='YOK')),
        ).exclude(yas_grubu__isnull=True).exclude(yas_grubu='')
        .order_by('-sporcu_sayisi')[:15]
    )
    for age in age_stats:
        age['ort_puan'] = round(age['ort_puan'] or 0, 1)

    style_stats = list(
        base_qs.values('stil').annotate(
            sporcu_sayisi=Count('sporcu_id', distinct=True),
            sonuc_sayisi=Count('id'),
            ort_puan=Avg('puan', filter=Q(puan__gt=0)),
            en_yuksek_puan=Max('puan'),
        ).exclude(stil__isnull=True).exclude(stil='').order_by('-sonuc_sayisi')
    )
    for style in style_stats:
        style['ort_puan'] = round(style['ort_puan'] or 0, 1)

    toplam_kayit = base_qs.count()
    puanli_kayit = puan_qs.count()
    dereceli_kayit = base_qs.filter(derece_saniye__gt=0).count()
    veri_kapsami = {
        'toplam_kayit': toplam_kayit,
        'puanli_kayit': puanli_kayit,
        'dereceli_kayit': dereceli_kayit,
        'giris_karsilastirmasi': toplam_karsilastirilan,
        'puan_orani': round((puanli_kayit / toplam_kayit) * 100, 1) if toplam_kayit else 0,
        'derece_orani': round((dereceli_kayit / toplam_kayit) * 100, 1) if toplam_kayit else 0,
    }

    # Tekil yarış sonuçlarına da fark hesaplamalarını ekle
    if secili_yaris_no and tekil_yaris_sonuclari:
        for r in tekil_yaris_sonuclari:
            g_raw = (r.giris_derecesi or '').strip()
            if g_raw.upper() in ('NT', 'NT.', 'DERECE YOK', '-'):
                r.fark_durum = 'nt'
            elif g_raw and r.derece_saniye and r.derece_saniye > 0:
                g_sn = _time_to_seconds(g_raw)
                if g_sn and g_sn > 0:
                    fark = round(r.derece_saniye - g_sn, 2)
                    yuzde = round(((g_sn - r.derece_saniye) / g_sn) * 100, 1)
                    r.fark_saniye = fark
                    r.fark_yuzde = yuzde
                    if fark < 0:
                        r.fark_durum = 'gelisti'
                    elif fark > 0:
                        r.fark_durum = 'geriledi'
                    else:
                        r.fark_durum = 'ayni'
                else:
                    r.fark_durum = 'nt'
            else:
                r.fark_durum = 'yok'

    context = {
        'event': event,
        'yaris_programi': yaris_programi,
        'secili_yaris_no': secili_yaris_no,
        'secili_tur': secili_tur,
        'secili_yaris_detay': secili_yaris_detay,
        'cinsiyet_filtre': cinsiyet_filtre,
        'toplam_puan': toplam_puan,
        'ort_puan': ort_puan,
        'max_puan': max_puan,
        'toplam_derece': toplam_derece,
        'toplam_sporcu': toplam_sporcu,
        'toplam_kulup': toplam_kulup,
        'baraj_gecenler': baraj_gecenler,
        'club_rankings': club_rankings,
        'club_event_rankings': club_event_rankings,
        'kulup_sirala': kulup_sirala,
        'min_sporcu': min_sporcu,
        'yaris_podium': yaris_podium,
        'tekil_yaris_sonuclari': tekil_yaris_sonuclari,
        'has_giris_analizi': has_giris_analizi,
        'toplam_karsilastirilan': toplam_karsilastirilan,
        'gelistiren_count': gelistiren_count,
        'gerileyen_count': gerileyen_count,
        'ayni_count': ayni_count,
        'nt_count': nt_count,
        'gelisim_orani': gelisim_orani,
        'gerileme_orani': gerileme_orani,
        'ort_fark': ort_fark,
        'en_cok_gelistirenler': en_cok_gelistirenler,
        'club_gelisim_list': club_gelisim_list,
        'race_insights': race_insights,
        'athlete_profiles': athlete_profiles,
        'age_stats': age_stats,
        'style_stats': style_stats,
        'veri_kapsami': veri_kapsami,
        'gelisim_ozeti': {
            'gelistiren': gelistiren_count,
            'gerileyen': gerileyen_count,
            'ayni': ayni_count,
            'oran': gelisim_orani,
            'ort_fark': ort_fark,
            'ort_gelisim_yuzdesi': round(
                sum(item['toplam_yuzde'] for item in race_gelisim_dict.values()) / toplam_karsilastirilan,
                2,
            ) if toplam_karsilastirilan else 0,
        },
    }

    if request.headers.get('HX-Request'):
        return render(request, 'sonuclar/partials/musabaka_analiz_content.html', context)

    return render(request, 'sonuclar/musabaka_analiz.html', context)


# ==============================================================================
# Mobil Uygulama APK İndirme ve Yönetim Arayüzü View'ları
# ==============================================================================
from django.http import FileResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect
from django.contrib import messages
from django.contrib.auth import authenticate, login
from django.db.models import F
from .models import MobilUygulamaSurumu


def mobil_uygulama(request):
    """Mobil uygulama tanıtım ve doğrudan indirme sayfası."""
    en_son_surum = MobilUygulamaSurumu.objects.filter(aktif=True).order_by('-surum_kodu', '-olusturulma_tarihi').first()
    onceki_surumler = (
        MobilUygulamaSurumu.objects.filter(aktif=True)
        .exclude(id=en_son_surum.id if en_son_surum else None)
        .order_by('-surum_kodu')[:5]
    ) if en_son_surum else []

    context = {
        'en_son_surum': en_son_surum,
        'onceki_surumler': onceki_surumler,
    }
    return render(request, 'sonuclar/mobil_uygulama.html', context)


def mobil_uygulama_indir(request, surum_id=None):
    """APK dosyasını güvenli ve sayaçlı biçimde indirir."""
    if surum_id:
        surum = get_object_or_404(MobilUygulamaSurumu, id=surum_id, aktif=True)
    else:
        surum = MobilUygulamaSurumu.objects.filter(aktif=True).order_by('-surum_kodu', '-olusturulma_tarihi').first()
        if not surum:
            messages.error(request, "Henüz yayınlanmış bir mobil uygulama APK sürümü bulunmuyor.")
            return redirect('sonuclar:mobil_uygulama')

    if not surum.dosya or not surum.dosya.storage.exists(surum.dosya.name):
        messages.error(request, "İstenen APK dosyası sunucu diskinde bulunamadı.")
        return redirect('sonuclar:mobil_uygulama')

    # İndirme sayacını artır
    MobilUygulamaSurumu.objects.filter(id=surum.id).update(indirme_sayisi=F('indirme_sayisi') + 1)

    filename = f"yuzme_takip_v{surum.surum_adi}.apk"
    return FileResponse(surum.dosya.open('rb'), as_attachment=True, filename=filename)


def mobil_uygulama_yukle(request):
    """
    Mobil uygulama APK dosyası yükleme ve basit yönetim paneli.
    Staff/Admin kontrolü içerir.
    """
    if not (request.user.is_authenticated and request.user.is_staff):
        if request.method == 'POST' and 'login_action' in request.POST:
            u_name = request.POST.get('username', '').strip()
            u_pass = request.POST.get('password', '').strip()
            user = authenticate(request, username=u_name, password=u_pass)
            if user is not None and user.is_staff:
                login(request, user)
                messages.success(request, f"Hoş geldiniz, {user.username}!")
                return redirect('sonuclar:mobil_uygulama_yukle')
            else:
                messages.error(request, "Geçersiz kullanıcı adı, şifre veya yetkisiz hesap.")
        return render(request, 'sonuclar/mobil_uygulama_login.html')

    if request.method == 'POST' and 'upload_apk' in request.POST:
        surum_adi = request.POST.get('surum_adi', '').strip()
        surum_kodu = request.POST.get('surum_kodu', '').strip()
        degisiklik_notlari = request.POST.get('degisiklik_notlari', '').strip()
        zorunlu = request.POST.get('zorunlu_guncelleme') == 'on'
        aktif = request.POST.get('aktif', 'on') == 'on'
        apk_file = request.FILES.get('dosya')

        if not surum_adi:
            messages.error(request, "Lütfen bir sürüm adı girin (örn: 1.0.0).")
        elif not apk_file:
            messages.error(request, "Lütfen bir APK dosyası seçin.")
        elif not apk_file.name.lower().endswith('.apk'):
            messages.error(request, "Yüklenen dosya geçerli bir .apk paketi olmalıdır.")
        else:
            try:
                kodu_int = int(surum_kodu) if surum_kodu else 1
            except ValueError:
                kodu_int = 1

            surum = MobilUygulamaSurumu(
                surum_adi=surum_adi,
                surum_kodu=kodu_int,
                dosya=apk_file,
                degisiklik_notlari=degisiklik_notlari,
                zorunlu_guncelleme=zorunlu,
                aktif=aktif
            )
            surum.save()
            messages.success(request, f"v{surum.surum_adi} APK sürümü başarıyla yüklendi ve yayına alındı!")
            return redirect('sonuclar:mobil_uygulama_yukle')

    surumler = MobilUygulamaSurumu.objects.all().order_by('-surum_kodu', '-olusturulma_tarihi')
    context = {
        'surumler': surumler,
    }
    return render(request, 'sonuclar/mobil_uygulama_yukle.html', context)


def mobil_uygulama_durum_degistir(request, surum_id):
    """APK sürümünün aktif/pasif durumunu değiştirir."""
    if not (request.user.is_authenticated and request.user.is_staff):
        return HttpResponseForbidden("Yetkisiz işlem.")
    if request.method == 'POST':
        surum = get_object_or_404(MobilUygulamaSurumu, id=surum_id)
        surum.aktif = not surum.aktif
        surum.save(update_fields=['aktif'])
        durum_str = "Yayına alındı (Aktif)" if surum.aktif else "Yayından kaldırıldı (Pasif)"
        messages.success(request, f"v{surum.surum_adi} durumu güncellendi: {durum_str}")
    return redirect('sonuclar:mobil_uygulama_yukle')


def mobil_uygulama_sil(request, surum_id):
    """APK sürümünü ve diskteki dosyasını siler."""
    if not (request.user.is_authenticated and request.user.is_staff):
        return HttpResponseForbidden("Yetkisiz işlem.")
    if request.method == 'POST':
        surum = get_object_or_404(MobilUygulamaSurumu, id=surum_id)
        v_name = surum.surum_adi
        if surum.dosya:
            try:
                surum.dosya.delete(save=False)
            except Exception:
                pass
        surum.delete()
        messages.success(request, f"v{v_name} sürümü ve APK dosyasının kaydı başarıyla silindi.")
    return redirect('sonuclar:mobil_uygulama_yukle')


def _get_parser_denetim_dir():
    from pathlib import Path
    from django.conf import settings
    prod = Path("/home/ubuntu/app/logs/parser_denetim")
    if Path("/home/ubuntu/app/logs").exists():
        return prod
    return Path(settings.BASE_DIR).parent / "logs" / "parser_denetim"


def _load_parser_denetim_report(tarih_str=""):
    import json
    denetim_dir = _get_parser_denetim_dir()
    if not denetim_dir.exists():
        return None, []
    daily_files = sorted(denetim_dir.glob("daily_*.json"), reverse=True)
    available_dates = [p.stem.replace("daily_", "") for p in daily_files[:30]]
    target_path = (denetim_dir / f"daily_{tarih_str}.json") if tarih_str else (denetim_dir / "latest.json")
    if not target_path.exists() and daily_files:
        target_path = daily_files[0]
    if not target_path.exists():
        return None, available_dates
    try:
        data = json.loads(target_path.read_text(encoding="utf-8"))
        return data, available_dates
    except Exception:
        return None, available_dates


def canli_parser_denetim(request):
    """Canli yaris parser kalite ve anomali raporunu yaris bazli gosterir."""
    tarih_str = request.GET.get("tarih", "").strip()
    event_id_raw = request.GET.get("event_id", "").strip()
    report, available_dates = _load_parser_denetim_report(tarih_str)

    selected_event = None
    if report and report.get("events"):
        ev_list = report["events"]
        if event_id_raw.isdigit():
            eid = int(event_id_raw)
            selected_event = next((e for e in ev_list if e.get("event_id") == eid), None)
        if not selected_event:
            selected_event = ev_list[0]

    return render(
        request,
        "sonuclar/canli_parser_denetim.html",
        {
            "report": report,
            "selected_event": selected_event,
            "available_dates": available_dates,
            "selected_tarih": tarih_str or (report.get("tarih") if report else ""),
        },
    )


def api_canli_parser_denetim(request):
    """Parser denetim JSON raporunu ham JSON olarak dondurur."""
    tarih_str = request.GET.get("tarih", "").strip()
    report, _ = _load_parser_denetim_report(tarih_str)
    if not report:
        return JsonResponse({"error": "Rapor bulunamadı", "events": []}, status=404)
    return JsonResponse(report, json_dumps_params={"ensure_ascii": False})

