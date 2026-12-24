# Canlı Parser Kulüp İsmi Eşleştirme & Normalizasyon İyileştirme Planı

> **Amaç:** Canlı yarış PDF'lerinde kısaltılmış, ekleri düşmüş, bitişik yazılmış, OCR hatası içeren veya güncel adı değişmiş kulüp/okul adlarını mevcut veritabanındaki kanonik `kulupler` kayıtlarıyla yüksek doğrulukla eşleştirmek; gereksiz yeni/mükerrer kulüp oluşturulmasını önlemek ve farklı illerdeki adaş kulüp/okulların yanlış birleşmesini engellemek.
>
> **İncelenen Kod:**
> - [live_engine.py](file:///c:/Users/OZDEN/Desktop/old_result/yuzme_projesi/sonuclar/live_engine.py#L1466-L1560) (`get_or_resolve_canonical_club`)
> - [athlete_matcher.py](file:///c:/Users/OZDEN/Desktop/old_result/yuzme_projesi/sonuclar/athlete_matcher.py#L116) (`clean_club_name_tags`)

---

## 1. Mevcut Sistemdeki Tespit Edilen Açıklar

1. **Bitişik Yazım ve OCR Bozulmalarında Yeni Kulüp Üretimi:**
   - `get_or_resolve_canonical_club()` yalnızca `tr_fold(kulup_adi)` (`by_norm`) ve `safe_club_stem()` (`by_stem`) sözlüklerine bakıyor.
   - PDF'lerde sık görülen **`SamsunSu SporlariSpor Kulubu`**, **`Bafra Ismet Inonullkokulu`**, **`Istanbul Buyuksehir Belediyesi Spor Kulut`** gibi boşluksuz veya `llkokul`/`Kulut`/`Kulubi` bozulmalı isimler `by_norm` ve `by_stem`'de eşleşmediği için yeni kulüp olarak veritabanına ekleniyor.
2. **Güncel Ad vs Eski Ad (Dolgu Kelime ve Dernek/Şirket Eki Farkları):**
   - Veritabanındaki eski kayıtlarda **`... Gençlik Ve Spor Kulübü Derneği`** yer alırken, güncel TYF/canlı listelerinde aynı kulüp **`... Spor Kulübü`** veya **`... SK`** olarak yayımlanıyor.
   - Benzer şekilde **`Büyükşehir Belediyesi` / `BŞB` / `İBB`**, **`GSK`**, **`GSİM`**, **`A.Ş.`** gibi kısaltma/açılım farkları birebir tam eşleşmeyi kırıyor.
3. **Okul Takımlarının (`okul_mu = 1`) Stem ve İl-Eki Katmanından Dışlanması:**
   - `live_engine.py` içindeki `if is_school_flag == 0:` koşulu nedeniyle okullar `by_stem` ve `_extract_city_tag_for_lookup` katmanlarına hiç girmiyor.
   - Aynı okulun farklı yazımları (`İsmet İnönü İlkokulu` vs `Bafra İsmet İnönü İlkokulu` vs `Ismet Inonullkokulu`) her yarışta yeni okul kaydı oluşturabiliyor.
4. **Fuzzy (`RapidFuzz`) Eşleşme Katmanı Yok:**
   - Tek harf OCR hatası (`Ozel` / `Özel`, `Anadolu Lisesi` / `And. Lisesi`, `Kulübü` / `Kulubu`) veya kesik son ek (`... Spor Kulüb`) durumlarında `il`-içi kontrollü fuzzy arama yapılmıyor.
5. **Çözümlenmiş Sporcunun Kulüp Geçmişinden Yararlanılmaması:**
   - `live_engine.py`, `athlete` çözümlendiğinde yalnızca `club_is_masked=True` ise `athlete.birincil_kulup` değerine bakıyor; oysa çoklu `stem` veya `fuzzy` aday kaldığında `athlete.birincil_kulup` ve `athlete.kulup_tarihcesi` kulüp belirsizliğini sıfır riskle çözebilir.
6. **Yeni Oluşturulan Kulüplerin RAM Cache'e İşlenmesi:**
   - Aynı PDF taraması içinde yeni bir kulüp ilk kez oluşturulduğunda `_CLUB_LOOKUP_CACHE` (`by_norm`, `by_stem`, `by_spaceless`) anlık güncellenmezse aynı PDF'deki sonraki satırlarda tutarsızlık riski doğar.

---

## 2. Önerilen İyileştirme Planı (Çok Katmanlı Kulüp Çözümleme)

### Adım 1 — Gelişmiş Kulüp Normalizasyonu ve Kısaltma Sözlüğü
`clean_and_expand_club_name()` / `club_norm()` içine aşağıdaki standart dönüşümleri ekle:
- **OCR / Yazım Düzeltmeleri:**
  - `llkokul(u)` → `İlkokul(u)`, `kulu[btp]` / `\bkulu\b` → `Kulübü`
  - CamelCase / bitişik ayırma (`SporKulubu` → `Spor Kulübü`, `YuzmeKulubu` → `Yüzme Kulübü`, `SuSporlari` → `Su Sporları`)
- **Standart Kısaltmalar:**
  - `\bs\.?\s*k\.?\b` → `Spor Kulübü`, `\bg\.?\s*s\.?\s*k\.?\b` → `Gençlik Ve Spor Kulübü`
  - `\bb\.?\s*ş\.?\s*b\.?\b` / `\bbsb\b` → `Büyükşehir Belediyesi`
  - `\bi\.?\s*b\.?\s*b\.?\b` → `İstanbul Büyükşehir Belediyesi` (il uyumluysa)
  - `\band\.?\b` → `Anadolu`, `\btek\.?\b` → `Teknik`, `\bmes\.?\b` → `Mesleki`
- **Çekirdek (`core_key`) Üretimi & Kısa/Okul Kademesi Koruması:**
  - Dolgu eklerini (`Gençlik`, `Ve`, `Spor`, `Kulübü`, `Derneği`, `A.Ş.`, `Ltd.`, `İhtisas`) soyarak kulübün ayırt edici çekirdek adını çıkar.
  - **`okul_mu = 1` Kademe Koruması:** Okul kayıtlarında okul kademesini (`ilkokul`, `ortaokul`, `lise`, `fen_lisesi`, `anadolu_lisesi`) `core_key` dışına **atma**; böylece aynı kolejin İlkokulu, Ortaokulu ve Anadolu Lisesi birbirine karışmaz.
  - **Kısa / Jenerik `core_key` Koruması:** Dolgu ekleri soyulduktan sonra oluşan `core_key` `< 4` karakterse veya yalnızca bir il adına / genel kelimeye (`spor`, `yuzme`, `belediye`, `ankara`, `istanbul` vb.) eşitse `by_core_il` indeksine **alma**; yalnızca `by_norm` ve `by_spaceless` aşamalarında eşleşmesine izin ver.

### Adım 2 — RAM İndekslerinin Tek Merkezden & Thread-Safe Yönetimi (`_get_club_lookup_cache`)
- Normalize ve `core_key` üretimini tek bir yardımcı fonksiyonda (`_index_club_into_cache(cache, club_obj)`) topla; hem ilk yüklemede hem yeni kulüp eklendiğinde **aynı fonksiyonu** çağır.
- Çoklu worker/thread güvenliği için tüm cache okuma/güncelleme işlemlerini **`threading.Lock`** ile koru.
- Tutulan indeksler:
  1. `by_norm`: `tr_fold(kulup_adi)`
  2. `by_spaceless`: `club_norm(kulup_adi).replace(" ", "")` *(bitişik yazımları O(1)'de yakalar)*
  3. `by_stem`: `safe_club_stem(kulup_adi)`
  4. `by_core_il`: `(core_key, il)` *(kısa/jenerik olmayan, okul kademesi korunmuş çekirdek + il)*
  5. `by_il`: `il -> [kulup_listesi]` *(il-içi fuzzy havuzu)*

### Adım 3 — 6 Aşamalı Deterministik + Kontrollü Fuzzy Çözümleme Sırası
`get_or_resolve_canonical_club()` içinde sırasıyla:
1. **Tam Normalizasyon (`by_norm`)** — mevcut davranış.
2. **Boşluksuz Tam Eşleşme (`by_spaceless`):**
   - Tekil eşleşme varsa (ve `il` çelişkisi yoksa) doğrudan bağla.
   - Çoklu eşleşme varsa `norm_il` (`event.sehir` / kulüp adından çıkarılan il) ile tekilleştir.
3. **Çekirdek + İl Eşleşmesi (`by_core_il`) & Stem (`by_stem`):**
   - `okul_mu = 0` kulüplerde `by_core_il` (eski `Gençlik Ve ... Derneği` ↔ yeni `Spor Kulübü` farkını çözer) ve `by_stem`.
   - `okul_mu = 1` okullarda **yalnızca aynı `norm_il` içinde** (`norm_il` boşsa asla farklı ille birleştirme!) `by_core_il` ve `by_spaceless` çalıştır.
4. **İl Ön/Son Eki Soyma (`_extract_city_tag_for_lookup`):**
   - `<İl>- ...` / `... -<İl>` / `İst. ...` eklerini hem kulüplerde hem aynı il şartıyla okullarda dene.
5. **Kontrollü Fuzzy (`RapidFuzz >= 90`) — Ön Filtreli & `token_sort_ratio`:**
   - Aday havuzu **yalnızca aynı `norm_il`** (veya `norm_il` yoksa jenerik olmayan `len(spaceless) >= 12` tekil kulüpler) ile sınırlandırılır.
   - İstanbul/Ankara/İzmir gibi büyük illerde performans için fuzzy öncesi **ilk harf/ilk token** ve **uzunluk farkı (`abs(len(a) - len(b)) <= 6`)** ön filtresi uygulanır.
   - `okul_mu` uyumu (`kulüp ↔ kulüp`, `okul ↔ okul`) zorunlu tutulur.
   - Kelime sırası değişimlerine karşı **`fuzz.token_sort_ratio`** (ve kontrollü alt-küme benzerliği) kullanılır; en iyi aday `>= 90` puan alır ve ikinci en iyi adayla arasında `>= 3` puan fark varsa (`tekil kazanan`) bağlanır.
6. **Sporcu Geçmişi ile Çoklu Aday Tekilleştirme (`live_engine.py`):**
   - Eğer 2–5. adımlarda birden fazla aday kulüp kaldıysa ve `athlete` zaten çözümlenmişse, `athlete.birincil_kulup` veya `athlete.kulup_tarihcesi` içindeki kulüple kesişen tekil adayı seç.

### Adım 4 — Güvenlik Kuralları (Yanlış Birleştirme Koruması)
- **Farklı İl Koruması:** `23 Nisan Ortaokulu - Samsun` ile `23 Nisan Ortaokulu` (Sakarya) gibi adaş okul/kulüplerin `il` uyuşmuyorsa kesinlikle birleştirilmemesi.
- **Maskeli Kulüp Koruması & Sporcu Doğrulaması:** `_is_masked_or_invalid_club()` `True` ise asla `kulupler` tablosuna maskeli yeni kulüp açılmaması; `athlete` çözümlenmişse `athlete.birincil_kulup` / `kulup_tarihcesi` kulüpleri üzerinde **`masked_matches_real(masked_club, cand_club)`** ile doğrulanan mevcut kulübe bağlanması, yoksa `Ferdi` kullanılması.
- **Anlık Thread-Safe Cache Güncellemesi:** Yeni bir kulüp oluşturulduğunda `_index_club_into_cache` üzerinden `threading.Lock` altında önbelleğin anında güncellenmesi.

---

## 3. Uygulama ve Doğrulama Planı

1. **Veri Simülasyonu (Salt-Okunur):**
   - `yuzme_work.db` içindeki geçmiş `ham_satir` kulüp örnekleri (`SamsunSu SporlariSpor Kulubu`, `Afyonkarahisar Keskinler Spor Kulübü`, `Adana Yüzme Sk`, `İsmet İnönü İlkokulu` vb.) üzerinde yeni çözümleyicinin doğruluğunun test edilmesi.
2. **Birim Testleri:**
   - Eski ad (`... Gençlik Ve Spor Kulübü Derneği`) ↔ yeni ad (`... Spor Kulübü`) eşleşmesi.
   - Farklı illerdeki adaş okulların ayrık kalması (`Samsun` ≠ `Sakarya`).
   - Maskeli kulüp (`F*** I***`) geldiğinde yeni kulüp açılmaması.
3. **Canlıya Alım:**
   - Testler geçtikten sonra `live_engine.py` (ve gerekiyorsa `sqlite_tr.py`) güncellenerek `130.61.177.72` sunucusuna yayınlanması ve `yuzme` servisinin yeniden başlatılması.
