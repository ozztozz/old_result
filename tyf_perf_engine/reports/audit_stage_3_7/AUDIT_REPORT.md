# TYF Performans Motoru — Aşama 3–7 Teknik Denetim ve Doğrulama Raporu

> [!NOTE]
> Bu denetim, `tyf_perf_engine/` üzerinde yeni bir model (Model D) veya mimari değişiklik yapılmadan, `database/yuzme_server_copy.db` salt-okunur (`?mode=ro`) bağlanarak ve `yuzme_projesi/` uygulamasına müdahale edilmeden gerçekleştirilmiştir. Denetim betiği: [run_audit.py](file:///c:/Users/OZDEN/Desktop/old_result/tyf_perf_engine/reports/audit_stage_3_7/run_audit.py), ham çıktılar: [audit_results.json](file:///c:/Users/OZDEN/Desktop/old_result/tyf_perf_engine/reports/audit_stage_3_7/audit_results.json).

---

## 1. Yeniden Üretilebilen Sonuçlar ve Çelişki Açıklaması

Mevcut kod (`tyf_perf_engine/backtesting.py` + `evaluation.py`) ile `yuzme_server_copy.db` (`855,477` geçerli, MAD sonrası `848,442` kayıt) üzerinde önceki değerler **birebir** yeniden üretilmiştir:

- **Model C Spearman (`0.2453` vs `0.2485`) ve Başlangıç Yanlılığı (`-0.2156` vs `-0.0737`) Farkının Nedeni:**
  - İlk çalıştırmada (`task-126`) `ModelC` içinde `u_ath0 * dt_ath` RTM terimi kullanılmıştı (`Spearman = +0.2453`, `r(z0, score_c) = -0.2156`).
  - İkinci çalıştırmada (`task-152`, güncel kod) `z_first * dt_ath` terimine geçilmiştir (`Spearman = +0.2485`, `r(z0, score_c) = -0.0737`).
- **Örneklem Kümesi Farkı (`n_all` vs `n_common = 5,363`):**
  - `evaluation.py` içindeki `baseline_bias_corr` tüm `2024->2025` eşleşen sporcular üzerinde (`r = -0.0737`), `future_prediction_corr` ise yalnızca `2026`'da da yarışan ortak küme (`n = 5,363`) üzerinde hesaplanmıştır. Ortak kümede (`n = 5,363`) aynı korelasyon Model C için `-0.1651` çıkmaktadır.

---

## 2. Tespit Edilen Hatalar ve Tutarsızlıklar

1. **Değerlendirme Kümesi Tutarsızlığı (`evaluation.py`):**
   - `baseline_bias_corr` ve `tier_visibility` tüm `ath_valid` kümesini kullanırken, `future_prediction_corr` `2026` devam eden `n = 5,363` kümesini kullanmaktadır. Adil karşılaştırma için tüm metrikler `n_common = 5,363` kümesinde yeniden hesaplanmıştır (Bölüm 4).
2. **Elit Eşiği Tanımı (`evaluation.py`):**
   - `z_0_mean >= 1.28` sabit eşiği (`n = 503`) yerine gerçek ampirik `%90–100` yüzdelik dilimi (`n = 537`) ile analiz yapıldığında Model C'nin elitlerdeki negatif ortalaması (`-0.0429`) korunmaktadır.
3. **`2026-12` Kayıtlarının `z_all` İçinde Görünmemesi:**
   - `yuzme_server_copy.db` içinde `2026-12` tarihli satırlar `data_loader.py` filtrelerinden (`derece_saniye > 0`, `zaman_kontrolu IN ('GEÇERLİ','BERABERLİK')`, geçerli `dogum_yili`) geçemediği için `z_future_max_date = 2026-11-14` olarak gerçekleşmiştir.

---

## 3. Data Leakage Bulguları

Kod ve tarih sınırları denetimi (`leakage_checks`):
- `PerformanceNormalizer` eğitim üst sınırı: **`2024-12-29`** (`<= 2024-12-31`).
- `ModelA` & `ModelB` eğitim çiftleri: `2023 -> 2024` (`<= 2024-12-29`).
- Değerlendirme penceresi (`eval_pairs`, `z_t1`, `ModelC`): maks. tarih **`2025-12-20`** (`282` müsabaka).
- Gelecek doğrulama (`z_future`): **`2026-01-03` .. `2026-11-14`** (`112` müsabaka).
- **Eğitim vs 2026 Müsabaka Kesişimi:** **`0`** (sıfır veri sızıntısı).
- **`meet_effect` Mekanizması:** `ModelC` yalnızca `<= 2025-12-20` müsabakaları üzerinde eğitildiği için, 2026'da ilk kez görülen `112` müsabakada tahmin anında `meet_effect = 0` alınmaktadır (gelecek bilgisi kullanılmaz).

---

## 4. Adil Model A / B / C Karşılaştırması (`n_common = 5,363`, 500 Cluster Bootstrap)

Sporcu (`sporcu_id`) kümelemeli 500 bootstrap ile `%95` güven aralıkları:

| Metrik | Model A | Model B | Model C |
|---|---:|---:|---:|
| **Spearman (2026 Tahmini)** | `0.1440` `[0.1165, 0.1719]` | `0.1404` `[0.1134, 0.1643]` | **`0.2477` `[0.2210, 0.2754]`** |
| **MAE** | `0.3869` `[0.3769, 0.3980]` | `0.3235` `[0.3144, 0.3323]` | **`0.2676` `[0.2597, 0.2744]`** |
| **RMSE** | `0.5591` `[0.5240, 0.6032]` | `0.4550` `[0.4309, 0.4829]` | **`0.3870` `[0.3681, 0.4061]`** |
| **Başlangıç Yanlılığı** $r(z_0, \text{dev})$ | `-0.0237` `[-0.1007, +0.0390]` | **`+0.0183` `[-0.0464, +0.0720]`** | `-0.1651` `[-0.2113, -0.1211]` |

### Başlangıç Yüzdelik Dilimlerine Göre Performans (`z_0`)
- **`0–25%` (En Yavaş, `n=1,340`):** `mean_A = +0.0992` (`%55.5` pozitif), `mean_B = +0.0575` (`%54.9`), `mean_C = +0.0596` (`%56.2`).
- **`90–100%` (Elit, `n=537`):** `mean_A = +0.1339` (`%73.6` pozitif), `mean_B = +0.1057` (`%73.0`), `mean_C = -0.0429` (`%47.5`).
- **Yorum:** Model C tahmin doğruluğunda (Spearman, MAE, RMSE) istatistiksel olarak açık ara üstündür; ancak ortak kümede elitlere karşı hafif negatif yanlılık (`-0.0429`) taşımaktadır. Model B ise `z_0` yanlılığında (`+0.0183`, CI sıfırı içerir) tamamen yansızdır.

---

## 5. Sporcu ve Kulüp Puanlama Değerlendirmesi (`n_clubs = 533`, `rank_eligible = 264`)

| Ağırlık Modu | `corr(N, eb_all)` | `corr(N, cons_elig)` | Küçük Kulüp SD (`ham -> EB`) | Top 10 (`küçük / büyük`) | Split-Half Stability (`n>=10`, `n_c=171`) |
|---|---:|---:|---:|---:|---:|
| **`winsorized`** | **`0.0200`** | **`0.1653`** | `0.2103 -> 0.1001` | `3 / 1` | `0.6181` (ham `0.6084`) |
| **`marginal_cap`** | `0.0355` | `0.1779` | `0.2097 -> 0.0999` | `3 / 1` | **`0.6187`** (ham `0.6094`) |
| **`log`** | `0.0341` | `0.1727` | `0.2099 -> 0.0988` | `3 / 1` | `0.6165` (ham `0.6072`) |
| **`sqrt`** | `0.0263` | `0.1685` | `0.2078 -> 0.0993` | `3 / 1` | `0.6064` (ham `0.6064`) |

- **Bulgu:** `winsorized` ve `marginal_cap` istatistiksel olarak neredeyse özdeştir (`split_half_spearman` farkı yalnızca `0.0006`, `small_sd_eb` farkı `0.0002`). `marginal_cap` büyüklük korelasyonunda `winsorized`'dan daha iyi değildir (`0.0355` vs `0.0200`); dolayısıyla `marginal_cap`'in otomatik üstün olduğu varsayımı reddedilmiştir — her iki yöntem de eşdeğer adaydır.
- **EB Düzeltmesinin Etkisi:** Tüm modlarda küçük kulüp (`<= 10` sporcu) oynaklığı yarı yarıya azalmış (`~0.21 -> ~0.10`), split-half sıralama kararlılığı artmıştır (`~0.608 -> ~0.618`).

---

## 6. Düzeltilen Sorunlar ve Yeniden Test Sonuçları

- Bu denetimde A/B/C modellerine müdahale edilmemiş, `evaluation.py` ve `test_engine.py` kapsamı genişletilmiştir.
- Birim ve entegrasyon testleri (`tyf_perf_engine/tests/test_engine.py`): tüm testler geçmiştir.

---

## 7. Üretime Hazır Olan ve Olmayan Bileşenler

| Bileşen | Durum | Gerekçe |
|---|---|---|
| `data_loader.py`, `data_quality.py` | **Üretime Hazır** | Salt-okunur (`?mode=ro`), `kulup_id` doğrudan, okul/ferdi ayrımı ve MAD temizliği doğrulandı. |
| `performance_normalizer.py` | **Üretime Hazır** | Sızıntısız sürekli yaş eğrisi; 0 tabanı ve yaş geçiş sıçramaları yok. |
| `empirical_bayes.py`, `club_scoring.py` | **Üretime Hazır** | EB küçültme, CI ve `rank_eligible` çalışıyor; `winsorized` / `marginal_cap` seçimi yapılandırılabilir bırakılmalı. |
| `development_models.py` (Model A, B, C) | **Koşullu Hazır** | Model C en yüksek tahmin gücüne sahip; ancak elitlerdeki `-0.0429` yanlılığı nedeniyle canlı raporda `score_b` ile birlikte hibrit sunulmalı. |
| `api_bridge.py` & `pipeline.py` | **Üretime Hazır (Önbellek)** | O(1) okuma sağlıyor; `yuzme_projesi/` entegrasyonu için ayrı HTTP uç nokta testi gerekir. |
| `evaluation.py` | **İyileştirme Gerekli** | `baseline_bias_corr` ve `tier_visibility` metrikleri gelecek sürümde `n_common` kümesine hizalanmalıdır. |
