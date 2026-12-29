# Feature Engineering ve Modelleme Veri Seti Üretim Planı

## 1. Amaç
`database/yuzme_server_copy.db` (salt-okunur) ve `output/reference/reference_distribution_50m_7_20.csv` referans tablosunu kullanarak, **boylamsal gelişim ve yarış öncesi performans tahmini (pre-race prediction)** için zamansal veri sızıntısından arındırılmış (`leakage-free`), gürültüye dayanıklı (robust) ve **P1 / P2 / P3** katmanlı feature engineering veri setini üretmek.

---

## 2. Temel Kısıtlar ve Sızıntı Önleme Kuralları
- **Veritabanı Modu:** Salt-okunur (`?mode=ro`). Ham veritabanı değiştirilmez.
- **Referans Kapsamı:** `2023-01-01` – `2026-12-31`, **50m (LCM)**, **7–20 yaş**, **17 bireysel olimpik branş** (`medley_200` ve `medley_400` dahil; yalnızca `medley_100`, bayrak, karma, `25m SCM` ve `25m` mini mesafeler hariç).
- **Kesin Zamansal Sızıntı Kuralı:** Tüm geçmiş, `prev`, `pb_*`, eğim (`slope_*`), kulüp, il ve rakip seviyesi (`field_*`) değişkenleri **yalnızca hedef yarış tarihinden önceki (`event_date < target_event_date` / `event_timestamp < target_event_timestamp`)** geçerli kayıtlarla hesaplanır.
- **Leave-One-Out Kuralı:** Kulüp, il ve rakip ortalamaları/medyanları hesaplanırken hedef sporcunun kendisi hariç tutulur.
- **Gürbüz İstatistik (Robustness):** Tekil şoklardan (hastalık/sakatlık/heyecan) etkilenmemek için ortalama yanında **medyan** ve **MAD**, klasik OLS yerine **Theil-Sen / Huber** eğimleri tercih edilir.
- **Empirical Bayes (Shrinkage):** Düşük örneklemli kulüp ve illerin ortalamaları doğrudan kullanılmaz; `Türkiye → bölge → il → kulüp` hiyerarşisiyle daraltılır.

---

## 3. Üretilecek Öznitelik Katmanları (P1 / P2 / P3)

### P1 — Temel Tahmin Gücü (Baseline Model)
1. **Yaş ve Biyolojik Bağlam:** `age_exact`, `cinsiyet`, `cinsiyet x age_exact` etkileşimi. *(Hedef değişken `z_perf_target` feature olarak kullanılmaz.)*
2. **Branş Uzmanlığı:** `z_rel_to_best_branch`, `branch_share_12m`, `branch_race_count_12m`.
3. **Sprinter vs. Dayanıklılık:** `z_sprint_minus_endurance`, `neighbor_distance_z_prev`.
4. **Sporcu Seviyesi ve Form:** `top3_mean_z_prev`, `athlete_tier_prev`, `son_3_medyan`, `days_gap_before_race`.
5. **PB ve Plato:** `pb_z_12m`, `days_since_pb`, `last_vs_pb_z_prev`.
6. **Gelişim Eğimi:** `slope_z_6m`, `slope_z_12m`, `months_since_growth`.
7. **İstikrar:** `z_volatilite_son_6`, `trend_r2`.
8. **Çevre ve Takvim:** `club_median_z_12m_prev` (shrinkage uygulanmış), `season_phase`, `month_sin`, `month_cos`.
9. **Rekabet Ortamı:** `field_strength_median_z_prev` (yarış öncesi başlangıç listesindeki rakiplerin medyan seviyesi).

