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
6. **Sıralı Bağımlılık (3 Ana Faz):**
   - **Faz 1 → Kulüpler (`kulupler`):** Önce kulüplerin tüm alanları temizlenir ve kulüp ID'leri tekilleştirilir.
   - **Faz 2 → Sporcular (`sporcular` & `sporcu_kulup_tarihce`):** Temizlenmiş kulüp ID'leri üzerinden sporcular temizlenir ve tekilleştirilir.
   - **Faz 3 → Yarış Sonuçları (`yaris_sonuclari`):** Temizlenmiş kulüp ve sporcu ID'leri üzerinden sonuç kayıtları temizlenir, ardından tüm özet sayaçlar ve tarihçeler yeniden hesaplanıp **Sıfır-Hata Final Denetimi** yapılır.
7. **Veri Kaybını Önleme Kuralı:** Mükerrer kulüp veya sporcu birleştirmelerinde silinecek kayıtlardaki dolu meta/iletişim/konum bilgileri (ör. `adres`, `telefon`, `web_sitesi`, `dogum_yili`, `cinsiyet`) asla çöpe atılmaz; ana kayda aktarılır.

---

## 2. Güncel İlerleme Durumu ve Kaldığımız Yer

> **Son Güncelleme:** `2026-12-13` | **Aktif Çalışma DB:** `db_op/yuzme_work.db` (`db_op/yuzme_work.db.gz` üzerinden açılır) | **Mevcut `kulupler` Sayısı:** `10.085` *(başlangıç: `10.262`)*

- **Aktif Faz:** Faz 1 (`kulupler`)
- **Tamamlananlar:**
  - [x] **1.1:** Referanssız `11` çöp kulüp silindi (`10.262` → `10.251`)
  - [x] **1.2.1:** Tırnak/noktalama (`7`), `( TK )` (`306`), `(T)/(E)/(K)/(B)` (`77`), `(TK MA)/(TK K)/Tk./Fr ` + sonda `(Tk)/(Ferdi)/(E)/(A)/(B)` + `Tk 15tşal` (`211`) temizlendi/birleştirildi
  - [x] **1.2.2.a–d:** `llkokul` (`338`), tamamı küçük harf (`15`), `ı`-başlangıç (`82`), `I`-başlangıç→`İ` (`1.186`) uygulandı
- **Kaldığımız Yer (Sıradaki Adım):**
  - [ ] **Adım 1.2.2.e — Tamamı BÜYÜK harfli kulüpler (`~1.013` kayıt)** için `--dry-run` CSV raporu hazırlanıp incelenecek.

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
- **Ayrıntılı Talimat:** [faz3_yaris_sonuclari_cleaning.md](file:///c:/Users/ozz/Desktop/old_result/db_op/faz3_yaris_sonuclari_cleaning.md)
