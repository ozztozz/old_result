# Türkiye Yüzme 0–100 Puan Dağılımı — Teknik Dokümantasyon

Bu doküman, `tr_points_0_100` sisteminin veri temizliği, istatistiksel dağılım üretimi, küçük örneklem havuzlaması, güven etiketlemesi ve canlı API puanlama katmanının teknik mimarisini açıklar.

---

## 1. Sistem Özeti ve Tasarım Hedefi

- **Amaç:** Türkiye'de yarışan her sporcuyu, yarışın yapıldığı **takvim yılındaki** aynı **havuz (`LCM` / `SCM`)**, **cinsiyet (`M` / `F`)**, **yaş (`yarış_yılı - doğum_yılı`, `8–18`)**, **yarıyıl (`H1` / `H2`)** ve **branş/mesafe** grubundaki yaşıtlarının kişisel en iyi (PB) dağılımına göre `1–100` yüzdelik ölçeğinde puanlamak.
- **Yıl ve Pencere Seçimi:**
  - **Yıl aralığı:** `2018–2026` (`2003–2017` arası kayıtlar, düşük havuz anahtar kelime payı ve sporcu sayısı anomalileri nedeniyle dışlanmıştır).
  - **Zaman penceresi:** Aylık (`1..12`) yerine **yarıyıl** (`H1`: Ocak–Haziran, `H2`: Temmuz–Aralık) kullanılır. Yapılan havuzlama deneyinde yarıyıl gruplaması hücre doluluğunu `%23.2`'den `%34.8`'e çıkarmış ve ortalama mutlak hatayı (`MAE`) ~%8–10 düşürmüştür.
- **Üretilen Dosyalar (`yuzme_projesi/sonuclar/`):**
  - Ana yıl-bazlı tablolar: `tr_points_0_100_lcm.json`, `tr_points_0_100_scm.json`
  - Hücre ve kapsam meta verileri: `tr_points_0_100_lcm_meta.json`, `tr_points_0_100_scm_meta.json`
  - Birleşik-yıl referans tabloları: `tr_points_0_100_lcm_pooled_years.json`, `tr_points_0_100_scm_pooled_years.json`
  - Eski aylık şema uyumluluk tabloları: `tr_points_0_100_lcm_compat.json`, `tr_points_0_100_scm_compat.json`

---

## 2. Veri Hazırlığı ve Temizlik Hattı (`scripts/build_tr_points_0_100.py`)

Ham yarış kayıtları (`yaris_sonuclari`, `sporcular`, `events`) aşağıdaki aşamalardan geçirilir:

1. **Temel Geçerlilik:** `derece_saniye > 0`, `zaman_kontrolu IN ('GEÇERLİ', 'BERABERLİK')`, geçerli doğum yılı (`8 <= yaş <= 30`, `30+` master kayıtları hariç), geçerli cinsiyet (`M`/`F`) ve geçerli branş (`_VALID_EVENTS`).
2. **Havuz Ayrımı (`LCM` / `SCM`):**
   - `musabaka_adi` ve `dosya_adi` üzerinde sıkı anahtar kelime taraması (`_strict_keyword_course`) yapılır; çakışan (`CONFLICT`) kayıtlar dışlanır.
   - Anahtar kelimesi belirsiz etkinliklerde `puan >= 50` (`MEDLEY_100` hariç) olan kayıtların FINA baz sürelerine yakınlığıyla oylama (`_puan_implied_vote`) yapılır; yeterli oyla `%80+` kısa kulvar çıkanlar `SCM`, kalan belirsizler `50m` varsayımıyla `assumed_lcm` olarak `LCM` havuzuna alınır.
   - `MEDLEY_100` yalnızca `SCM` için tutulur; `LCM`'de tamamen hariç tutulur.
3. **Etkinlik ve Mesafe Tutarlılık Filtresi:**
   - Hatalı mesafe/stil etiketlemesi olan etkinlikler ve `(etkinlik, cinsiyet, yaş, ev_key)` alt grupları (`n >= 15` için mesafe imzası ve log-sapma eşikleriyle) filtrelenir.
4. **Sporcu Başına Yarıyıl PB Seçimi:**
   - Her `(course, gender, year, age_b, half_year, ev_key)` hücresi için her sporcunun o yarıyıldaki **en iyi tek derecesi** (`min_cs`, salise cinsinden tam sayı) alınır.
   - `19–30` yaş grubu `"open"` olarak gruplanır.
5. **Aykırı Değer (Outlier) Filtresi:**
   - `(course, gender, age_b, ev_key)` bazında `log(süre)` dağılımından medyan ve `MAD` ile alt/üst sınırlar (`_outlier_bounds`) hesaplanır.
   - Hızlı uç aykırı değerler tüm yaşlarda temizlenir; `10 yaş ve altı` (`<= 10`) gruplarda yavaş uç aykırı değer filtresi uygulanmaz (`_should_apply_slow_outlier`).

