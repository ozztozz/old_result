# TYF Performans Motoru — Aşama 7.5: Model C Kalibrasyon Analizi Raporu

> [!NOTE]
> Bu analiz, mevcut Model A/B/C kodlarına ve `yuzme_server_copy.db` veritabanına (`?mode=ro`) hiçbir değişiklik yapılmadan, `n_common = 5,363` ortak sporcu kümesi üzerinde gerçekleştirilmiştir. Betik: [run_stage_7_5.py](file:///c:/Users/OZDEN/Desktop/old_result/tyf_perf_engine/reports/stage_7_5/run_stage_7_5.py), ham çıktılar: [stage_7_5_results.json](file:///c:/Users/OZDEN/Desktop/old_result/tyf_perf_engine/reports/stage_7_5/stage_7_5_results.json).

---

## 1. 10 Yüzdelik Dilim (`D1..D10`) Analizi (`n_common = 5,363`)

Her dilimde `n ≈ 536–537` sporcu vardır. `fut_resid`, 2026 gerçekleşen performansının `t1_z` kontrolü sonrası artığıdır; **Spearman** her dilim *içindeki* tahmin doğruluğunu gösterir.

| Dilim | $\bar{z}_0$ | `fut_resid` | A Ort. (`MAE` / `Sp`) | B Ort. (`MAE` / `Sp`) | C Ort. (`MAE` / `Sp`) |
|---|---:|---:|---|---|---|
| **D1 (0–10%)** | `-1.6536` | `+0.0073` | `+0.1610` (`0.5566` / `+0.3014`) | `+0.0901` (`0.4043` / `+0.3095`) | **`+0.0809`** (**`0.3353`** / **`+0.3107`**) |
| **D2 (10–20%)** | `-0.7226` | `+0.0459` | `+0.0606` (`0.4163` / `+0.1962`) | `+0.0375` (`0.3421` / `+0.1936`) | **`+0.0568`** (**`0.2984`** / **`+0.2044`**) |
| **D3 (20–30%)** | `-0.2981` | `+0.0099` | `+0.0526` (`0.3747` / `+0.2101`) | `+0.0316` (`0.3176` / `+0.2109`) | **`+0.0207`** (**`0.2753`** / **`+0.2862`**) |
| **D4 (30–40%)** | `-0.0206` | `-0.0089` | `+0.0606` (`0.3697` / `+0.2544`) | `+0.0393` (`0.3231` / `+0.2533`) | **`+0.0093`** (**`0.2957`** / **`+0.2814`**) |
| **D5 (40–50%)** | `+0.1962` | `-0.0255` | `+0.0762` (`0.3384` / `+0.2135`) | `+0.0540` (`0.2922` / `+0.2208`) | **`+0.0044`** (**`0.2389`** / **`+0.3367`**) |
| **D6 (50–60%)** | `+0.3969` | `+0.0004` | `+0.1259` (`0.3408` / `+0.1001`) | `+0.0935` (`0.2940` / `+0.1023`) | **`+0.0204`** (**`0.2463`** / **`+0.2379`**) |
| **D7 (60–70%)** | `+0.5943` | `-0.0249` | `+0.1363` (`0.3648` / `+0.0442`) | `+0.1032` (`0.3215` / `+0.0415`) | **`+0.0059`** (**`0.2603`** / **`+0.2218`**) |
| **D8 (70–80%)** | `+0.7980` | `-0.0203` | `+0.1532` (`0.3600` / `+0.0003`) | `+0.1165` (`0.3086` / `+0.0050`) | **`-0.0005`** (**`0.2362`** / **`+0.1762`**) |
| **D9 (80–90%)** | `+1.0448` | `-0.0153` | `+0.1761` (`0.3573` / `-0.0103`) | `+0.1358` (`0.3097` / `-0.0199`) | **`-0.0107`** (**`0.2276`** / **`+0.2371`**) |
| **D10 (90–100%)** | `+1.5707` | `+0.0314` | `+0.1371` (`0.3947` / `-0.0643`) | `+0.1076` (`0.3330` / `-0.0877`) | **`-0.0421`** (**`0.2600`** / **`+0.1666`**) |

---

## 2. En Yavaş %25 ve Elit %10 Grupları (Sporcu & Kulüp Kümelemeli %95 GA)

- **En Yavaş %25 (`Slowest_25pct`, `n = 1,341`, gerçekleşen `fut_resid = +0.0300`):**
  - **Model A:** Ort. `+0.0981` (`Sporcu GA [0.0640, 0.1331]`, `Kulüp GA [0.0523, 0.1405]`), `MAE = 0.4610`, `RMSE = 0.6660`, `Spearman = +0.2419`.
  - **Model B:** Ort. `+0.0570` (`Sporcu GA [0.0359, 0.0776]`, `Kulüp GA [0.0257, 0.0893]`), `MAE = 0.3601`, `RMSE = 0.5060`, `Spearman = +0.2445`.
  - **Model C:** Ort. `+0.0593` (`Sporcu GA [0.0449, 0.0739]`, `Kulüp GA [0.0411, 0.0779]`), **`MAE = 0.3094`**, **`RMSE = 0.4280`**, **`Spearman = +0.2637`**.
- **Elit %10 (`Elite_10pct`, `n = 537`, gerçekleşen `fut_resid = +0.0314`, ham `fut_delta_z = -0.2164`):**
  - **Model A:** Ort. `+0.1371` (`Sporcu GA [0.0919, 0.1790]`, `Kulüp GA [0.0420, 0.2089]`), `MAE = 0.3947`, `RMSE = 0.6591`, `Spearman = -0.0643`.
  - **Model B:** Ort. `+0.1076` (`Sporcu GA [0.0777, 0.1359]`, `Kulüp GA [0.0411, 0.1627]`), `MAE = 0.3330`, `RMSE = 0.5280`, `Spearman = -0.0877`.
  - **Model C:** Ort. `-0.0421` (`Sporcu GA [-0.0631, -0.0199]`, `Kulüp GA [-0.0723, -0.0233]`), **`MAE = 0.2600`**, **`RMSE = 0.4228`**, **`Spearman = +0.1666`**.

---

## 3. Elitlerdeki `-0.0429` Kök Nedeni ve Model B vs C Karşılaştırması

1. **Model B'nin Elitlerdeki Pozitif Sonucu Gelecekle Örtüşüyor mu?**
   - **Hayır.** `D7–D10` dilimlerinin tamamında Model B'nin gelecek 2026 performansıyla (`fut_resid`) korelasyonu sıfıra yakın veya negatiftir (`D10`: **`Spearman = -0.0877`**); `MAE` hatası Model C'den **%28 daha yüksektir** (`0.3330` vs `0.2600`). Model B'nin elitlerdeki `+0.1076` ortalaması, gerçekleşen `+0.0314` değerini `+0.0744` kadar **yukarı yönde abartmaktadır**.
2. **Model C'deki `-0.0429` Değerinin Kaynağı:**
   - Elit sporcularda ham `fut_delta_z` gerçekte **`-0.2164`** düşmektedir (tavan etkisi + RTM).
   - Model C'deki `beta_rtm * z_first * dt_ath` terimi (`beta_rtm = -0.1704`), `D10` sporcularında küçültülmemiş ilk gözlem (`z_first ≈ 1.5707`) üzerinden düzeltme yaptığı için gerçekleşen `fut_resid = +0.0314`'e kıyasla **`-0.0743`** düzeyinde hafif bir **RTM aşırı düzeltmesi** üretmektedir. Buna rağmen **sıralama doğruluğu (`Spearman = +0.1666`) elit grupta pozitif kalan tek model Model C'dir**.

---

## 4. Zaman Bazlı Sızıntısız Kalibrasyon Testi (2025 Eğitim -> 2026 Test)

Kalibrasyon parametreleri yalnızca geçmiş (`2023–2024 -> 2025`) verisi üzerinde öğrenilmiş, 2026 üzerinde test edilmiştir:

| Yöntem | Genel Spearman | Genel MAE | Genel RMSE | `r(z0, skor)` | Elit Ort. | Elit MAE | Elit RMSE |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Kalibrasyonsuz Model C** | `0.2485` | `0.2674` | `0.3871` | `-0.1662` | `-0.0429` | `0.2615` | `0.4326` |
| **Cal1 (Afin Ölçekleme: `0.1655*C - 0.0039`)** | `0.2485` | **`0.2415`** | **`0.3525`** | `-0.1662` | `-0.0110` | **`0.2292`** | **`0.4108`** |
| **Cal2 (`z_0` Ekli: `0.1666*C + 0.0016*z0 - 0.0040`)** | **`0.2491`** | **`0.2414`** | **`0.3525`** | **`-0.1290`** | **`-0.0085`** | **`0.2286`** | **`0.4106`** |

- **`Cal2` vs `Cal1`:** `z_0` eklemek genel Spearman'ı yalnızca `+0.0006` (`0.2485 -> 0.2491`), genel MAE'yi `0.0001` (`0.2415 -> 0.2414`) değiştirmektedir (`coef_z0 = +0.0016` ihmal edilebilir düzeydedir).
- **`Cal1` (Afin Ölçekleme):** `MAE`'yi **%9.7**, `RMSE`'yi **%8.9**, elit `MAE`'yi **%12.4** düşürmektedir; bunun nedeni Model C çıktısının **yıllıklandırılmış eğim** ($\text{SD}/\text{yıl}$) biriminde olması, 2026 hedefinin ise ~1 dönemlik artık olmasından kaynaklanan birim/ölçek farkıdır (sıralamayı hiç değiştirmez).

---

## 5. Nihai Karar

1. **Mevcut Model C korunmalıdır.** Sıralama ve gelişim ayrıştırmasında (`D1..D10` tüm dilimlerde en yüksek Spearman, en düşük MAE/RMSE; elitlerde tek pozitif Spearman `+0.1666`) Model A ve B'den açık ara üstündür.
2. **`z_0` tabanlı karmaşık kalibrasyona gerek yoktur** (zaman bazlı testte Spearman kazancı yalnızca `+0.0006`).
3. Yalnızca bir sonraki dönem için nokta-tahmin (`fut_resid` biriminde) raporlanacaksa, sıralamayı koruyan basit bir **ölçekleme katsayısı (`Cal1`)** yeterlidir; sporcu/kulüp sıralama motoru için mevcut Model C olduğu gibi korunur.