### P2 — Gelişim, Biyolojik Faz ve Bağlam
1. **Zirve ve Yaş Düzleşmesi:** `gap_to_p05`, `puberty_window_weight` (Kız: `11.0–14.5`, Erkek: `13.0–16.5` yumuşak pencere), `cinsiyet x puberty_window_weight`.
2. **Branş Niyet ve Transfer:** `is_first_attempt`, `musabaka_seviyesi`, `cross_stroke_breadth_12m`, `best_other_stroke_z_prev`, `dayaniklilik_katsayisi_100_50`, `dayaniklilik_katsayisi_200_100`, `dayaniklilik_katsayisi_400_200`, `best_distance_log`.
3. **Elit Bağlam:** `national_race_share_12m`.
4. **PB, Geçmiş Kapsamı ve Momentum Derinliği:** `pb_z_observed_history`, `pb_z_24m`, `history_coverage_days`, `history_coverage_years`, `is_history_left_censored`, `pb_improvement_count_12m`, `pb_improvement_velocity`, `season_best_vs_pb`, `acceleration_z_3m` (`n >= 3` şartıyla), `deceleration_score`, `growth_consistency`, `positive_trend_streak`, `negative_trend_streak`.
5. **Şok ve İstikrar:** `pb_distance_mean_son_5`, `is_negative_shock_prev`.
6. **Kulüp, İl ve Rekabet:** `club_mean_delta_z_12m_prev`, `club_n_athletes_12m`, `is_club_transfer_prev`, `days_in_current_club`, `okul_mu`, `province_median_z_12m_prev`, `is_home_province`, `field_size_branch`, `rank_pct_in_field_prev`.
7. **Sezon Dinamiği:** `season_race_seq`, `days_since_season_start`, `is_summer_peak_window`.

### P3 — Veri Kalitesi, İleri Etkileşimler ve Şok Ayrıştırma
1. **Akademik Şok (Dolaylı Pencere):** `is_lgs_age_band` (`13.0–15.0` yumuşak ağırlık), `is_yks_age_band` (`17.0–19.5` yumuşak ağırlık), `race_freq_drop_vs_prev_year`, `season_gap_months` ve `band x race_freq_drop` etkileşimleri.
2. **Genel Hastalık / Yorgunluk Ayrımı:** `same_meet_cross_branch_drop` (aynı müsabakadaki diğer branşlarda eşzamanlı düşüş).
3. **Veri Kapsamı ve Güvenilirlik:** `province_expected_races_12m`, `observed_vs_expected_race_ratio`, `days_since_last_province_event`, `calendar_year`, `province_coverage_tier`, `province_source_mix_live_pct`, `club_shrinkage_weight`, `province_shrinkage_weight`.
4. **İleri Transfer ve Projeksiyon:** `slope_z_3m` (`n >= 3` şartıyla), `projected_6m_z` (yaş/tavan sönümlemeli), `current_vs_pb_pct` (yalnızca raporlama amaçlı, model girdisi dışı), `performance_ceiling_gap` (ilk model sonrası), `field_top3_mean_z_prev`, `profile_consistency_across_distances`.

---

## 4. Doğrulama ve Çıktı Dosyaları
Çıktılar `output/features/` klasörüne yazılır (bellek/disk verimliliği için **Parquet** tercih edilir):
1. `features_50m_7_20_p1.parquet` — P1 temel set (baseline model için)
2. `features_50m_7_20_full.parquet` — P1 + P2 + P3 tam set
3. `feature_audit_report.json` — Her sütun için doluluk oranı (`null_pct`), min/medyan/maks ve özet doğrulama sonuçları.

---

## 5. İlave Veri ve Leakage Güvenlik Kuralları

### 5.1. Tahmin Zamanı ve Hedef Değişken
- Tahmin senaryosu **yarış öncesi (pre-race prediction)** olarak kabul edilecektir.
- Her satır bir `athlete_id × race_id × event_id` kombinasyonunu temsil edecektir.
- Hedef değişken **`z_perf_target`** olacaktır.
- `z_perf_target`, yalnızca hedef yarışın gerçekleşmiş performansından hesaplanacaktır.
- Hedef değişken hiçbir şekilde feature üretiminde kullanılmayacaktır.
- Yarışın başlangıç listesi ve organizasyon bilgileri, tahmin anında biliniyorsa kullanılabilir.
- Hedef yarışın gerçekleşmiş sonuçları, rakip performansları ve sıralamaları feature olarak kullanılamaz.
- Tüm geçmiş değişkenler kesin olarak **`event_date < target_event_date`** koşuluyla hesaplanacaktır.

