# Modelleme, Ablation ve Genelleme Doğrulama Planı

## 1. Amaç
`output/features/` altında üretilen ve leakage audit doğrulamasından geçen veri setlerini kullanarak **50m (LCM), 7–20 yaş, 17 olimpik branş** için yarış öncesi (`pre-race`) `z_perf_target` tahmin modellerini eğitmek, **P1 → P1+P2 → Full (P1+P2+P3)** katmanlarının gerçek katkısını ablation ile ölçmek ve **Temporal Generalization** ile **Unseen Athlete Generalization** performanslarını raporlamak.

---

## 2. Girdi Dosyaları ve Ön Koşullar
- **Veri Setleri:**
  - `output/features/features_50m_7_20_p1.parquet` (P1 temel set)
  - `output/features/features_50m_7_20_full.parquet` (P1 + P2 + P3 tam set)
- **Audit Doğrulamaları (Eğitim Öncesi Zorunlu Kontrol):**
  - `output/features/leakage_audit_report.json` (`0` ihlal / tüm satır ve feature'larda PASS)
  - `output/features/dataset_summary.json` (P1 ve Full satır sayısı ve anahtar `athlete_id × race_id × event_id` mutabakatı)
  - `output/features/feature_lineage.parquet`
- **Hedef Değişken:** `z_perf_target`
- **Model Girdisi Dışı Tutulacaklar:** Kimlik/metadata sütunları (`athlete_id`, `race_id`, `event_id`, `event_date`, `prediction_timestamp`) ve yalnızca raporlama amaçlı alanlar (`current_vs_pb_pct`, ham hedef süre).

---

## 3. Veri Bölme (Split) Protokolleri
İki ayrı değerlendirme protokolü paralel olarak çalıştırılır:

### A. Temporal Generalization (Ana Protokol)
- **Train:** Geçmiş dönem (ör. `2023-01-01` – `2024-12-31` veya `2023–2025` ilk yarısı)
- **Validation:** Train sonrası dönem (hyperparameter tuning ve early stopping için)
- **Test:** Validation sonrası en güncel dönem (ör. `2026` — yalnızca final raporlamada bir kez kullanılır)
- **Grup Kuralı:** Aynı yarışa (`event_id`) ait tüm kayıtlar aynı veri bölümünde tutulur.
- **Referans Dağılımı:** Her fold için referans istatistikleri yalnızca ilgili eğitim döneminden dondurulmuş (frozen) olmalıdır.

### B. Unseen Athlete Generalization
- **Ayrım:** Test sporcuları (`athlete_id`) eğitim ve validation kümelerinden **tamamen** çıkarılır.
- **Geçmiş Kullanımı:** Test sporcularının `event_timestamp < target_event_timestamp` koşulunu sağlayan geçmiş kayıtları yalnızca inference özelliklerini üretmek için kullanılır.
- **Dondurma:** Model parametreleri, ölçekleyiciler ve referans dağılımları test sporcularının hedef sonuçlarından etkilenmez.

---

## 4. Aday Model Ailesi ve Kayıp Fonksiyonları
Aynı veri bölmeleri ve aynı random seed ile 4 temel model karşılaştırılır:
1. **Naive Baseline (Referans Çıta):** `son_3_medyan` (eksikse `0.0` / yaş-cinsiyet-branş ortancası).
2. **Lineer / Düzenlileştirilmiş Baseline:** `Ridge` veya `HuberRegressor` (ölçekleme ve eksik doldurma yalnızca `train` üzerinde fit edilerek).
3. **LightGBM Regressor:** `objective="huber"` (ve karşılaştırma için `l2` / `rmse`), early stopping validation üzerinde.
4. **CatBoost Regressor:** `loss_function="Huber:delta=1.0"` (kategorik değişkenleri doğrudan işleme avantajıyla).

---

## 5. Ablation Çalışması (Katmanlı Katkı Ölçümü)
Her model ailesi (özellikle en iyi GBDT modeli) için aşağıdaki **kümülatif ve tekil blok çıkarma** deneyleri aynı split üzerinde çalıştırılır:

### A. Kümülatif Katman Ablation
- **Deney 1 (`P1`):** Yalnızca temel tahmin gücü seti.
- **Deney 2 (`P1 + P2`):** Gelişim, ergenlik, PB/momentum ve bağlam özellikleri eklendikten sonraki değişim.
- **Deney 3 (`Full = P1 + P2 + P3`):** Akademik şok, aynı müsabaka düşüşü, veri kapsamı ve shrinkage bayrakları eklendikten sonraki değişim.

### B. Blok Bazlı Çıkarma Testi (Leave-One-Block-Out — Full üzerinden)
Her bloğun marjinal katkısını (`ΔMAE`, `ΔRMSE`) görmek için en iyi modelden sırasıyla şu bloklar çıkarılarak yeniden eğitilir:
1. Branş uzmanlığı (`z_rel_to_best_branch`, `branch_share_12m`, `branch_race_count_12m`, `is_first_attempt`)
2. Sprinter / dayanıklılık & mesafeler arası transfer
3. PB ve plato bloğu (`pb_z_*`, `days_since_pb`, `last_vs_pb_z_prev`)
4. Eğim ve momentum (`slope_z_*`, `acceleration_z_3m`, `trend_r2`, `months_since_growth`)
5. İstikrar ve şok (`z_volatilite_son_6`, `is_negative_shock_prev`, `same_meet_cross_branch_drop`)
6. Kulüp ve il etkisi (Empirical Bayes shrinkage uygulanmış metrikler)
7. Takvim, ergenlik ve LGS/YKS penceresi
8. Rakip/yarışma kalitesi (`field_strength_median_z_prev`, `field_size_branch`)
9. Veri kapsamı ve güvenilirlik (`province_coverage_tier`, `observed_vs_expected_race_ratio`)

---

## 6. Değerlendirme Metrikleri ve Kırılımlı Hata Analizi
### Ana Metrikler
- **MAE** (Ortalama Mutlak Hata — şoklara dayanıklı birincil metrik)
- **RMSE** (Kök Ortalama Kare Hata — büyük sapmaları yakalamak için)
- **R²** ve **Spearman Rank Korelasyonu** (sıralama doğruluğu için)
- **Medyan Mutlak Hata (MedAE)** ve **P90 Hata** (kuyruk riski için)

### Zorunlu Kırılımlı Hata Raporu (`segment_error_report.csv`)
Her model ve ablation deneyi için hatalar aşağıdaki segmentlerde ayrı ayrı raporlanır:
1. **Cinsiyet:** `F`, `M`
2. **Yaş Bandı:** `7–10`, `11–13`, `14–16`, `17–20`
3. **Sporcu Seviyesi:** `tier_1_elit`, `tier_2_gelisen_rekabetci`, `tier_3_taban`
4. **Branş Niyeti:** Baskın branş (`branch_share_12m >= 0.25` veya `z_rel_to_best_branch >= -0.5`) vs. Deneme/yan branş
5. **İl Veri Kapsamı:** `yuksek`, `orta`, `dusuk` (`province_coverage_tier`)
6. **Branş Grubu:** Sprint (`50m`), Orta (`100m–200m`), Mesafe (`400m–1500m`), Karışık (`medley_200/400`)
7. **Tarih / Geçmiş Durumu:** `is_history_left_censored == 1` vs. `0`

---

## 7. Açıklanabilirlik (SHAP) ve Belirsizlik Bandı
- **SHAP Analizi:** En iyi model için hem **global öznitelik önemi** (`mean(|SHAP|)`) hem de **segment bazlı SHAP** (ör. Kız vs. Erkek ergenlik döneminde ve Elit vs. Normal sporcularda hangi değişkenlerin baskın olduğu) üretilir.
- **Tahmin Aralığı (Quantile Regression):** En iyi LightGBM/CatBoost kurulumu `p10`, `p50`, `p90` kantilleri için de eğitilerek **`coverage_80pct`** (gerçek sonucun `%80` aralığına düşme oranı) doğrulanır; yüksek `z_volatilite_son_6` ve düşük kapsamlı illerde bandın doğal olarak genişlemesi kontrol edilir.

---

## 8. Çıktı Dosyaları ve Reproducibility
Tüm çıktılar `output/models/` klasörüne kaydedilir:
1. `ablation_metrics_temporal.csv` — Temporal protokol P1 / P1+P2 / Full ve blok çıkarma sonuçları
2. `ablation_metrics_unseen_athlete.csv` — Unseen Athlete protokol sonuçları
3. `segment_error_report.csv` — Kırılımlı MAE/RMSE/MedAE/P90 raporu
4. `shap_summary_global.csv` ve `shap_summary_segments.json`
5. `quantile_coverage_report.json` (`p10–p90` kalibrasyon doğrulaması)
6. `best_model_metadata.json` — Model türü, hiperparametreler, sabit random seed, Python/kütüphane sürümleri, girdi Parquet hash değerleri ve config özeti

### Tamamlanma Kriterleri
- [ ] Eğitim öncesi `leakage_audit_report.json` doğrulandı ve model girdilerinde hiçbir yasaklı/hedef sütun bulunmadı.
- [ ] Temporal ve Unseen Athlete protokollerinin her ikisi de tamamlandı ve naive/lineer baseline ile kıyaslandı.
- [ ] Kümülatif (`P1 → P1+P2 → Full`) ve blok bazlı ablation tabloları üretildi.
- [ ] Kırılımlı hata raporu (`cinsiyet`, `yaş`, `elit/normal`, `baskın/deneme`, `il kapsamı`, `branş grubu`) eksiksiz çıkarıldı.
- [ ] `best_model_metadata.json` içine hash, seed ve sürüm bilgileri kaydedildi.