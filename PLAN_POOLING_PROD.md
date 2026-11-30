# `build_tr_points_0_100.py` Üretim Havuzlama Geçiş Planı (`PLAN_POOLING_PROD.md`)

Bu belge, `scripts/experiment_pooling.py` ve `scripts/experiment_pooling_results.csv` (1.124.130 temiz kayıt) deneyinden elde edilen bulguların **yıl bazlı ana ürün** olarak `scripts/build_tr_points_0_100.py` ve tüketen puanlama katmanına (`tr_score_calc.py`, `mobile_api/views_athletes.py`) güvenli, modüler ve test edilebilir biçimde taşınması için uygulama planını tanımlar.

---

## 0. Kural Kökeni ve Deney Eşlemesi (Madde 4)

| Kural / Eşik | Değer | Kökeni (Deney Bulgusu vs Sonradan Eklenen Koruma) |
| :--- | :--- | :--- |
| Zaman penceresi | `yarıyıl` (`H1` / `H2`) | **Deney:** `ay` (`%23,2`) → `yarıyıl` (`%34,8`) doluluk artışı ve `~%8–10` daha düşük MAE. |
| `M0` taban eşiği (Kademe 1) | `n_own >= 60` | **Deney:** `M0` `n=60`'ta `yarıyıl` MAE `4.73`, yanlılık `< 0.001`. |
| `11–14` yaş Kademe 2 | `M3b`, `w=0.5` | **Deney:** Madde 7 otomatik kural seçimi (`11–14`: `M3b` `MAE=5.42` vs `M0=6.67`). |
| `15–18` yaş `M1` yasağı | `M1` yok, `M3b` (`n_eff >= 30`) | **Deney:** `M1` genel `M0`'dan kötü (`7.94` vs `7.21`); `15–18` için sıkı alt sınır. |
| `8–10` yaş `n_own >= 25` → `M0` | `n_own >= 25` → `M0`; `15..24` → `M3b` (`w=0.35`) | **Deney + Koruma:** Madde 7 (`8–10`: `M0` seçildi, iyileştirme `< %15`); `15..24` için sıkı `w=0.35` koruma olarak eklendi. |
| Tek yönlü sınır yaşlar (`8`, `18`) | `w = 0.35` | **Sonradan eklenen koruma:** Tek komşulu yaşlarda aşırı komşu baskısını önlemek için. |
| Gerçek PB önceliği (`merge_weighted_pb`) | `S_own` sporcusu komşudan alınmaz | **Sonradan eklenen koruma:** Aynı sporcunun dönüştürülmüş yapay süresiyle gerçek süresini ezmemek için. |
| `Δ` clamping & `min_pairs` | `[-0.35, +0.35]`, `min_pairs=5` (`<=10`: `15`) | **Sonradan eklenen koruma:** Aşırı yaş kaydırma sıçramalarını ve küçük çift gürültüsünü önlemek için. |
| `open` (`19–30`) kuralı | `n_own >= 60` → `M0`, aksi boş | **Deney + Koruma:** `open` için `truth=0` olduğu için `M3b` uygulanmaz; yalnızca yeterli `n_own >= 60` varsa `M0`. |
| `SCM` güven eşikleri | `n_own>=90` high, `M3b n_eff>=45` med, altı low | **Sonradan eklenen koruma:** Seyrek `SCM` hücrelerini kullanıcıya dürüstçe etiketlemek için. |

---

## 1. Mevcut Kod Analizi ve Etki Alanı