---

## 3. İstatistiksel Dağılım ve Havuzlama (`scripts/pooling_core.py`)

### 3.1 Ağırlıklı Weibull Kuantil ve Monotonluk
- `1`'den `100`'e kadar puan eşikleri `_QS_1_100 = clip(1.0 - linspace(0.005, 0.995, 100), 0.005, 0.995)` yüzdelik noktalarında hesaplanır (`1` en yavaş uç, `50` medyan, `100` en hızlı uç).
- `weighted_quantiles(values, weights, qs)` fonksiyonu sıralı değerler üzerinde `p = cumsum(w) / (sum(w) + 1.0)` ile doğrusal enterpolasyon yapar (tüm ağırlıklar `1.0` olduğunda `np.quantile(..., method='weibull')` ile birebir eşleşir).
- `thresholds_array_from_weighted`, salise cinsinden yuvarlama sonrası `np.minimum.accumulate` uygulayarak puan arttıkça sürenin kesinlikle azalmasını (veya eşit kalmasını) garanti eder (`0` monotonluk ihlali).

### 3.2 Düzeltmeli Komşu Yaş Havuzlaması (`M3b`)
Küçük hücrelerde komşu yaşların doğrudan birleştirilmesi yaşa bağlı hız farkı nedeniyle yanlılık (bias) yaratır. Bunu önlemek için `estimate_pair_age_shifts` uygulanır:
- Aynı `(course, gender, ev_key, sporcu_id)` için ardışık yaşlardaki en iyi sürelerin log farkı hesaplanır:
  $$\Delta_{a' \to a} = \text{median}\big(\log(t_{a}) - \log(t_{a'})\big)$$
- Aşırı uçları engellemek için kaydırma `[-0.35, +0.35]` aralığına sıkıştırılır (`clamp_range`).
- Komşu yaştaki bir sporcunun süresi hedef yaşa $t_{\text{adj}} = t_{a'} \cdot \exp(\Delta_{a' \to a})$ şeklinde taşınır.
- **Gerçek PB Önceliği (`merge_weighted_pb`):** Sporcunun hedef yaş hücresinde (`S_own`) zaten derecesi varsa `1.0` ağırlıkla yalnızca kendi gerçek derecesi alınır; komşu yaştan yalnızca `S_own`'da bulunmayan sporcular `w` ağırlığıyla eklenir.

### 3.3 Kademeli Karar Ağacı (`resolve_cell_thresholds`)
Her hücre `(course, gender, year, age_b, half_year, ev_key)` için yalnızca **aynı takvim yılından** veri kullanılarak şu kurallar uygulanır:

| Durum | Yöntem | Komşu Yaş Ağırlığı (`w`) & Koşullar | Sonuç |
|---|---|---|---|
| `age_b == "open"` (`19–30`) | — | Yıllık `n_own >= 60` yalnızca `1–5` hücrede sağlanıyor | `None` (`veri_yok`) |
| `n_own < 15` | Kademe 3 | Yetersiz örneklem | `None` (`veri_yok`) |
| `n_own >= 60` | **Kademe 1 (`M0`)** | Yalnızca kendi hücresi (`w = 1.0`) | Hesaplanır |
| `15 <= n_own < 60` ve **`age >= 15`** | Kademe 3 | Bağımsız doğrulamada `15–18` yaşta `M3b` yanlılık sınırını (`|bias90| >= 0.010`) aştığı için `M3b` kapalı | `None` (`veri_yok`) |
| `15 <= n_own < 60` ve **`8 <= age <= 10`** | **Kademe 2 (`M3b_pooled_tight`)** | `w = 0.35`, `min_pairs >= 15`, `n_eff >= 25.0` | Hesaplanır (aksi `None`) |
| `15 <= n_own < 60` ve **`11 <= age <= 14`** | **Kademe 2 (`M3b_pooled`)** | `w = 0.50`, `min_pairs >= 5`, `n_eff >= 25.0` | Hesaplanır (aksi `None`) |

---

## 4. Güven Etiketleri ve Meta Şeması (`_meta.json`)

Her hücre için `method_used`, `n_own`, `n_effective`, `confidence_flag`, `half_year` alanları tutulur:

- **`LCM` temel güven eşikleri:** `n_own >= 60` -> `"high"`; `M3b_pooled` -> `"medium"`; `M3b_pooled_tight` -> `"medium_low"`.
- **`SCM` güven eşikleri:** `n_own >= 90` -> `"high"`; `M3b` ile `n_eff >= 45` -> `"medium"`; diğerleri `"low"`.
- **11–14 Yaş `2025–2026` Üst Sınırı:** Bu yaş grubunda `2025–2026` yıllarındaki etkinlik kapsam genişlemesi nedeniyle `confidence_flag` üst sınırı `"medium"` olarak kısıtlanır (`"high"` -> `"medium"`).
- **`2026` Kısmi Yıl Kuralı:** `2026` hücreleri `partial_year: true` işaretlenir ve güven bir kademe düşürülür; `2026 15–18` yaş hücreleri doğrudan `confidence_flag = "low"` alır.
- **Üst Düzey Meta Alanları (`_meta`):**
  - `coverage_version` (`"2026-11-30"`), `generated_at`, `year_range`, `excluded_years`, `window_mode: "half_year"`, `open: "no_data"`
  - `event_mix`: `2018–2026` x yaş grubu (`8-10`, `11-14`, `15-16`, `17-18`) bazında `baraj/seçme/şampiyona` kayıt ve sporcu payları (`elit_payi_kayit`, `elit_payi_sporcu`)
  - `known_issues`: Eski yılların dar/elit ağırlıklı, yakın yılların geniş kapsamlı olmasından kaynaklanan yıllar arası kapsam farkı ve kanıt özeti (`15–16` yaş tüm-etkinlik medyanı `+%16–20`, yalnızca baraj/seçme/şampiyona medyanı `±%3.5`, aynı sporcuların yıllık `%3–5` hızlanması).

---

## 5. Canlı Puanlama ve Geriye Dönük 6 Aylık Geçiş (`yuzme_projesi/sonuclar/tr_score_calc.py`)

Canlı API uç noktaları (`views_athletes.py`: `get_athlete_detail` ve `get_athlete_races`) puanlama için `compute_tr_points_detail(...)` fonksiyonunu çağırır:

1. **Hücre Eşleme:** `year` (`>= 2018`), `age` (`8..18`), `course` (`LC`->`LCM`, `SC`->`SCM`), `gender`, `stroke_distance` ve `month` (`1..6 -> H1`, `7..12 -> H2`) ile tablo ve meta okunur.
2. **Geriye Dönük 6 Aylık Geçiş Yayması (`_blend_thresholds`):**
   - Yarıyıl sınırlarındaki (`1 Ocak` ve `1 Temmuz`) ani basamak düşüşünü yumuşatmak için, gelecek dönemden veri çekmeden yalnızca **önceki dönemden güncel döneme** 6 aylık adım uygulanır:
     $$\text{eşik}(m) = \text{eşik}_{\text{önceki}} + \frac{m_{\text{yarıyıl}}}{6} \cdot \left(\text{eşik}_{\text{güncel}} - \text{eşik}_{\text{önceki}}\right)$$
   - `m_yarıyıl = month` (`H1` için `1..6`) veya `month - 6` (`H2` için `1..6`). Haziran (`6/6`) ve Aralık (`6/6`) tam güncel dönem eşiğine eşittir.
   - **Korumalar:** `partial_year: true` (`2026`), `confidence_flag == "low"` (güncel veya önceki hücre) ve sınır durumlarında (`2018 H1`, `8 yaş H1` veya önceki hücre boşsa) yayma kapatılır ve doğrudan güncel hücre kullanılır.
3. **Puan Bulma (`_score_from_thresholds`):** `100`'den `1`'e inilerek `time_cs <= limit_cs` olan ilk puan döndürülür (tüm eşiklerden yavaşsa `0`).
4. **API Çıktısı:** `tr_points` (`int | null`), `tr_points_status` (`"ok"` | `"veri_yok"`), `tr_points_low_confidence`, `tr_points_note` (`8–10` yaş düşük kuyruk notu), `tr_points_method_used`, `tr_points_n_own`, `tr_points_n_effective`, `tr_points_confidence_flag`, `tr_points_partial_year` ve ayrı referans olarak `tr_points_pooled_years`.

---

## 6. Doğrulama ve Test Kapsamı

- **Birim Testleri:** `scripts/test_pooling_core.py` ve `scripts/test_tr_score_calc.py` (yıl bazlı sorgu, `2026` `partial_year` & `low` güven, `2018` öncesi & `open` & boş hücre `veri_yok`, geriye dönük 6 aylık geçiş yayması ve `partial_year` koruması).
- **Canlı API ve Şema Kontrolü:** Sunucuda (`yuzme.service`) rastgele 200 sporcu üzerinde `0` HTTP 500 ve `0` şema hatası; `M0`, `M3b_pooled_tight`, `SCM`, `2026`, `2025 11–14` (`"medium"` tavan) ve `open` senaryoları canlı HTTP yanıtlarıyla doğrulanmıştır.