### 5.2. Referans Dağılımı ve Normalizasyon
- Referans tablosunun şeması ve örneklem sayıları öncelikle incelenecektir.
- Referans eşleştirmesi `cinsiyet × yaş × branş` bazında yapılacaktır.
- Referans dağılımında yaşın tam sayı veya ondalıklı olma durumu doğrulanacaktır.
- Yetersiz örneklemli referans grupları için önceden tanımlanmış fallback politikası uygulanacaktır.
- Her satır için kullanılan referans grubunun örneklem sayısı ve referans kapsamı audit dosyasına kaydedilecektir.
- Referans dağılımı hedef yarışın performansını içermemelidir. *(Zamansal train/test ayrımında referans tablosu yalnızca eğitim penceresinden dondurularak kullanılmalıdır.)*

### 5.3. PB ve Geçmiş Kapsamı
Aşağıdaki değişkenler ayrı üretilecektir:
- `pb_z_observed_history`
- `pb_z_12m`
- `pb_z_24m`
- `history_coverage_days`
- `history_coverage_years`
- `is_history_left_censored`
- Veritabanında gözlemlenmeyen geçmiş, gerçek kariyer geçmişi olarak varsayılmayacaktır.

### 5.4. Empirical Bayes
Kulüp ve il istatistiklerinde:
- Hedef sporcu hariç tutulacaktır (`leave-one-out`).
- Yalnızca hedef yarış tarihinden önceki kayıtlar kullanılacaktır.
- Kulüp, il ve genel ortalamalar ayrı ayrı hesaplanacaktır.
- Shrinkage ağırlıkları örneklem sayısına bağlı olacaktır.
- Mümkünse **`Türkiye → bölge → il → kulüp`** hiyerarşisi uygulanacaktır.
- Her seviyenin örneklem sayısı ve shrinkage ağırlığı kaydedilecektir.
- Küçük örneklemli gruplarda ham ortalama kullanılmayacaktır.

### 5.5. Robust Trend Hesaplama
- **Theil-Sen** eğimi veya **Huber** regresyonu kullanılacaktır.
- Her trend değişkeni için gözlem sayısı ve tarihsel dağılım kontrolü yapılacaktır.
- Aynı gün gerçekleşen birden fazla yarışın trendi yapay biçimde etkilemesi önlenecektir (günlük tekilleştirme/medyan).
- Yetersiz gözlemde feature `null` bırakılacaktır.
- `slope_z_3m` ve `acceleration_z_3m` için en az **3 geçerli gözlem** ve yeterli zamansal dağılım aranacaktır.
- PB gelişim hızı yalnızca gerçek PB iyileşmelerinden hesaplanacaktır.

### 5.6. Feature Lineage ve Leakage Audit
Her feature için aşağıdaki metadata tutulacaktır:
- `feature_name`
- `source_table`
- `source_columns`
- `calculation_window`
- `max_source_date`
- `source_record_count`
- `feature_calculation_status`
- `leakage_check_status`
- Tüm geçmiş tabanlı feature'lar için **`max_source_date < target_event_date`** koşulu doğrulanacaktır.
- Leakage kontrolü yalnızca örnek satırlarda değil, **bütün veri setinde** uygulanacaktır.

### 5.7. Veri Bütünlüğü
- Aynı sporcu, yarış ve branş için mükerrer kayıtlar kontrol edilecektir.
- Geçersiz performans süreleri ve fiziksel olarak olanaksız değerler tespit edilecektir.
- Eksik değerler otomatik olarak sıfıra dönüştürülmeyecektir.
- Her feature için `null` nedeni mümkün olduğunca sınıflandırılacaktır.
- Ham veritabanı salt okunur kalacaktır.
- Kaynak veriler üzerinde hiçbir `UPDATE`, `INSERT` veya `DELETE` işlemi yapılmayacaktır.