### 1.1 `scripts/build_tr_points_0_100.py` Değişiklik Noktaları
| Satır / Fonksiyon | Mevcut Davranış | Planlanan Değişiklik |
| :--- | :--- | :--- |
| `_pooled_sample` (L223) | `month` (`1..12`) bazında `[month-r, month+r]` komşu ay havuzlaması (`M1` mantığı) yapar. | **Kaldırılacak / Değiştirilecek.** Deneyde `M1` hem `M0`'dan yüksek MAE (`7.94` vs `7.21`) ürettiği hem de bias artırdığı için komşu ay havuzlaması üretimden çıkarılacak. |
| `_compute_percentiles` (L243) | Yalnızca ağırlıksız `np.quantile(..., method="weibull")` hesaplar. | Ortak `pooling_core.py` içindeki `thresholds_from_weighted(values, weights)` fonksiyonunu kullanacak (ağırlıksız durumda bit-birebir aynı). |
| `build_distribution` PB Toplama (L522–548) | `age_pb[(g_key, course, age, ev_key)][month][sid]` (aylık kırılım) olarak toplar. | Zaman penceresi **`yarıyıl`** (`1`: Oca–Haz, `2`: Tem–Ara) olacak; `age_pb[(g_key, course, age, ev_key)][half_year][sid]` yapısına geçilecek. |
| `build_distribution` Tablo & Meta Üretimi (L595–656) | `1..12` ay döngüsünde `_pooled_sample` çağırır; meta yalnızca `{"n", "radius"}` yazar. | Kademeli Karar Ağacı (Bölüm 2) çalıştırılacak. `tr_score_calc.py` geriye dönük uyumu için JSON'daki `1..6` ayları yarıyıl `1` eşiklerini, `7..12` ayları yarıyıl `2` eşiklerini referans alacak (veya doğrudan `H1`/`H2` + ay eşlemesi desteklenecek). |
| `_validate_tables` (L757) | `open` ve `1..12` ay hücrelerinde `1..100` monotonluğunu kontrol eder. | Monotonluk kontrolüne ek olarak elit bant (`85..100`) sapma eşiği ve `bias` koruma kalkanı doğrulaması eklenecek. |

### 1.2 Ortak Modül İzolasyonu (`scripts/pooling_core.py`)
Kod tekrarını önlemek için `experiment_pooling.py` ve `build_tr_points_0_100.py` tarafından paylaşılacak salt-istatistiksel bir çekirdek modül (`scripts/pooling_core.py`) oluşturulacaktır:
- `weighted_quantiles(values, weights, qs)` (`experiment_pooling.py:L49`)
- `thresholds_from_weighted(values, weights)` (`experiment_pooling.py:L68`)
- `estimate_pair_age_shifts(pb_records, min_pairs=5, clamp_range=(-0.35, 0.35))` (`experiment_pooling.py:L387` içindeki `pair_shift` + `med_shift` mantığının izole edilmiş hali)
- `merge_weighted_pb(sources)` (`experiment_pooling.py:L466` içindeki `_merge_best_weighted`: aynı sporcu birden fazla kaynaktan gelirse en iyi/küçük dönüştürülmüş süreyi ve en yüksek ağırlığı alır)
- `resolve_cell_thresholds(...)`: Bölüm 2'deki Kademeli Karar Ağacını tek bir saf fonksiyon olarak uygular.

`experiment_pooling.py` bu fonksiyonları doğrudan `pooling_core.py`'dan import edecek şekilde güncellenecektir.

---

## 2. Kademeli Karar Ağacı ve Eşik Kuralları (Tiered Fallback Logic)

Her hücre `(course, gender, ev_key, age, half_year)` için (`half_year ∈ {1, 2}`, `1` = Oca–Haz, `2` = Tem–Ara) sporcu bazlı PB kümesi $S_{\text{own}}$ ($n_{\text{own}} = |S_{\text{own}}|$) üzerinde aşağıdaki karar ağacı işletilir:

### 2.1 Zaman Penceresi
- Varsayılan pencere: **`yarıyıl`** (`H1`: 1–6. aylar, `H2`: 7–12. aylar).
- Deneyde `yarıyıl`, `ay` penceresine göre hücre doluluğunu `%23,2 → %34,8` artırmış ve tüm yöntemlerde MAE'yi `~%8–10` düşürmüştür.

