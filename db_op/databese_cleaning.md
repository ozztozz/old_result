# Veritabanı Temizlik ve Doğrulama Ana Planı (`databese_cleaning.md`)

> **Amaç:** Veritabanında (`yuzme_server_copy.db`) PDF/canlı takip parsing süreçlerinden kaynaklanan tüm tutarsızlıkları, yazım hatalarını, mükerrer kayıtları ve çöp satırları **sıfıra indirgemek**; veri kalitesi konusunda hiçbir kuşku bırakmayacak şekilde uçtan uca doğrulanmış bir veritabanı elde etmek.

---

## 1. Temel İlkeler ve Çalışma Metodolojisi

1. **Çalışma Dizini:** Tüm analiz, taslak test (dry-run), doğrulama, temizlik betikleri ve işlem raporları `db_op/` klasörü altında geliştirilip saklanır.
2. **Önce Yedek & Kopya Üzerinde Çalışma:** Asıl dosya (`database/yuzme_server_copy.db`) doğrudan değiştirilmeden önce `db_op/` içinde çalışma kopyası alınır ve her faz öncesi snapshot yedek oluşturulur.
3. **Ortak Tasarım, Tekil Değerlendirme ve Manuel Onay:**
   - Bütün adımlar kullanıcı ile **birlikte tasarlanır**; hiçbir temizlik veya güncelleme adımı otomatik olarak başlatılmaz.
   - Birden fazla tespit/karar aynı anda sorulmaz; her bulgu **tekil tekil (teker teker)** değerlendirilir, onay alındıktan sonra uygulanır ve bir sonraki bulguya geçilir.
   - Uygulama öncesinde ilgili tekil adımın kapsamı, kuralları ve salt-okunur analiz sonuçları değerlendirilir.
4. **Taslak → Hipotez Testi → Onay → Uygulama Döngüsü:**
   - Her alan / alt görev için önce **salt-okunur (read-only) bir analiz/taslak betiği** yazılır.
   - Taslak betik veritabanında çalıştırılır; varsayımımızın veritabanında gerçek bir karşılığı olup olmadığı, kaç satırı etkilediği ve örnek before/after çıktıları raporlanır.
   - Yanlış pozitif (false positive) riski sıfırlandığında ve çözüm önerisi doğrulandığında güncelleme uygulanır.
5. **Adım Sonrası Değişiklik Raporlaması (Audit Trail):**
   - Uygulanan her adım sonrasında; **yapılan işlemi**, **etkilenen/değişen/silinen kayıt sayılarını** ve **değişen kayıtların öncesi/sonrası (before/after) bilgilerini** tutan kalıcı bir rapor (`db_op/raporlar/` altında) oluşturulur.
6. **Sıralı Bağımlılık (4 Ana Faz):**
   - **Faz 1 → Kulüpler (`kulupler`):** Önce kulüplerin tüm alanları temizlenir ve kulüp ID'leri tekilleştirilir.
   - **Faz 2 → Sporcular (`sporcular` & `sporcu_kulup_tarihce`):** Temizlenmiş kulüp ID'leri üzerinden sporcular temizlenir ve tekilleştirilir.
   - **Faz 3 → Yarış Sonuçları (`yaris_sonuclari`):** Temizlenmiş kulüp ve sporcu ID'leri üzerinden sonuç kayıtları temizlenir, ardından tüm özet sayaçlar ve tarihçeler yeniden hesaplanıp **Sıfır-Hata Final Denetimi** yapılır.
   - **Faz 4 → Canlı Veritabanına Geçiş (`yuzme_veritabani.db`):** Birleştirme `id_map` haritaları çıkarılır, temizlik süresince canlı sunucuya eklenen fark (delta) verileri ve sistem tabloları kayıpsız aktarılır, WAL-güvenli atomik değişim ve Redis yenilemesi ile canlıya alınır.
7. **Veri Kaybını Önleme Kuralı:** Mükerrer kulüp veya sporcu birleştirmelerinde silinecek kayıtlardaki dolu meta/iletişim/konum bilgileri (ör. `adres`, `telefon`, `web_sitesi`, `dogum_yili`, `cinsiyet`) asla çöpe atılmaz; ana kayda aktarılır.

---

## 2. Güncel İlerleme Durumu ve Kaldığımız Yer

> **Son Güncelleme:** `2026-12-14` | **Aktif Çalışma DB:** `db_op/yuzme_work.db` (`db_op/yuzme_work.db.gz` üzerinden açılır) | **Mevcut `kulupler` Sayısı:** `9.302` *(başlangıç: `10.262`)*

