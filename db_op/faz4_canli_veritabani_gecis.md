# Faz 4: Canlı Veritabanına Geçiş ve Senkronizasyon Talimatı (`faz4_canli_veritabani_gecis.md`)

> **Ana Plan:** [databese_cleaning.md](file:///c:/Users/OZDEN/Desktop/old_result/db_op/databese_cleaning.md)  
> **Hedef Sunucu:** Oracle Cloud (`130.61.177.72`) — `/home/ubuntu/app/database/yuzme_veritabani.db` (SQLite WAL modu)  
> **Ön Koşul:** Faz 1 (`kulupler`), Faz 2 (`sporcular` & `sporcu_kulup_tarihce`) ve Faz 3 (`yaris_sonuclari` + Sıfır-Hata Final Denetimi) eksiksiz tamamlanmış olmalıdır.

---

## 0. Neden Doğrudan Dosya Ezme (`scp` Overwrite) Yapılmaz?

1. **Canlı Yarış Farkı (Delta):** Yerelde `2026-12-13` tarihli snapshot (`db_op/yuzme_work.db`) temizlenirken, canlı sunucuda `local_live_engine.py` / `live_engine.py` yeni yarışları (`events`, `canli_yarislar`, `canli_yaris_dosyalari`, `yaris_sonuclari` ve yeni `sporcular`/`kulupler`) işlemeye devam etmektedir.
2. **Aynı Veritabanındaki Sistem ve Uygulama Tabloları:** `tyf_belgeler`, `baraj_kurallari`, `mobil_uygulama_surumleri`, `auth_user`, `auth_permission`, `django_admin_log`, `django_session`, `django_migrations` aynı SQLite dosyası içindedir; canlıdaki güncel halleri birebir korunmalıdır.
3. **WAL Dosyaları ve Önbellek Katmanı:** Canlı SQLite `-wal` / `-shm` dosyalarıyla çalışmakta ve önünde **Redis önbelleği (`redis-server` + `warmup_redis`)**, **`yuzme.service` (Gunicorn)** ve **`yuzme-stream.service` (Uvicorn SSE)** bulunmaktadır.

---

## 1. Uygulama Adımları

### 4.1. Kümülatif ID Eşleme Haritasının (`id_map`) Çıkarılması
- **Kapsam:** `db_op/raporlar/*_uygulanan.csv` içindeki tüm `BIRLESTIRILDI` satırları taranarak zincirleme birleşmeler (`A → B` ve `B → C` ise `A → C`) çözülür.
- **Çıktı:** `db_op/raporlar/faz4_kulup_id_map.csv` (`eski_kulup_id → nihai_kulup_id`) ve `db_op/raporlar/faz4_sporcu_id_map.csv` (`eski_sporcu_id → nihai_sporcu_id`).
- **Doğrulama:** Haritadaki tüm `nihai_id` değerlerinin temizlenmiş `yuzme_work.db` içinde mevcut olduğu, hiçbir `eski_id`'nin hem silinmiş hem açıkta kalmadığı doğrulanır.

---

### 4.2. Canlı Yazma Durdurma ve Taze Canlı Yedek (Bakım Penceresi Başlangıcı)
- **Zamanlama:** Aktif canlı yarış olmayan saat dilimi (ör. `20:00` sonrası) seçilir.
- **İşlemler:**
  1. Sunucuda `local_live_engine.py --durdur` (ve aktifse `live_engine.py --durdur`) çalıştırılır; saatlik canlı takip cron satırı geçici olarak yorum satırına alınır.
  2. Sunucuda WAL-güvenli tam yedek alınır:
     - Bir kopyası kalıcı geri dönüş (rollback) yedeği olarak `/home/ubuntu/backups/yuzme_pre_clean_YYYYMMDD_HHMMSS.db.gz` altında saklanır.
     - İkinci kopyası delta karşılaştırması için yerel `db_op/yuzme_live_latest.db` konumuna indirilir.

---

### 4.3. Canlı Delta (Fark) Analizi ve Birleştirme (`--dry-run` → Onay → `--apply`)
- **Salt-Okunur Fark Analizi (`--dry-run`):** `yuzme_live_latest.db` ile temizlenmiş `yuzme_work.db` karşılaştırılarak `2026-12-13` snapshot'ından sonra canlıda değişen/eklenen her kayıt raporlanır:
  1. **Sistem ve Belge Tabloları (`tyf_belgeler`, `baraj_kurallari`, `mobil_uygulama_surumleri`, `auth_*`, `django_*`):** Canlı veritabanındaki güncel tablolar eksiksiz olarak korunur/aktarılır (`event_id` bağlantıları kontrol edilerek).
  2. **Yeni Müsabaka ve Canlı Takip Kayıtları (`events`, `canli_yarislar`, `canli_yaris_dosyalari`, `yaris_sonuclari`):**
     - Snapshot sonrası eklenmiş yeni yarış sonuçlarında geçen `kulup_id` ve `sporcu_id` değerleri **4.1'deki `id_map`** üzerinden temizlenmiş ana kayıtlara yönlendirilir.
     - Snapshot sonrasında canlıda ilk kez oluşturulmuş yeni `kulupler` veya `sporcular` varsa, Faz 1–2'deki standart temizlik/eşleştirme fonksiyonlarından geçirilerek mevcut temiz kayıtla eşleştirilir veya temiz yeni kayıt olarak eklenir.
- **Onay Sonrası Birleştirme:** Delta raporu incelenip onaylandıktan sonra aktarım uygulanır.

---

### 4.4. Yayın Öncesi Final Denetim, Sayaçlar ve Türetilmiş Çıktılar
1. **Sayaç ve Tarihçe Güncellemesi:** Delta aktarımı sonrasında `kulupler`, `sporcular`, `events` özet sayaçları/tarihleri ve `sporcu_kulup_tarihce` bağlantıları son kez senkronize edilir.
2. **Sıfır-Hata Bütünlük Testi:**
   - `PRAGMA integrity_check;` → `ok`
   - `PRAGMA foreign_key_check;` → `0` satır
   - Dangling `kulup_id`, `sporcu_id`, `event_id`, `sporcu_kulup_tarihce_id` → `0`
   - `sqlite_sequence` tablosunun güncel `MAX(id)` değerleriyle uyumu doğrulanır.
3. **Sıkıştırma ve İstatistik:** `VACUUM;` ve `ANALYZE;` çalıştırılıp `gzip` ile sunucuya yüklenecek paket hazırlanır.
4. **Türetilmiş Puan Cetvelleri:** Gerekliyse temizlenmiş veritabanı üzerinden `scripts/build_tr_points_0_100.py` yeniden çalıştırılarak güncel TR puan cetvelleri üretilir.

---

### 4.5. Atomik Canlı Geçiş (WAL-Güvenli Swap — ~15–30 sn Kesinti)
1. Temizlenmiş `.db.gz` dosyası sunucuda `/tmp/yuzme_clean_ready.db.gz` olarak yüklenir ve `/home/ubuntu/app/database/yuzme_veritabani.db.new` olarak açılır (`chown ubuntu:ubuntu`).
2. Sunucuda `yuzme.service` ve `yuzme-stream.service` durdurulur (`sudo systemctl stop yuzme yuzme-stream`).
3. Mevcut `yuzme_veritabani.db` (ve varsa `yuzme_veritabani.db-wal`, `yuzme_veritabani.db-shm`) `.old_YYYYMMDD_HHMMSS` uzantısıyla yedek adına taşınır (**eski `-wal`/`-shm` dosyaları kesinlikle yeni `.db` yanında bırakılmaz**).
4. `mv yuzme_veritabani.db.new yuzme_veritabani.db` ile atomik değişim tamamlanır.

---

### 4.6. Redis Temizliği, Servis Açılışı ve Canlı Doğrulama (Smoke Test)
1. **Önbellek Sıfırlama:** Eski/birleştirilmiş kulüp ve sporcu ID'lerini tutan Redis önbelleği temizlenir (`redis-cli FLUSHDB`).
2. **Servislerin Başlatılması:** `sudo systemctl start yuzme yuzme-stream` çalıştırılır ve `systemctl status` ile kontrol edilir.
3. **Redis Isıtma:** `python manage.py warmup_redis --target-mb 5500` başlatılır.
4. **Canlı Doğrulama (Smoke Test):**
   - Web arayüzü (`/` , `/kulupler/`, `/sporcular/`, `/canli-yarislar/`),
   - Mobil API uçları (`/api/v1/...`),
   - SSE yayın ucu (`/canli/stream/`) ve örnek birleştirilmiş kulüp/sporcu profilleri doğrulanır.
5. **Canlı Takip Açılışı:** Saatlik `local_live_engine.py --cron` görevi yeniden aktif edilir.

---

### 4.7. Acil Geri Dönüş (Rollback) ve Kalıcı Parser Koruması
- **Acil Geri Dönüş (Rollback):** Geçiş sonrası herhangi bir beklenmedik hata görülürse `yuzme` ve `yuzme-stream` durdurulur, yeni `.db`/`-wal`/`-shm` kaldırılır, Adım 4.5'te ayrılan `.old_*` (veya Adım 4.2'deki `.backup`) geri taşınır, `redis-cli FLUSHDB` yapılıp servisler saniyeler içinde eski haline döndürülür.
- **Kalıcı Parser Koruması:** Faz 1–3 boyunca temizlenen kirlilik kalıplarının (`(TK)` ön ekleri, `llkokul` / Türkçe `İ-I` dönüşümleri, sahte satır filtreleri vb.) yeni yarışlarda tekrar oluşmaması için `local_live_engine.py` ve PDF parser normalizasyon fonksiyonları temizlik kurallarıyla hizalanır.
