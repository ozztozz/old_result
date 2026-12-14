# Faz 2: Sporcular (`sporcular` & `sporcu_kulup_tarihce`) Alan Bazlı Temizlik Talimatı

> **Ana Plan:** [databese_cleaning.md](file:///c:/Users/ozz/Desktop/old_result/db_op/databese_cleaning.md)  
> **Tablolar:** `sporcular` (`80.012` kayıt, `9` sütun) ve `sporcu_kulup_tarihce` (`68.241` kayıt, `8` sütun)  
> **Ön Koşul:** Faz 1 (`kulupler`) tamamlanmış olmalıdır.

---

## A. `sporcular` Tablosu (9 Sütun)

### 2.1. `id` (Birincil Anahtar & Referans Bütünlüğü)
- **Mevcut Durum:** `80.012` kayıt (`min=1`, `max=169778`). `yaris_sonuclari` içinde dangling `sporcu_id` yok; ancak `2.056` sporcunun `0` yarışı var.
- **Taslak Testi:** `0` yarışlı `2.056` sporcunun kaynağını ve `sporcu_kulup_tarihce` referanslarını listele.
- **Çözüm Önerisi:** Mükerrer sporcu birleştirmelerinde tüm `yaris_sonuclari.sporcu_id` ve `sporcu_kulup_tarihce.sporcu_id` referanslarını ana sporcuya aktar; geçersiz çöp/hayalet kayıtları temizle.

---

### 2.2. `sporcu_adi` (Sporcu / Takım Adı)
- **Mevcut Durum:** `NULL=0`, **`empty=5`**, `75.797` tekil değer. İlk taramada gözlemlenen sorunlar:
  - Sayısal çöp `Takım` kayıtları: `'7.00'`, `'5.00'`, `'3.00'`, `'1.00'`, `'2.00'`, `'4.00'`, `'6.00'`, `'8.00'`
  - İsim ön ekleri: `'D.07 Pourrashıdı ALİBEİGLOU'`, **`td.` ön ekli (`4` kayıt)** ve **`disk.` ön ekli (`46` kayıt, ör. `157766: disk.Kaan BEBEK`)**
  - Bitişik isim-soyisim / ön ek kaynaklı doğrulanmış mükerrer örnekler *(Faz 2 birleştirmede kesin dahil edilecek)*:
    - **`Kaan GÜNDÜZTEPE` (`31997`):** `149105 ('KAANGUNDUZTEPE')` ve `149153 ('td.KAANGUNDUZTEPE')` aynı sporcudur *(ek not: `1668149` ve `1830891` `event_id=27` içinde aynı yarışın mükerrer satırlarıdır)*.
    - **`Esma MURAT` (`32169`):** `149260 ('ESMAMURAT')` aynı sporcudur *(ek not: `1805680` ve `1669591` `event_id=20` içinde aynı yarışın mükerrer satırlarıdır)*.
  - Türkçe `İ/I/ı/i` casing hataları (`Aren Athletıcs Spor Kulübü`, `Pourrashıdı`) ve `1` mojibake kaydı
  - `9.083` adet `Maskeli sporcu (...)` kaydı
- **Alt Adımlar:**
  1. **Boş & Sayısal Çöp Kayıtlar:** `sporcu_adi = ''` olan 5 satırı ve `1.00`–`8.00` gibi sayısal çöp kayıtları `yaris_sonuclari.ham_satir` üzerinden incele; kurtarılamayan çöp kayıtları sil.
  2. **Ön Ek, Sembol ve Whitespace Temizliği:** `D.07` gibi doğum yılı ön eklerini ayıklayıp `dogum_yili` boşsa oraya yaz; `td.` (`4` kayıt) ve `disk.` (`46` kayıt — Faz 3'te ilgili sonuçlara DSQ/EXH durumu işlendikten sonra/birlikte) ön eklerini, parantez/noktalama artıklarını ve çoklu boşlukları temizle.
  3. **Türkçe Karakter & Casing Standardizasyonu:** Mojibake ve `İ/ı` hatalarını düzelt, isim-soyisim biçimini tek standarda çek; bitişik `ADSOYAD` (`KAANGUNDUZTEPE`, `ESMAMURAT` vb.) kayıtlarını boşluklu biçime ayırıp eşleştir.
  4. **Mükerrer Sporcu Birleştirme (Deduplication):** `(norm_ad, dogum_yili, cinsiyet)` üzerinde tespit edilen `196+` grubu (`436+` satır), boşluksuz/ön-ekli eşleşmeler (`Kaan GÜNDÜZTEPE` ↔ `149105`/`149153`, `Esma MURAT` ↔ `149260`, `disk.Kaan BEBEK` `157766` ↔ `21024 Kaan BEBEK` gibi yaş-doğum yılı kayması kontrolüyle) ve `dogum_yili=NULL` olan eşleşmeleri birleştir. `Maskeli sporcu` kayıtları için yanlış birleştirmeyi önleyen katı kural uygula.

---

### 2.3. `dogum_yili` ve `yas_dogum_yili` (Doğum Yılı Alanları)
- **Mevcut Durum:** `dogum_yili`: `3.710` `NULL`, `min=1927`, `max=2022`. `yas_dogum_yili`: `43.328` `NULL`, `59` boş string (`""`), `77` tekil değer.
- **Taslak Testi:**
  - `dogum_yili IS NULL` olan `3.710` sporcudan kaçının `yas_dogum_yili` veya `yaris_sonuclari` (`hesaplanan_yas`, `sporcu_yas`, `event` tarihi) üzerinden kesin olarak bulunabildiğini test et.
  - `dogum_yili` ile `yas_dogum_yili` arasında çelişki olan kayıtları listele.
- **Çözüm Önerisi:** `yas_dogum_yili` boş stringlerini `NULL`'a çevir; kesinleşen eksik `dogum_yili` değerlerini doldur.

---

### 2.4. `cinsiyet` (Sporcu Cinsiyeti)
- **Mevcut Durum:** `ERKEK` (`39.952`), `Erkek` (`1.998`), `KADIN` (`33.614`), `Kadın` (`2.387`), `Takım` (`410`), `Karma` (`4`), `NULL` (`1.647`).
- **Taslak Testi:** `NULL` olan `1.647` sporcunun `yaris_sonuclari.cinsiyet` dağılımını kontrol et (tekil/tutarlı mı, çelişkili mi?).
- **Çözüm Önerisi:** Tüm değerleri tek standarda (`ERKEK`, `KADIN`, `Takım`, `Karma`) çek; yarış sonuçlarından kesinleşen `NULL` kayıtları doldur.

---

### 2.5. `birincil_kulup_id` (Ana Kulüp Referansı)
- **Mevcut Durum:** `3.133` `NULL`, `6.074` tekil kulüp. Dangling referans `0`.
- **Taslak Testi:** `birincil_kulup_id IS NULL` olan `3.133` sporcunun `yaris_sonuclari.kulup_id` üzerinden kulüp bulunabilirliğini ölç.
- **Çözüm Önerisi:** Sporcunun en güncel (veya en çok yarıştığı) geçerli kulübünü `birincil_kulup_id` olarak ata.

---

### 2.6. `toplam_yaris_sayisi`, `ilk_yaris_tarihi`, `son_yaris_tarihi` (Özet Alanlar)
- **Mevcut Durum:** `ilk_yaris_tarihi` ve `son_yaris_tarihi` `14.104` sporcuda `NULL`.
- **Taslak Testi:** Mevcut değerler ile `yaris_sonuclari` + `events` üzerinden hesaplanan gerçek değerlerin farkını ölç.
- **Çözüm Önerisi:** Faz 2 sonunda tüm sporcu sayaç ve tarihlerini sıfırdan yeniden hesapla.

---

## B. `sporcu_kulup_tarihce` Tablosu (8 Sütun)

> Sütunlar: `id`, `sporcu_id`, `kulup_id`, `ilk_yaris_tarihi` (`5.235 NULL`, `53 empty`), `son_yaris_tarihi` (`5.247 NULL`), `toplam_yaris_sayisi`, `donem_sirasi`, `aktif_kulup_mu`.

- **Mevcut Durum:** `68.241` kayıt (`41.507` tekil sporcu); ancak `sporcular` `80.012` kayıt ve `yaris_sonuclari` içinde `645.677` satırda `sporcu_kulup_tarihce_id IS NULL`.
- **Taslak Testi:** `yaris_sonuclari` + `events` tarih sırasına göre tüm sporcuların kulüp geçiş dönemlerini simüle et ve mevcut tarihçe ile karşılaştır.
- **Çözüm Önerisi:** Faz 1 ve Faz 2 birleştirmeleri tamamlandıktan sonra `sporcu_kulup_tarihce` tablosunu `ilk_yaris_tarihi` (boş stringler `NULL`), `son_yaris_tarihi`, `toplam_yaris_sayisi`, `donem_sirasi` ve `aktif_kulup_mu` ile tutarlı biçimde yeniden inşa et.