- **Aktif Faz:** Faz 1 (`kulupler`)
- **Tamamlananlar:**
  - [x] **1.1:** Referanssız `11` çöp kulüp silindi (`10.262` → `10.251`)
  - [x] **1.2.1:** Tırnak/noktalama (`7`), `( TK )` (`306`), `(T)/(E)/(K)/(B)` (`77`), `(TK MA)/(TK K)/Tk./Fr ` + sonda `(Tk)/(Ferdi)/(E)/(A)/(B)` + `Tk 15tşal` (`211`) temizlendi/birleştirildi
  - [x] **1.2.2.a–f:** `llkokul` (`338`), tamamı küçük harf (`15`), `ı`-başlangıç (`82`), `I`-başlangıç→`İ` (`1.186`), tamamı BÜYÜK harf (`679`), bitişik kelimeler/eksik boşluklar (`370`) uygulandı
  - [x] **1.2.3.a.1–2:** OCR harf/`ue`-`oe`/`ı→i` yazım hataları (`186`: `169` güncelleme + `17` birleştirme; `9.817` → `9.800`) ve 3 katmanlı genel Türkçe karakter kurtarma (`940`: `795` güncelleme + `145` birleştirme; `9.800` → `9.655`) uygulandı
  - [x] **1.2.3.b.1–2:** Kısaltma açılımları tamamlandı: **1.2.3.b.1** (`677` kayıt; `9.655` → `9.589`) ve **1.2.3.b.2** (`159` kayıt; `9.589` → `9.569`) uygulandı
  - [x] **1.2.3.c:** Başta/sonda yer alan il eki/kısaltmalarının kaldırılıp doğrulanmış ana kulüplerle birleştirilmesi (`96` birleştirme; `9.569` → `9.473`) uygulandı
  - [x] **1.2.3.d:** Noktalı ve noktasız kısaltma kullanan kulüplerin temizlenmesi ve birleştirilmesi (`U.A.E`→`UAE`, `K.K.T.C.`↔`KKTC`, `İ.Y.İ.K.`↔`İYİK`, `F.M.V`↔`FMV`, `T.O.B.B.`↔`TOBB`, `G.S.`→`Gençlik Spor`, `A.I.H.Lisesi`→`Anadolu İmam Hatip Lisesi` vb.; `56` kayıt: `46` güncelleme + `9` birleştirme + `1` ana; `9.473` → `9.464`) uygulandı
  - [x] **1.2.4.a–c:** Tam normalizasyon (`20`; `9.464` → `9.444`), ortak iletişim (`56`; `9.444` → `9.388`) ve `safe_club_stem` kök eşleşmesi (`86` birleştirme + `5` Gordion satır taşması + `3` Kobaş Sakarya düzeltmesi + `16402` hedef ad tamamlama; `9.388` → `9.302`) uygulandı
  - [x] **1.2.6.a:** Kulüp adlarında yarış skoru/derece kayması olan `232` kulüp / `293` sonuç satırı kurtarıldı (`6` yeni okul/kulüp açıldı, `4` referanssız sahte sporcu silindi; `10.085` → `9.859`)
  - [x] **Canlı Motor Koruması:** Title Case koruması (`commit 58cd96b`), `1.2.3.b.1–2` kısaltma açılımları (`4c68335`, `6ae951f`), `1.2.3.c` il eki eşleştirmesi (`254943a`) ve `1.2.3.d` noktalı/noktasız kısaltma eşleştirmesi (`b7715be`) `live_engine.py` / `sqlite_tr.py` içinde sunucuda aktif edildi.
- **Kaldığımız Yer (Öncelikli Sıradaki Adım):**
  - [ ] **Adım 1.2.4.d — Kademeli Benzerlik ve İleri Seviye Mükerrer Birleştirme (4 Alt Adım):**
    - [ ] **1.2.4.d.1 (Basit Regex, Kesin Kural & `30`-Karakter Kesik Önek Eşleşmeleri):** Bitişik/ayrık (`Gençlik Spor`↔`Gençlikspor`), kesik son ekler (`Ortaoku`↔`Ortaokulu`, `İlkok`↔`İlkokulu`, `Kolej`↔`Koleji`, `Lises`↔`Lisesi`, `Kulüb`↔`Kulübü`), PDF `30`-karakter kesik önek (`startswith` + `il`), baştaki `Özel` farkı ve 1 harf yazım farkları
    - [ ] **1.2.4.d.2 (Kademeli Fuzzy Eşleştirme — %95+ → %90–94):** Aynı il, aynı okul kademesi, aynı sayısal kod + `adres`/konum ve ortak sporcu doğrulamasıyla kademeli eşik taraması
    - [ ] **1.2.4.d.3 (İleri Seviye Token-Set & Kurum Alias Eşleştirme):** `rapidfuzz` (`token_set_ratio`, `token_sort_ratio`, `partial_ratio`) + Kurum Alias Sözlüğü (`FMV`↔`Fevziye Mektepleri Vakfı`, `TED`↔`Türk Eğitim Derneği`, `ODTÜ`↔`Orta Doğu Teknik Üniversitesi`, `İTÜ`, `İBB` vb.)
    - [ ] **1.2.4.d.4 (Final Ortak Sporcu Havuzu Kontrolü):** `yaris_sonuclari` / `sporcu_kulup_tarihce` üzerinden yüksek sporcu kesişimi gösteren kulüplerin son kontrolü *(kulüp transferi ile okul–kulüp ayrımı elenerek)*

