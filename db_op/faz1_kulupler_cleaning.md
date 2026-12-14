# Faz 1: Kulüpler (`kulupler`) Alan Bazlı Temizlik Talimatı

> **Ana Plan:** [databese_cleaning.md](file:///c:/Users/ozz/Desktop/old_result/db_op/databese_cleaning.md)  
> **Tablo:** `kulupler` (başlangıç `10.262` → güncel **`8.802`** kayıt, `17` sütun)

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
- [x] **1.2.6.a (ÖNCELİKLİ — Kulüp adlarında yarış skoru / derece kayması)** — `232` kulüp / `293` sonuç kurtarıldı, `6` yeni okul-kulüp açıldı, `4` referanssız sahte sporcu silindi (`faz1_adim1_2_6_a_skor_kaymasi_uygulanan.csv`)
- [x] **1.2.2.e (Tamamı BÜYÜK harfli kulüpler)** — `679` kayıt işlendi (`678` Türkçe Title Case + `1` birleştirme; `238` korunan/özel kayıt hariç tutuldu; `faz1_adim1_2_2_e_buyuk_harf_uygulanan.csv`)
- [x] **1.2.2.f (Bitişik kelimeler / eksik boşluklar)** — `370` kayıt işlendi (`329` güncelleme + `41` birleştirme; farklı illerdeki `3` okul il etiketiyle ayrıldı; `faz1_adim1_2_2_f_bitisik_kelime_uygulanan.csv`)
- [x] **1.2.3.a.1 (OCR yazım hataları & `ue`/`oe` & `ı→i`)** — `186` kayıt işlendi (`169` güncelleme + `17` birleştirme; `faz1_adim1_2_3_a_1_ocr_yazim_uygulanan.csv`)
- [x] **1.2.3.a.2 (Genel Türkçe karakter kurtarma — 3 katman)** — `940` kayıt işlendi (`795` güncelleme + `145` birleştirme; `faz1_adim1_2_3_a_2_turkce_karakter_uygulanan.csv`)
- [x] **1.2.3.b.1 (İhtisas, Üniversite, `S.K.`/`K.`/`Klb.`, Okul, `B.Ş.B.`/`B.B.`, `Esk.`/`Ç.Kale`, `Genç.`/`Vak.`/`Eğt.` kısaltmaları)** — `677` kayıt işlendi (`604` güncelleme + `66` birleştirme + `7` ana; farklı illerdeki `14` okul il etiketiyle ayrıldı; `faz1_adim1_2_3_b_1_ihtisas_uni_uygulanan.csv`)
- [x] **1.2.3.b.2 (Kalan kısaltmalar: `G.S.K.`/`GSK`, `S.S.K.`, `Y.S.K.`, `G.H.S.K`, `B.Şehir`, `Bld.`/`Bel.`/`Beld.`, `Hiz.`, `Glş.`, `Kol.`, `Şht.`, `M.T.A.L.`/`A.İ.H.L.`/`İ.H.O.`, `K.Maraş`/`D.Bakır`/`T.Dağ`/`Y.Mahalle` + kalan `S.K.`)** — `159` kayıt işlendi (`138` güncelleme + `20` birleştirme + `1` ana; `faz1_adim1_2_3_b_2_kalan_kisaltmalar_uygulanan.csv`)
- [x] **1.2.3.c (Başta/sonda yer alan il adı & il kısaltmalarının kaldırılıp ana kulüple eşleştirilmesi)** — Doğrulanmış `96` kayıt ana kulüplerle birleştirildi (`faz1_adim1_2_3_c_il_eki_temizle_uygulanan.csv`)
- [x] **1.2.3.d (Noktalı ve noktasız kısaltma kullanan kulüplerin tespiti, birleştirilmesi & canlı tarama kontrolü)** — `56` kayıt işlendi (`46` güncelleme + `9` birleştirme + `1` ana; `faz1_adim1_2_3_d_noktali_kisaltma_uygulanan.csv`) + `safe_club_stem()` / `clean_and_expand_club_name()` canlı motora eklendi
- [x] **1.2.4.a (Katman A — Tam normalizasyon eşleşmesi)** — `20` çift birleştirildi + `5` hedef ad düzeltildi (`faz1_adim1_2_4_a_tam_normalizasyon_uygulanan.csv`)
- [x] **1.2.4.b (Katman B — Ortak iletişim bilgisi)** — Doğrulanmış `56` çift birleştirildi (`faz1_adim1_2_4_b_ortak_iletisim_uygulanan.csv`)
- [x] **1.2.4.c (Katman C — `safe_club_stem` kök eşleşmesi)** — `86` çift birleştirildi (`5` Gordion + `3` Kobaş Sakarya düzeltmesi dahil; `faz1_adim1_2_4_c_kok_eslesme_uygulanan.csv`)
- [x] **1.2.4.d.1 (Katman D.1 — Basit Regex, Kesin Kural & `30`-Karakter Kesik Önek Eşleşmeleri)** — `171` birleştirme uygulandı (`9.302` → `9.131`; `faz1_adim1_2_4_d_1_regex_kesik_onek_uygulanan.csv`)
- [x] **1.2.3.c.2 (Kalan sonda il adı/kısaltması ekleri)** — 4 alt grup uygulandı (`1_TEKRAR_IL` `7`, `2_SONDA_IL_KISALTMA` `12`, `3_TIRE_SLASH_IL` `67`, `4_SONDA_TAM_IL` `45`; toplam `131` temiz kayıt, `9.131` → `9.104`)
- [x] **1.2.6.b (Diğer sahte / parsing hatası kayıtlar)** — 5 alt adım uygulandı (`9` doğum yılı taşması, `59` paralimpik `S/SB/SM`, `52` `event=1132/1133/1146` soyadı taşması, `21` baraj/DSQ/puan/e-posta/istatistik, `258` satır `event=1120` kurtarma + `145` sahte soyadı-kulüp silinmesi; `9.104` → `8.865`)
- [x] **1.2.7 (ANALİG / İl Karması / TOHM / Olimpik Destek)** — `58` il karması (`12` güncelleme + `46` birleştirme → `<İl> İl Karması`; `8.865` → `8.819`) ve `8` TOHM/Olimpik Destek standardizasyonu uygulandı (`faz1_adim1_2_7_il_karmasi_uygulanan.csv`, `faz1_adim1_2_7_tohm_olmp_uygulanan.csv`)
- [x] **1.2.8 (Ferdi / Unattached)** — Seçenek A uygulandı: `73` kayıt (`60` güncelleme `<İl> Ferdi` + `6894` okul düzeltmesi, `13` birleştirme; `2486.il=NULL`; `8.819` → `8.806`; `faz1_adim1_2_8_ferdi_standardize_uygulanan.csv`)
- [x] **1.2.9 (Yabancı kulüpler)** — `144` yabancı kulüp/ülke takımında `il='Yurtdışı'` standardize edildi + `4` bariz mükerrer birleştirildi (`8.806` → `8.802`; `faz1_adim1_2_9_yabanci_kulupler_uygulanan.csv`)
- [ ] **1.2.5 (Maskeli kulüpler — sonraya bırakıldı)** ← **KALDIĞIMIZ YER**
- [ ] **1.2.4.d.2 (Katman D.2 — Kademeli Fuzzy Eşleştirme: %95+ → %90–94; kesin temizlikler sonrası en sona bırakıldı)**
- [ ] **1.2.4.d.3 (Katman D.3 — İleri Seviye `rapidfuzz` Token-Set + Kurum Alias Sözlüğü: `FMV`, `TED`, `ODTÜ`, `İTÜ`, `İBB`)**
- [ ] **1.2.4.d.4 (Katman D.4 — Final Ortak Sporcu Havuzu Kontrolü: yüksek `sporcu_id` kesişimi)**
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
  - **Yazım hataları & kısaltmalar:** `kulibu`, `klübü`, `kulubü`, `kulubu`, `iikoul`, `oklulu`, `İH.`/`İHT.` (`İhtisas`), `Yİ.`/`Y.İ.`/`Y.İ.K.` (`Yüzme İhtisas`), `ÜNİ.`/`ÜNİV.`/`ÜNV.` (`Üniversitesi`), `S.K.`/`Sk.`/`SK` (`Spor Kulübü`), `B.B.S.K`/`Bbsk`, `G.S.İ.M.`/`GSİM`, `İYİK`/`İ.Y.İ.K.`.
- **Alt Adımlar:**
  1. **Adım 1.2.1 — Gürültü, Tırnak, Parantez Ekleri ve Çöp Kayıt Temizliği:**
     - Baş/son tırnakları (`"`, `'`, `,,`), baştaki `)` ve sondaki `+` işaretlerini temizle.
     - `( TK )` / `(Tk)` / `(TK)` ve `(T)` ön eklerini kaldır; `(A)`, `(B)`, `(E)` gibi takım/cinsiyet ayrım eklerinin kaldırılıp birleştirilmesi kararını netleştir.
     - Temizleme sonrası mevcut başka bir kulüp adıyla çakışan kayıtları otomatik olarak ana kulüple birleştir (FK aktarımı + silme).
     - `11781, 11787, 11788` gibi baraj metni satırları ile `26171..26265` maske artıklarının temizleme/silme kararını uygula (`ham_satir` referansıyla).
  2. **Adım 1.2.2 — Türkçe Karakter, `İ/I/ı/i`, `llkokulu` ve Casing Düzeltmesi (`[x]` Tamamlandı):**
     - *Analiz Bulguları (`faz1_adim1_2_2_turkce_analiz.py`, `*` hariç `10.208` kulüp):*
       - Mojibake (`Ã`, `Å`, `Ä`, `\ufffd`): **`0`** kayıt *(temiz)*.
       - **1.2.2.a — `llkokul` / `Illkokul` (`l`/`İ` karışıklığı):** `338` kayıt uygulandı (`faz1_adim1_2_2_a_llkokul_uygulanan.csv`).
       - **1.2.2.b — Tamamı küçük harfli kulüpler:** `15` kayıt uygulandı (`faz1_adim1_2_2_b_kucuk_harf_uygulanan.csv`).
       - **1.2.2.c — Küçük `ı` ile başlayan kelimeler (`ısparta`, `ımkb`, `ışık` vb.):** `82` kayıt uygulandı (`faz1_adim1_2_2_c_kucuk_i_uygulanan.csv`).
       - **1.2.2.d — Başında `I` olup `İ` olması gereken kelimeler (`Istanbul`, `Izmir`, `Ilkokulu`, `Itü`, `Idv` vb.):** `1.186` kayıt uygulandı (`faz1_adim1_2_2_d_buyuk_i_uygulanan.csv`).
       - **1.2.2.e — Tamamı BÜYÜK harfli kulüpler:** `679` kayıt işlendi (`678` Türkçe Title Case + `1` birleştirme `14668→16496`; `238` korunan/özel kayıt hariç tutuldu; `faz1_adim1_2_2_e_buyuk_harf_uygulanan.csv`).
       - **1.2.2.f — Bitişik Kelimeler / Eksik Boşluklar (`SevimOner`, `CukurambarSinav`, `EmreTunca`, `DoguOrtaokulu`, `YENIBOSNADOGUSANAYIILKOKULU` vb.):** `370` kayıt işlendi (`329` güncelleme + `41` birleştirme; farklı illerdeki `3` okul il etiketiyle ayrıldı; `faz1_adim1_2_2_f_bitisik_kelime_uygulanan.csv`).
  3. **Adım 1.2.3 — Yazım Hataları (Typos) ve Kısaltma / Açılım Standardizasyonu:**
     - **a) Yazım Hataları ve Genel Türkçe Karakter Kurtarma (`[x]` Tamamlandı — `1.2.3.a.1` & `1.2.3.a.2`):**
       - **1.2.3.a.1 (OCR / `ue`-`oe` / `ı→i` Hataları):** `186` kayıt (`169` güncelleme + `17` birleştirme: `Kulubi`/`Klubu`/`Kulibu`/`Kuluebue`, `lkokulu`/`Ortakulu`/`Lısesı`/`Kolejı`/`Yuezme`/`Ihitsas` vb.; farklı illerdeki `3` okul il etiketiyle ayrıldı; `faz1_adim1_2_3_a_1_ocr_yazim_uygulanan.csv`).
       - **1.2.3.a.2 (3 Katmanlı Genel Türkçe Karakter Kurtarma):** `940` kayıt (`795` güncelleme + `145` birleştirme — Katman 1 kulüp öz-sözlüğü `784`, Katman 2 yardımcı DB `33`, Katman 3 düşük frekanslı `93`, Katman 4 morfoloji `30`; farklı illerdeki `4` okul il etiketiyle ayrıldı; `faz1_adim1_2_3_a_2_turkce_karakter_uygulanan.csv`). *(Not: `20544: 'Fmv Ozelisik Okulları'` bitişik yazımı sonraki adımda ayrılacak.)*
     - **b) Kısaltma ve Kesik Kelime Açılımları / Standardizasyonu (Sıradaki Adım):**
         - **İhtisas kısaltmaları:** `İH`, `İH.`, `İh`, `İh.`, `İHT`, `İHT.`, `İht`, `İht.` → **`İhtisas`** *(örn. `ANKARA YÜZME İH.` → `Ankara Yüzme İhtisas`, `BURSA YÜZME İHT.` → `Bursa Yüzme İhtisas`)*.
         - **Yüzme İhtisas kısaltmaları:** `Yİ`, `Yİ.`, `Y.İ`, `Y.İ.` → **`Yüzme İhtisas`** *(örn. `REYHAN Yİ.` → `Reyhan Yüzme İhtisas`)*; `Y.İ.K`, `Y.İ.K.`, `İK.` → **`Yüzme İhtisas Kulübü` / `İhtisas Kulübü`**; `Y.İ.S.K.` → **`Yüzme İhtisas Spor Kulübü`**.
         - **Üniversite kısaltmaları:** `ÜNİ`, `ÜNİ.`, `Üni`, `Üni.`, `ÜNİV.`, `Üniv.`, `ÜNV.`, `Ünv.`, `ÜN.` → **`Üniversitesi`** *(örn. `BAŞKENT ÜNİ. ADANA` → `Başkent Üniversitesi Adana`, `19 MAYIS ÜNİ.` → `19 Mayıs Üniversitesi`)*.
         - **Kulüp / Spor / Belediye / Okul kısaltmaları:** `SK` / `SK.` / `S.K.` / `S.K` (`Spor Kulübü` veya standart `SK` kararı), `GSK` / `G.S.K.`, `BBSK`, `GSİM` / `G.S.İ.M.`, `YK` / `Y.K.`, `KLB.` / `KL` / `K.`, `SP.` / `SPR.` / `S.`, `BLD.` / `BEL.` / `BELD.`, `O.O.` (`Ortaokulu`), `İ.O.` / `İO` (`İlkokulu`), `A.L.` (`Anadolu Lisesi`), `A.İ.H.L.` / `AİHL`, `İ.H.O.`.
         - **İl ön/son kısaltmalarının açılımı (il adı kulübün resmi parçasıysa):** `Esk.` (`Eskişehir`), `K.Maraş` (`Kahramanmaraş`), `Ç.Kale` (`Çanakkale`) vb. *(ör. `ESK.YÜZME İHT.` → `Eskişehir Yüzme İhtisas`; kulüp başına/sonuna fazladan eklenmiş il etiketleri ise ayrı **Adım 1.2.3.c**'de ele alınır)*.
     - *Çözüm:* Her alt kısaltma/yazım grubu için doğrulanmış sözlük ve açılım standardı belirlenip tekil dry-run onayıyla uygulanır; açılım sonrası aynı isme kavuşan kayıtlar (`REYHAN Yİ.` ↔ `Reyhan Yüzme İhtisas` gibi) otomatik birleştirilir.
     - **Adım 1.2.3.c — Kulüp Başındaki/Sonundaki İl Adı ve İl Kısaltmalarının Kaldırılarak Ana Kulüple Eşleştirilmesi (Ayrı Kontrol Adımı):**
       - *Mevcut Durum:* Ulusal müsabaka PDF'lerinde kulüp adının başına veya sonuna müsabaka/il etiketi olarak `İst.`, `IST.`, `İstanbul`, `-İst.`, `- İstanbul`, `/İzmir`, `Ank.`, `-Ankara`, `-Bursa` vb. eklenmiş kayıtlar bulunmaktadır *(örn. `IST. ENKA`, `IST. FMV ISIK`, `ENKA SPOR - İSTANBUL`, `İST. TSYD`, `IZMIR ARKAS`, `ARKAS S.K.İZMİR`, `İST.KINALIADA SU S.`)*. Hatta bazı kayıtlarda `kulupler.il` sütununa kulübün gerçek ili yerine yarışın yapıldığı şehir yazılmıştır *(ör. `id=3164 'IST. ENKA'` kaydında `il='Samsun'`)*.
       - *Taslak Testi & Koruma Kuralı:*
         1. Başında veya sonunda il adı / il kısaltması (`İst.`, `İstanbul`, `Ank.`, `İzmir`, `-İst.`, `/Gaziantep` vb.) bulunan tüm kulüpleri ve bu il eki kaldırıldığında veritabanında eşleştiği aday ana kulüpleri (`Enka`, `FMV Işık`, `Arkas`, `TSYD`, `Kınalıada Su Sporları` vb.) **ayrı bir `--dry-run` CSV** olarak çıkar.
         2. **Yanlış Birleştirme Koruması:** Çok şubeli zincir okullar (`TED`, `Doğa`, `Bahçeşehir`, `Bilfen`, `Sınav`, `Beykent Koleji-Edirne` vs `Beykent Koleji-İstanbul`) ile il adını resmi unvanında taşıyan kulüpler (`Edirne DSİ`, `Ankara Üniversitesi`, `Bursa Büyükşehir Belediyespor` vb.) ayrıştırılır; yalnızca il eki fazladan yazılmış aynı kulübün varyasyonları onay sonrası ana kulüple birleştirilir ve `kulupler.il` alanı gerçek iliyle doğrulanır.
     - **Adım 1.2.3.d — Noktalı ve Noktasız Kısaltma Kullanan Kulüplerin Tespiti ve Birleştirilmesi (Ayrı Kontrol Adımı):**
       - *Mevcut Durum:* Aynı kısaltma veya kulüp/ülke kodu farklı PDF'lerde hem harf aralarında noktalı hem de noktasız (veya karma) biçimde yazılabilmektedir *(örn. `U.A.E` / `UAE`, `K.K.T.C.` / `K.K.T.C` / `KKTC`, `V.A.M.O.S.` / `VAMOS` / `Vamos`, `İ.Y.İ.K.` / `İYİK`, `A.Y.S.İ` / `AYSİ`, `T.E.D.A.Ş.` / `TEDAŞ`, `T.S.Y.D.` / `TSYD`, `T.D.İ.` / `TDİ`, `İ.T.Ü.` / `İTÜ`, `İ.M.K.B.` / `İMKB`, `İ.T.O.` / `İTO`, `O.M.Ü` / `OMÜ`, `G.S.İ.M.` / `GSİM`, `V.K.V.` / `VKV`, `S.E.V.` / `SEV`, `E.C.A.` / `ECA`, `S.K.` / `SK`, `G.S.K.` / `GSK`)*.
       - *Taslak Testi & Plan:*
         1. Çok harfli noktalı kısaltma kalıbı (`(?:[A-ZÇĞİÖŞÜa-zçğıöşü]\.\s*){2,}[A-ZÇĞİÖŞÜa-zçğıöşü]?\.?`) içeren tüm `kulupler` kayıtlarını tara; kısaltma içindeki noktalar (ve ara boşluklar) kaldırıldığında oluşan noktasız biçimiyle veritabanındaki mevcut karşılıklarını eşleştirip **ayrı bir `--dry-run` CSV** olarak raporla.
         2. Her kısaltma/marka için tekil kanonik yazımı (örn. kurum/ülke kısaltmalarında noktasız `KKTC`, `İTÜ`, `TEDAŞ`, `TSYD`, `İYİK`, `GSİM`; kulüp özel adlarında `Vamos` vb.) netleştirip onay sonrasında noktalı/noktasız mükerrer kayıtları ana kulüpte birleştir.
         3. **Canlı Tarama / Canlı Motor Kontrolü (`live_engine.py`, `local_live_engine.py`, `sqlite_tr.py`):** Canlı yarış PDF'lerinden noktalı kısaltma (`V.A.M.O.S.`, `K.K.T.C.`, `İ.T.Ü.`, `U.A.E.` vb.) geldiğinde yeni mükerrer kulüp açılmaması için `get_or_resolve_canonical_club()` ve `safe_club_stem()` içinde harf-arası noktaları birleştiren eşleştirme/normalizasyon kuralını (`V.A.M.O.S.` → `Vamos` / `vamos` kökü; şu an `safe_club_stem` noktayı boşluğa çevirdiği için `v a m o s` ≠ `vamos` oluyor) doğrula, güncelle ve sunucuda aktif et.
  4. **Adım 1.2.4 — Mükerrer Kulüp İsimlerinin Birleştirilmesi (Deduplication — `faz1_adim1_2_4_mukerrer_analiz.py`, `472` aday çift):**
     - **1.2.4.a — Katman A (`A_TAM_NORMALIZASYON`, `20` çift):** Noktalama/boşluk/büyük-küçük harf/Türkçe katlama sonrası birebir aynı olanlar.
     - **1.2.4.b — Katman B (`B_ORTAK_ILETISIM`, `116` çift):** Aynı `telefon`, `instagram` veya `web_sitesi` paylaşan kulüpler *(ortak antrenör/il temsilcisi telefonu ve okul-kulüp ayrımı korunarak)*.
     - **1.2.4.c — Katman C (`C_KOK_ESLESME`, `124` çift):** Aynı `safe_club_stem` kökü paylaşan kulüpler *(ANALİG il takımları ve farklı il kulüpleri hariç tutularak)*.
     - **1.2.4.d — Katman D (`D_YUKSEK_BENZERLIK` — Kademeli 4 Alt Adım):**
       - **1.2.4.d.1 (Basit Regex, Kesin Kural & `30`-Karakter Kesik Önek Eşleşmeleri):** Bitişik/ayrık (`Gençlik Spor`↔`Gençlikspor`), kesik son ekler (`Ortaoku`↔`Ortaokulu`, `İlkok`↔`İlkokulu`, `Kolej`↔`Koleji`, `Lises`↔`Lisesi`, `Kulüb`↔`Kulübü`), PDF `30`-karakter kesik önek (`startswith` + `il`), `Özel` ön eki farkı ve tek harfli kesin yazım farkları.
       - **1.2.4.d.2 (Kademeli Fuzzy Eşleştirme):** Önce **%95+** eşiği, ardından **%90–94** eşiği (aynı il, aynı okul kademesi, aynı sayısal kod, `adres`/konum ve ortak sporcu sinyaliyle).
       - **1.2.4.d.3 (İleri Seviye Kütüphane + Kurum Alias Eşleştirme):** `rapidfuzz` (`token_set_ratio`, `token_sort_ratio`, `partial_ratio`) + Kurum Alias Sözlüğü (`FMV`↔`Fevziye Mektepleri Vakfı`, `TED`↔`Türk Eğitim Derneği`, `ODTÜ`↔`Orta Doğu Teknik Üniversitesi`, `İTÜ`, `İBB` vb.) ve alt-küme farkları (`Ted Ankara Koleji V. Ö. L.` vb.).
       - **1.2.4.d.4 (Final Ortak Sporcu Havuzu Kontrolü):** `yaris_sonuclari` / `sporcu_kulup_tarihce` üzerinden yüksek sporcu kesişimi gösteren kulüplerin son kontrolü *(kulüp transferleri ve okul–kulüp geçişleri ayrılarak kalan gizli mükerrerlerin yakalanması)*.
     - *Çözüm:* Her alt katman tekil `--dry-run` onayıyla birleştirilir; birleştirme sırasında diğer alanlardaki (`adres`, `telefon`, `web_sitesi` vb.) dolu veriler kaybedilmeden ana kayda aktarılır.
  5. **Adım 1.2.5 — Maskeli Kulüp Kayıtları (Güncel/Canlı Kayıtlar — Özel Görev):**
     - *Mevcut Durum:* `kulupler` içinde `*` içeren **`12` güncel kayıt** bulunmaktadır (`2026-11-27` ve `2026-12-08` `CANLI_SONUC` kaynaklı; Samsun `5`, Balıkesir `6`, Mersin `1`). Ayrıca `id=10195` (`'s y'`) örneğinde olduğu gibi, **kulüp adında hiç `*` bulunmadığı halde** `Maskeli sporcu (...)` kaydına bağlı güncel maskeli kulüpler de vardır. Bu kayıtlarda OCR hatası beklenmez; KVKK/PDF maskelemesi kaynaklıdır.
     - *Hedef & Plan:*
       1. Hem `*` içeren hem de `Maskeli sporcu` / `CANLI_SONUC` üzerinden maskeli olduğu anlaşılan (`'s y'` gibi) tüm kulüp kayıtlarını, bağlı `sporcular`, `yaris_sonuclari` ve `canli_yaris_dosyalari` verileriyle çıkar.
       2. Aynı sporcunun geçmiş/maskesiz yarışlarından gerçek kulübü kesin olarak tespit edilebiliyorsa (ör. Samsun'daki `'*e i*su *E*'` varyasyonları) gerçek kulüple eşleştirme veya maskeli kayıt olarak ayrı bir statüde koruma kararını uygula.
  6. **Adım 1.2.6 — Yarış Skoru Kaymalı ve Sahte / Parsing Hatası Kayıtlar (`1.2.6.a` Tamamlandı + `1.2.6.b`):**
     - **Adım 1.2.6.a (`[x]` Tamamlandı — `232` kulüp / `293` sonuç satırı kurtarıldı; `faz1_adim1_2_6_a_skor_kaymasi_uygulanan.csv`):**
       - `232` skor kaymalı kulüp (`A1: 74`, `A2: 65`, `A3: 75`, `A4: 79`) temizlenip mevcut kulüplerle birleştirildi (`6` yeni okul-kulüp açıldı, `4` referanssız sahte sporcu silindi); `149` gerçek bitiş derecesi, `71` sporcu bağlantısı/soyadı, `65` mesafe ve `75` puan kaydı (`65` kurtarma + `10` sahte `, 00` puan temizliği) onarıldı (`10.085` → `9.859`). *(Kayıt kurtarma detayları `faz1_adim1_2_6_a_skor_kaymasi_kurtar.py` içinde saklıdır.)*
     - **Adım 1.2.6.b — Diğer Sahte / Parsing Hatası Kayıtlar:**
       - MTS baraj metinleri (`11781, 11787, 11788`), e-posta adresleri (`Goknilufer32@Gmail.Com`, `Emrahdeveci21@Gmail.Com`), diskalifiye/kural açıklamaları (`sw4.4...`, `SW6.2...`), yalnızca rakam/bayrak puanları (`1.00`..`8.00`, `2026`, `61`, `1.064`), `1.2.2.e` analizinde yakalanan `ALYA SU SPORLARI KL`, `ZM R EGE ÜN .`, `IŞIKKENT SPOR KUL Ü BÜ`, `TYF MHK BAŞKANI` vb. kayıtlar.
       - **Soyadı & Doğum Yılı Taşması Kümesi (`event=1132, 1133, 1146` — `faz1_adim1_2_6_b_kaynak_pdf_kulupler_dry_run.csv`):** `2009-kasim-kisakulvar-oneleme2.pdf`, `2009-mart-istanbul-acikyasturkiyekupasi.pdf` ve `2010-turkiyeyazsonuc-temmuz-istanbul.pdf` dosyalarında `id=14160..14650` aralığında **`101`** kulüp (ör. `FIRILDAK ENKA Spor Kulübü İSTANBUL`, `ÇİÇEK YILM SELÇUK ÜNİ.-KONYA`, `DURNAAYAS ADANA`) ile tüm veritabanındaki **`9`** doğum yılı taşmalı kulüp (`1995..1997`: `14263..14272`, `14633`) — bu kayıtlarda sporcunun 3. kelimesi (soyadı) `sporcular.sporcu_adi` alanından kopup `kulup_adi` başına yapışmıştır.
       - **Paralimpik Sınıf Kodu Taşmaları (`S2`–`S15` — `44` kayıt):** `'S3 Ağrı İbrahim Çeçen Üniversites'`, `'S7 Atlas Engelliler Spor Kulübü'`, `'S7 Fly Spor Kulübü'`, `'S8 Ferdi-Karaman'`, `'S15 Ferdi-Tekirdağ'` ve `39` yabancı milli para-yüzme takımı (`'S10 Hungary'`, `'S13 Germany'` vb.) — baştaki `S\d+` sınıf kodu temizlenip `1.2.8` / `1.2.9` kapsamında değerlendirilecektir.
       - **Kulüp Sütunsuz PDF'ten Soyadın Kulüp Yazılması (`event=1120` — `faz1_adim1_2_6_b_tasma_kumeleri_dry_run.csv`):** `2007-10-KASIMYARISLARI.pdf` dosyasında **`145` küçük kulüp** (`234` satır; `Tok`, `Alp`, `Efe` vb.) `ham_satir` üzerinden incelenip temizlenecektir.
  7. **Adım 1.2.7 — ANALİG / İl Karması / Olimpik Destek & TOHM Takım Kayıtları (Özel Görev):**
     - *Mevcut Durum:* Kulüp yerine il/bölge/federasyon seçme karması adına yarışılan müsabakalardan gelen **`135` kayıt** bulunmaktadır (`faz1_adim1_2_7_analig_il_karmasi_dry_run.csv`):
       - **Yalnızca il adı veya ön ekli il adı:** `Diyarbakır`, `(T)Diyarbakır`, `Ankara`, `İzmir` vb.
       - **Açık `İl Karması` / `Karması` kayıtları:** `Ankara İl Karması` (`15438`), `Niğde İl Karması` (`15439`), `Kayseri İl Karması` (`15440`), `Aksaray İl Karması` (`15441`), `Yozgat İl Karması` (`15442`), `Kırşehir İl Karması` (`15443`), `Kırıkkale İl Karması` (`15437`), `Sivas İl Karması` (`15445`), `Edirne Karması` (`14688`), `İzmir İl Karması` (`14798`), `Muğla İl Karması` (`15720`), `Aydın İl Karması` (`15721`), `Kahramanmaraş İl Karması` (`16059`) vb.
       - **GSGM Olimpik Destek Projesi il karmaları (`7` kayıt — `id=14585, 14587, 14603, 14604, 14606, 14608, 14614`):** `İstanbul-2012 Olmp.Des.Projesi`, `Ankara-2010 Olmp.Des.Projesi`, `İzmir-2012 Olmp.Des.Projesi`, `Kocaeli-2012 Olmp.Des.Projesi`, `Denizli-2012 Olmp.Des Projesi`, `Bursa-2012 Olmp.Des.Projesi`, `Samsun-2012 Olmp.Des.Projesi`.
       - **TOHM il merkezleri (`7` kayıt — `id=6077..6082, 25723`):** `Tohm Adana`, `Tohm Ankara`, `Tohm Bursa`, `Tohm İzmir`, `Tohm Kayseri`, `Tohm Trabzon`, `THOM`.
     - *Hedef & Plan:*
       1. Büyük/küçük harf duyarsız (`(?i)`) olarak yukarıdaki 4 alt grubun tamamını (`135` kayıt) ANALİG / GSGM / SEM / TOHM müsabaka dağılımlarıyla `faz1_adim1_2_7_analig_il_karmasi_dry_run.csv` içinde takip et *(Adım `1.2.2.e` Title Case dönüşümünden sonra da hiçbir kayıt listeden düşmez)*.
       2. Gerçek kulüplerle karışmaması için il/proje karması kayıtlarının nasıl adlandırılacağı/etiketleneceği (ör. `Diyarbakır İl Karması`) veya birleştirileceği kararını netleştir.
  8. **Adım 1.2.8 — Ferdi / Kulüpsüz (`Ferdi`, `Unattached`, `Bireysel` vb.) Kayıtlar (Özel Görev):**
     - *Mevcut Durum:* Kulüpsüz/bireysel yarışan sporcular için `unattached` (`id=25762`, Burdur/Masterlar), `Ferdi`, `Bireysel` vb. farklı kulüp kayıtları bulunmaktadır.
     - *Hedef & Plan:*
       1. Tüm `Ferdi` / `Unattached` / `Bireysel` varyasyonlarını dry-run CSV olarak listele.
       2. Tek bir standart altında birleştirme veya `kulup_id = NULL` / özel `Ferdi` kulüp kaydı olarak standardize etme kararını uygula.
  9. **Adım 1.2.9 — Yabancı Kulüpler ve Uluslararası Masterlar Takımları (Özel Görev):**
     - *Mevcut Durum:* Uluslararası müsabakalardan (ör. Masterlar Şampiyonası, Nemocup vb.) gelen yabancı kulüp ve ülke takımları bulunmaktadır (`105-th element`, `AO PAL. FALIROU`, `AZƏRBAYCAN`, `JUG`, `LFG`, `U.A.E` vb.). Bunlara Türkçe yazım/casing kuralları zorlanmamalıdır.
     - *Hedef & Plan:*
       1. Yabancı kulüpleri ve ülke/federasyon takımlarını tespit edip dry-run CSV olarak listele.
       2. Türkçe yazım düzeltme adımlarından hariç tutarak kendi orijinal/uluslararası adlarıyla tutarlı şekilde koru, `il` sütununu **`'Yurtdışı'`** olarak standardize et ve varsa mükerrerlerini birleştir.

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
- **Çözüm Önerisi:** `il` değerlerini resmi 81 il + yabancı kulüpler için **`'Yurtdışı'`** standardına normalize et; `kulup_adi` / `adres` üzerinden kesinleşen `NULL` il alanlarını doldur.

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