### 5.8. Modelleme Hazırlığı
- P1 ve Full veri setleri **aynı satır anahtarına** (`athlete_id × race_id × event_id`) sahip olacaktır.
- P1 ve Full veri setlerinin satır sayıları mutabık olacaktır.
- Train/validation/test ayrımı **zamansal** olacaktır.
- Aynı yarışa ait kayıtlar farklı veri bölümlerine düşmeyecektir.
- Ayrıca daha önce görülmemiş sporcular için **ayrı bir genelleme testi** hazırlanacaktır.
- Feature seçiminde **ablation** ve **SHAP** analizi kullanılacaktır.
- Hedef yarışın sonucunu dolaylı olarak içeren değişkenler model girdisinden çıkarılacaktır.

### 5.9. Ek Audit Çıktıları
`feature_audit_report.json` dosyasına ek olarak `output/features/` altında:
- `data_quality_report.json`
- `reference_coverage_report.json`
- `leakage_audit_report.json`
- `feature_lineage.parquet`
- `dataset_summary.json`
oluşturulacaktır.

---

## 6. İleri Düzey Modelleme ve Veri Güvenliği Kuralları

### 6.1. Referans Dağılımında Fold Bazlı Dondurma
- Referans dağılımı tüm veri seti üzerinden yeniden hesaplanmayacaktır.
- Her train/validation/test ayrımında referans dağılımı yalnızca ilgili eğitim döneminden oluşturulacaktır.
- Validation ve test dönemleri referans dağılımının hesaplanmasına katkıda bulunmayacaktır.
- Referans dağılımının sürüm bilgisi ve oluşturulma tarihi kaydedilecektir.
- Yaş × cinsiyet × branş gruplarında yetersiz örneklem varsa önceden tanımlanmış hiyerarşik fallback uygulanacaktır.

### 6.2. Aynı Gün ve Aynı Yarış İşleme
- Aynı sporcunun aynı gün farklı branşlardaki yarışları birbirinden bağımsız korunacaktır.
- Trend hesaplamalarında aynı gün aynı branştaki mükerrer gözlemler kontrol edilecektir.
- Aynı gün farklı mesafelerdeki yarışlar cross-distance feature üretiminde kullanılabilir.
- Ancak hedef yarış tarihindeki hiçbir gerçekleşmiş sonuç, yarış öncesi tahminde kullanılamaz.

### 6.3. Yarış Öncesi Rakip Bilgisi
- `field_strength_median_z_prev` yalnızca başlangıç listesinde bulunan rakiplerin geçmiş performanslarından hesaplanacaktır.
- Rakiplerin hedef yarıştan önceki son geçerli performansları kullanılacaktır.
- Hedef sporcu rakip grubundan çıkarılacaktır (`leave-one-out`).
- Başlangıç listesi tahmin anında mevcut değilse ilgili feature `null` bırakılacaktır.
- Gerçekleşen yarış sıralaması, derece ve sonuç bilgileri kullanılmayacaktır.
- Başlangıç listesi ile gerçekleşen katılımcı listesinin farklı olması halinde tahmin anındaki liste esas alınacaktır.

### 6.4. Performans Skoru ve PB Yönü
- Referans z-skorunun yüksek değerinin daha iyi performansı mı temsil ettiği açıkça doğrulanacaktır.
- PB hesaplamalarında branşa özgü performans yönü dikkate alınacaktır.
- Süre bazlı branşlarda düşük saniye değerinin daha iyi performans olduğu doğrulanacaktır.
- Geçersiz, diskalifiye, DNS ve DNF kayıtları PB hesaplamasına dahil edilmeyecektir.
- PB iyileşmesi yalnızca aynı branş ve aynı havuz türündeki karşılaştırılabilir performanslar arasında hesaplanacaktır.