---

## 3. Veritabanı Mevcut Durum Özeti (Başlangıç)

| Tablo | Kayıt Sayısı | Sütun Sayısı | Ayrıntılı Alt Talimat Dosyası |
| :--- | :---: | :---: | :--- |
| `kulupler` | **10.262** | 17 | [faz1_kulupler_cleaning.md](file:///c:/Users/ozz/Desktop/old_result/db_op/faz1_kulupler_cleaning.md) |
| `sporcular` | **80.012** | 9 | [faz2_sporcular_cleaning.md](file:///c:/Users/ozz/Desktop/old_result/db_op/faz2_sporcular_cleaning.md) |
| `sporcu_kulup_tarihce` | **68.241** | 8 | [faz2_sporcular_cleaning.md](file:///c:/Users/ozz/Desktop/old_result/db_op/faz2_sporcular_cleaning.md) |
| `yaris_sonuclari` | **1.382.086** | 33 | [faz3_yaris_sonuclari_cleaning.md](file:///c:/Users/ozz/Desktop/old_result/db_op/faz3_yaris_sonuclari_cleaning.md) |

---

## 3. Fazlara Göre Yol Haritası

### Faz 1: Kulüpler (`kulupler`)
- **Kapsam:** `id`, `kulup_adi`, `okul_mu`, `il`, `adres`, `telefon`, `web_sitesi`, `google_maps_url`, `instagram`, `facebook`, `enlem`, `boylam`, `iletisim_guncellenme_tarihi`, `toplam_sporcu_sayisi`, `toplam_yaris_sayisi`, `ilk_yaris_tarihi`, `son_yaris_tarihi`.
- **Ayrıntılı Talimat:** [faz1_kulupler_cleaning.md](file:///c:/Users/ozz/Desktop/old_result/db_op/faz1_kulupler_cleaning.md)

### Faz 2: Sporcular (`sporcular` & `sporcu_kulup_tarihce`)
- **Kapsam:** `sporcular` (`id`, `sporcu_adi`, `dogum_yili`, `yas_dogum_yili`, `cinsiyet`, `birincil_kulup_id`, `toplam_yaris_sayisi`, `ilk_yaris_tarihi`, `son_yaris_tarihi`) ve `sporcu_kulup_tarihce` (8 sütunun tamamı).
- **Ayrıntılı Talimat:** [faz2_sporcular_cleaning.md](file:///c:/Users/ozz/Desktop/old_result/db_op/faz2_sporcular_cleaning.md)

### Faz 3: Yarış Sonuçları (`yaris_sonuclari`) ve Final Denetim
- **Kapsam:** `yaris_sonuclari` tablosunun 33 sütununun tamamı (kimlik/ilişki, kaynak/dosya izleme, yarış meta verileri, derece/performans/ara dereceler, mükerrerlik temizliği ve sıfır-hata final denetimi).
- **Ayrıntılı Talimat:** [faz3_yaris_sonuclari_cleaning.md](file:///c:/Users/OZDEN/Desktop/old_result/db_op/faz3_yaris_sonuclari_cleaning.md)

### Faz 4: Canlı Veritabanına Geçiş ve Senkronizasyon (Oracle Cloud Prod)
- **Kapsam:** Kümülatif `kulup_id` / `sporcu_id` eşleme haritası (`id_map`), canlı takip durdurma & WAL-güvenli yedek, snapshot sonrası canlı fark (delta) ve sistem tabloları (`tyf_belgeler`, `baraj_kurallari`, `mobil_uygulama_surumleri`, `auth_*`, `django_*`) birleştirmesi, atomik DB değişimi, Redis `FLUSHDB` + `warmup_redis`, canlı doğrulama (smoke test), rollback garantisi ve parser koruması.
- **Ayrıntılı Talimat:** [faz4_canli_veritabani_gecis.md](file:///c:/Users/OZDEN/Desktop/old_result/db_op/faz4_canli_veritabani_gecis.md)
