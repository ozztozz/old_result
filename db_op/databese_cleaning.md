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

> **Son Güncelleme:** `2026-12-23` | **Aktif Çalışma DB:** `db_op/yuzme_work.db` (`db_op/yuzme_work.db.gz` üzerinden açılır) | **Mevcut `kulupler` / `sporcular` Sayısı:** `7.918` / `73.096`

- **Aktif Faz:** Faz 2 Tamamlandı → Sıradaki: Faz 3 (`yaris_sonuclari`)
- **Tamamlananlar:**
  - [x] **1.1:** Referanssız `11` çöp kulüp silindi (`10.262` → `10.251`)
  - [x] **1.2.1:** Tırnak/noktalama (`7`), `( TK )` (`306`), `(T)/(E)/(K)/(B)` (`77`), `(TK MA)/(TK K)/Tk./Fr ` + sonda `(Tk)/(Ferdi)/(E)/(A)/(B)` + `Tk 15tşal` (`211`) temizlendi/birleştirildi
  - [x] **1.2.2.a–f:** `llkokul` (`338`), tamamı küçük harf (`15`), `ı`-başlangıç (`82`), `I`-başlangıç→`İ` (`1.186`), tamamı BÜYÜK harf (`679`), bitişik kelimeler/eksik boşluklar (`370`) uygulandı
  - [x] **1.2.3.a.1–2:** OCR harf/`ue`-`oe`/`ı→i` yazım hataları (`186`: `169` güncelleme + `17` birleştirme; `9.817` → `9.800`) ve 3 katmanlı genel Türkçe karakter kurtarma (`940`: `795` güncelleme + `145` birleştirme; `9.800` → `9.655`) uygulandı
  - [x] **1.2.3.b.1–2:** Kısaltma açılımları tamamlandı: **1.2.3.b.1** (`677` kayıt; `9.655` → `9.589`) ve **1.2.3.b.2** (`159` kayıt; `9.589` → `9.569`) uygulandı
  - [x] **1.2.3.c:** Başta/sonda yer alan il eki/kısaltmalarının kaldırılıp doğrulanmış ana kulüplerle birleştirilmesi (`96` birleştirme; `9.569` → `9.473`) uygulandı
  - [x] **1.2.3.d:** Noktalı ve noktasız kısaltma kullanan kulüplerin temizlenmesi ve birleştirilmesi (`U.A.E`→`UAE`, `K.K.T.C.`↔`KKTC`, `İ.Y.İ.K.`↔`İYİK`, `F.M.V`↔`FMV`, `T.O.B.B.`↔`TOBB`, `G.S.`→`Gençlik Spor`, `A.I.H.Lisesi`→`Anadolu İmam Hatip Lisesi` vb.; `56` kayıt: `46` güncelleme + `9` birleştirme + `1` ana; `9.473` → `9.464`) uygulandı
  - [x] **1.2.4.a–c:** Tam normalizasyon (`20`; `9.464` → `9.444`), ortak iletişim (`56`; `9.444` → `9.388`) ve `safe_club_stem` kök eşleşmesi (`86` birleştirme + `5` Gordion satır taşması + `3` Kobaş Sakarya düzeltmesi + `16402` hedef ad tamamlama; `9.388` → `9.302`) uygulandı
  - [x] **1.2.4.d.1:** Basit regex, kesik son ekler, `30`-karakter kesik önek (`startswith`) ve `Özel` ön eki farkı (`117` birleştirme: `1` bitişik/ayrık + `24` kesik son ek + `43` `30`-karakter kesik önek + `49` `Özel` farkı; `9.302` → `9.185`) uygulandı
  - [x] **1.2.4.d.2.a–c:** Kademeli fuzzy tamamlandı: **%95+ & ortak sporcu** (`50`; `9.185` → `9.135`), **%90–94 & ortak sporcu** (`60`; `9.135` → `9.075`) ve **%95+ aynı il & `okul_mu`** (`20`; `9.075` → `9.055`) uygulandı
  - [x] **1.2.4.d.3 (`ortak_sporcu >= 3` & `%100` kelime kapsamı):** Aynı il & `okul_mu`, aynı sayısal kod ve `SAFE_EXTRA_TOKENS` korumasıyla `123` birleştirme (`9.055` → `8.932`) uygulandı
  - [x] **1.2.4.d.4 (`ortak_sporcu >= 1` & `%100` kelime kapsamı):** `10022 Denizli Lisesi` hariç tutularak `141` birleştirme (`8.932` → `8.791`) uygulandı
  - [x] **1.2.4.d.5 (`ortak_sporcu >= 5` & anlamlı ortak kelime):** Aynı il & `okul_mu`, kampüs ve farklı kulüp korumasıyla `112` birleştirme (`8.791` → `8.679`) uygulandı
  - [x] **1.2.4.d.6 (`ortak_sporcu >= 10` & genişletilmiş benzerlik):** Kısaltma/lakap (`17` Grup A) ve farklı/boş il veya hatalı `okul_mu` (`40` Grup B) kaynaklı toplam `57` kesin birleştirme (`8.679` → `8.622`) uygulandı
  - [x] **1.2.4.d.7.a (`ortak_sporcu >= 5` + Token-Sort/Alias):** `TSYD`, `TDİ`, `İTÜ`, `GSİM` vb. kurum aliasları ve yüksek ortak sporcuyla `21` birleştirme (`8.622` → `8.601`) uygulandı
  - [x] **1.2.4.d.7.b (`ortak_sporcu >= 3` + Token-Sort/Alias):** `22` birleştirme (`8.601` → `8.579`) uygulandı
  - [x] **1.2.4.d.7.c (`ortak_sporcu >= 2` + Token-Sort/Alias):** `9001 Nova` ve `11886 Mudanya` hariç tutularak `14` birleştirme (`8.579` → `8.565`) uygulandı
  - [x] **1.2.4.d.7.d (`ortak_sporcu >= 1` + Token-Sort/Alias):** `41` birleştirme (`8.565` → `8.524`) uygulandı
  - [x] **1.2.4.d.8.a (Aynı İl & Okul + Alias `token_sort == 1.000`):** `23` birleştirme (`8.524` → `8.501`) uygulandı
  - [x] **1.2.4.d.8.b (Aynı İl & Okul `0.90–0.99` Seçilmiş Eşleşmeler):** `47` birleştirme (`8.501` → `8.454`) uygulandı
  - [x] **1.2.4.d.9.a (`< 20` Sporcu & `%100` Örtüşme):** İsim benzerliği `>= 0.75` ve doğrulanmış kısaltmalarla (`BSYK`, `ANKÜN`, `PYA`, `ESSK`, `İBB`, `TDİ` vb.) `66` birleştirme (`8.454` → `8.388`) uygulandı
  - [x] **1.2.4.d.9.b (`< 20` Sporcu & `%80–99` Örtüşme):** `21` kesin birleştirme (`8.388` → `8.367`) uygulandı
  - [x] **1.2.4.d.9.c (`< 20` Sporcu & `%50–79` Örtüşme):** `45` kesin birleştirme (`8.367` → `8.322`) uygulandı
  - [x] **1.2.4.d.10 (`20–49` Sporcu & `%50–99` Örtüşme):** `G.Saray`, `F.Bahçe`, `Paüm` vb. `8` kesin birleştirme (`8.322` → `8.314`) uygulandı
  - [x] **1.2.4.d.11 (`50–99` Sporcu & `%50–99` Örtüşme):** `FB`, `GS`, `TDİ Yüzme/İzmir`, `Marmaris` (`4` birleştirme; `8.314` → `8.310`) uygulandı
  - [x] **1.2.4.d.12 (`100–499` Sporcu & `%80–99` Örtüşme):** `19351 İstanbul Büyükşehir Belediyesi Spor Kulut` → `3182 İBB Spor Kulübü` (`181/200` sporcu; `8.310` → `8.309`) uygulandı
  - [x] **1.2.5 (Maskeli Kulüp Kayıtları):** `live_engine.py` parser/kulüp koruması (`7 passed`) eklendi; `3` maskeli kulüp `Ferdi`'ye birleştirildi, `10` yetim yıldızlı kulüp + `8` yetim sporcu temizlendi, `18715 Kuzey ER` düzeltildi (`8.309` → `8.296`)
  - [x] **1.3 (`okul_mu` — Okul/Kulüp Ayrımı):** İsim + okul yarışı oranı (%80+) çapraz doğrulamasıyla `721` kayıt güncellendi (`712` `0→1`, `9` `1→0`); ardından `8.123` kayıtlık final denetiminde kesin okul yarışları + isim kontrolüyle `36` kayıt daha düzeltildi (`21` `0→1`, `15` `1→0`; güncel dağılım: `0: 2.502`, `1: 5.621`)
  - [x] **1.4 (`il` — İl Bilgisi Standardizasyonu):** `1.043` genel/bölge/TYF yarışı kapsam dışı bırakılıp `374` tekil yerel il yarışı ve baştaki/ayraçlı il adları kullanılarak `628` kayıt güncellendi (`197` eksik il doldurma + `28` `'Tyf'` temizleme + `403` hatalı il düzeltme); ardından `8.123` kayıtlık final denetiminde `129` kayıt daha düzeltildi (`40` boş il doldurma + `89` çok-illi yarış kaynaklı hatalı il düzeltme; kalan `NULL il`: `587`)
  - [x] **1.2.6.a:** Kulüp adlarında yarış skoru/derece kayması olan `232` kulüp / `293` sonuç satırı kurtarıldı (`6` yeni okul/kulüp açıldı, `4` referanssız sahte sporcu silindi; `10.085` → `9.859`)
  - [x] **1.2.6.b (Diğer Sahte / Parsing Hatası Kayıtlar):** `16` birleştirme/kurtarma (e-posta, MHK, soyad kayması, puan kayması, `1995/96/97` doğum yılı kayması, `1954 Hendek`) + `15` sahte kayıt silme (`sw4.4/SW6.2`, `MTS`, `1.00..8.00`, `2026`, `61`) uygulandı (`8.296` → `8.265`)
  - [x] **1.2.7 (ANALİG / İl Karması / Olimpik Destek & TOHM):** `46` il karması birleştirme + `33` isim/okul bayrağı ve yazım standardizasyonu (`<İl> İl Karması`, `THOM→TOHM`, `Olmp.Des→Olmp.Des.Projesi`) uygulandı (`8.265` → `8.219`)
  - [x] **1.2.8 (Ferdi / Kulüpsüz Kayıtlar):** `83` Ferdi/Bireysel/Unattached kaydı `2486 Ferdi` (`il=NULL`) altında birleştirildi, `6894 Saint Benoit Ferdi` okul kaydı `6893`'e aktarıldı (`8.219` → `8.135`)
  - [x] **1.2.9 (Yabancı Kulüpler & Ülke Takımları):** `12` yabancı kulüp/ülke birleştirmesi + `Kazakhstan.` yazım temizliği uygulandı (`8.135` → `8.123`)
  - [x] **1.2.10 (Kelime Varyasyonları ve Yazım Standardizasyonu):** `Kulubü/Klübü/Kulüb`, `Orta Okulu/Ortaoku/Ortao`, `İlk Okulu/İlokulu`, `Lises/Lis`, `Anadol`, `Sopr`, `Gnç` ve karma `SPOR/KULÜBÜ/IL/VE/ORTAOKULU/İLKOKULU/LİSESİ/İHTİSAS` yazımları standardize edildi (`204` isim düzeltme + `6` çakışan birleştirme; `8.123` → `8.117`)
  - [x] **1.2.11 (Kısa, Şüpheli Rakamlı, Paralimpik ve Kaymış Kayıtlar):** `57` Paralimpik `S/SB/SM` sınıf ön eki, `10` iki-sütun PDF sporcu adı+yaşı kayması, `15` kısa soyad kayması ve `5` OCR/kırık/e-posta kaydı (`21307`, `18843`, `10198`, `18845`, `1880`) temizlendi/birleştirildi (`57` birleştirme + `30` yeniden adlandırma; `8.117` → `8.060`)
  - [x] **1.2.12 (Olağandışı Noktalama ve İl/Takım Ekleri):** `(TAKIM)`, `,,`, `_`, `, FER`, `, İz`, ` .`, kapanmamış `(` ve baştaki/sondaki `İl,`/`İl/`/`, İlçe` ekleri temizlendi (`72` isim temizleme + `9` aynı il/okul birleştirme; `8.060` → `8.051`)
  - [x] **1.5 (Serper Adres–İl Uyum Denetimi):** `562` dolu adres tarandı; yanlış ilden çekilen `10` kulübün Serper iletişim/konum alanları sıfırlandı (`NULL`), `4592` (`Samsun→Mersin`) düzeltildi ve `18829` (`18819` Erzurum ile) birleştirildi (`8.051` → `8.050`)
  - [x] **1.6–1.11 (İletişim, Web, Sosyal Medya, Konum ve Zaman Damgası):** `3` boş string `adres` `NULL` yapıldı, `8` `web_sitesi` düzeltildi (`3` `https://`, `5` sosyal medya aktarımı), `26` `instagram` ve `96` `facebook` linki kanonikleştirildi, `260` yetim `iletisim_guncellenme_tarihi` `NULL` yapıldı (`386` kulüp, `393` alan güncellemesi)
  - [x] **1.12 (Sayaç ve Tarih Yeniden Hesaplama):** `yaris_sonuclari` + `events` üzerinden `7.915` kulüp için `toplam_sporcu_sayisi`, `toplam_yaris_sayisi`, `ilk_yaris_tarihi` ve `son_yaris_tarihi` sıfırdan hesaplandı (`6.791` + `12` kulüp güncellendi)
  - [x] **1.13 (Faz 1 Final Denetim Bulguları):** `1` dangling `sporcu_kulup_tarihce.kulup_id=8317` satırı temizlendi (`0` dangling FK), `8` kesin `B2` mükerrer çifti birleştirildi ve `13524..13672` aralığındaki `127` tek kelimelik sporcu soyadı kayması aktarıldı (`8.050` → `7.915`)
  - [x] **Canlı Motor Koruması (`1.2.5`):** `live_engine.py` içinde KVKK maskeli/kırık kulüp metinleri (`*`, `t *`, `s y` vb.) için `Kulup` oluşturma engellendi (`7 passed`)
  - [x] **Canlı Motor Koruması:** Title Case koruması (`commit 58cd96b`), `1.2.3.b.1–2` kısaltma açılımları (`4c68335`, `6ae951f`), `1.2.3.c` il eki eşleştirmesi (`254943a`) ve `1.2.3.d` noktalı/noktasız kısaltma eşleştirmesi (`b7715be`) `live_engine.py` / `sqlite_tr.py` içinde sunucuda aktif edildi.
  - [x] **2.1 (Hayalet Sporcular):** `0` yarışlı sporcular temizlendi (`faz2_adim2_1_hayalet_sporcu_uygulanan.csv`).
  - [x] **2.2.1 (Çöp & Ön Ek Temizliği):** Boş `sporcu_adi`, sayısal çöp ve `disk.` / `td.` / `D.xx` ön ekleri temizlendi (`faz2_adim2_2_1_cop_ve_onek_uygulanan.csv`; `sporcular`: `78.003`).
  - [x] **2.2.2 (Sembol/Etiket & DSQ Metni Temizliği):** `49` sahte DSQ/DNF açıklama kaydı (`272` `yaris_sonuclari` satırı ile birlikte) silindi, `3` okul-karışmış kayıt (`149068`, `149139`, `157722`) ayrıştırılıp okullarına bağlandı, `43` adet `(T.D.)` / `(Down)` / `(Otizm)` / `(.` / `(` sembolü temizlendi (`faz2_adim2_2_2_sembol_dsq_uygulanan.csv`; `sporcular`: `77.954`). Tek-kelimeli soyad birleştirmeleri toplu işlem için **2.2.4**'e bırakıldı.
  - [x] **2.2.3.a (Kalan DNF Metni & OCR Kırılmaları):** `24` kalan DNF/DSQ metin artığı (`123` `yaris_sonuclari` satırı ile birlikte) silindi, `126` `Ue/Oe` → `Ü/Ö` ve `525` boşluklu `i ` kırılması (`Bi LGiN` → `BİLGiN`) düzeltildi (`faz2_adim2_2_3_a_ocr_dsq_uygulanan.csv`; `sporcular`: `77.930`).
  - [x] **2.2.3.b.1 (`ALL_LOWER` & Büyük Harf İçi `i→İ`):** `52` kalan DNF/DSQ metni silindi, `2` `terk` ön eki ve `15` tamamı küçük harfli isim temizlendi, `979` kayıtta kelime bazlı casing korunarak `i→İ` düzeltildi (`faz2_adim2_2_3_b_1_lower_i_uygulanan.csv`; `sporcular`: `77.878`).
  - [x] **2.2.3.b.2 (`SOYAD Ad` → `Ad SOYAD`):** `54` `SOYAD Ad` kaydı `Ad SOYAD` sırasına çevrildi (`TİRYAKİ Arda Sabri` → `Arda Sabri TİRYAKİ`), `6` `Ad Soyad` istisnası standardize edildi (`faz2_adim2_2_3_b_2_soyad_ad_uygulanan.csv`).
  - [x] **2.2.3.b.3 (`ALL_UPPER` → `Ad SOYAD`):** `10.694` tamamı büyük harfli çok kelimeli sporcu kaydı `Ad SOYAD` biçimine çevrildi (`faz2_adim2_2_3_b_3_all_upper_uygulanan.csv`).
  - [x] **2.2.3.c (Bitişik `ADSOYAD` & Bozuk Soyad Boşlukları):** `1` mojibake (`ERDOÄ AN` → `ERDOĞAN`), `16` bitişik `ADSOYAD` (`KAANGUNDUZTEPE`, `ESMAMURAT`, `CAGANGİRAYGUNDUZ`, `KADİRPOYRAZOKCESİZ` vb.) ayrıştırıldı, `24` bozuk soyad boşluğu (`P O LAT`, `ODEMİSLİO GLU`, `PEHLİV AN`, `BİLİ KSER` vb.) birleştirildi (`faz2_adim2_2_3_c_kelime_uygulanan.csv`).
  - [x] **2.2.3.d (Kulüp/Okul Adı Kayması Kurtarma):** `1.645` kulüp/okul-adlı sporcu kaydının `ham_satir` verileri ayrıştırılarak `4.648` yarış mevcut temiz sporculara, `3.352` yarış yeni açılan `1.482` temiz sporcuya aktarıldı; `1.270` sahte kulüp-adlı sporcu silindi ve `305` bayrak takımı `cinsiyet='Takım'` yapıldı (`faz2_adim2_2_3_d_kulup_kaymasi_uygulanan.csv`; `sporcular`: `78.090`).
  - [x] **2.2.4.a (Kesin Mükerrer Sporcu Birleştirme):** Korpus Ad-Soyad skoru + en güncel yarış tarihi önceliğiyle `201` kesin mükerrer (`34` `TAM_NORM`, `167` `TOKEN_SORT`) birleştirildi (`faz2_adim2_2_4_a_kesin_mukerrer_uygulanan.csv`; `sporcular`: `77.889`).
  - [x] **2.2.4.b (`dogum_yili=NULL` Mükerrer Birleştirme):** `215` kayıt (`213` `AYNI_KULUP`, `2` `AYNI_IL`) tekil doğum yılı doğrulamasıyla birleştirildi (`faz2_adim2_2_4_b_eksik_dy_uygulanan.csv`; `sporcular`: `77.674`).
  - [x] **2.2.4.c (Tek-Kelimeli Soyad Eşleştirme):** `24` tek-kelimeli soyad kaydı (`20` `AYNI_KULUP`, `4` `AYNI_IL`) tam-adlı adaşlarıyla birleştirildi (`faz2_adim2_2_4_c_tek_kelime_soyad_uygulanan.csv`; `sporcular`: `77.650`).
  - [x] **2.2.4.d (Kalan Tek-Kelimeli & Özel Kayıtlar):** `115886`/`115901 V.A.M.O.S` ve `120412 Modafen` altından `147` bireysel yarış gerçek sporcularına aktarıldı (`7` bayrak satırı + `2` DNF artığı `Mt'de`/`METRDEN` silindi), `41` bayrak/kulüp kaydı `cinsiyet='Takım'` yapıldı ve `8` noktalı kısaltma düzeltildi (`faz2_adim2_2_4_d_kalan_tek_kelime_uygulanan.csv`; `sporcular`: `77.647`).
  - [x] **2.3 (`dogum_yili` & `yas_dogum_yili`):** `787` yaş→doğum yılı kayması (`1927–1959`) gerçek sporcularıyla birleştirildi, `23` eksik `dogum_yili` dolduruldu, `58` boş `yas_dogum_yili` `NULL` yapıldı (`faz2_adim2_3_dogum_yili_uygulanan.csv`; `sporcular`: `76.860`).
  - [x] **2.4 (`cinsiyet`):** `3.980` kayıt güncellendi (`2.413` standardizasyon, `1.461` DB+`turkishnames` isim korpusu çıkarımı, `82` yarış kaydı, `24` yarış arkadaşı oybirliği; güncel dağılım: `ERKEK: 41.134`, `KADIN: 34.903`, `Takım: 764`, `Karma: 39`, `NULL: 20`; `faz2_adim2_4_cinsiyet_uygulanan.csv`).
  - [x] **2.2.4.e (Aynı Kulüp + Doğum Yılı + İkinci Ad Farkı):** Aynı kulüp, doğum yılı ve cinsiyet altında yarış serisi çakışması olmayan `174` ikinci-ad farkı birleştirildi (`faz2_adim2_2_4_e_ikinci_ad_uygulanan.csv`; `sporcular`: `76.686`).
  - [x] **2.2.4.g (Kalan `(fd)`/`(tk)`/`(ferdi)` & Parantez Artıkları):** `478` kayıt (`271` birleştirme, `203` ad/yıl temizliği, `4` `Takım` işaretleme) işlendi (`faz2_adim2_2_4_g_fd_tk_ferdi_uygulanan.csv`; `sporcular`: `76.415`).
  - [x] **2.2.4.f (Aynı Ad + Aynı Kulüp + ±1 Yıl Farkı):** `112` kayıt (`sp_races` çakışma korumasıyla) birleştirildi (`faz2_adim2_2_4_f_pm1_yil_uygulanan.csv`; `sporcular`: `76.303`).
  - [x] **2.2.4.i (`1960` Parsing Kayması):** `251` `1960` kaydından `174` çocuk/genç kaydı (`158` `AYNI_KULUP`, `16` `TEKIL_DB`) gerçek `>= 2000` sporcularıyla birleştirildi (`faz2_adim2_2_4_i_1960_kaymasi_uygulanan.csv`; `sporcular`: `76.129`).
  - [x] **2.2.4.j (Masters Yaş→Doğum Yılı Kayması):** `37` Masters yaş-kayıtları gerçek doğum yıllarıyla birleştirildi (`faz2_adim2_2_4_j_masters_yas_uygulanan.csv`; `sporcular`: `76.092`).
  - [x] **2.2.4.h (Aynı Kulüp + Doğum Yılı + Fuzzy `>= 0.92`):** `235` yüksek benzerlikli çift birleştirildi (`faz2_adim2_2_4_h_fuzzy_uygulanan.csv`; `sporcular`: `75.857`).
  - [x] **2.2.5 (Türkçe Harfi Düşüp Boşluklanmış İsimler):** Ünsüz iskeleti eşleşmesiyle `45` kırık boşluklu kayıt (`25` `AYNI_KULUP`, `20` `TEKIL_DB`) gerçek sporcularıyla birleştirildi (`faz2_adim2_2_5_kirik_bosluk_uygulanan.csv`; `sporcular`: `75.812`).
  - [x] **2.2.5.b (Kalan Kırık Boşluklar, 14 Artık & Tekrarlanan Soyadlar):** `6` `±2` yıl ünsüz-iskelet birleştirmesi, `3` artık birleştirmesi, `8` ad/yıl temizliği, `9` `Takım` işaretleme ve `16` tekrarlanan soyad temizliği uygulandı (`faz2_adim2_2_5_b_kalan_artik_uygulanan.csv`; `sporcular`: `75.803`).
  - [x] **2.2.6.a (`Maskeli sporcu` → Aynı Kulüp Tekil Eşleşme):** `206` Maskeli sporcu kaydı aynı `(kulup_id, dogum_yili, cinsiyet)` içindeki tekil gerçek sporcusuyla birleştirildi (`faz2_adim2_2_6_a_maskeli_uygulanan.csv`; `sporcular`: `75.597`).
  - [x] **2.2.6.b (Aynı İl + Doğum Yılı + İkinci Ad Farkı):** `73` il-bazlı ikinci-ad farkı (`sp_races` çakışma korumalı) birleştirildi (`faz2_adim2_2_6_b_il_ikinci_ad_uygulanan.csv`; `sporcular`: `75.524`).
  - [x] **2.2.6.c (Aynı İl + Doğum Yılı + Fuzzy `>= 0.92`):** `59` yüksek benzerlikli il-içi çift birleştirildi (`faz2_adim2_2_6_c_il_fuzzy_uygulanan.csv`; `sporcular`: `75.465`).
  - [x] **2.2.6.d (`Maskeli sporcu` → İl Bazlı Tekil Eşleşme):** `88` Maskeli sporcu kaydı aynı `(il, dogum_yili, cinsiyet)` içindeki tekil gerçek adaşıyla birleştirildi (`faz2_adim2_2_6_d_il_maskeli_uygulanan.csv`; `sporcular`: `75.377`).
  - [x] **2.2.7 (Kalan Boşluk Kırılmaları & Son 2 DNF Artığı):** `Av CI`/`Oz EN`/`Di NC` ve `130xxx`/`133xxx` kırık boşlukları (`70` ad düzeltme, `36` tekil adaş birleştirme), `2` DNF artığı (`118875`, `124567`) ve `1` `Takım` (`160959`) işlendi (`faz2_adim2_2_7_kalan_bosluk_uygulanan.csv`; `sporcular`: `75.339`).
  - [x] **2.2.8 (Çok Kısa Adlar & `MTS` Çöp Kayıtları):** `3` `MTS` baraj/çöp kaydı (`19` sonuç satırıyla) silindi, `2` `Kulaç` bayrak takımı işaretlendi, `5` `60xxx` kaydının `ham_satir`'dan tam adı kurtarıldı (`faz2_adim2_2_8_kisa_ad_uygulanan.csv`; `sporcular`: `75.336`).
  - [x] **2.2.9 (Kulüpsüz Sporcuların `ham_satir` Kurtarması):** `1.586` kulüpsüz & `ham_satir`'lı sporcudan `498`'i (`379` `KULUP_BAGLA`, `119` `AD_AYIR_VE_BAGLA`) kurtarıldı (`faz2_adim2_2_9_kulupsuz_kurtar_uygulanan.csv`).
  - [x] **2.2.9.b (Kulüpsüz Sporcuların Esnek/Fuzzy Kulüp Kurtarması):** Kalan `1.088` kulüpsüz & `ham_satir`'lı sporcudan `304`'ü (`70` `CEKIRDEK`, `234` `FUZZY`) daha kurtarıldı (`faz2_adim2_2_9_b_kulupsuz_fuzzy_uygulanan.csv`).
  - [x] **2.5 (`birincil_kulup_id` Senkronizasyonu):** `okul_mu=1`, `İl Karması`, `GSİM` ve `Ferdi` kulüp dışı sayılarak gerçek yüzme kulübü önceliklendirildi; `4.022`+ sporcu güncellendi (`faz2_adim2_5_birincil_kulup_uygulanan.csv`).
  - [x] **2.2.9.d (Kulüpsüz + Doğum Yılı Boş Sporcuların Adaş Birleştirmesi):** `birincil_kulup_id IS NULL` ve `dogum_yili IS NULL` olan `56` sporcu (`44` `TEKIL_AYNI_SEHIR`, `11` `COKLU_AYNI_SEHIR`, `1` `TEKIL_SEHIR_YOK`; `118` yarış çakışması korunarak) kulüplü ana kayıtlarına birleştirildi (`faz2_adim2_2_9_d_kulupsuz_birlestir_uygulanan.csv`; `sporcular`: `75.280`, `kulupsuz`: `1.118`).
  - [x] **2.2.9.c (Kulüpsüz Sporcuların Şehir/Alias Destekli Kulüp Kurtarması):** Yalnızca `okul_mu=0` gerçek kulüpler ve `İBB` alias + il çakışması koruması (`>= 0.88` fuzzy) ile `89` sporcu (`TAM: 67`, `CEKIRDEK: 9`, `FUZZY: 13`) daha gerçek kulüplerine bağlandı (`faz2_adim2_2_9_c_kulupsuz_sehir_uygulanan.csv`; `sporcular`: `75.280`, `kulupsuz`: `1.029`).
  - [x] **2.2.9.e (Kalan `ham_satir` Kurtarma & Son Artık Temizliği):** `82` kayıt (`7` çöp silme, `8` `Takım`, `16` kulüp-kayması birleştirme, `4` kulüp-kayması düzeltme, `47` `ham_satir`'dan kulüp bağlama) işlendi (`faz2_adim2_2_9_e_kalan_ham_uygulanan.csv`; `sporcular`: `75.257`, `kulupsuz`: `951`).
  - [x] **2.2.4.a/e/f/h (Kulüp Kurtarma Sonrası İkinci Tur Birleştirme):** Yeni bağlanan kulüplerle açığa çıkan `133` aynı-kulüp mükerreri (`2.2.4.a`: `117`, `2.2.4.e`: `2`, `2.2.4.f`: `3`, `2.2.4.h`: `11`) birleştirildi (`sporcular`: `75.124`, `kulupsuz`: `951`).
  - [x] **2.2.10 (1-Yarışlı Şüpheli Adların `ham_satir` Üzerinden Kurtarılması):** `55` kayıt (`32` `ham_satir`'dan soyadı kurtarma, `5` adaş birleştirme, `7` `(TK)`/`(fd)`/`12` temizliği, `5` yapışık okul/kulüp ayıklama, `3` `Takım`, `2` çöp silme, `1` Enka kulüp kayması) işlendi (`faz2_adim2_2_10_tek_yarisli_uygulanan.csv`; `sporcular`: `75.116`, `kulupsuz`: `944`).
  - [x] **2.2.11–2.2.14 (Kulüp Adlı, Tek Kelimeli, `event=761` OCR & Kırık Kısa Adlar):** `73` kulüp/okul adlı kayıt (`2.2.11`, `75.105`), `108` `ham_satir`'lı tek kelimeli + `16` baraj çöpü (`2.2.12`, `75.082`), `event_id=761` `8` PDF görsel OCR kurtarma (`2.2.13`: `173` birleştirme, `74.909`) ve `1`-harfli sızıntı/kırık boşluk (`2.2.14`: `35` işlem, `74.887`) uygulandı.
  - [x] **2.2.15–2.2.25 (`dogum_yili=NULL`, `ll→İl`, Farklı Cinsiyet, `±1` Yıl, `Maskeli`, Az Yarışlı & `Takım/Karma` Kurtarma):** Kalan `dy=NULL` (`2.2.15`: `130`), `ll/II/l→İ` + ikinci ad (`2.2.16`–`2.2.17`: `45`), farklı cinsiyet (`2.2.18`: `133`), `±1` yıl (`2.2.19`: `11`), `Maskeli` regex (`2.2.20`: `342`), kulüp/il benzerlik & fuzzy (`2.2.21`–`2.2.23`: `182`), az yarışlı parent (`2.2.24`: `40`), `Takım/Karma` bireysel kurtarma (`2.2.25`: `96`, `74.021`) ve `2.3.b–c` (`111` `dy` + `3` `cinsiyet`) uygulandı.
  - [x] **2.2.26–2.2.34 & `2.3.d` (Kulüpsüz/Ferdi, `Takım` Mükerrerleri, Tek-Yaşlı Event DY & Geniş Alt-Küme/Ünsüz-İskelet):** Kulüpsüz/Ferdi (`2.2.26`: `11`), `Takım` mükerrer (`2.2.27`: `164`), son denetim (`2.2.28`: `18`), tek-yaşlı event `dy` doldurma (`2.3.d`: `274`) + açığa çıkan kesin/fuzzy (`2.2.29`+`2.2.21`/`23`: `81`), noktalı kısaltma (`2.2.30`: `36`), tek kelimeli soyad (`2.2.31`: `8`), kulüp/il geniş alt-küme & noktalı (`2.2.32`–`2.2.33`: `518`) ve ünsüz-iskeleti (`2.2.34`: `26`; `sporcular`: `73.160`) uygulandı.
  - [x] **Faz 2 Kapanışı — Adım 2.5, 2.6 & `sporcu_kulup_tarihce`:** `birincil_kulup_id` son senkronizasyonu (`2.5`: `208` güncelleme), `sporcular` sayaç/tarih yenilemesi (`2.6`: `20.822` güncelleme), `sporcu_kulup_tarihce` yeniden inşası (`65.490` → `117.995` kayıt, `72.381` tekil sporcu) ve `yaris_sonuclari.sporcu_kulup_tarihce_id` bağlaması (`1.372.994` satır) tamamlandı.
  - [x] **Faz 1 & Faz 2 Güncel Veri Üzerinden Yeniden Tarama (Tekrar Çalıştırma):** `1.1`, `1.2.4.a/c`, `2.2.4.a/b/h`, `2.2.20`, `2.2.22`, `2.5` ve `2.6` yeniden çalıştırıldı (`kulupler`: `7.918`, `sporcular`: `73.096`).
  - [x] **Faz 3 (`yaris_sonuclari`) — Adım 3.1–3.7 Tamamlandı:** Sahte `Istatistik_Kulup_Genel.pdf` (`7` satır) silindi, `kulup_id` (`4.196`), `cinsiyet` standardizasyonu & doldurma (`7.789`), `hesaplanan_yas` doldurma/düzeltme (`582.568` / `353`), `DQ→DSQ` (`208`), `disk.` (`150`) & `td.` (`1.242`) ayrıştırması, `kulvar=0→NULL` (`1.444`), `'Bekleniyor'` çakışmaları (`1.316` satır) ve tam mükerrer sonuçlar (`3.895` fazla satır) temizlendi; `events`/`kulupler`/`sporcular`/`sporcu_kulup_tarihce` sayaçları senkronize edildi (`yaris_sonuclari`: `1.381.518`, `sporcu_kulup_tarihce`: `117.907`).
  - [x] **Faz 3 — Adım 3.8 & 3.9 (`ham_satir` Kulüp ve Bireysel Sporcu Kurtarma):**
    - **Adım 3.8:** `ham_satir` üzerinden **`5.329`** satırın eksik `kulup_id` bilgisi kurtarıldı (`FERDI`: `2.610`, `TAM_BOSLUKSUZ`: `1.480`, `FUZZY`: `1.221`, `ONEK_KESIK_IL`: `18`), `82` `birincil_kulup_id` güncellendi.
    - **Adım 3.9:** Kulüp/Takım kaydına bağlı bireysel yarışlardan **`2.160`** satır mevcut sporcularına aktarıldı, **`135`** yeni tekil sporcu oluşturularak **`219`** satır bağlandı (toplam **`2.379`** kurtarılan satır), boş kalan **`58`** eski kulüp/okul sporcusu silindi. Aktarım sonrası açığa çıkan **`1.414`** tam mükerrer `yaris_sonuclari` satırı temizlendi ve tüm sayaçlar/tarihçe senkronize edildi (`events`: `1.438`, `kulupler`: `7.918`, `sporcular`: `73.173`, `sporcu_kulup_tarihce`: `118.285`, `yaris_sonuclari`: `1.380.104`).
  - [x] **Faz 3 — Adım 3.10 (`events` Tarih Kurtarma & Yaş/Tarihçe Senkronizasyonu):** `yaris_tarihi_baslangic IS NULL` olan `148` event içinde `musabaka_adi`, `dosya_adi` (tarih/Unix timestamp) ve yaş konsensüsü ile **`48` event** (`53.021` yarış) kurtarıldı. Ardından **`52.679`** eksik `hesaplanan_yas` dolduruldu (`299` düzeltildi; kalan `NULL`: `52.225`), `169` `birincil_kulup_id` ve `7.879` sporcu tarihi güncellendi; yarışı olup tarihi `NULL` kalan kulüp sayısı **`30`**, sporcu sayısı **`399`**'a düştü (`kalan tarih=NULL event`: `100`).
  - [x] **Tablolar Arası `cinsiyet` Standardizasyonu:** `sporcular.cinsiyet` içindeki `'ERKEK'` → `'Erkek'` (`39.111`) ve `'KADIN'` → `'Kadın'` (`33.397`) olarak güncellendi; `sporcular` ve `yaris_sonuclari` (`Erkek` / `Kadın` / `Karma` / `Takım`) tek standarda getirildi.
  - [x] **Kalan `kulup_id` Tamamlama (`birincil_kulup_id` Üzerinden):** `kulup_id IS NULL` olan satırlardan sporcusunun `birincil_kulup_id` bilgisi dolu **`2.197`** satır güncellendi ve `sporcu_kulup_tarihce_id` bağlandı (`1.379.117` bağlı; gerçekten kulüpsüz kalan `987` satır `NULL` bırakıldı).
  - [x] **Faz 3 Son Denetim & Yan Alan Temizliği:** `mesafe/stil IS NULL = 0`, boş string `'' = 0` (tüm metin sütunları), bozuk `ara_dereceler` JSON `= 0` doğrulandı; `DSQ` (`777`), `DNF` (`159`) ve `Bekleniyor` (`1`) satırlarında dolu kalmış **`937` `sira`** değeri `NULL` yapıldı (`derece_saniye`/`puan` zaten `0`).
  - [x] **Faz 3 — Adım 3.11 (Maskeli Sporcu Derece-Bazlı Birleştirme):** Kalan `6.496` maskeli sporcu taranarak `(event_id, mesafe, stil, ROUND(derece_saniye, 2), cinsiyet)` + doğum yılı + maske regex'i ile 1-e-1 eşleşen **`8`** maskeli kayıt gerçek sporcusuna birleştirildi ve **`23`** mükerrer yarış satırı eritildi (`events`: `1.438`, `kulupler`: `7.918`, `sporcular`: `73.165`, `sporcu_kulup_tarihce`: `118.277`, `yaris_sonuclari`: `1.380.081`).
  - [x] **FMV Kulüp Birleştirmesi & 1.3/1.4 Doğrulaması:** `20544` (`Fmv Ozelisik Okulları` → `2614` `Fmv Işık Okulları`) ve `23378` (`İstanbul- Fmv Özel Erenköy Işık Lisesi` → `2606`) birleştirildi (`kulupler`: **`7.916`**); `1.3` (`okul_mu`) ve `1.4` (`il`) `--dry-run` kontrollerinde güncellenecek kayıt **`0`** çıktı.
  - [x] **`Takım` / `Karma` Sayaç & Tarihçe Arındırması:** `616` `Takım`/`Karma` kaydına ait **`569`** `sporcu_kulup_tarihce` satırı çıkarıldı; `kulupler` ve `events` `toplam_sporcu_sayisi` sayaçları `Takım`/`Karma` hariç olarak yeniden hesaplandı.
  - [x] **Tireli İl Kulüpleri & Adım 3.9 Sonrası `135` Sporcu Süzgeci:** `3` aynı-il tireli kulüp (`16049→16504`, `16108→10264`, `16129→12340`) ve Adım 3.9'da oluşturulan `135` yeni sporcudan **`59`** kesin OCR/boşluk mükerreri birleştirildi (`1` ad temizlendi, `53` mükerrer yarış satırı eritildi, `46` `hesaplanan_yas` dolduruldu, `21` düzeltildi).
  - [x] **Boş `results.lxf` (`118` Satır) & `td.` Yan Alan Temizliği:** `event_id=1532` içindeki tüm alanları boş **`118`** `derece IS NULL` satırı silindi (`derece IS NULL = 0`); `Takım Dışı (EXH)` (`1.226` satır) kayıtlarında süre (`derece`/`derece_saniye`) korunarak sıralama ve puan (`sira`, `puan`) alanları `NULL` yapıldı (`1.172` satır güncellendi).
  - [x] **`derece ↔ derece_saniye` & Fiziksel Sınır Denetimi:** Tüm süreli kayıtlarda parse/sapma hatası **`0`** doğrulandı; `100m < 44 sn` kayıtlarından **`4`** satırın gerçek süresi `ham_satir`'dan onarıldı (`2:20.68`, `2:39.86`, `2:42.38`, `1:28.98`), kalan **`100`** bayrak-ayağı satırı ile `200m Kelebek` (`1:41.91`, `id=2006619`) kaydının `derece_saniye` alanı `NULL` yapılarak `uyari_notu`'na işlendi.
  - [x] **Son Yaş & Cinsiyet Tamamlaması:** **`2`** `sporcular.cinsiyet` alanı tamamlandı (`kalan: 47`); `3.4` yaş süzgeci (`4–99` yaş aralığı) çalıştırıldığında aralık dışı `202` satır dahil `kalan hesaplanan_yas IS NULL`: **`52.144`** (`45.719`'u kalan `100` tarihsiz event, `3.578`'i `dogum_yili=NULL`, `2.645`'i `Takım/Karma`, `202`'si aralık dışı yaş). Güncel sayılar: `events: 1.438`, `kulupler: 7.913`, `sporcular: 73.106`, `sporcu_kulup_tarihce: 117.651`, `yaris_sonuclari: 1.379.910` (`PRAGMA integrity_check = ok`, kopuk FK `0`).
  - [x] **Adım 2.3.b–c (Yarış Yaş Ortalaması/Std Sapma + TYF Yaş Rekorları Anomali Temizliği):** `faz2_adim2_3_b_yas_rekor_anomali_analiz.py` (`782` sporcu: `130` `YAS_DY_KAYMASI`, `525` `KARISMIS_ADAS`, `34` `DERECE_MESAFE_HATASI`, `93` `REKOR_KONTROL`) sonrasında yüksek güvenli alt küme (`faz2_adim2_3_c_yas_anomali_guvenli_duzelt.py`) uygulandı: `170` yanlış adaş `yaris_sonuclari` satırı (`85` kaynak sporcu) gerçek ikizine aktarıldı, `6` yaş→doğum yılı kayması (`Deniz ALPER` `146069`+`147069` → `2006` dahil) düzeltilip birleştirildi ve `424` satırda `hesaplanan_yas` senkronize edildi (`sporcular`: `73.207`, kopuk FK: `0`).
  - [x] **Adım 2.3.d (`ham_satir` Kanıtlı `dogum_yili` Düzeltmesi — Yerel + Canlı):** `faz2_adim2_3_d_ham_dy_duzelt.py` ile ikiz kaydı olmayan ama `ham_satir` ad+soyadı ve yaşı doğrulanan `15` sporcu (`146576 Poyraz ARABACI`: `2014→2010`, `146925 Belinay UYAR`: `2014→2010`, `146617 OTL Marwan BARAKA`: `2015→2009` vb.) hem yerelde (`yuzme_work.db`) hem canlıda (`oracle-cloud` + Redis temizliği) güncellendi.
- **Durum:**
  - Faz 1, Faz 2 ve Faz 3 temizlik adımları `yuzme_work.db` üzerinde tamamlandı (`PRAGMA integrity_check = ok`, ana tablolarda kopuk FK `0`).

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
