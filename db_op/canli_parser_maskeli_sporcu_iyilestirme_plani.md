# Canlı Parser & Maskeli Sporcu Eşleştirme İyileştirme Planı

> **Amaç:** Canlı yarış PDF'lerinde KVKK gereği maskelenmiş (`*`) olarak yayımlanan sporcuların mümkün olan en yüksek doğrulukla veritabanındaki mevcut gerçek sporcularla eşleştirilmesi; var olan bir sporcu için gereksiz yere yeni `Maskeli sporcu (...)` kaydı oluşturulmasının önlenmesi ve yanlış pozitif (farklı sporcuya bağlama) riskinin sıfıra indirilmesi.
>
> **İncelenen Dosyalar:**
> - [athlete_matcher.py](file:///c:/Users/OZDEN/Desktop/old_result/yuzme_projesi/sonuclar/athlete_matcher.py)
> - [live_engine.py](file:///c:/Users/OZDEN/Desktop/old_result/yuzme_projesi/sonuclar/live_engine.py)

---

## 1. Mevcut Sistemdeki Tespit Edilen Sorunlar

### 1.1. KRİTİK: SQLite Türkçe `KADIN` vs `'Kadın'` (`iexact`) Uyumsuzluğu
- **Konum:** [athlete_matcher.py](file:///c:/Users/OZDEN/Desktop/old_result/yuzme_projesi/sonuclar/athlete_matcher.py#L221-L263)
- **Kök Neden:**
  - `match_athlete()` içinde `target_gender` değeri `"ERKEK"` veya `"KADIN"` (ASCII büyük harf) olarak üretiliyor.
  - `_get_masked_pool()` içinde ise `cand_qs.filter(Q(cinsiyet__iexact=gender_filter) | ...)` sorgusu çalıştırılıyor.
  - Temizlenen veritabanında `sporcular.cinsiyet` standardı **`'Erkek'`** ve **`'Kadın'`** (küçük Türkçe `'ı'` = `U+0131`) olarak tutulmaktadır. SQLite'ın `LIKE` operatörü ise yalnızca ASCII harfler için büyük/küçük harf duyarsızdır (`'ı' != 'I'`).
  - Bu nedenle SQLite'da `'Kadın' LIKE 'KADIN'` **FALSE** döner.
- **Etkisi:** Tüm **kadın** maskeli sporcular, 1. aşama (`yaş + cinsiyet`) arama havuzunun tamamen dışında kalır; yalnızca 4. aşama (`yaş/cinsiyet olmadan` fallback) içinde yakalanabilirse bulunur, aksi halde gereksiz yere yeni `Maskeli sporcu (...)` kaydı açılır.

### 1.2. Çoklu Adaylarda İl (`event.sehir`) ve Müsabaka İçi Daraltma Eksikliği
- **Konum:** [live_engine.py](file:///c:/Users/OZDEN/Desktop/old_result/yuzme_projesi/sonuclar/live_engine.py#L1591-L1616)
- **Kök Neden:**
  - `live_engine.py`, `match_athlete()`'den `muhtemel_eslesmeler` listesi aldığında yalnızca `birincil_kulup=club | kulup_tarihcesi__kulup=club` üzerinden daraltma deniyor.
  - PDF'deki kulüp adı da KVKK nedeniyle maskeli ise (`club_is_masked = True`, ör. `F*** I*** S* K*`), `club` çözülemediği veya `None` kaldığı için bu daraltma çalışmıyor.
  - Adaylar farklı şehirlerde olsa bile `event.sehir` (müsabaka ili) üzerinden daraltma yapılmıyor.
- **Etkisi:** Aynı maske desenine uyan 2 farklı şehirdeki aday varken sistem tekilleştirme yapamayıp yeni `Maskeli sporcu (...)` kaydı açıyor.

### 1.3. Aynı Müsabaka İçindeki Start Listesi / Kulvar / Derece Eşleşmesinin Kullanılmaması
- **Konum:** [live_engine.py](file:///c:/Users/OZDEN/Desktop/old_result/yuzme_projesi/sonuclar/live_engine.py#L1591-L1655)
- **Kök Neden:**
  - Bir müsabakanın start listesinde açık adıyla (veya kulvar/seri bilgisiyle) yer alan bir sporcu, sonuç PDF'inde maskeli gelebilir (veya tersi: önce maskeli start listesi, sonra açık sonuç listesi).
  - Mevcut akışta aynı `event` altındaki `(yaris_no, mesafe, stil, seri, kulvar)` veya `(mesafe, stil, ROUND(derece_saniye, 2))` üzerinden mevcut sporcu arama adımı yok.
- **Etkisi:** Aynı müsabaka içinde hem maskeli hem maskesiz iki ayrı `sporcular` kaydı ve iki ayrı yarış sonucu oluşuyor.

### 1.4. Mevcut `Maskeli sporcu (...)` Kaydını Yeniden Kullanma Kısıtı
- **Konum:** [live_engine.py](file:///c:/Users/OZDEN/Desktop/old_result/yuzme_projesi/sonuclar/live_engine.py#L1633-L1647)
- **Kök Neden:**
  - Mevcut `Maskeli sporcu (...)` kaydını yeniden kullanma sorgusu (`birincil_kulup=club, dogum_yili=birth_year`) içinde **`cinsiyet` filtresi yok**.
  - Ayrıca `club_is_masked=True` olduğunda (`club` bulunamadığında) bu blok hiç çalışmıyor; aynı `event` içinde daha önce açılmış `Maskeli sporcu (...)` kayıtlarına bakılmıyor.

### 1.5. `4. Aşama` (Fallback) Aramada Doğum Yılı Çakışma Koruması Eksikliği
- **Konum:** [athlete_matcher.py](file:///c:/Users/OZDEN/Desktop/old_result/yuzme_projesi/sonuclar/athlete_matcher.py#L350-L355)
- **Kök Neden:**
  - `1. Aşama` (`target_year`, `target_gender`) ve `±1 yıl` aşamalarında aday bulunamazsa `4. Aşama` `_search_in_pool(None, None)` çalışıyor.
  - Bu aşamada veritabanındaki sporcunun `dogum_yili` dolu ve gelen `target_year` ile `> 1` yıl farklıysa (ör. 2010 doğumlu sporcu ile 2016 doğumlu adaş) veya `cinsiyet` açıkça zıtsa (`Erkek` vs `Kadın`) eleme yapılmıyor.
- **Etkisi:** Yanlış doğum yılındaki/cinsiyetteki bir adaşa bağlama (yanlış pozitif) riski doğar.

---

## 2. Önerilen İyileştirme Planı (Öncelik Sırasıyla)

### Adım 1 — Merkezi `normalize_gender` & Türkçe-Güvenli Havuz (`athlete_matcher.py` & `live_engine.py`)
1. `athlete_matcher.py` ve `live_engine.py` için ayrı listeler tutmak yerine ortak tek bir **`normalize_gender(val)`** yardımcısı tanımla:
   - `"Bayan"`, `"Bayanlar"`, `"Kız"`, `"Kızlar"`, `"Kadın"`, `"Female"`, `"Girl"`, `"Women"` → **`"Kadın"`**
   - `"Erkek"`, `"Erkekler"`, `"Bay"`, `"Male"`, `"Boy"`, `"Men"` → **`"Erkek"`**
2. `_get_masked_pool()` içinde `cinsiyet__iexact` yerine indeks dostu ve Türkçe-güvenli **`cinsiyet__in=[...]`** sorgusunu kullan (`["Kadın", "KADIN", "Kızlar", "Kız", "Bayan", "Bayanlar"]` / `["Erkek", "ERKEK", "Erkekler", "Bay"]` veya `NULL`/`""`).
3. `_MASKED_POOL_CACHE` anahtarını da bu normalize cinsiyete göre tut.

### Adım 2 — `4. Aşama` Fallback Güvenlik Kalkanı (`athlete_matcher.py`)
1. `_search_in_pool(None, None)` aşamasında aday listesi döndükten sonra:
   - Eğer gelen `target_year` belli ise ve adayın `dogum_yili` doluysa `abs(sp.dogum_yili - target_year) <= 1` şartını zorunlu tut (doğum yılı `> 1` yıl farklı olan adayı ele).
   - Eğer gelen `target_gender` belli ise ve adayın `cinsiyet` alanı doluysa (`Erkek`/`Kadın`), zıt cinsiyetteki adayı ele.
2. Böylece hem yaş/cinsiyet alanı eksik (`NULL`) eski sporcular kurtarılır hem de farklı yaştaki/cinsiyetteki sporcularla yanlış birleşme engellenir.

### Adım 3 — Müsabaka İçi (`event`) Çok Katmanlı Tekilleştirme (`live_engine.py`)
`match_athlete` sonucunda `bulunan_id` gelmediğinde, yeni `Maskeli sporcu (...)` **oluşturmadan önce** şu sırayla arama yap:
1. **Start Listesi / Kulvar Eşleşmesi:** Aynı `(event, yaris_no, mesafe, stil, seri, kulvar)` içinde zaten kayıtlı bir sporcu varsa — start listesinden çekilip (DNS/SCR) yerine başka biri yüzme riskine karşı — `masked_matches_real` + **`dogum_yili` (`±1`)** + **`cinsiyet`** uyumu birlikte sağlandığında ve **yalnızca tekil eşleşme (`len == 1`)** varsa o sporcuyu kullan.
2. **Derece Eşleşmesi (Sonuç PDF'lerinde):** Aynı `(event, mesafe, stil, cinsiyet)` ve `ROUND(derece_saniye, 2)` değerine sahip, doğum yılı (`±1`) uyumlu ve maske deseni uyan **yalnızca tekil bir sporcu (`len(matches) == 1`)** varsa o sporcuyu kullan.
3. **`muhtemel_eslesmeler` Daraltması (Çift Sinyal Korumalı):**
   - Önce çözümlenmiş `club` (`birincil_kulup` veya `kulup_tarihcesi`) ile daralt.
   - Kulüp maskeliyse (`club_is_masked`):
     - Adayın `birincil_kulup.kulup_adi` / `kulup_tarihcesi` adıyla maskeli kulüp metnini **`masked_matches_real(masked_club, cand_club)`** üzerinden sına (`len == 1` şartıyla).
     - `event.sehir` daraltmasını ise il dışından katılım riskine karşı **yalnızca gerçekten il içi yarışlarda** (`İl Birinciliği`, `Okul Sporları İl`, `İl İçi Vize` vb.) ve ikinci bir sinyalle (kulüp maskesi veya bu `event`'te yarışan kulüp kümesi) destekleniyorsa uygula; tek başına şehirle tekilleştirme yapma.

### Adım 4 — Mevcut `Maskeli sporcu (...)` Kaydını Yeniden Kullanma İyileştirmesi (`live_engine.py`)
1. `Sporcu.objects.filter(sporcu_adi__startswith="Maskeli sporcu (")` sorgusuna **`cinsiyet` filtresini** ekle (`gender` biliniyorsa zıt cinsiyetle birleşmesini engelle).
2. `club` biliniyorsa `(birincil_kulup=club, dogum_yili=birth_year, cinsiyet=...)` içinde; `club_is_masked` ise kısa yaygın isimlerde (`A*** Y***`) çakışmayı önlemek için `_masked_token_overlap >= 2` yerine **aynı `event` içinde maske string'inin birebir aynı olması (`clean_name`) + `dogum_yili` + `cinsiyet` eşitliği** şartıyla mevcut kaydı yeniden kullan.

### Adım 5 — Sonradan Açık Sonuç Geldiğinde Güvenli (`atomic`) Birleştirme
- Aynı müsabakada önce maskeli (`CANLI_START_LISTESI`), sonra maskesiz (`CANLI_SONUC` veya resmi PDF) sonuç geldiğinde:
  - Maskeli sporcuyu açık sporcuya bağlama ve aktarma işlemini **`transaction.atomic()`** içinde yürüt.
  - Açık sporcunun `sporcu_kulup_tarihce` (`UNIQUE(sporcu_id, kulup_id)`) veya aynı yarışta zaten bir `yaris_sonuclari` kaydı varsa `IntegrityError` oluşmaması için çakışan mevcut açık kaydı koru, mükerrer/yetim maskeli satırı güvenle sil.

---

## 3. Doğrulama & Test Planı

1. **Birim Testleri (Yerel DB Kopyası Üzerinde):**
   - Kadın maskeli sporcu (`cinsiyet="Kadın"` / `"Kızlar"`) için `match_athlete()`'in `1. Aşama`'da gerçek `'Kadın'` sporcuyu bulduğunun doğrulanması.
   - `4. Aşama` fallback'te doğum yılı `>= 2` yıl farklı adayların elendiğinin doğrulanması.
   - `club_is_masked=True` senaryosunda `event.sehir` veya kulvar/derece eşleşmesiyle tekil sporcunun bulunduğunun doğrulanması.
2. **Geçmiş Maskeli Kayıtlar Üzerinde Simülasyon (`--dry-run`):**
   - Mevcut veritabanındaki kalan `6.488` `Maskeli sporcu (...)` kaydından bir örneklem üzerinde yeni `match_athlete` çalıştırılıp kaç tanesinin sıfır yanlış pozitif ile yakalandığının ölçülmesi.
3. **Canlıya Alım:**
   - Testler geçtikten sonra `athlete_matcher.py` ve `live_engine.py` dosyalarının `130.61.177.72` sunucusuna yayınlanması ve `yuzme` servisinin yeniden başlatılması.
