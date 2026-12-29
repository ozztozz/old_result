# Final Üretim Modeli, Quantile (p10/p50/p90) ve SHAP Planı

## 1. Amaç
Ablation sonuçlarında her iki protokolde de (`Temporal` ve `Unseen Athlete`) en iyi genelleme performansını veren **`P1 + P2` (`63` öznitelik)** seti ile **`9_Veri_Kapsami_Guvenilirlik` bloğu çıkarılmış** seçili **`P3`** etkileşimlerini kullanarak final **`LGBM_Huber`** üretim modelini eğitmek, **`p10 / p50 / p90` belirsizlik bantlarını** kalibre etmek ve **SHAP** açıklanabilirlik çıktılarını üretmek.

---

## 2. Girdi Özellik Seti ve Dışlanacak Blok
- **Temel Set:** `output/features/features_50m_7_20_full.parquet` (`666.100` satır, `["sporcu_id", "result_id", "event_id"]` anahtarı).
- **Hedef Değişken:** `z_perf_target`
- **Model Girdisine Alınacaklar (`P1_P2_SelectedP3`):**
  - `P1 + P2` tam set (`63` öznitelik).
  - Seçili `P3` eklemeleri: `is_lgs_age_band`, `is_yks_age_band`, `race_freq_drop_vs_prev_year`, `season_gap_months` (ve varsa `same_meet_cross_branch_drop`, `field_top3_mean_z_prev`).
- **Model Girdisinden Kesinlikle Çıkarılacaklar:**
  - `9_Veri_Kapsami_Guvenilirlik` bloğunun tamamı (`province_expected_races_12m`, `observed_vs_expected_race_ratio`, `days_since_last_province_event`, `calendar_year`, `province_coverage_tier`, `province_source_mix_live_pct`, `club_shrinkage_weight`, `province_shrinkage_weight` vb.).
  - Bu sütunlar yalnızca **raporlama / güven aralığı (segment) etiketi** olarak saklanacaktır.
  - Kimlik/metadata ve hedefle ilişkili yasaklı sütunlar (`sporcu_id`, `result_id`, `event_id`, `event_date`, `current_vs_pb_pct`, `derece_saniye`, `log_perf`).

---

## 3. Karşılaştırılacak Aday Final Konfigürasyonlar
Aynı `Temporal` (`2023–2024` train / `2025` val / `2026` test) ve `Unseen Athlete` (`%20 holdout`) bölmeleri üzerinde, `RANDOM_SEED = 42` sabit tutularak iki set karşılaştırılır:
1. **`P1_P2_Core` (`63` öznitelik):** Önceki en iyi referans (`Temporal MAE = 0.46484`, `Unseen MAE = 0.41277`).
2. **`P1_P2_SelectedP3` (`~69` öznitelik):** `P1_P2_Core` + seçili `P3` etkileşimleri (`Veri_Kapsami_Guvenilirlik` hariç).
- **Algoritma:** `lightgbm.LGBMRegressor(objective="huber")`, validation üzerinde early stopping.
- **Kabul Kuralı:** `P1_P2_SelectedP3` her iki protokolde de `P1_P2_Core`'dan daha düşük veya eşit `MAE` üretirse final model olarak seçilir; aksi halde daha sade olan `P1_P2_Core` seçilir.

---

## 4. Belirsizlik Bandı (Quantile Regression: `p10`, `p50`, `p90`)
Seçilen final özellik setiyle 3 ayrı LightGBM kantil modeli eğitilir:
- `objective="quantile", alpha=0.10` (`y_p10` — alt sınır / konservatif beklenti)
- `objective="quantile", alpha=0.50` (`y_p50` — medyan tahmin)
- `objective="quantile", alpha=0.90` (`y_p90` — üst sınır / iyi gün potansiyeli)

### Zorunlu Kalibrasyon Kontrolleri (`quantile_coverage_report.json`)
- **Genel Kapsama (`coverage_80pct`):** `y_p10 <= z_perf_target <= y_p90` oranının `0.78–0.82` bandında olması.
- **Bant Genişliği (`band_width = y_p90 - y_p10`):**
  - `baskin_brans` vs. `deneme_yan_brans` karşılaştırması (deneme branşında bant belirgin geniş olmalı).
  - `tier_1_elit` vs. `tier_3_taban` karşılaştırması (`tier_3_taban`'da bant daha geniş olmalı).
  - `province_coverage_tier` (`yuksek` / `orta` / `dusuk`) karşılaştırması (düşük kapsamda bant genişlemeli).

---

## 5. SHAP Açıklanabilirlik Analizi
Seçilen final `LGBM_Huber` modeli için `shap.TreeExplainer` çalıştırılır:
- **Global SHAP:** Test setinden deterministik örneklem (`n = 20.000`, `seed = 42`) üzerinde en etkili ilk 25 öznitelik (`mean(|SHAP|)`).
- **Segment Bazlı SHAP:**
  1. Cinsiyet × Yaş: `Kız (11–14)` vs. `Erkek (13–16)` (ergenlik dönemi farkları).
  2. Seviye: `tier_1_elit` vs. `tier_3_taban`.
  3. Branş Niyeti: `baskin_brans` vs. `deneme_yan_brans`.

---

## 6. Çıktı Dosyaları (`output/models/final/`)
1. `final_model_comparison.csv` — `P1_P2_Core` vs. `P1_P2_SelectedP3` (`Temporal` ve `Unseen` metrikleri).
2. `final_segment_error_report.csv` — Seçilen final modelin kırılımlı hata tablosu.
3. `quantile_coverage_report.json` — Genel ve segment bazlı `p10–p90` kapsama ve bant genişliği özeti.
4. `shap_summary_global.csv` ve `shap_summary_segments.json`.
5. `best_model_metadata.json` — Seçilen özellik listesi, hiperparametreler, seed, sürüm bilgileri ve SHA-256 hash kayıtları.
6. Model dosyaları: `lgbm_huber_final.txt`, `lgbm_q10.txt`, `lgbm_q50.txt`, `lgbm_q90.txt`.