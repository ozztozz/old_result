# Faz 1: Kulüpler (`kulupler`) Alan Bazlı Temizlik Talimatı

> **Ana Plan:** [databese_cleaning.md](file:///c:/Users/ozz/Desktop/old_result/db_op/databese_cleaning.md)  
> **Tablo:** `kulupler` (başlangıç `10.262` → güncel **`10.085`** kayıt, `17` sütun)

## 0. Adım İlerleme Takibi (Checklist)

- [x] **1.1** — Referanssız `11` çöp kulüp silindi (`faz1_adim1_1_referanssiz_kulupler_uygulanan.csv`)
- [x] **1.2.1 (Gürültü/Noktalama)** — Onaylı `7` kayıt güncellendi/birleştirildi (`faz1_adim1_2_1_gurultu_noktalama_uygulanan.csv`)
- [x] **1.2.1 (`( TK )` Ön Eki)** — `306` kayıt temizlendi/birleştirildi (`faz1_adim1_2_1_tk_onek_uygulanan.csv`)
- [x] **1.2.1 (`(T)/(E)/(K)/(B)` Ön Eki)** — `77` kayıt temizlendi/birleştirildi (`faz1_adim1_2_1_grup_onek_uygulanan.csv`)
- [x] **1.2.1 (Ek Takım/Ferdi Ön & Son Ekleri + `15tşal`)** — `211` kayıt temizlendi/birleştirildi (`faz1_adim1_2_1_takim_ferdi_ek_uygulanan.csv`)
- [x] **1.2.2.a (`llkokul` → `İlkokul`)** — `338` kayıt uygulandı (`faz1_adim1_2_2_a_llkokul_uygulanan.csv`)
- [x] **1.2.2.b (Tamamı küçük harf)** — `15` kayıt uygulandı (`faz1_adim1_2_2_b_kucuk_harf_uygulanan.csv`)
- [x] **1.2.2.c (Küçük `ı` başlangıçlı)** — `82` kayıt uygulandı (`faz1_adim1_2_2_c_kucuk_i_uygulanan.csv`)
- [x] **1.2.2.d (`I` → `İ` başlangıçlı)** — `1.186` kayıt uygulandı (`faz1_adim1_2_2_d_buyuk_i_uygulanan.csv`)
- [ ] **1.2.2.e (Tamamı BÜYÜK harfli kulüpler)** ← **KALDIĞIMIZ YER (Sıradaki adım: dry-run CSV)**
- [ ] **1.2.2.f (Bitişik kelimeler / eksik boşluklar)**
- [ ] **1.2.3 (Yazım hataları & kısaltmalar)**
- [ ] **1.2.4 (Mükerrer kulüp birleştirme)**
- [ ] **1.2.5 (Maskeli kulüpler — dry-run bekliyor)**
- [ ] **1.2.6 (Sahte / parsing hatası kayıtlar — dry-run alındı: `faz1_adim1_2_6_sahte_kulupler_dry_run.csv`)**
- [ ] **1.2.7 (ANALİG / İl Karması — dry-run alındı: `faz1_adim1_2_7_analig_il_karmasi_dry_run.csv`)**
- [ ] **1.2.8 (Ferdi / Unattached)**
- [ ] **1.2.9 (Yabancı kulüpler)**
- [ ] **1.3 – 1.12 (Diğer kulüp sütunları: `okul_mu`, `il`, `adres`, `telefon`, `web_sitesi`, `google_maps_url`, `instagram`, `facebook`, `enlem`, `boylam`, sayaçlar)**

---

### 1.1. `id` (Birincil Anahtar & Referans Bütünlüğü)
- **Mevcut Durum:** `10.262` tekil kayıt (`min=21`, `max=26278`). Dangling referans yok.
- **Analiz Bulguları (`faz1_adim1_analiz.py`):**
  - **Tamamen Referanssız (`11` kayıt — `id=26257..26278`):** `SW.7.7...`, `SW6.2...`, `S.W 4.4...` gibi kural/DSQ metinleri ve `*t **`, `*tl**`, `l *`, `**l *`, `tl**` gibi maske artıkları (`ys=0, sp=0, tr=0, iletisim=0`).
  - **`yaris_sonuclari=0` ama `sporcular`/`tarihce` referanslı (`20` kayıt):** Gerçek kulüp/okullar (ör. `Antalya Özel Alanya Doğa Ortaokulu`, `Dervişler Ortaokulu`) ile maskeli çöp kayıtlar (`*e i*su *E*`, `* l**`, `t *`) bir arada.
- **Hedef:** Mükerrer kulüp birleştirmelerinde ve çöp kayıt silme işlemlerinde `yaris_sonuclari.kulup_id`, `sporcular.birincil_kulup_id` ve `sporcu_kulup_tarihce.kulup_id` referanslarının **%100 tutarlı** kalması.
- **Çözüm Önerisi:**
  - Referanssız `11` kural/maske çöpü doğrudan silinir.
  - Birleştirmelerde en çok referansa/iletişim verisine sahip kayıt **ana `id`** olarak korunur; diğer `id`'lerin tüm FK'ları aktarılır ve `sporcu_kulup_tarihce` `UNIQUE(sporcu_id, kulup_id)` çakışmaları güvenli şekilde birleştirilir.

---

### 1.2. `kulup_adi` (Ana İsim Alanı — 4 Adımlı Temizlik)
- **Mevcut Durum:** `10.262` tekil değer (`NULL=0`, `empty=0`).
- **Analiz Bulguları (`faz1_adim1_analiz.py`):**
  - **Tırnak artıkları (`3` kayıt):** `'"Olimpik Dolphin S.K."'`, `'"Yalova Geleneksel Eğitim Ve K'`, `'PK ,,Barakuda"'`.
  - **Başında/sonunda gürültü noktalama:** `')Antalya Toplum Koleji'`, `'Hasim Iscan llkokulu+'` (Not: `*` içeren maskeli kayıtlar güncel canlı kayıtlardır ve OCR hatası sayılmaz; ayrı görev **1.2.5** altında ele alınır).
  - **`( TK )` / `(Tk)` / `(TK)` ön eki (`306` kayıt):** Örn. `'(Tk) Beştepe Koleji'`, `'( TK ) Haskoy Cumhuriyet Ilkokulu (E)'`.
  - **`(T)` / `(A)` / `(B)` grup ön eki (`77` kayıt):** Örn. `'(T) Adana Anadolu Lisesi'`, `'(B) Antalya İstek Özel Antalya Yeditepe Ortaokulu'`.
  - **Parantezsiz veya çok harfli takım/ferdi ön ekleri (`(TK MA)`, `Tk.`, `Tk `, `Fr `, `Fd ` vb.):** Örn. `'(TK MA) D. D. Emsan Ilkokulu'`, `'Tk.Hasan Tahsin Kırali Ilkokulu'`, `'Fr Izmir Karşıyaka Özel Takev'` *(1.2.1 ek kontrolü olarak ayrıca ele alınacak)*.
  - **`(A)` / `(B)` / `(E)` son eki (`27` kayıt):** Örn. `'Anafartalar İlkokulu (A)'`, `'Atatürk Ilkokulu (B)'`, `'Haskoy Cumhuriyet Ilkokulu (E)'`.
  - **Sahte / Hatalı Parse Edilmiş Kayıtlar (Referanslı):**
    - MTS baraj metinleri (`3` kulüp / `19` sonuç): `11781 ('13 Bayanlar: 10:17.13; 13 Erkekler:')`, `11787`, `11788`.
    - E-posta adresi (`1` kulüp / `10` sonuç): `22641 ('Goknilufer32@Gmail.Com')`.
    - Soyadın kulüp olarak yazılması (`3` kulüp / `4` sonuç): `13559 ('Tok')`, `13607 ('Alp')`, `13647 ('Efe')` (`2007-10-KASIMYARISLARI.pdf`).
    - Kısa kodlu/maskeli bozukluklar: `10195 ('s y')`, `10196 ('* ky')`, `18843 ('Sa')`, `26171..26265` maske artıkları.
  - **Korunacak Kısa Gerçek Kulüpler:** `FB` (801), `GS` (443), `TDİ` (1119), `TYK` (63), `ABC` (20), `Van` (89), `U.A.E` (3), `JUG` (10), `LFG` (16) gibi kısa ama geçerli kulüp/ülke kodları **kesinlikle silinmez**.
  - **Türkçe `İ/I/ı/i` & `llkokulu` casing:** `Istanbul`, `Izmir`, `Itü`, `Idv`, `ılker`, `llkokulu`, ALL CAPS / all lowercase.
  - **Yazım hataları & kısaltmalar:** `kulibu`, `klübü`, `kulubü`, `kulubu`, `iikoul`, `oklulu`, `S.K.`/`Sk.`/`SK`, `B.B.S.K`/`Bbsk`, `G.S.İ.M.`/`GSİM`, `İYİK`/`İ.Y.İ.K.`.
- **Alt Adımlar:**
  1. **Adım 1.2.1 — Gürültü, Tırnak, Parantez Ekleri ve Çöp Kayıt Temizliği:**
     - Baş/son tırnakları (`"`, `'`, `,,`), baştaki `)` ve sondaki `+` işaretlerini temizle.
     - `( TK )` / `(Tk)` / `(TK)` ve `(T)` ön eklerini kaldır; `(A)`, `(B)`, `(E)` gibi takım/cinsiyet ayrım eklerinin kaldırılıp birleştirilmesi kararını netleştir.
     - Temizleme sonrası mevcut başka bir kulüp adıyla çakışan kayıtları otomatik olarak ana kulüple birleştir (FK aktarımı + silme).
     - `11781, 11787, 11788` gibi baraj metni satırları ile `26171..26265` maske artıklarının temizleme/silme kararını uygula (`ham_satir` referansıyla).
  2. **Adım 1.2.2 — Türkçe Karakter, `İ/I/ı/i`, `llkokulu` ve Casing Düzeltmesi:**
     - *Analiz Bulguları (`faz1_adim1_2_2_turkce_analiz.py`, `*` hariç `10.208` kulüp):*
       - Mojibake (`Ã`, `Å`, `Ä`, `\ufffd`): **`0`** kayıt *(temiz)*.
       - **1.2.2.a — `llkokul` / `Illkokul` (`l`/`İ` karışıklığı):** **`352`** kayıt *(ör. `Ergenekon llkokulu`, `T.E.Kllkokulu`, `Tegmen Kalmazllkokulu`, `Sehit Abdulhamit Bilgen Illkokulu`)*.
       - **1.2.2.b — Tamamı küçük harfli kulüpler:** **`21`** kayıt *(ör. `altın horoz gençlik ve spor kulubü derneği`)*.
       - **1.2.2.c — Küçük `ı` ile başlayan kelimeler (`ısparta`, `ımkb`, `ışık` vb.):** **`80`** kayıt.
       - **1.2.2.d — Başında `I` olup `İ` olması gereken kelimeler (`Istanbul`, `Izmir`, `Ilkokulu`, `Itü`, `Idv` vb.):** **`829`** kayıt.
       - **1.2.2.e — Tamamı BÜYÜK harfli kulüpler:** **`1.013`** kayıt *(kısaltmalar `FB`, `GS`, `ABC`, `ANKÜN` korunarak Türkçe Title Case'e çevrilecek)*.
       - **1.2.2.f — Bitişik Kelimeler / Eksik Boşluklar (`SevimOner`, `CukurambarSinav`, `EmreTunca`, `DoguOrtaokulu` vb.):** Küçük harften hemen sonra büyük harf (`[a-zçğıöşü][A-ZÇĞİÖŞÜ]`) ile bitişik yazılmış kelimelerin ayrılması.
     - *Çözüm:* Her alt grup tekil olarak dry-run CSV ile doğrulanıp uygulanır; çakışanlar `merge_club` ile birleştirilir.
  3. **Adım 1.2.3 — Yazım Hataları (Typos) ve Kısaltma Standardizasyonu:**
     - *Taslak Testi:* Kelime frekans analizi çıkarıp düşük frekanslı/bozuk yazımlı kelimeleri (`kulibu`, `klübü`, `kulubü`, `kulubu`, `iikoul`, `lkokul`, `ortokul`, `beledye`, bitişik kelimeler vb.) listele.
     - *Çözüm:* Doğrulanmış kelime değiştirme sözlüğü ve kısaltma standardı (`Kulübü`, `İlkokulu`, `Ortaokulu`, `Lisesi`, `SK`, `GSK`, `BBSK`, `GSİM` vb.) uygula.
  4. **Adım 1.2.4 — Mükerrer Kulüp İsimlerinin Birleştirilmesi (Deduplication):**
     - *Taslak Testi:* Temizlenmiş `kulup_adi` üzerinde (a) tam normalizasyon eşleşmesi, (b) aynı `telefon`/`instagram`/`web_sitesi`/`adres` paylaşan kulüpler, (c) yüksek bulanık benzerlik (≥ %90) adaylarını listele.
     - *Çözüm:* Onaylı grupları tek ana kulüpte birleştir; birleştirme sırasında diğer alanlardaki (`adres`, `telefon`, `web_sitesi` vb.) dolu verileri kaybetmeden ana kayda aktar.
  5. **Adım 1.2.5 — Maskeli Kulüp Kayıtları (Güncel/Canlı Kayıtlar — Özel Görev):**
     - *Mevcut Durum:* `kulupler` içinde `*` içeren **`12` güncel kayıt** bulunmaktadır (`2026-11-27` ve `2026-12-08` `CANLI_SONUC` kaynaklı; Samsun `5`, Balıkesir `6`, Mersin `1`). Ayrıca `id=10195` (`'s y'`) örneğinde olduğu gibi, **kulüp adında hiç `*` bulunmadığı halde** `Maskeli sporcu (...)` kaydına bağlı güncel maskeli kulüpler de vardır. Bu kayıtlarda OCR hatası beklenmez; KVKK/PDF maskelemesi kaynaklıdır.
     - *Hedef & Plan:*
       1. Hem `*` içeren hem de `Maskeli sporcu` / `CANLI_SONUC` üzerinden maskeli olduğu anlaşılan (`'s y'` gibi) tüm kulüp kayıtlarını, bağlı `sporcular`, `yaris_sonuclari` ve `canli_yaris_dosyalari` verileriyle çıkar.
       2. Aynı sporcunun geçmiş/maskesiz yarışlarından gerçek kulübü kesin olarak tespit edilebiliyorsa (ör. Samsun'daki `'*e i*su *E*'` varyasyonları) gerçek kulüple eşleştirme veya maskeli kayıt olarak ayrı bir statüde koruma kararını uygula.
  6. **Adım 1.2.6 — Kulüp Adı Olmayan Sahte / Parsing Hatası Kayıtlar (Özel Görev):**
     - *Mevcut Durum:* `11781 ('13 Bayanlar: 10:17.13; 13 Erkekler:')`, `11787`, `11788` gibi MTS baraj metinleri, e-posta adresleri (`Goknilufer32@Gmail.Com`), **diskalifiye / kural açıklama satırları** (`'m dönüşünde'`, `'sw4.4 Sinyalden önce başlangıç'`, `'SW6.2 Dönüş hariç...'`), **kulüp adına yapışmış süre/puan satırları** (`'Istanbul Itu GelistirmeVakfi Okullari2:48.82lut416'`, `'YBELİADA SU SPORLA01:33,52'`), yalnızca rakam/derece (`'7.00'`, `'1:45.20'`, `'2026'`) veya soyadın kulüp olarak yazıldığı kayıtlar noktalama gürültüsü dışındaki gerçek parsing hatalarıdır.
     - *Hedef & Plan:*
       1. Tüm `kulupler` içinde süre (`\d+:\d+`), baraj/kategori (`Bayanlar:`, `Erkekler:`, `MTS`), e-posta (`@`), **diskalifiye/kural açıklamaları** (`SW`, `DQ`, `dönüşünde`, `dokunmadığından`, `hatalı çıkış`, `diskalifiye` vb.), yalnızca rakam/derece veya cümle yapısında olan tüm sahte kulüpleri bağlı `yaris_sonuclari.ham_satir` ve `dosya_adi` ile birlikte dry-run CSV olarak raporla.
       2. Tekil inceleme ve onay sonrasında sahte kulüplerle birlikte bunlara bağlı sahte sonuç/sporcu kayıtlarını temizle veya ham satırdan gerçek kulübü kurtar.
  7. **Adım 1.2.7 — ANALİG / İl Karması Takım Kayıtları (Özel Görev):**
     - *Mevcut Durum:* Anadolu Yıldızlar Ligi (ANALİG) müsabakalarında sporcular bireysel kulüpleri yerine il karması adına yarıştığı için `kulupler` tablosunda `Diyarbakır`, `(T)Diyarbakır`, `Ankara`, `İstanbul` vb. yalnızca il adından oluşan takım kayıtları bulunmaktadır.
     - *Hedef & Plan:*
       1. Yalnızca il adı (veya `(T)İlAdı`, `İl Karması`, `İl Takımı`) şeklinde geçen kayıtları ve bunların ANALİG / diğer müsabaka dağılımlarını dry-run CSV olarak raporla.
       2. Gerçek kulüplerle karışmaması için il karması kayıtlarının nasıl adlandırılacağı/etiketleneceği (ör. `Diyarbakır İl Karması`) veya birleştirileceği kararını netleştir.
  8. **Adım 1.2.8 — Ferdi / Kulüpsüz (`Ferdi`, `Unattached`, `Bireysel` vb.) Kayıtlar (Özel Görev):**
     - *Mevcut Durum:* Kulüpsüz/bireysel yarışan sporcular için `unattached` (`id=25762`, Burdur/Masterlar), `Ferdi`, `Bireysel` vb. farklı kulüp kayıtları bulunmaktadır.
     - *Hedef & Plan:*
       1. Tüm `Ferdi` / `Unattached` / `Bireysel` varyasyonlarını dry-run CSV olarak listele.
       2. Tek bir standart altında birleştirme veya `kulup_id = NULL` / özel `Ferdi` kulüp kaydı olarak standardize etme kararını uygula.
  9. **Adım 1.2.9 — Yabancı Kulüpler ve Uluslararası Masterlar Takımları (Özel Görev):**
     - *Mevcut Durum:* Uluslararası müsabakalardan (ör. Masterlar Şampiyonası, Nemocup vb.) gelen yabancı kulüp ve ülke takımları bulunmaktadır (`105-th element`, `AO PAL. FALIROU`, `AZƏRBAYCAN`, `JUG`, `LFG`, `U.A.E` vb.). Bunlara Türkçe yazım/casing kuralları zorlanmamalıdır.
     - *Hedef & Plan:*
       1. Yabancı kulüpleri ve ülke/federasyon takımlarını tespit edip dry-run CSV olarak listele.
       2. Türkçe yazım düzeltme adımlarından hariç tutarak kendi orijinal/uluslararası adlarıyla tutarlı şekilde koru ve varsa mükerrerlerini birleştir.

---

### 1.3. `okul_mu` (Okul / Kulüp Ayrım Bayrağı)
- **Mevcut Durum:** `0` (`4.292` kayıt) ve `1` (`5.970` kayıt), `NULL=0`.
- **Taslak Testi:** `okul_mu=0` olup adında `İlkokulu`, `Ortaokulu`, `Lisesi`, `Koleji`, `Okulları`, `Üniversitesi` geçenler ile `okul_mu=1` olup adında yalnızca `Kulübü`/`Derneği`/`SK`/`GSK` geçen kayıtları listele.
- **Çözüm Önerisi:** Çelişkili kayıtların `okul_mu` değerini doğrulanmış kural setiyle güncelle.

---

### 1.4. `il` (İl Bilgisi)
- **Mevcut Durum:** `1.117` kayıt `NULL`, `80` tekil değer (Türkiye'de 81 il var).
- **Taslak Testi:**
  - Mevcut `80` tekil `il` değerini resmi 81 il listesiyle karşılaştır (`Istanbul` vs `İstanbul`, `İçel` vs `Mersin` vb.).
  - `il IS NULL` olan `1.117` kaydın kaç tanesinin `kulup_adi` veya `adres` üzerinden kesin il eşleşmesi verdiğini test et.
- **Çözüm Önerisi:** `il` değerlerini resmi 81 il standardına normalize et; `kulup_adi` / `adres` üzerinden kesinleşen `NULL` il alanlarını doldur.

---

### 1.5. `adres` (Adres Alanı)
- **Mevcut Durum:** `9.613` `NULL`, `6` adet boş string (`""`), `563` tekil değer.
- **Taslak Testi:** `adres = ''` olan 6 satırı ve format/karakter anomalisi (`\n`, `\t`, çift boşluk, çok kısa/anlamsız metin) içeren satırları listele.
- **Çözüm Önerisi:** Boş stringleri `NULL`'a çevir, whitespace temizliği yap; kulüp birleştirmelerinde dolu `adres` bilgisini ana kayda taşı.

---

### 1.6. `telefon` (Telefon Numarası)
- **Mevcut Durum:** `9.525` `NULL`, `636` tekil değer.
- **Taslak Testi:** Tüm `636` telefon değerini format açısından tara (uzunluk, geçersiz karakter, `+90`/`0` tutarsızlığı) ve aynı telefonu paylaşan kulüp gruplarını listele.
- **Çözüm Önerisi:** Geçerli Türkiye telefon formatına (`0XXX XXX XX XX` veya `444 X XXX`) normalize et; geçersiz çöp değerleri temizle.

---

### 1.7. `web_sitesi` (Web Sitesi URL)
- **Mevcut Durum:** `9.787` `NULL`, `429` tekil değer.
- **Taslak Testi:** Şemasız URL'ler, `instagram.com`/`facebook.com` içerenler, geçersiz domain/boşluk içerenler ve aynı URL'yi paylaşan kulüp gruplarını listele.
- **Çözüm Önerisi:** URL formatını normalize et; sosyal medya linklerini ilgili sütuna taşı; birleştirmelerde koru.

---

### 1.8. `google_maps_url` (Google Maps Bağlantısı)
- **Mevcut Durum:** `9.666` `NULL`, `506` tekil değer.
- **Taslak Testi:** `google.com/maps` / `goo.gl/maps` / `maps.app.goo.gl` kalıbına uymayan değerleri ve aynı Maps URL'sini paylaşan kulüp gruplarını listele.
- **Çözüm Önerisi:** Geçersiz formatları temizle, paylaşılan URL'leri mükerrer kulüp kontrolünde çapraz doğrulama sinyali olarak kullan.

---

### 1.9. `instagram` ve `facebook` (Sosyal Medya Bağlantıları)
- **Mevcut Durum:** `instagram`: `9.496` `NULL` (`672` tekil); `facebook`: `9.680` `NULL` (`514` tekil).
- **Taslak Testi:** Kanonik `https://www.instagram.com/...` ve `https://www.facebook.com/...` kalıbı dışındaki değerleri (`@kullaniciadi`, takip parametreli linkler, ters sütun) ve paylaşılan hesapları listele.
- **Çözüm Önerisi:** Kanonik URL formatına normalize et, gereksiz query parametrelerini temizle, kulüp birleştirmelerinde dolu alanları ana kayda aktar.

---

### 1.10. `enlem` ve `boylam` (Coğrafi Koordinatlar)
- **Mevcut Durum:** Her ikisinde de `9.696` `NULL` (`479`/`480` tekil). Kısmi kayıt `0`, Türkiye sınırları dışında kayıt `0`.
- **Taslak Testi:** `enlem=0` / `boylam=0` veya `il` ile koordinat çelişkisi var mı kontrol et.
- **Çözüm Önerisi:** Birleştirme işlemlerinde koordinat çiftlerinin bütünlüğünü koru.

---

### 1.11. `iletisim_guncellenme_tarihi` (Zaman Damgası)
- **Mevcut Durum:** `8.988` `NULL`, `1.266` tekil değer.
- **Taslak Testi:** Format dışı tarihler ve iletişim alanlarının tamamı `NULL` olduğu halde tarihi dolu satırları kontrol et.
- **Çözüm Önerisi:** Tarih formatını doğrula; birleştirmelerde en güncel zaman damgasını koru.

---

### 1.12. `toplam_sporcu_sayisi`, `toplam_yaris_sayisi`, `ilk_yaris_tarihi`, `son_yaris_tarihi`
- **Mevcut Durum:** `toplam_yaris_sayisi=0` olan `313` kulüp var; buna karşın `ilk_yaris_tarihi` ve `son_yaris_tarihi` **`2.025` kulüpte `NULL`** (yaklaşık `1.712` kulübün yarışı olduğu halde tarihleri eksik).
- **Taslak Testi:** Mevcut sayaçlar ile `yaris_sonuclari` + `events` üzerinden hesaplanan gerçek değerler arasındaki farkı ölç.
- **Çözüm Önerisi:** Faz 1 sonunda tüm sayaç ve tarihleri `yaris_sonuclari` + `events` üzerinden **sıfırdan yeniden hesapla**.