### 6.5. Veri Bölme ve Model Değerlendirmesi
İki ayrı değerlendirme protokolü oluşturulacaktır:
- **A. Temporal Generalization:**
  - Train: Geçmiş dönem.
  - Validation: Train sonrasındaki dönem.
  - Test: Validation sonrasındaki dönem.
  - Aynı yarışın tüm kayıtları aynı veri bölümünde tutulacaktır.
- **B. Unseen Athlete Generalization:**
  - Test sporcuları eğitim ve validation verilerinden tamamen çıkarılacaktır.
  - Test sporcularının tahmin tarihinden önceki geçmişleri, yalnızca inference sırasında erişilebilir özellikler üretmek için kullanılabilir.
  - Model parametreleri ve referans dağılımları test sporcularının hedef sonuçlarından etkilenmeyecektir.

### 6.6. Reproducibility ve Çalıştırma Kontrolü
- Feature üretim kodu deterministik olacaktır.
- Random seed kullanılacaksa sabitlenecektir.
- Kullanılan Python ve kütüphane sürümleri kaydedilecektir.
- Kaynak veritabanının hash değeri ve referans CSV hash değeri kaydedilecektir.
- Feature üretim parametreleri bir config dosyasında tutulacaktır.
- Kod tekrar çalıştırıldığında aynı kaynak ve config ile aynı çıktı üretilmelidir.
- İşlem sırasında hata oluşursa kısmi çıktı başarılı üretim olarak işaretlenmemelidir.

### 6.7. İlave Leakage ve Prediction-Time Kontrolleri
- Referans dağılımı, sporcu geçmişi ve kulüp/il istatistikleri birbirinden bağımsız zaman kurallarıyla hesaplanır.
- `start_list_available_at <= prediction_timestamp` kontrolü uygulanır.
- Yarış başlangıç saati bulunmayan aynı tarihli sonuçlar otomatik olarak geçmiş veriye dahil edilmez.
- Her feature için `max_source_timestamp <= prediction_timestamp` ve geçmiş performanslarda `event_timestamp < target_event_timestamp` koşulları doğrulanır.
- Unseen Athlete testinde sporcuların geçmiş verileri yalnızca inference amaçlı kullanılır; hedef dönem sonuçları eğitim ve referans hesaplamasına dahil edilmez.
- Leakage audit hem satır bazında hem feature bazında doğrulanır.

---

## 7. Tamamlanma Kriterleri
- [ ] Hiçbir `prev` / `pb` / `slope` / `club` / `field` sütununda hedef yarış (`t_race`) veya gelecek tarihli veri kullanılmadı (`leakage_audit_report.json` tüm veri setinde ve satır/feature bazında PASS).
- [ ] `slope_z_3m` ve `acceleration_z_3m` yalnızca `n >= 3` ve yeterli zamansal dağılım olduğunda hesaplandı.
- [ ] `club_*` ve `province_*` ortalamaları Empirical Bayes daraltmasıyla üretildi.
- [ ] Referans dağılımı fold bazlı olarak yalnızca eğitim döneminden dondurulup validation/test dönemlerine uygulandı.
- [ ] Başlangıç listesi olmayan veya `start_list_available_at <= prediction_timestamp` koşulunu sağlamayan yarışlarda `field_strength_median_z_prev` `null` bırakıldı.
- [ ] Z-skor yönü ve PB saniye yönü (`düşük saniye = daha iyi`) otomatik testle doğrulandı.
- [ ] `features_50m_7_20_p1.parquet` ve `features_50m_7_20_full.parquet` aynı satır anahtarı ve birebir aynı satır sayısına sahip.
- [ ] 5.9'daki tüm audit çıktıları ile `dataset_summary.json` içinde Temporal/Unseen Athlete planları, sürüm, hash ve config bilgileri eksiksiz kaydedildi.