### 2.2 Kademe 1 — Yeterli Yerel Örneklem (`n_own >= 60`)
- **8–18 yaş:** Doğrudan yerel örneklem (**`M0`**, ağırlık `1.0`) kullanılır. (`M0` `n=60`'ta `yarıyıl` MAE `4.73`, yanlılık `< 0.001`.)
- `method_used = "M0"`, `confidence_flag = "high"`.

### 2.3 Kademe 2 — Orta/Küçük Örneklem (`15 <= n_own < 60`)
Yaş grubunun gelişim eğrisi dikkate alınarak 3 alt kural uygulanır:

1. **11–14 Yaş Grubu (`15 <= n_own < 60`):**
   - Doğrudan **`M3b`** (sporcu-çifti kaydırmalı $\pm 1$ yaş havuzlaması) uygulanır.
   - Matematiksel formül: Komşu yaş $a' \in \{a-1, a+1\} \cap [8, 18]$ için sporcu bazlı kaydırma:
     $$\Delta_{a' \to a} = \operatorname{median}_{i \in \text{çift}} \bigl(\ln t_{i,a} - \ln t_{i,a'}\bigr)$$
     Komşu yaştaki her süre $t_{j,a'}$, $t'_{j} = \exp(\ln t_{j,a'} + \Delta_{a' \to a})$ olarak dönüştürülür. Ağırlıklar: kendi yaşı $w = 1.0$, komşu yaşlar $w = 0.5$.
   - `method_used = "M3b_pooled"`, `confidence_flag = "medium"`.

2. **8–10 Yaş Grubu:**
   - **Alt kural A (`n_own >= 25`):** Dik gelişim eğrisi nedeniyle yerel veri korunur → **`M0`** (`method_used = "M0"`, `confidence_flag = "medium"`).
   - **Alt kural B (`15 <= n_own < 25`):** Sıkı katsayılı **`M3b`** uygulanır: komşu yaş ağırlığı `0.5` yerine **`0.35`** ile sınırlandırılır ve kaydırma yalnızca `min_pairs >= 15` ise uygulanır (yetersiz çift varsa Kademe 3'e düşer).
   - `method_used = "M3b_pooled_tight"`, `confidence_flag = "medium_low"`.

3. **15–18 Yaş Grubu (`15 <= n_own < 60`):**
   - **`M1` (komşu ay) kesinlikle kullanılmaz.**
   - Yalnızca **`M3b`** uygulanır (`w_neighbor = 0.5`, tek komşulu `18` yaşta `w_neighbor = 0.35`). Eğer `M3b` sonrası efektif $n_{\text{eff}} < 30$ kalırsa **Kademe 3**'e yönlendirilir.

4. **Tek Yönlü Sınır Yaşlar (`8` ve `18`) ve Gerçek PB Önceliği:**
   - Yalnızca tek komşusu bulunan **`8` yaş** (komşusu `9`) ve **`18` yaş** (komşusu `17`) hücrelerinde `M3b` komşu ağırlığı `0.5` yerine **`0.35`** olarak sınırlandırılır.
   - `merge_weighted_pb`: Sporcu kendi yaş hücresinde (`S_own`) zaten varsa komşu yaştan dönüştürülmüş süreyi alma; komşu yaştan yalnızca `S_own` içinde bulunmayan sporcuları dahil et.

### 2.4 Kademe 3 — Yetersiz Veri / Açık Yaş / Seyrek `SCM`
- **`open` (`19–30` yaş) özel kuralı:** `n_own >= 60` ise **`M0`** (`method_used = "M0"`), aksi halde **koşulsuz boş** (`no_data`).
- **`8–18` yaş:** `n_own < 15` veya `M3b` sonrası $n_{\text{eff}} < 25$ (`15–18` yaşta `< 30`) ise hücre boş bırakılır (`"empty_cell_policy": "no_data"`).
- **Tüketen Katmanda (`tr_score_calc.py` & `views_athletes.py`):**
  - Puanlama, yarışın yapıldığı yıla (`year`) ve yaşa (`yarış_yılı - doğum_yılı`) göre yıl bazlı hücreyi seçer.
  - Hücre boşsa `tr_points = None`, `tr_points_status = "veri_yok"`.
  - Birleşik-yıl tablo (`tr_points_0_100_{lcm,scm}_pooled_years.json`) otomatik olarak `tr_points` yerine geçmez; varsa ayrı `tr_points_pooled_years` alanında (`"yıllar birleşik referans"` etiketiyle) sunulur.
  - FINA / Rudolph fallback ayrı `international_reference` alanında döndürülür; TR puanının yerine geçmez.
  - Mevcut API kontratı (`tr_points`, `tr_points_status`, `tr_points_low_confidence`) korunur.

---

## 3. İstatistiksel Koruma Kalkanları (Guardrails)

1. **Monotonluk Kontrolü:**
   - `thresholds_from_weighted` içinde `np.minimum.accumulate` (önce float, `rint` sonrası tekrar `int` üzerinde) uygulanır.
   - Üretim sonunda `_validate_tables` tüm hücrelerde $\forall p \in [2, 100]: \; T_p \le T_{p-1}$ ve $T_{100} > 0$ şartını doğrular; ihlal sayısı `> 0` ise dosya yazımı durdurulur (`sys.exit(1)`).
2. **Yanlılık (Bias) ve Ölçek Katsayısı Kısıtı (Clamping):**
   - Sporcu-çifti log-kaydırma katsayısı $\Delta_{a' \to a}$ için güvenli sınır: $\Delta \in [-0.35, +0.35]$ (tek yılda `%30` üstü gelişim/gerileme sıçramasını önler).
   - `M3b` çift sayısı `< 5` (8–10 yaşta `< 15`) ise yaş kaydırması güvenilmez sayılır ve komşu yaş eklenmez.
   - Efektif örneklem büyüklüğü $n_{\text{eff}} = \sum w_i < 25$ (Kademe 2 sonrası) ise hücre reddedilip Kademe 3'e (`veri_yok` / uluslararası fallback) düşürülür.

---

## 4. Şeffaflık ve Çıktı Şeması Güncellemesi

- **Ana cetvel (`tr_points_0_100_{lcm,scm}.json` — YIL BAZLI):**
  - Hiyerarşi: `gender -> year ("2023".."2026") -> age ("8".."18" / "open") -> half_year ("H1"/"H2") -> ev_key -> "1".."100"`.
  - `M0` ve `M3b` süreleri yalnızca **aynı takvim yılı** içinden gelir (komşu yıl havuzlaması yok).
- **Birleşik-yıl cetvel (`tr_points_0_100_{lcm,scm}_pooled_years.json`):**
  - Yarıyıl + Kademe 1–3 mantığıyla tüm yıllar birleşik olarak ayrı dosyada üretilir (`gender -> age -> half_year -> ev_key -> "1".."100"`).
- **Ay anahtarlı uyumluluk dosyası (`tr_points_0_100_{lcm,scm}_compat.json`):**
  - Eski ay anahtarlı (`"1".."12"`) tüketiciler için ayrı dosyada üretilir; ana yıl-bazlı dosya aya zorlanmaz.
- **Meta cetvel (`tr_points_0_100_{lcm,scm}_meta.json`):**
  - Üst düzey `_meta`: `"reference": "aynı yıldaki aynı yaş ve cinsiyetteki yaşıtlar"`, `"window_mode": "half_year"`, `"years"` (yıl bazında kayıt, distinct sporcu, keyword/assumed payı; `2026` için `"partial_year": true`).
  - Hücre nesneleri: `method_used`, `n_own`, `n_effective`, `half_year`, `confidence_flag`.
- **`tr_score_calc.py` ve `mobile_api`:** `compute_tr_points_detail` dönüşüne `method_used`, `n_own`, `n_effective`, `confidence_flag` ve Kademe 3 durumunda `fallback_rudolph` / `fallback_fina` bilgisi eklenir.

---

## 5. A/B Regresyon ve Doğrulama Test Stratejisi

1. **A/B Regresyon Raporu (`scripts/compare_prod_vs_m3b.py` — salt okunur):**
   - Eski `tr_points_0_100_{lcm,scm}.json` (aylık + `M1`) ile yeni yarıyıl + `M3b` çıktısını hücre bazında karşılaştırır:
     - **Elit bant (`85..100` puan) sapması:** $\Delta \ln T_p$ dağılımı (medyan, p95, max). Beklenti: `M0`/`M3b` medyan sapması `< %1,5`.
     - **Ekstrem puan sıçramaları:** Mevcut `2024–2026` verisinden rastgele `1.000` sporcu üzerinde eski vs yeni puan farkı (`|yeni - eski| > 10` oranı ve nedenleri).
     - **Kapsama değişimi:** Boş hücre oranının `LCM` ve `SCM`'de düşüşü.
2. **Birim Testleri (`pytest`):**
   - `test_pooling_core.py`:
     - `weighted_quantiles` ağırlıksız durumda `np.quantile(method="weibull")` ile `1e-9` hassasiyetle eşleşme.
     - `resolve_cell_thresholds` kademe sınırları (`n_own=60`, `n_own=25` 8–10 yaş, `n_own=20` 11–14 yaş, `n_own=15` 15–18 yaş `M1` kullanılmaması, `n_own=10` ve `open` → Kademe 3).
     - Bias clamping (`Δ` değeri `[-0.35, 0.35]` dışına taşmıyor).
     - Monotonluk garantisi.

---

## 6. Adım Adım Uygulama Sırası (Checklist)

1. **Adım 1 — Ortak Çekirdek (`scripts/pooling_core.py`):**
   - `weighted_quantiles`, `thresholds_from_weighted`, `estimate_pair_age_shifts`, `merge_weighted_pb`, `resolve_cell_thresholds` fonksiyonlarını izole et; `experiment_pooling.py`'yi buradan import edecek şekilde güncelle.
   - *Kabul Kriteri:* Mevcut `test_experiment_pooling.py` ve yeni `test_pooling_core.py` testleri `100%` geçer.
2. **Adım 2 — Üretim Üreticisi (`scripts/build_tr_points_0_100.py`):**
   - Yarıyıl (`H1`/`H2`) kırılımını, Kademe 1–3 karar ağacını, clamping korumasını ve yeni `_meta` şemasını entegre et (`M1` kaldırılır).
   - *Kabul Kriteri:* `--dry-run` çıktısında monotonluk ihlali `0`, tüm meta hücrelerinde `method_used`, `n_own`, `n_effective`, `confidence_flag` dolu.
3. **Adım 3 — A/B Regresyon Karşılaştırması:**
   - Eski tablolarla yeni üretilen tabloları geçici dizinde karşılaştır; elit bant (`85–100`) sapmalarını ve kapsama artışını doğrula.
   - *Kabul Kriteri:* Elit bantta beklenmeyen sistematik kayma yok (`|medyan| < 0.015`), eski `M1` kaynaklı ay sıçramaları giderilmiş.
4. **Adım 4 — Tüketen Katman (`tr_score_calc.py` ve `views_athletes.py`):**
   - `compute_tr_points_detail` içine `method_used`, `n_own`, `n_effective`, `confidence_flag` ve Kademe 3'te FINA/Rudolph fallback bilgisi ekle.
   - *Kabul Kriteri:* Mevcut API kontratı (`tr_points`, `tr_points_status`, `tr_points_low_confidence`) bozulmaz; birim/smoke testler geçer.
5. **Adım 5 — Gerçek DB Üretimi ve Canlıya Hazırlık:**
   - Sunucu DB üzerinde yeni `tr_points_0_100_{lcm,scm}.json` ve `_meta.json` dosyalarını üret, tüm `pytest` paketini çalıştır.
   - *Kabul Kriteri:* Tüm testler yeşil, üretim JSON ve meta dosyaları `sonuclar/` altında güncel.
