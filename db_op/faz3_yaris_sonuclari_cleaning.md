# Faz 3: Yarış Sonuçları (`yaris_sonuclari`) Alan Bazlı Temizlik Talimatı

> **Ana Plan:** [databese_cleaning.md](file:///c:/Users/ozz/Desktop/old_result/db_op/databese_cleaning.md)  
> **Tablo:** `yaris_sonuclari` (`1.382.086` kayıt, `33` sütun)  
> **Ön Koşul:** Faz 1 (`kulupler`) ve Faz 2 (`sporcular` & `sporcu_kulup_tarihce`) tamamlanmış olmalıdır.

---

### 3.1. Kimlik ve İlişki Sütunları (`id`, `sporcu_id`, `kulup_id`, `sporcu_kulup_tarihce_id`, `event_id`, `canli_dosya_id`)
- **Mevcut Durum:**
  - `sporcu_id` (`77.956` tekil) ve `event_id` (`1.373` tekil): `NULL=0`, dangling=0.
  - `kulup_id`: **`20.153` `NULL`** (`10.231` tekil).
  - `sporcu_kulup_tarihce_id`: **`645.677` `NULL`** (`54.605` tekil).
  - `canli_dosya_id`: `1.271.192` `NULL` (`5.798` tekil — canlı takip kaynaklı kayıtlar).
- **Taslak Testi:** `kulup_id IS NULL` olan `20.153` satırın `ham_satir` veya `sporcular.birincil_kulup_id` üzerinden kurtarılabilirliğini test et.
- **Çözüm Önerisi:** Faz 2'de yeniden inşa edilen `sporcu_kulup_tarihce` tablosu üzerinden `645.677` `NULL` `sporcu_kulup_tarihce_id` alanını eksiksiz bağla; kurtarılabilen `kulup_id` değerlerini tamamla.

---

### 3.2. Kaynak ve Ham Dosya İzleme Sütunları (`kaynak_turu`, `dosya_adi`, `sayfa_no`, `satir_no`, `ham_satir`, `sporcu_maskeli`)
- **Mevcut Durum:**
  - `kaynak_turu`: `11` tekil değer (`NULL=0`).
  - `dosya_adi`: `688.577` `NULL`, `2.022` tekil değer.
  - `sayfa_no`, `satir_no`: `693.803` `NULL`.
  - `ham_satir`: `800.645` `NULL`.
  - `sporcu_maskeli`: `1.275.769` `NULL`, **`13.145` boş string (`""`)**.
- **Taslak Testi:**
  - `dosya_adi` içinde `Istatistik`, `Puan`, `Madalya`, `Siralama`, `Baraj`, `Ozet` geçen (ör. `Istatistik_Kulup_Genel.pdf`, `Istatistik_Kulup_Yas_Grubu.pdf`) tüm yanlış parse edilmiş dosyaları ve satırlarını listele.
  - `sporcu_maskeli = ''` olan `13.145` satırı kontrol et.
- **Çözüm Önerisi:** Yarış sonucu/start listesi olmayan istatistik PDF'lerinden gelen sahte satırları sil; `sporcu_maskeli` boş stringlerini `NULL`'a çevir.

---

### 3.3. Yarış Kategori ve Meta Sütunları (`yaris_no`, `cinsiyet`, `mesafe`, `stil`, `yas_grubu`, `gun`, `tahmini_saat`)
- **Mevcut Durum:**
  - `yaris_no`: `142.271` `NULL`, `26` boş string (`""`).
  - `cinsiyet`: `Erkekler` (`687.294`), `Kızlar` (`571.180`), `Erkek` (`57.699`), `Kadın` (`51.345`), `Karışık` (`4.719`), `Karma` (`1.937`), **`''` (`7.835`)**, `NULL` (`77`).
  - `mesafe`: `25, 50, 100, 200, 400, 800, 1500` ve **`13` `NULL`** (istatistik PDF satırları).
  - `stil`: `7` geçerli stil ve **`13` `NULL`**.
  - `yas_grubu`: `675.430` `NULL`, **`47.337` boş string (`""`)**, `126` tekil değer.
  - `gun`: `1.336.400` `NULL` (`4` tekil); `tahmini_saat`: `1.360.240` `NULL` (`467` tekil).
- **Taslak Testi:** Boş (`''`/`NULL`) `cinsiyet` satırlarının `sporcular.cinsiyet` veya `canli_yaris_dosyalari.cinsiyet` ile doldurulabilirliğini test et; `yas_grubu` format varyasyonlarını listele.
- **Çözüm Önerisi:** `cinsiyet` değerlerini tek standarda (`Erkek`, `Kadın`, `Karma`) indirge; `yaris_no` ve `yas_grubu` boş stringlerini `NULL`'a çek ve `yas_grubu` formatlarını normalize et.

---

### 3.4. Sporcu Yaş Sütunları (`sporcu_yas`, `hesaplanan_yas`)
- **Mevcut Durum:** `sporcu_yas`: `208.662` `NULL`, **`2.149` boş string (`""`)**, `138` tekil değer; `hesaplanan_yas`: `683.834` `NULL`, `76` tekil değer (`4–99` aralığında).
- **Taslak Testi:** `sporcular.dogum_yili` ve `events.yaris_tarihi_baslangic` bilinen kayıtlarda `hesaplanan_yas` ile `yaris_yili - dogum_yili` arasındaki tutarlılığı test et.
- **Çözüm Önerisi:** Boş stringleri `NULL`'a çevir; hesaplanabilen eksik `hesaplanan_yas` değerlerini tutarlı biçimde tamamla.

---

### 3.5. Derece, Sıra, Puan ve Durum Sütunları (`sira`, `derece`, `derece_saniye`, `puan`, `baraj`, `beraberlik_mi`, `zaman_kontrolu`, `uyari_notu`)
- **Mevcut Durum:**
  - `sira`: `44.023` `NULL`, `1.448` boş string (`""`), `498` tekil.
  - `derece`: `118` `NULL`, `62.920` tekil.
  - `derece_saniye`: `29.051` `NULL` (`Bekleniyor`: 17.615, `DNS`: 6.054, `DSQ`: 3.600, `DNF`: 1.357, `DQ`: 208, `EXH`: 99 + `118` NULL).
  - `puan`: `141.933` `NULL` (`0–1200` aralığında).
  - `baraj`: `681.785` `NULL`, `4.724` boş string (`""`), `1.419` tekil.
  - `beraberlik_mi`: `693.803` `NULL`, `2` tekil.
  - `zaman_kontrolu`: `111.058` `NULL`, `7` tekil.
  - `uyari_notu`: `604.273` `NULL`, **`768.013` boş string (`""`)**.
- **Taslak Testi:**
  - Tüm süreli `derece` değerlerini yeniden parse edip `derece_saniye` ile `> 0.01 sn` fark olanları tespit et.
  - `DQ` → `DSQ` standardizasyonu, **`disk.` / `td.` ön ekli sporcu kayıtlarından gelen diskalifiye/takım-dışı sonuçlar** (özellikle **`disk.Kaan BEBEK` — `sporcu_id=157766`, `ys_id=1831367`, `ham_satir`: `disk.Kaan BEBEK 13 Dinamik NesillerAkademis2:35.91ulubu ...`** ve diğer `45` `disk.` / `4` `td.` kaydı; diskalifiye olduğu halde `derece` alanına süre yazılmış satırların `DSQ`/`EXH` olarak düzeltilmesi), `derece IS NULL` olan `118` satırın durumu ve `sira`/`baraj`/`uyari_notu` boş stringlerini kontrol et.
- **Çözüm Önerisi:** `derece` ↔ `derece_saniye` tutarsızlıklarını onar; durum kodlarını (`DSQ`, `DNS`, `DNF`, `EXH`, `Bekleniyor`) ve `disk.`/`td.` kaynaklı diskalifiye satırlarını standardize et; boş stringleri `NULL`'a çevir.

---

### 3.6. Kulvar, Seri, Giriş Derecesi ve Ara Dereceler (`kulvar`, `seri`, `giris_derecesi`, `ara_dereceler`)
- **Mevcut Durum:** `kulvar`: `1.273.577` `NULL` (`11` tekil); `seri`: `1.285.320` `NULL` (`995` tekil); `giris_derecesi`: `1.293.732` `NULL` (`23.710` tekil); `ara_dereceler`: `1.344.417` `NULL` (`34.512` tekil).
- **Taslak Testi:** `kulvar` aralığı (`0` veya `> 10` var mı?), `giris_derecesi` formatı ve `ara_dereceler` JSON geçerliliğini (`json.loads` testi) denetle.
- **Çözüm Önerisi:** Bozuk JSON veya geçersiz `kulvar`/`giris_derecesi` formatlarını temizle.

---

### 3.7. Mükerrer Yarış Sonuçlarının Temizlenmesi ve Final Denetim
- **Mevcut Durum:** İlk taramada `(sporcu_id, event_id, mesafe, stil, yaris_no, derece)` anahtarında **`277` potansiyel mükerrer grup** tespit edildi.
- **Taslak Testi:**
  1. Birebir aynı sonuç satırlarını ve
  2. Aynı `(sporcu_id, event_id, mesafe, stil, yaris_no)` içinde `Bekleniyor` (start listesi) ile gerçek sonucun çakıştığı satırları listele.
- **Çözüm Önerisi:** En eksiksiz sonuç kaydını koruyup mükerrerleri ve geçersiz kalmış `Bekleniyor` satırlarını sil; ardından `events`, `sporcular`, `kulupler` sayaçlarını senkronize et ve **`PRAGMA integrity_check` + `PRAGMA foreign_key_check` + Sıfır-Hata Final Audit** ile tüm veritabanını doğrula.
