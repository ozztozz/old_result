# Oracle Cloud Sunucu Yönetim ve Kullanım Kılavuzu

Bu kılavuz, Oracle Cloud üzerinde çalışan **Yüzme Projesi (Sonuçlar & Canlı Takip)** ve **Kulüp Yönetim Sistemi** altyapısını yönetmeniz, kod güncellemelerini yayınlamanız, servisleri izlemeniz ve canlı yarışları taratmanız için gereken tüm bilgileri ve komutları içerir.

---

## 1. Sunucu Bilgileri ve Bağlantı

- **Sunucu IP Adresi:** `130.61.177.72`
- **Varsayılan Kullanıcı:** `ubuntu`
- **Web Adresleri:**
  - 🏊 **Yüzme Projesi (Web):** [https://yuzme.duckdns.org](https://yuzme.duckdns.org) *(veya http://130.61.177.72)*
  - 📱 **Yüzme Mobil / Flutter Web:** [https://yuzme.duckdns.org/app/](https://yuzme.duckdns.org/app/)
  - 🏆 **Kulüp Yönetim Sistemi:** [https://fkalpha.duckdns.org](https://fkalpha.duckdns.org)

### SSH ile Sunucuya Bağlanma
Bilgisayarınızın terminalinden (PowerShell veya Bash):
```bash
ssh -i /path/to/your-private-key.key ubuntu@130.61.177.72
ssh -i .\ssh-key-2026-10-28.key ubuntu@130.61.177.72
```

---

## 2. Dizin Yapısı ve Mimarisi

Sunucu üzerinde iki ana proje bağımsız Gunicorn servisleri (Yüzme Projesi **ASGI `UvicornWorker`** ile) ve ortak Nginx ters vekili (reverse proxy) üzerinden çalışmaktadır:

| Proje | Dizin | Sanal Ortam (venv) | Veritabanı | Systemd Servisi |
| :--- | :--- | :--- | :--- | :--- |
| **Yüzme Projesi (ASGI)** | `/home/ubuntu/app/yuzme_projesi` | `/home/ubuntu/app/venv` | `/home/ubuntu/app/database/yuzme_veritabani.db` | `yuzme.service` *(8 × `UvicornWorker`)* |
| **Canlı SSE Yayını** | `/home/ubuntu/app/yuzme_projesi` | `/home/ubuntu/app/venv` | Redis Pub/Sub (`127.0.0.1:8001`) | `yuzme-stream.service` |
| **Flutter Web (`/app/`)** | `/home/ubuntu/app/swim_web/` *(untracked)* | - | Statik Nginx `alias /app/` | `nginx` |
| **Kulüp Yönetimi** | `/home/ubuntu/kulup_yonetim/swim_club_project` | `/home/ubuntu/kulup_yonetim/venv` | `/home/ubuntu/kulup_yonetim/swim_club_project/db.sqlite3` | `kulup.service` |
| **Yedekler** | `/home/ubuntu/backups/` | - | Otomatik gzip'li SQLite .db yedekleri | Cron job (`backup_db.sh`) |

> [!WARNING]
> `/home/ubuntu/app/swim_web/` klasörü Git tarafından izlenmeyen (**untracked**) Flutter Web derleme çıktısını tutar. Sunucuda `git stash -u` veya `git clean` çalıştırmak `/app/` yolunda **404** hatasına yol açar; gerekirse sadece `git stash` (bayraksız) kullanın.
>
> `yuzme.service`'in eski WSGI (`gthread`) yedeği `/etc/systemd/system/yuzme.service.wsgi.bak` konumunda saklanır.

---

## 3. En Çok Kullanılan Servis Komutları (Hızlı Başvuru)

### Servis Durumlarını İnceleme
```bash
# Yüzme projesi durumu
sudo systemctl status yuzme

# Kulüp yönetim projesi durumu
sudo systemctl status kulup

# Nginx web sunucusu durumu
sudo systemctl status nginx
```

### Servisleri Yeniden Başlatma (Restart)
Kod güncellemesi, ayar değişikliği veya kilitlenme durumunda:
```bash
# Sadece Yüzme projesini yeniden başlat
sudo systemctl restart yuzme

# Sadece Kulüp yönetim projesini yeniden başlat
sudo systemctl restart kulup

# Nginx'i yeniden başlat
sudo systemctl restart nginx
```

### Canlı Logları Takip Etme
Uygulamada bir hata olduğunda canlı log akışını görmek için:
```bash
# Yüzme projesinin canlı Django/Gunicorn logları (çıkmak için Ctrl+C)
journalctl -u yuzme -f

# Kulüp yönetim projesinin logları
journalctl -u kulup -f

# Nginx erişim ve hata logları
sudo tail -f /var/log/nginx/error.log
sudo tail -f /var/log/nginx/access.log
```

---

## 4. Yeni Kod Güncellemesini Canlıya Alma (Deployment)

Yerelde yaptığınız değişiklikleri sunucuya çekip aktif etmek için aşağıdaki adımları sırayla çalıştırın:

### Yüzme Projesi Güncelleme
```bash
# 1. Proje ana dizinine gidin
cd /home/ubuntu/app

# 2. Git güncellemelerini çekin
git pull origin main  # veya origin master

# 3. Sanal ortama girin
source venv/bin/activate

# 4. Yeni Python kütüphanesi eklendiyse yükleyin
pip install -r requirements.txt
pip install -r google_cloud_runner/requirements.txt

# 5. Django dizinine geçip statik dosyaları derleyin
cd yuzme_projesi
python manage.py collectstatic --noinput

# 6. Veritabanı şema değişikliği (migration) varsa uygulayın
python manage.py migrate

# 7. Servisi yeniden başlatın
sudo systemctl restart yuzme
```

---

## 5. TYF Canlı Yarış Takibi ve Canlı Motor (live_engine)

Tüm canlı yarış işlemleri, PDF ayrıştırmaları ve 10 saniyelik dinleme döngüsü tek bir merkezi motor üzerinden (`live_engine.py`) çalışır.

### Mimari İşleyiş:
1. **1. Servis (Saatlik Cron Orkestratörü):**
   - Her saat başında çalışır.
   - 08:00 - 19:00 çalışma penceresini denetler.
   - Sizin onayladığınız veya takipte olan (`ISLENIYOR`) aktif yarış varsa ve 2. Servis çalışmıyorsa 2. Servisi arka planda başlatır.
2. **2. Servis (10 Saniyelik Canlı Takipçi / Daemon):**
   - 1. Servisin aktivasyonuyla veya web arayüzünden başlatılır.
   - PID kilidi ile tekil kopya garantisi sağlar (çift çalışma veya DB kilitlenmesi yaşanmaz).
   - Her 10 saniyede bir yeni sonuç/start listesi PDF'i arar, indirip Gemini ile veritabanına işler.
   - **Saat 19:00 olduğunda** veya takipte yarış kalmadığında kendini otomatik ve güvenle kapatır.

---

### Yöntem A: Web Arayüzünden (Önerilen)
1. Tarayıcınızda [https://yuzme.duckdns.org/canli-yarislar/](https://yuzme.duckdns.org/canli-yarislar/) sayfasına gidin.
2. **"Yeni Canlı Yarış Ekle"** butonuna basarak TYF canlı linkini yapıştırın.
3. Listede yarışın yanındaki **"Takip Et"** (`▶`) butonuna tıklayın. Motor anında 10 saniyelik canlı dinlemeye başlar.
4. İstediğiniz zaman **"Durdur"** (`■`) butonuna basarak takibi kapatabilirsiniz.

---

### Yöntem B: Sunucuda Saatlik Cron Kurulumu (Otomasyon)
Sunucuda terminalde `crontab -e` komutunu çalıştırıp aşağıdaki satırı ekleyin:
```bash
# Her saat başında yarış kontrolü ve motor orkestrasyonu (Servis 1)
0 * * * * cd /home/ubuntu/app/yuzme_projesi && /home/ubuntu/app/venv/bin/python sonuclar/live_engine.py --cron >> /home/ubuntu/app/live_cron.log 2>&1
```

---

### Yöntem C: Terminalden Yönetim Komutları (Hızlı Başvuru)
```bash
cd /home/ubuntu/app/yuzme_projesi
source ../venv/bin/activate

# 1. Canlı takipçi motorunun durumunu kontrol et
python sonuclar/live_engine.py --durum

# 2. 1. Servisi (Saatlik orkestratörü) elle tetikle
python sonuclar/live_engine.py --cron

# 3. 2. Servisi (10 saniyelik dinleme döngüsünü) ön planda başlat (test için)
python sonuclar/live_engine.py --daemon

# 4. Çalışan canlı takipçiyi durdur
python sonuclar/live_engine.py --durdur

# 5. Belirli bir yarış ID'sini zorla anında tara
python sonuclar/live_engine.py --id 6
```

> [!NOTE]
> Projede **Gemini Kota Koruması** devrededir. `.env` dosyanızda `GEMINI_API_KEY` kotası dolduğunda otomatik olarak `GEMINI_API_KEY_2` devreye girer.

---

### Yerel Canlı Motor (`local_live_engine.py`) — 5 Saniyelik Hızlı Takip

`sonuclar/local_live_engine.py`, PDF'leri Gemini API'ye göndermeden tamamen yerel parser (`LocalStartListParser` ve `LocalResultListParser`) ile çözen, **5 saniyelik** yüksek frekanslı canlı takip motorudur. Çalışma penceresi Türkiye saatiyle **08:00 - 20:00** arasıdır.

#### Çalıştırma ve Yönetim Komutları
```bash
cd /home/ubuntu/app/yuzme_projesi
source ../venv/bin/activate

# 1. Motorun çalışıp çalışmadığını kontrol et (PID bilgisini gösterir)
python sonuclar/local_live_engine.py --durum

# 2. Canlı takipçiyi arka planda başlat (5 sn aralıkla)
python sonuclar/local_live_engine.py --baslat

# 3. Çalışan canlı takipçiyi durdur
python sonuclar/local_live_engine.py --durdur

# 4. Saatlik cron orkestratörünü elle tetikle (08:00-20:00 arası aktif yarış varsa daemon başlatır)
python sonuclar/local_live_engine.py --cron

# 5. Ön planda test amaçlı çalıştır (Ctrl+C ile durdurulur)
python sonuclar/local_live_engine.py --daemon

# 6. Tekil bir canlı yarış URL'sini zorla yeniden tara (bildirim tetiklemeden mevcut dosyaları onarır)
python sonuclar/local_live_engine.py --url "https://canli.tyf.gov.tr/live/2026/1006042/" --force

# 7. Belirli bir müsabakada (Event ID) mükerrer seri/kulvar kayıtlarını ve farklılaşmış yarış numaralarını birleştir
python sonuclar/local_live_engine.py --temizle 1612
```

#### 5 Dakikalık Cron Kurulumu (Aktif Sunucu Yapılandırması)
`crontab -e` içinde 08:00–20:00 arasında her 5 dakikada bir otomatik kontrol için:
```bash
*/5 8-20 * * * cd /home/ubuntu/app/yuzme_projesi && /home/ubuntu/app/venv/bin/python manage.py run_local_live --cron >> /home/ubuntu/app/live_cron.log 2>&1
```

#### İkincil Sonuç Doğrulama ve Onarım (`canli_sonuc_denetle`)
Canlı 5 sn akışındaki hızlı `LocalResultListParser` (~3 ms/PDF) çıktılarını, boş zamanlarda vektör-hücre + font-stili tabanlı `VectorResultListParser` (~19 ms/PDF) ile çapraz denetlemek; satır sayısı, puan, bozuk PDF `/ActualText` kaynaklı eksik harfli maskeler (`maske_bozuk`) ve kirli bayrak barajlarını (`bayrak_baraj_kirli`) tespit edip onarmak için:
```bash
cd /home/ubuntu/app/yuzme_projesi
source ../venv/bin/activate

# 1. Son 2 günün sonuçlarını salt-okunur (dry-run) denetle
python manage.py canli_sonuc_denetle --son-gun 2

# 2. Belirli bir müsabakayı denetle (ör. Event ID 822)
python manage.py canli_sonuc_denetle --event-id 822

# 3. Fark tespit edilen PDF'leri VectorResultListParser ile veritabanına uygula
python manage.py canli_sonuc_denetle --son-gun 1 --apply
```

Aktif sunucu `crontab` satırı (her akşam 20:10 TR saatinde `flock` kilidiyle tekil çalışır):
```bash
10 20 * * * flock -n /tmp/canli_sonuc_denetle.lock -c 'cd /home/ubuntu/app/yuzme_projesi && /home/ubuntu/app/venv/bin/python manage.py canli_sonuc_denetle --son-gun 1 --apply >> /home/ubuntu/app/logs/canli_sonuc_denetle.log 2>&1'
```

#### Çalışıp Çalışmadığı Nasıl Kontrol Edilir?
1. **Motorun kendi durum komutu ile:**
   ```bash
   cd /home/ubuntu/app/yuzme_projesi && /home/ubuntu/app/venv/bin/python sonuclar/local_live_engine.py --durum
   ```
   *(Aktifse `[+] 5 Saniyelik Canlı Takipçi AKTİF çalışıyor (PID: ...)` çıktısı verir.)*

2. **Linux süreç ve PID dosyası ile:**
   ```bash
   # Çalışan Python sürecini listele
   ps aux | grep local_live_engine

   # PID dosyasını kontrol et
   cat /tmp/local_live_worker.pid
   ```

#### Loglar Nasıl Kontrol Edilir?
`--baslat` veya `--cron` ile arka planda başlatılan `local_live_engine.py` çıktıları sistem geçici dizinindeki `/tmp/local_live_worker.log` dosyasına yazılır:
```bash
# Canlı log akışını anlık takip et (çıkmak için Ctrl+C)
tail -f /tmp/local_live_worker.log

# Son 100 log satırını görüntüle
tail -n 100 /tmp/local_live_worker.log

# Sadece hata/uyarı satırlarını filtrele
grep -E "\[(ERROR|WARNING)\]" /tmp/local_live_worker.log

# Cron kullanıyorsanız saatlik cron tetikleme logu:
tail -f /home/ubuntu/app/local_live_cron.log
```

---

## 6. Veritabanı Yedekleme ve Kurtarma

Sunucuda otomatik yedekleme cron servisi tanımlıdır.

### Manuel Yedek Alma
Herhangi bir büyük işlem veya güncelleme öncesi anında yedek almak için:
```bash
bash /home/ubuntu/scripts/backup_db.sh
```
Yedekler `/home/ubuntu/backups/` dizininde tarih-saat damgasıyla gzip sıkıştırmalı olarak saklanır (`yuzme_YYYYMMDD_HHMMSS.db.gz`). 7 günden eski yedekler otomatik temizlenir.

### Yedeği Geri Yükleme (Restore)
Olası bir veri kaybında yedeği geri yüklemek için:
```bash
# 1. Yüzme servisini durdurun
sudo systemctl stop yuzme

# 2. Seçtiğiniz yedeği açın
gunzip -c /home/ubuntu/backups/yuzme_20261029_120000.db.gz > /home/ubuntu/database/yuzme_veritabani.db

# 3. Dosya izinlerini ubuntu kullanıcısına verin
sudo chown ubuntu:ubuntu /home/ubuntu/database/yuzme_veritabani.db

# 4. Servisi tekrar başlatın
sudo systemctl start yuzme
```

### Sunucudaki Veritabanını Lokale İndirme (WAL-Güvenli)
Sunucuda SQLite WAL modunda çalıştığı için `.db` dosyasını doğrudan `scp` ile çekmek yerine önce `.backup` ile tutarlı bir anlık kopya alıp sıkıştırarak indirin (Windows PowerShell, proje kök dizininden):
```powershell
# 1. Sunucuda tutarlı yedek al ve sıkıştır
ssh -i .\env\ssh-key-2026-10-28.key ubuntu@130.61.177.72 "sqlite3 /home/ubuntu/app/database/yuzme_veritabani.db '.backup /tmp/yuzme_server_copy.db' && gzip -f /tmp/yuzme_server_copy.db && ls -lh /tmp/yuzme_server_copy.db.gz"

# 2. Sıkıştırılmış yedeği lokale indir
scp -i .\env\ssh-key-2026-10-28.key ubuntu@130.61.177.72:/tmp/yuzme_server_copy.db.gz .\database\yuzme_server_copy.db.gz

# 3. Lokalde arşivden çıkar ve sunucudaki geçici dosyayı sil
.\.venv\Scripts\python.exe -c "import gzip, shutil; shutil.copyfileobj(gzip.open('database/yuzme_server_copy.db.gz', 'rb'), open('database/yuzme_server_copy.db', 'wb'))"
ssh -i .\env\ssh-key-2026-10-28.key ubuntu@130.61.177.72 "rm -f /tmp/yuzme_server_copy.db.gz"
```

---

## 7. Sık Karşılaşılan Sorunlar ve Çözümleri

### 1. Web Sitesinde "502 Bad Gateway" Hatası
- **Sebep:** Gunicorn servisi durmuş veya bir hata nedeniyle başlamamış olabilir.
- **Çözüm:**
  ```bash
  sudo systemctl status yuzme
  journalctl -u yuzme -n 50 --no-pager
  sudo systemctl restart yuzme
  ```

### 2. Disk Doluluğu Kontrolü
Oracle Always Free sunucularında disk dolarsa veritabanı kilitlenebilir:
```bash
# Disk kullanım oranını kontrol et
df -h /

# Bellek ve işlemci durumunu izle
free -m
htop
```

### 3. Nginx Ayarlarını Test Etme
Nginx yapılandırmasını değiştirdiğinizde servisi yeniden başlatmadan önce syntax hatası olup olmadığını test edin:
```bash
sudo nginx -t
sudo systemctl reload nginx
```

---

## 8. Redis Önbellek, RAM Barajı ve Anlık SSE Yayını (`yuzme-stream`)

Sunucu üzerindeki **24 GB ARM** kaynaklarda Oracle Cloud Free Tier boşta kalma (idle) barajının (%20 RAM) güvenli şekilde üzerinde kalmak, SQLite yükünü azaltmak ve canlı sonuçları anlık itmek için **Redis + Uvicorn SSE** altyapısı çalışmaktadır.

### Mimari Özeti
- **Redis (`redis-server`):** `/etc/redis/redis.conf` sonunda `maxmemory 8gb`, `maxmemory-policy allkeys-lru`, `save ""`, `appendonly no` ve `bind 127.0.0.1 ::1` ayarlarıyla çalışır.
- **Paylaşımlı Önbellek, Sıkıştırma & Failover:** `yuzme_projesi/settings.py` içinde `django_redis.cache.RedisCache` (`ZlibCompressor`, `health_check_interval: 30`, `IGNORE_EXCEPTIONS: True`, `1 sn` timeout) tanımlıdır. Mobil API önbelleği `/live/<id>/...` uçlarında yarışa özel sürüm (`mv`), `/athletes/` uçlarında ise global canlı sürümden bağımsız 120 sn TTL kullanır. Redis durursa uygulama hata vermeden doğrudan SQLite üzerinden çalışmaya devam eder.
- **Anlık Canlı Yayın (`yuzme-stream.service` & ASGI `yuzme.service`):** `yuzme-stream.service` (`127.0.0.1:8001`) ve ana `yuzme.service` (`8 × UvicornWorker`) paylaşımlı `get_async_redis_client` havuzu üzerinden Redis Pub/Sub (`yuzme:live:updates` ve `yuzme:live:meet:<id>`) olaylarını web (`/canli/stream/`) ve mobil (`/api/v1/live/<id>/stream/`) istemcilere anlık ve non-blocking olarak iter.

### Hızlı Kontrol ve Yönetim Komutları
```bash
# Servis durumlarını kontrol et
sudo systemctl status redis-server yuzme yuzme-stream

# Redis'i veya SSE servisini yeniden başlat
sudo systemctl restart redis-server
sudo systemctl restart yuzme-stream

# SSE servisinin canlı loglarını izle
journalctl -u yuzme-stream -f

# Redis bağlantı ve bellek durumunu gör
redis-cli ping
redis-cli dbsize
redis-cli info memory | grep -E "used_memory_human|used_memory_rss_human|maxmemory_human|maxmemory_policy"
redis-cli info stats | grep -E "keyspace_hits|keyspace_misses|evicted_keys"
```

### Redis Cache Warmup (Canlı Snapshot, Performans Motoru & RAM Tabanı)
Sunucu yeniden başladığında (`@reboot`) veya her 6 saatte bir `crontab` üzerinden otomatik çalışarak aktif canlı yarış snapshot'larını (`yuzme:live:meet:<id>:snapshot`), `tyf_perf_engine` indekslerini (`yuzme:perf:*`) ve Oracle Cloud RAM tabanını (`yuzme:warm:ram_anchor:*`) hazırlar:
```bash
cd /home/ubuntu/app/yuzme_projesi
/home/ubuntu/app/venv/bin/python manage.py warmup_redis --target-mb 5500
```
*(Cron çıktıları `/home/ubuntu/app/warmup_redis.log` dosyasına yazılır.)*

### Canlı SSE Akışını Test Etme
```bash
# HTTPS üzerinden SSE bağlantısının açıldığını doğrula
curl -sN --max-time 3 https://yuzme.duckdns.org/canli/stream/
```


