# Faz 1 (`kulupler`) Nihai Doğrulama Özeti

| Kod | Kontrol | Sonuç | Kanıt / Detay |
| :--- | :--- | :---: | :--- |
| **A1** | Veritabani butunlugu & FK | **FAIL** | integrity=ok, fk_violations=18046 |
| **A2** | Bosta kalan kulup_id (Dangling FK) | **FAIL** | sporcu_kulup_tarihce.kulup_id=1 |
| **A3** | sporcu_kulup_tarihce cift (sporcu, kulup) | **PASS** | 0 cift (Faz 2'de temizlenecek) |
| **A5** | Tablo satir sayisi mutabakati | **PASS** | kulupler: 10154->8050 (-2104); sporcular: 77354->79988 (+2634); sporcu_kulup_tarihce: 67431->65660 (-1771); yaris_sonuclari: 1374295->1382039 (+7744); events: 1417->1434 (+17) |
| **B1** | Ayni (ad, il) ciftleri | **PASS** | 0 satir (0 grup) |
| **B2** | Ayni il+okul rapidfuzz >=92 adaylari | **UYARI** | 32 cift |
| **D1-D9** | Kalan isim anomalileri | **UYARI** | 133 kayit |
| **F1** | il alani (81 il & yabanci/KKTC) | **PASS** | NULL=569, 81-il-disi={'Kıbrıs (KKTC)': 14, 'Skopje': 35} |
| **F9** | Sayac ve tarih sifir-fark kontrolu | **PASS** | fark=0 |
