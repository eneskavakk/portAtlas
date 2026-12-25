<p align="center">
  <img src="frontend/assets/portatlas-logo.png" alt="PortAtlas" width="360">
</p>

<h3 align="center">Fabrika ağı için fiziksel bağlantı kaydı ve OT güvenlik yönetimi</h3>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-0.124-009688?logo=fastapi&logoColor=white">
  <img alt="SQLite" src="https://img.shields.io/badge/SQLite-003B57?logo=sqlite&logoColor=white">
  <img alt="Frontend" src="https://img.shields.io/badge/Frontend-vanilla%20JS-F7DF1E?logo=javascript&logoColor=black">
  <img alt="IEC 62443" src="https://img.shields.io/badge/IEC%2062443-zone%2Fconduit%20%C2%B7%20SL--A%2FSL--T-b91c1c">
  <img alt="Tests" src="https://img.shields.io/badge/tests-154%20Python%20%2B%2015%20Node-2ea44f">
</p>

PortAtlas, bir fabrikadaki endüstriyel cihazların **hangi kabloyla, hangi switch portuna bağlı olduğunu** kayıt altında tutan; bağlantı değişikliklerini, arızaları ve **OT (Operasyonel Teknoloji) güvenlik durumunu** aynı veri modelinde birleştiren bir web uygulamasıdır.

Fikir basit: OT güvenliği, envanteri bilmeden yapılamaz. Hangi PLC'nin hangi portta olduğu, o bağlantıyı kimin ne zaman neden değiştirdiği ve cihazın hangi güvenlik bölgesinde durduğu ayrı Excel dosyalarında değil, tek bir doğrulanabilir kayıtta durur.

> **Durum:** v0.3.0, yerel demo. Gerçek sahada kullanıma hazır bir pilot değildir. Bir IEC 62443 uygunluk aracı da değildir (bkz. [Kapsam sınırları](#kapsam-sınırları)).

---

## İçindekiler

- [OT güvenlik modülü](#ot-güvenlik-modülü)
- [Fiziksel bağlantı ve arıza modülü](#fiziksel-bağlantı-ve-arıza-modülü)
- [Keşif ve mutabakat](#keşif-ve-mutabakat)
- [Ağ topolojisi ve port sağlığı](#ağ-topolojisi-ve-port-sağlığı)
- [DoS tespiti](#dos-tespiti)
- [Güvenlik tasarımı](#güvenlik-tasarımı)
- [Mimari](#mimari)
- [Kurulum](#kurulum)
- [Testler](#testler)
- [Dizin yapısı](#dizin-yapısı)
- [Kaynaklar](#kaynaklar)
- [Kapsam sınırları](#kapsam-sınırları)

---

## OT güvenlik modülü

Modül, **IEC 62443** serisindeki kavramları (SUC, zone, conduit, güvenlik seviyesi vektörü, FR1–FR7) kayıt ve iş akışı olarak modeller. Standart metni kopyalanmaz; kavramlar ürün kararlarına çevrilmiştir.

### Zone ve conduit modeli

| Kavram | PortAtlas'ta karşılığı |
| --- | --- |
| **SUC** (System under Consideration) | Değerlendirilen sistemin sınırı ve sorumlusu |
| **Zone** | Aynı güvenlik ihtiyacını paylaşan varlık grubu. Fiziksel konumdan **türetilmez**; bir cihazın tek bir birincil zone üyeliği vardır |
| **Conduit** | Aynı sistemdeki **iki farklı** zone arasındaki iletişim: yön (tek/çift), protokol ve port, amaç, koruma önlemleri |

Veritabanı bu kuralları kendisi zorlar: bileşik yabancı anahtarlar conduit uçlarının aynı sistemde kalmasını, `CHECK` kısıtı bir conduit'in kendine bağlanmamasını garanti eder.

```mermaid
flowchart LR
  subgraph SUC["SUC: Üretim hattı"]
    Z1["Zone: Saha cihazları<br/>PLC, CNC, robot"]
    Z2["Zone: Kontrol / SCADA"]
    Z3["Zone: Fabrika IT ağı"]
  end
  Z1 -- "conduit: Modbus/TCP<br/>tek yön" --> Z2
  Z2 -- "conduit: OPC UA<br/>çift yön" --> Z3
```

### SL-A ve SL-T: iki ayrı kayıt

| | **SL-A** (Achieved) | **SL-T** (Target) |
| --- | --- | --- |
| Arayüzde | Mevcut değerlendirilen seviye | Hedef güvenlik seviyesi |
| Dayanak | Mevcut durum incelemesi ve kanıt referansı | Risk değerlendirmesi, karar veya gereksinim referansı |
| Kapsam | Zone veya conduit | Zone veya conduit |
| Değer | FR1–FR7 için **yedi ayrı** değer (0–4 veya *belirlenmedi*) | FR1–FR7 için yedi ayrı değer |
| Yetki | Yalnızca IT/OT sorumlusu | Yalnızca IT/OT sorumlusu |

Tasarım kararları:

- **Seviye otomatik atanmaz.** SL-A kontrol sayısından, SL-T cihaz kritikliğinden veya komşu zone'dan türetilmez.
- **Tek bir "genel SL" yoktur.** Ortalama, en düşük değer veya uygunluk yüzdesi üretilmez; vektör olduğu gibi tutulur.
- **`null` ile `0` farklıdır.** "Belirlenmedi" saklanır, sıfır sayılmaz. Bilinmeyen değer güvenli kabul edilmez.
- **Revizyonlu kayıt.** Değişiklik eskiyi güncellemez, yeni revizyon açar. Onay için yedi değer, gerekçe ve kanıt/risk referansı zorunludur.
- **Eskiyen profil işaretlenir.** Zone üyeliği, cihaz kritikliği veya ilgili bağlantı değişirse profil silinmez; **"Gözden geçirme gerekli"** olur ve karşılaştırmaya girmez.
- **Boşluk (gap) analizi.** İki güncel, onaylı profil arasında her FR için `max(0, SL-T − SL-A)` gösterilir. Bu yalnızca sıralı bir seviye farkıdır; risk puanı veya sertifikasyon sonucu değildir.

Boşluk olan FR'den, ilgili SL-T revizyonuna bağlı bir **bulgu** doğrudan açılabilir. Aynı hedef revizyon ve FR için açık bulgu varsa mükerrer kayıt oluşmaz, mevcut aksiyon önerilir.

### Cihaz kritikliği ve PortAtlas-OT-v1 kontrol listesi

Her cihaz için operasyonel kritiklik belirlenir (eksikse `bilinmiyor` kalır, güvenlik seviyesiyle karıştırılmaz) ve sürümlü, sabit sekiz maddelik liste uygulanır:

| Kod | Kontrol |
| --- | --- |
| OT01 | Cihazın operasyonel sorumlusu belirli mi? |
| OT02 | Makine, port ve kablo etiketleri kayıtla tutarlı mı? |
| OT03 | Kullanılmayan portların amacı ve uygunluğu gözden geçirildi mi? |
| OT04 | Uzaktan erişim durumu ve yetkili sorumlusu biliniyor mu? |
| OT05 | Güvenlik bölgesi ve operasyonel kritiklik gözden geçirildi mi? |
| OT06 | Son bağlantı değişikliğinin gerekçesi ve yapan kişisi kayıtlı mı? |
| OT07 | Ayar yedekleme ve geri dönüş sorumluluğu biliniyor mu? |
| OT08 | Cihaza ve ağ dolabına fiziksel erişim kontrolü gözden geçirildi mi? |

Sonuçlar dört ayrı durumdur: **Uygun**, **Uygun değil**, **Bilinmiyor**, **Uygulanamaz**.

- Tamamlanan kontrol **dondurulur**; yeniden kontrol yeni kayıt açar.
- *Uygulanamaz* kararı gerekçe ister ve ayrıca **sorumlu onayı** bekler.
- Bir cihazın portu taşınırsa ilgili maddeler (OT02, OT06) otomatik olarak "yeniden incelenmeli" işaretlenir; zone veya kritiklik değişirse OT05. Diğer sonuçlar korunur.

### Bulgu ve aksiyon yaşam döngüsü

```mermaid
stateDiagram-v2
  [*] --> Açık: Kontrol veya SL boşluğundan bulgu
  Açık --> Planlandı: Sorumlu öncelik, sahip, hedef tarih (gerekçeli)
  Planlandı --> Uygulandı: Teknisyen uygular, kanıt referansı girer
  Uygulandı --> Doğrulandı: Sorumlu doğrular
  Uygulandı --> Planlandı: Gerekçeyle işleme döner
  Doğrulandı --> Kapalı
  Kapalı --> Açık: Sorumlu gerekçeyle yeniden açar
  Açık --> İptal
```

Kurallar kod ve testlerle zorlanır:

- **Görev ayrılığı:** yüksek öncelikli bulguyu uygulayan kişi, aynı bulguyu doğrulayamaz.
- **Kanıt zorunlu:** kanıt referansı olmadan doğrulamaya gönderilemez.
- **Mükerrer ve yanlış kapsam engeli:** aynı kapsamda açık bulgu varken ikincisi açılmaz.
- **Geçmiş korunur:** sorumlu, tarih ve öncelik değişiklikleri OT geçmişinde izlenir; iptal kayıtları silinmez.
- Kapalı ve iptal bulgular "gecikmiş" sayılmaz.

### OT API

Tüm uçlar `/api/ot` altındadır ve `/docs` (OpenAPI) üzerinden denenebilir.

| Uç | İş |
| --- | --- |
| `GET /overview` | Zone/conduit profilleri, açık ve gecikmiş bulgular, bilinmeyen kritiklik, zone atanmamış cihazlar |
| `POST /systems` · `POST/PATCH /zones` · `PUT /zones/{id}/members` | SUC, zone ve üyelik |
| `POST/PATCH /conduits` | Conduit tanımı |
| `POST /levels` | SL-A / SL-T revizyonu (taslak veya onaylı) |
| `PUT /devices/{id}/criticality` · `GET /devices/{id}` | Cihaz güvenlik kaydı |
| `POST/PUT/GET /assessments` · `POST /assessments/{id}/approve-applicability` | Kontrol listesi ve uygulanamaz onayı |
| `POST /findings` · `PATCH /findings/{id}/plan` · `POST /findings/{id}/actions` | Bulgu, plan ve aksiyonlar |
| `GET /history` | OT denetim geçmişi |

Keşif uçları `/api/discovery` altındadır: `GET /overview`, `POST /tokens` · `POST /tokens/{id}/revoke`, `POST /runs` (yalnızca collector token'ı), `GET /items/{id}` · `POST /items/{id}/decision`.

Yeni tablolar `002_ot_security.sql` ve `003_finding_target_links.sql` göçleriyle eklenir. Mevcut cihaz ve bağlantı verileri sıfırlanmaz.

---

## Fiziksel bağlantı ve arıza modülü

OT kayıtlarının dayandığı envanter katmanı:

- Cihaz ekleme, düzenleme ve kullanım dışına alma; konum hiyerarşisi, kablo ve ağ arayüzü.
- **Bağlantı pasaportu:** çoklu arayüzlü cihazlar, 16/24 gibi değişken port sayılı switch'ler için görsel port paneli.
- **Gerekçeli bağlantı işlemleri:** kurma, port taşıma, kablo değişimi, sonlandırma. Her işlem tek bir transaction'dır ve önce/sonra geçmişi tutulur.
- **Ayrı saha doğrulaması:** bağlantıyı yapan ile doğrulayan ayrı kayıtlardır; uyuşmazlık da kaydedilir.
- **Arıza yaşam döngüsü:** açma, atama, müdahale, bekleme, doğrulanmış çözüm ve yeniden açma.
- Dashboard (yerel Chart.js), bağlantı ve arıza CSV raporları, A4 yazdırma/PDF çıktısı.

Bütünlük kuralları SQLite katmanında zorlanır: bir kablo ucu aynı anda yalnızca tek aktif bağlantıya ait olabilir (kısmi unique index), eşzamanlı iki isteğin aynı hedef porta yazması durumunda biri başarılı, diğeri çakışma alır.

---

## Keşif ve mutabakat

Kayıtlar, yönetilebilir switch'lerden okunan verilerle düzenli olarak karşılaştırılır. Amaç elle tutulan envanteri kendini doğrulayan envantere dönüştürmek; bunu yaparken üretim ağını riske atmamaktır.

PortAtlas yalnızca tanımladığınız switch yönetim adreslerini SNMPv3 authPriv ile okur. GET/BULK kullanır. PLC, HMI ve robotlara keşif paketi göndermez, adres aralığı taramaz ve switch ayarlarını değiştirmez.

### Tarama sonuçları

**Keşif → Tarama sonuçları** ekranı en son kaydedilen taramayı açar. Geçmiş listesinden tarih ve çalışma numarasıyla eski bir tarama seçin. Yeni taramalar geldikçe seçili görüntü değişmez. **Son taramayı göster** ile en yeni sonuca geçebilirsiniz.

Her iki rol de uyuşmazlık oluşmayan taramalar dahil tüm kayıtlı görüntüleri inceleyebilir. Tablo, gözlenen port durumunu, uplink işaretini, porttaki tüm MAC adreslerini, varsa IP ve LLDP adını gösterir. Güncel envanter sütunu MAC adresini bugünkü kayıtlarla eşleştirir. Bu sütun zamanla değişebilir. Eksik bilgi çizgiyle gösterilir. Başarısız denemeler gözlem üretmez ve hata bilgisi Otomatik tarama bölümünde kalır.

Geçmiş ve ayrıntılar oturum gerektiren `GET /api/discovery/runs` ve `GET /api/discovery/runs/{run_id}` uçlarından okunur. Geçmişe bakmak switch’e istek göndermez.

### Uygulama içinden otomatik tarama

1. IT/OT sorumlusuyla **Keşif → Otomatik tarama** bölümünü açın. **Hedef ekle** ile etkin bir switch seçin. Mevcut bir hedef için **Düzenle** düğmesini kullanın. Teknisyenler listeyi ve sonuçları okuyabilir.
2. Yönetim adresini, UDP portunu, salt okunur SNMPv3 kullanıcısını, doğrulama ve şifreleme protokollerini girin. İki anahtar da en az 8 karakter olmalıdır. Düzenleme sırasında boş bırakılan anahtar korunur.
3. Port numaralandırmasını, gerekirse köprüden ön panele eşlemeleri (`101=1, 102=2`), atlanacak ad ön eklerini ve uplink portlarını seçin. ARP bilgisi yalnızca switch tablosundan okunur.
4. Kaydedin ve **Şimdi tara** ile deneyin. Zamanlama kapalıyken de tek seferlik deneme yapılabilir. Hata durumunda son başarı ve eski gözlemler korunur. **Sil** hedefi ve anahtarlarını kaldırır, çalışma geçmişi kalır.
5. Otomatik taramayı etkinleştirin. Aralık 1–1440 dakika, varsayılan 15 dakikadır. Sunucu 30 saniyede bir son denemeye göre vadesi gelen hedefleri sırayla işler. Tek Uvicorn süreci kullanın. Açılışta yarım kalan taramalar hata olarak işaretlenir. `PORTATLAS_SCHEDULER=false` zamanlayıcıyı kapatır, elle taramayı engellemez.

Hedef API’si `GET /api/discovery/targets`, `PUT` ve `DELETE /api/discovery/targets/{switch_id}`, `POST /api/discovery/targets/{switch_id}/scan` uçlarını sunar. Güncellemede listeden alınan `version` gönderilir. Yazma işlemleri sorumlu oturumu ve CSRF belirteci ister. İç çalışmalarda kullanılan tek dahili kimlik dışarıdan gözlem gönderemez.

**Anahtarlar ve ağ erişimi.** Sunucu SNMPv3 anahtarlarını Fernet ile şifreler. API yalnızca tanımlı olup olmadıklarını döndürür. Ana anahtar `PORTATLAS_SECRET_KEY` ortam değişkeninden okunur. Değişken yoksa ilk kullanımda `data/secret.key` üretilir. Dosyayı yalnızca servis hesabına açın ve veritabanı yedeğinden ayrı, güvenli bir yerde yedekleyin. Ana anahtar kaybolursa mevcut değerler çözülemez. Tüm proje klasörünü buluta eşitlemek anahtarı ve veritabanını aynı yere kopyalayabilir.

Uygulama içi okumada sunucu switch yönetim ağına erişir ve anahtarları çözebilir. Sunucunun ele geçirilmesi yönetim ağına erişim ve anahtarların açığa çıkması riski taşır. Sunucunun çıkışını ilgili switch adresleri ve SNMP portlarıyla sınırlayın, kaynağı switch ACL’sinde kısıtlayın, HTTPS ve ayrı sorumlu hesapları kullanın. Ağ ayrımı gerekiyorsa hedeflere anahtar girmeden bağımsız collector kullanın. Bu modelde sunucunun switch ağına erişmesi gerekmez.

**Cisco IE-3300 laboratuvarı.** Boş veritabanında önce `python -m scripts.manage create-admin` çalıştırın. `lab/collector.ie3300.example.json` dosyasını `lab/collector.ie3300.json` adıyla kopyalayıp yönetim adresini ve SNMPv3 kullanıcı adını kendi laboratuvarınıza göre ayarlayın. Anahtarları dosyaya yazmayın. Yerel yapılandırma yoksa kurulum örnek adresi kullanır.

`python -m scripts.lab_ie3300` komutu `PA-IE3300-01` switch’ini ve kapalı, anahtarsız tarama hedefini ekler. Mevcut kayıtlar korunur. Demo denemesi için ayrı bir veritabanında `python -m scripts.manage demo` ardından aynı laboratuvar komutu kullanılabilir.

`if_name` ile Te1/1, Te1/2 ve Gi1/3–Gi1/10 sırasıyla 1–10 olur. `Ap` ön eki dahili Ap1/1’i dışarıda tutar. Uplink 10’dur. SNMP için switch ACL’sinde izinli bir kaynak adresi ve yönetim ağına bağlantı gerekir. [Laboratuvar test adımları](lab/IE3300_TARAMA_TESTI.example.md).

**Port açma/kapatma (isteğe bağlı).** Hedef ayarlarında **Port aç/kapat yetkisini etkinleştir** seçilirse IT/OT sorumlusu **Tarama sonuçları** ekranından bir portu kapatabilir veya açabilir. PortAtlas bunu SNMPv3 SET ile `IF-MIB::ifAdminStatus` üzerinden yapar (`shutdown` / `no shutdown`). Bu iş için okuma kullanıcısından ayrı bir SNMPv3 yazma kullanıcısı gerekir. Yazma kullanıcısı aynı doğrulama ve şifreleme protokollerini kullanır ve switch'te yalnızca ifAdminStatus'a yazabilecek şekilde sınırlandırılmalıdır. Kurallar:

- Uplink portları kapatılamaz.
- Gerekçe ve onay zorunludur.
- Her deneme, başarısız olanlar da, `port_admin_actions` tablosuna ve denetim günlüğüne yazılır.
- Sonuç switch'ten tekrar okunarak doğrulanır.
- PortAtlas `write memory` yapmaz; switch yeniden başlatılırsa değişiklik geri alınır.

İlgili uçlar `POST /api/discovery/targets/{switch_id}/ports/{number}/admin` (`{"enabled": false, "reason": "…"}`) ve `GET /api/discovery/targets/{switch_id}/port-actions`. [IE-3300 yazma kullanıcısı kurulumu ve test adımları](lab/IE3300_PORT_KONTROL.example.md).

```mermaid
flowchart LR
  SW["Switch'ler<br/>MAC tablosu, LLDP,<br/>port durumu, ARP"] -- "SNMPv3 salt-okunur" --> COL["Collector<br/>(OT ağında)"]
  SW -- "SNMPv3 salt-okunur" --> APP["PortAtlas sunucusu"]
  APP --> OBS
  COL -- "HTTPS + Bearer token" --> OBS[("Gözlemler<br/>ayrı tablolar")]
  OBS --> REC["Uyuşmazlık kuyruğu"]
  REC -- "gerekçeli karar" --> REG[("Yetkili kayıt")]
```

| Uyuşmazlık | Koşul | Kabul edilirse |
| --- | --- | --- |
| Yer değişmiş | Bağlı arayüzün MAC'i kayıttakinden farklı portta görüldü | Aynı kabloyla port taşıma |
| Kayıtsız bağlantı | Kayıtlı arayüz görüldü, aktif bağlantısı yok | Seçilen kabloyla bağlantı kurma |
| Tanımsız cihaz | Erişim portunda hiçbir kayda ait olmayan MAC | Var olan veya yeni makineye arayüz + bağlantı |
| Kopuk bağlantı | Aktif bağlantının portu kapalı | Bağlantıyı sonlandırma |

Tasarım kararları:

- **Keşif kaydı değiştirmez, öneri üretir.** Kabul veya reddi yalnızca IT/OT sorumlusu verir; gerekçe zorunludur.
- **Kabul, normal iş kurallarından geçer.** Port uygunluğu, kablo kullanımı ve sürüm kontrolleri aynıdır; başarısız kabul hiçbir kaydı yarım değiştirmez. Taşıma, bağlantı geçmişinde kalem numarasıyla görünür ve OT02/OT06'yı yeniden incelemeye düşürür.
- **Niyet alanları insanda kalır.** Varlık kodu, konum, kablo, zone ve kritiklik otomatik yazılmaz. Gözlenen IP ve son görülme yeri pasaportta ayrıca "son görülme (keşif)" olarak gösterilir.
- **Koşul ortadan kalksa da kalem kapanmaz.** Kısa süre takılıp çıkarılan bir cihaz iz bırakır; kalem "artık görülmüyor" olarak işaretlenir.
- **Uplink'ler alarm üretmez.** Collector'da uplink işaretli ya da dörtten fazla MAC görülen portlar tekil cihaz kontrolüne girmez.
- **Boş görüntü reddedilir.** Yanıt vermeyen switch'in boş verisi, açık kalemleri "düzelmiş" gibi gösteremez.
- **Collector kimliği oturumdan ayrıdır.** Token yalnızca gözlem gönderebilir, düz değeri bir kez gösterilir, veritabanında SHA-256 özeti tutulur ve iptal edilebilir.

**Collector'ı çalıştırma** (collector makinesinde):

```bash
python -m pip install -r requirements-collector.txt
cp collector/collector.example.json collector.json   # switch adresleri, SNMPv3 kullanıcıları, uplink portları
export PORTATLAS_COLLECTOR_TOKEN=...                 # Keşif ekranında oluşturulan anahtar
export SW_HAT2_AUTH_KEY=... SW_HAT2_PRIV_KEY=...     # SNMPv3 anahtarları yapılandırmaya yazılmaz
python -m collector.portatlas_collector --config collector.json --dry-run   # önce göndermeden bakın
python -m collector.portatlas_collector --config collector.json             # cron ile periyodik çalıştırılabilir
```

Port numarası varsayılan olarak bridge port numarasıdır; farklı numaralandıran switch'ler için `port_mode: "if_name"` veya `port_map` kullanılır. Gerçek switch olmadan denemek için `--from-file collector/samples/sw-hat2-01.json` hazır bir görüntü gönderir.

---

## Ağ topolojisi ve port sağlığı

**Ağ topolojisi** (`#topology`) ekranında switch kutusundan port paneline, kayıtlı makineden pasaporta, kablo üzerinden port sağlığına geçilir. Düz çizgi, envanterdeki doğrudan bağlantıdır. Kesikli çizgi gözlem katmanını gösterir. Switch kutusundaki sayılar doğrudan bağlı benzersiz makine ve bunların yüksek kritiklik atanan alt kümesidir. Bir makinenin birden fazla arayüzü olabilir. Arama, switch ve görünüm filtresi, ölçekleme ve sürükleyerek kaydırma kullanılabilir. LLDP adı ve uplink işareti birer gözlemdir. Otomatik switchler arası yol doğrulaması yapılmaz.

**Kablo ve port sağlığı** (`#health`) son taramayı ve port başına en yeni 48 gözlemi gösterir. Kaynak ve ölçüm zamanına bakın. Yenile düğmesi kayıtları okur. Switch kapalıyken son başarılı ölçüm güncel durumu garanti etmez. İlk karşılaştırma için aynı kaynaktan ve aynı bağlantıdan iki ölçüm gerekir. Eski collector görüntüleri sayaç olmadan kabul edilir. Yeni collector ile sunucu birlikte güncellenmelidir.

- Δ, bir önceki karşılaştırılabilir ölçüme göre artıştır. Kablo, kaynak, arayüz eşlemesi veya sayaç serisi değiştiğinde yeni seri başlar. Sayaç azaldığında taşma ile sıfırlamayı ayırt etmeye çalışmadan o aralık atlanır.
- Pilot eşikleri [port_health.py](backend/services/port_health.py) içinde tanımlıdır. FCS ve hizalama farklarının toplamı 15 dakikaya ölçeklenir. En az 3 gerçek hata ve 15 dakikada en az 10 hata hızında şüphe, en az 10 gerçek hata ve 15 dakikada en az 100 hata hızında kritik artış gösterilir. Bunlar laboratuvarda ayarlanacak başlangıç değerleridir. Genel giriş hataları toplama ikinci kez eklenmez. Paket atımları ayrı izlenir.
- Yaklaşık FCS ppm değeri, FCS artışının alınan unicast, multicast, broadcast ve FCS artışları toplamına oranının milyonda ifadesidir. Trafik sayaçları eksikse oran boş kalır. Bağlantı değişimi sayısı sadece ardışık taramalarda görülen geçişleri kapsar.
- **Arıza kaydı aç** seçilen ölçümü, portu ve varsa o andaki kabloyu arıza kaydına bağlar. Kayıtlı uç yoksa arıza switch üzerinden açılır. Aynı bağlantıdaki açık sağlık arızası tekrar kullanılır. Üç temiz, trafik gözlenen aralıktan sonra iyileşme notu gösterilebilir. Arızayı teknisyen veya sorumlu doğrular. Bu modüller port durumunu değiştirmez.
- Oturum ile `GET /api/network`, `GET /api/ports/{port_id}/health` ve CSRF korumalı `POST /api/port-health/{observation_id}/incident` kullanılır. 007 göçü mevcut kayıtları silmeden uygulanır.

[Cisco IE-3300 için ayrı switch ayarları ve doğrulama listesi](lab/IE3300_PORT_SAGLIGI_VE_TOPOLOJI.md)

### VLAN görünümü

**Ağ topolojisi → VLAN** (`#topology?view=vlan`) son taramada üyelik bilgisi bulunan portları switch başına gruplar. Renk ve etiketler VLAN numarasını gösterir. Bir VLAN seçildiğinde onun erişim portları ve onu taşıyan ortak trunk görünür. Trunk üzerindeki renkli hatlar tek porttan ayrılır ve aynı uçta birleşir. Filtre seçildiğinde diğer hatlar soluk ve kesikli gösterilir. Dörtten fazla üyeliği olan trunk için seçilen VLAN dahil dört hat çizilir ve tüm üyelikler hedef kartında listelenir. Filtre adres satırına kaydedilir. Kablo bağlantısından port sağlığına, cihaz adından pasaporta geçebilirsiniz.

Fabrika demosunda 11 saha switch’i ve **SW-CORE-01** üzerinde 6 VLAN bulunur. Örnekte her VLAN için `192.168.<VLAN numarası>.0/24` bloğu kullanılır. Bu eşleştirme demo adresleme tercihidir.

| Switch | Örnek VLAN’lar | Saha portu ↔ çekirdek portu |
|---|---|---|
| SW-BOYA-01 | 10 Üretim, 20 Bakım | 15 ↔ 39 |
| SW-MON1-01 | 10 Üretim, 20 Bakım, 30 Otomasyon, 40 Kalite | 23 ↔ 41 |
| SW-LOJ-01 | 20 Bakım, 50 Lojistik | 23 ↔ 38 |
| SW-KK-01 | 40 Kalite, 60 Görüntü işleme | 15 ↔ 37 |

Yeni ağ demoları bu verilerle başlar. Önceden oluşturulmuş varsayılan fabrika demosunda `python -m scripts.seed_vlan --db data/portatlas.db` komutu eksik üyelikleri ekler ve örnek makine IP’lerini envanter ve temsili taramalarda eşleştirir. Tekrar çalıştırmak kayıt eklemez. SNMP hedefi tanımlı switch’ler ve gerçek taramalar kapsam dışıdır.

`POST /api/discovery/runs` için her portta isteğe bağlı `vlan` alanı desteklenir. Örnek bir trunk gözlemi aşağıdadır.

```json
{"number":15,"oper_status":"up","uplink":true,"vlan":{"mode":"trunk","members":[{"id":10,"name":"Üretim","tagged":true},{"id":20,"name":"Bakım","tagged":true}]}}
```

`access` tek bir etiketsiz üyelik, `trunk` bir veya daha fazla üyelik alır. VLAN kimliği 1–4094 aralığındadır. Eksik üyelik bilinmiyor kabul edilir. Bu sürüm dosya veya API ile gelen üyelikleri okur. Yerleşik SNMP tarayıcısı VLAN üyeliklerini otomatik toplamıyor. Harita switch yapılandırmasını değiştirmez.

### Çevrimdışı ağ demosu

Sanal ortam kurulduktan sonra proje dizininde `./run-network-demo.sh` çalıştırın. Her çalıştırma `tmp/` altında yeni bir demo veritabanı oluşturur. Gerçek veritabanını kullanmaz ve otomatik taramayı kapatır. [Topoloji](http://127.0.0.1:8127/#topology) veya [port sağlığı](http://127.0.0.1:8127/#health) ekranını demo hesabıyla açın. Port doluysa `PORTATLAS_PORT=8128 ./run-network-demo.sh` ile farklı bir port seçebilirsiniz.

Yeni demoda 57 makine, 15 switch, 284 port ve 84 kablo bulunur. On dört temsili switch için 24'er tarama, toplam 6.576 port gözlemi oluşturulur. Örnek `PA-IE3300-01` profiline sahte ölçüm eklenmez. Profil yalnızca örnek adres ve kullanıcıyla, anahtarsız ve kapalı açılır. Demo gerçek laboratuvar yapılandırma dosyasını okumaz.

**Kalıcı kullanım** için `./run.sh` ile normal veritabanını açın. `./run-network-demo.sh` her çalıştırmada ayrı dosya oluşturduğu için kalıcı SNMP bilgilerinizi bu demoya kaydetmeyin. Aynı çevrimdışı demoyu yeniden açmak isterseniz ilk çalıştırmada yazdırılan yolu `PORTATLAS_DB` ile verin ve `PORTATLAS_SCHEDULER=false` kullanın.

| Örnek switch | Senaryo |
| --- | --- |
| SW-CORE-01 | 11 kayıtlı fiber uplink ve bağlı switch ekranları |
| SW-HAT1-01, SW-HAT1-02 | FCS artışı, sayaç sıfırlama |
| SW-HAT2-02, SW-HAT3-01 | Hizalama hatası, paket atımları |
| SW-HAT4-01, SW-HAT5-01, SW-HAT5-02 | Aralıklı kopma, iyileşme, eksik FCS |
| SW-MON1-01, SW-MON2-01 | Başka portta gözlenen cihaz, kopuk bağlantı |
| SW-LOJ-01, SW-BOYA-01, SW-KK-01 | Tanımsız cihaz, giriş hataları, hız düşüşü |

1. Topolojide `KBL-0087` arayın. SW-HAT2-01 üzerindeki Port 05 bağlantısına tıklayın.
2. Son ölçümde Δ FCS +139 ve kritik artış uyarısını kontrol edin.
3. **Arıza kaydı aç** ile CNC-014 için oluşturulan kaydı inceleyin. Port sağlığı ekranına döndüğünüzde mevcut arızaya giden bağlantı görünür.

---

## DoS tespiti

**DoS tespiti** (`#dos`) her taramada okunan paket ve bayt sayaçlarından portun ortalama hızını hesaplar. Paket içeriği incelenmez; alarm saldırının kanıtı değildir, IDS yerine geçmez.

| Belirti | Başlangıç eşiği | Önem |
| --- | --- | --- |
| Paket seli (flood) | en az 5.000 paket/sn, portun normalinin 5 katı ve ortalama paket en çok 200 bayt | Kritik, hemen |
| Broadcast fırtınası | porttan gelen en az 1.000 broadcast/sn ve normalin 5 katı | Kritik, hemen |
| Hat doluluğu | port hızının %80'i | Uyarı, iki ölçüm üst üste |
| Olağandışı artış | en az 1.000 paket/sn ve normalin 5 katı | Uyarı, iki ölçüm üst üste |

- Normal, portun aynı bağlantıdaki son 20 normal ölçümünün ortancasıdır; en az 5 ölçüm gerekir. Flood, broadcast ve doluluk için sabit eşikler öğrenme sürerken de geçerlidir. Eşikler [dos.py](backend/services/dos.py) içindedir ve sahada ayarlanmalıdır.
- Cihazdan switch'e giren trafik olası kaynağı, switch'ten cihaza çıkan trafik olası hedefi gösterir.
- Alarmı IT/OT sorumlusu gerekçeyle kapatır: saldırı şüphesi yüksek öncelikli arıza açar, beklenen trafik o bağlantıda görülen seviyeyi kabul eder. Port kendiliğinden kapatılmaz.
- Hızlar iki tarama arasındaki ortalamadır; 10 saniyeden kısa aralık değerlendirilmez. Kısa saldırılar uzun aralıkta kaybolabilir, 1 dakikalık otomatik tarama önerilir.
- Temsili alarmlar için ağ demosu yüklü bir demo veritabanında `python -m scripts.dos_demo --db data/portatlas.db` çalıştırın. Yalnızca demo switch'lerinin ölçümleri değişir; gerçek taraması veya hedefi olan switch atlanır.

### Yapay zekâ yorumu (isteğe bağlı)

**Yapay zekâ ile açıkla** düğmesi alarmı, bu bilgisayarda çalışan bir Ollama modeliyle sade dille açıklar. Ölçümü, yönü ve ilişkili portu kod yazar; model yalnızca olası nedenleri ve kontrol adımlarını yazar. Alarmı yine sayısal kurallar verir.

1. [Ollama](https://ollama.com/download) kurun ve modeli indirin: `ollama pull gemma4:e2b` (4,6 GB)
2. Başka model için `PORTATLAS_LLM_MODEL`, başka adres için `PORTATLAS_LLM_URL` ortam değişkenini ayarlayın.

- Modele alarmın switch, port, cihaz ve hız bilgileri, varsa aynı switch'te ters yönde alarm veren port, portun son iki değişiklik gerekçesi ve cihazın açık arıza başlıkları gider. SNMP bilgileri, adresler ve kullanıcılar gitmez. Varsayılan adres 127.0.0.1'dir; uzak bir adres seçerseniz bu bilgiler o sunucuya gider.
- Modelin kayıt değiştirme, port kapatma veya switch'e erişme yetkisi yoktur.
- Verilen bilgide bulunmayan cihaz kodu veya en az üç haneli sayı içeren cevap reddedilir. Bu denetim her hatayı yakalamaz; yorumu sahada doğrulayın.
- Ollama kapalıysa yalnızca bu düğme hata verir, diğer her şey çalışır.

### PortAtlas'a sor

Sağ alttaki panel; son değişiklikler, bağlantı yeri, kapatılan portlar, arızalar, DoS alarmları, uyuşmazlıklar, boş portlar, taramalar, kablo sağlığı, güvenlik bulguları ve genel durum sorularını yanıtlar.

- Yerel model yalnızca sorunun konusunu seçer. Cihaz, port, kişi ve tarihi kod bulur; cevap doğrudan veritabanından yazılır. Panel nasıl anladığını her cevapta gösterir.
- Hiçbir kaydı değiştirmez ve komut çalıştırmaz. Sorular saklanmaz.
- Ollama kapalıysa soru anahtar sözcüklerle yorumlanır; bazı sorular anlaşılmayabilir.

---

## Güvenlik tasarımı

Bir OT envanter uygulamasının kendisi de saldırı yüzeyidir. Uygulanan önlemler:

| Alan | Uygulama |
| --- | --- |
| **Parola saklama** | scrypt (`n=16384, r=8, p=1`) ve kullanıcı başına rastgele 16 baytlık tuz; düz metin parola saklanmaz |
| **Parola doğrulama** | `hmac.compare_digest` ile sabit süreli karşılaştırma; kullanıcı yoksa sahte hash ile aynı işlem yapılır (kullanıcı adı sızıntısı azaltılır) |
| **Oturum** | Rastgele belirteç; veritabanına yalnızca **SHA-256 özeti** yazılır. Çerez `HttpOnly` + `SameSite=Strict`, 8 saatlik ömür; giriş denemeleri sınırlanır. HTTPS arkasında `PORTATLAS_SECURE_COOKIE=true` |
| **CSRF** | Durum değiştiren isteklerde CSRF belirteci doğrulanır |
| **Yetki** | İki rol (IT/OT sorumlusu, saha teknisyeni). Yetki **backend'de** denetlenir; arayüzde düğmeyi gizlemek tek başına koruma sayılmaz. Pasif kullanıcı girişi reddedilir |
| **Tarayıcı başlıkları** | `Content-Security-Policy` (`default-src 'self'`, `script-src 'self'`, `frame-ancestors 'none'`), `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin` |
| **Önbellek** | Tüm `/api/*` yanıtları `Cache-Control: no-store` |
| **Harici bağımlılık yok** | CDN kullanılmaz; Chart.js 4.6.1 lisansıyla birlikte yerel `vendor/` altındadır. CSP bu yüzden sıkı tutulabilir |
| **Hata yönetimi** | Tek biçimli JSON hata, her isteğe `X-Request-ID`. Veritabanı hataları ayrıntı sızdırmadan günlüğe yazılır |
| **Eşzamanlılık** | Kayıtlarda sürüm numarası (optimistic locking); eski sürümle yazma reddedilir. Tekrar eden istekler için idempotency anahtarı |
| **SQL** | Parametreli sorgular; dinamik parça yalnızca sabit tablo/sütun adlarından gelir |
| **Denetim izi** | Bağlantı, SL, kontrol ve bulgu değişiklikleri kimin/ne zaman/neden bilgisiyle saklanır, üzerine yazılmaz |

Demo hesapları yalnızca yerel, temsili veri içindir. **Gerçek ortamda varsayılan parolayı kullanmayın**; `python -m scripts.manage create-admin` ile kendi yöneticinizi oluşturun.

---

## Mimari

```mermaid
flowchart TB
  UI["Tarayıcı<br/>HTML + CSS + vanilla JS (ES modules)<br/>TR / EN, yerel Chart.js"]
  API["FastAPI<br/>routes.py · ot_routes.py"]
  SVC["Servis katmanı<br/>connections · queries · ot"]
  DB[("SQLite<br/>numaralı SQL göçleri")]
  UI -- "JSON + CSRF" --> API
  API --> SVC --> DB
```

- **Backend:** Python, FastAPI, Pydantic v2, standart `sqlite3`. ORM yoktur; iş kuralları servis katmanında, bütünlük kısıtları SQL'dedir.
- **Frontend:** Derleme adımı ve framework yoktur. ES modülleri, hash tabanlı yönlendirme.
- **Veritabanı:** Tek SQLite dosyası. Açılışta bekleyen göçler (`backend/db/migrations/001–010`) otomatik çalışır.
- **Dil:** Arayüz Türkçe ve İngilizcedir (TR/EN anahtarı). Kullanıcının girdiği cihaz/zone adları ve kanıt kayıtları çevrilmez.

---

## Kurulum

Python 3.11+ gerekir. Node veya frontend derlemesi gerekmez.

### Çift tıklayarak başlatma

Windows’ta [PortAtlas.bat](PortAtlas.bat), macOS’te [PortAtlas.command](PortAtlas.command) dosyasına çift tıklayın. Dosyayı proje klasöründe tutun. İlk açılışta sanal ortam hazırlanır ve gerekli paketler yüklenir. Bu adım için internet bağlantısı gerekebilir.

Varsayılan `data/portatlas.db` yoksa ilk açılışta VLAN’lı fabrika demosu oluşturulur. Sonraki açılışlarda kayıtlarınız korunur. `PORTATLAS_DB` ile özel bir yol seçtiğinizde örnek veri eklenmez.

Sunucu hazır olduğunda [PortAtlas](http://127.0.0.1:8000/) tarayıcıda açılır. Tekrar çift tıklarsanız çalışan uygulama açılır. Kullanım sırasında terminal penceresini açık tutun. Durdurmak için pencerede **Ctrl+C** tuşlarına basın.

### Elle kurulum

```bash
git clone https://github.com/eneskavakk/portAtlas.git
cd portAtlas

python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt

python -m scripts.manage demo        # temsili veriyle başla
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Uygulama: <http://127.0.0.1:8000> · API: <http://127.0.0.1:8000/docs>

Sonraki açılışlarda `./run.sh` yeterlidir.

| Hesap | Rol | Parola |
| --- | --- | --- |
| `admin` | IT/OT sorumlusu | `PortAtlas2026!` |
| `teknisyen` | Saha teknisyeni | `PortAtlas2026!` |

Bu hesaplar demo kurulumu sırasında oluşturulur.

**Demo olmadan kurulum:**

```bash
python -m scripts.manage init
python -m scripts.manage create-admin
```

**OT örnek verisi** (temsili 1 SUC, 3 zone, 1 conduit; seviye veya kanıt uydurmaz):

```bash
python -m scripts.manage ot-demo
```

**Keşif örnek verisi** (örnek switch görüntüsünü işler, uyuşmazlık kuyruğunu doldurur; yetkili kayıtları değiştirmez):

```bash
python -m scripts.manage discovery-demo
```

**Yapılandırma**

| Değişken | Varsayılan | Anlamı |
| --- | --- | --- |
| `PORTATLAS_DB` | `data/portatlas.db` | Veritabanı dosyası |
| `PORTATLAS_SECRET_KEY` | `data/secret.key` | Fernet biçiminde ana anahtar |
| `PORTATLAS_SCHEDULER` | `true` | Otomatik switch taramasını çalıştırır |
| `PORTATLAS_SECURE_COOKIE` | `false` | HTTPS arkasında `true` yapın |
| `PORTATLAS_LLM_MODEL` | `gemma4:e2b` | Alarm yorumunda kullanılacak Ollama modeli |
| `PORTATLAS_LLM_URL` | `http://127.0.0.1:11434` | Ollama adresi |
| `PORTATLAS_PORT` | `8000` | Yerel başlatıcıların kullanacağı port |

**Yedek:** `python -m scripts.manage backup --output yedek.db` (hedef yeni dosya olmalı; mevcut dosyanın üzerine yazmaz, yedeğin bütünlüğünü kontrol eder).

### Önerilen ilk gezinti

1. `admin` ile girin ve menüden **OT güvenlik → Zone'lar**'a gidin.
2. Bir sistem kapsamı, ardından zone'lar ve aralarında bir conduit oluşturun; cihazları zone'lara atayın.
3. Bir zone için SL-T (hedef) ve SL-A (mevcut) revizyonu girip onaylayın; FR farkını görün ve farktan bulgu açın.
4. Aramada `CNC-014`'ü bulun, pasaportu açıp bir bağlantıyı başka porta taşıyın. Cihazın OT kontrol maddelerinin (OT02/OT06) nasıl "yeniden incelenmeli" olduğuna bakın.
5. `teknisyen` ile girip bulgu aksiyonunu kanıtla kaydedin; `admin` ile doğrulayın.

---

## Testler

```bash
python -m pytest -q                              # çekirdek, OT, keşif ve tarama
node --test tests/frontend_i18n.test.mjs         # TR/EN çeviri tutarlılığı
```

Testler her seferinde yeni geçici SQLite veritabanı kullanır. OT testleri şunları doğrular:

- zone üyeliğinin konumdan bağımsızlığı ve tekilliği; farklı sistemler arası conduit engeli
- SL-A/SL-T bağımsızlığı, FR farkı, yedi değer ve dayanak zorunluluğu, `null` ile `0` ayrımı
- seviye revizyonları ve eski sürümle çakışma; üyelik veya port değişiminde profilin eskimesi
- eksik/bilinmeyen/uygulanamaz kontrol sonuçları; tamamlanmış kontrolün değiştirilememesi
- mükerrer ve yanlış kapsamlı bulgu engeli; kanıt zorunluluğu; **yüksek öncelikte farklı doğrulayıcı kuralı**
- eski veritabanının veri kaybı olmadan yükseltilmesi

Keşif testleri şunları doğrular: gözlem alımının kayıtları değiştirmemesi; dört uyuşmazlık türü; uplink portunun alarm üretmemesi; tekrar eden taramada mükerrer kalem açılmaması; boş ve kısmi görüntünün kalemleri temizlememesi; token güvenliği ve iptali; teknisyen yetki sınırı; kabulün bağlantı kurallarından geçmesi ve başarısız kabulün hiçbir şeyi değiştirmemesi; collector'ın SNMP tablolarını ayrıştırması.

Ek olarak gerçek API cevaplarından 12 OT görünümünün HTML üretimi ve role göre düğme görünürlüğü Node ile doğrulanır. Bu, tarayıcıda görsel/etkileşim kabulü yerine geçmez.

---

## Dizin yapısı

```
backend/
  api/            routes.py (çekirdek), ot_routes.py (OT), discovery_routes.py (keşif), dos_routes.py (DoS), assistant_routes.py (sohbet)
  services/       connections.py, queries.py, ot.py, discovery.py, scanner.py, scan_targets.py, dos.py, advisor.py, assistant.py
  db/             database.py, migrations/001–010 (SQL)
  schemas.py, ot_schemas.py, discovery_schemas.py, security.py, errors.py, main.py
collector/        portatlas_collector.py (SNMPv3 collector), örnek yapılandırma ve görüntü
frontend/
  index.html
  js/             app.js, ot.js, discovery.js, api.js, ui.js, i18n.js, translations.js
  css/            tokens.css, app.css, ot.css, discovery.css
  vendor/         Chart.js 4.6.1 (lisansıyla)
scripts/          manage.py (init, demo, ot-demo, discovery-demo, create-admin, backup), seed_ot.py
tests/            test_core.py, test_ot.py, test_discovery.py, Node testleri
```

---

## Kaynaklar

Kavramsal kaynaklar: [IEC 62443-3-2](https://webstore.iec.ch/en/publication/30727), [ISA 62443-3-3 önizlemesi](https://www.isa.org/getmedia/d73509e9-b626-4709-a406-be6fc7616b79/ISA-62443-3-3_Preview.pdf), [Cisco IEC 62443 açıklaması](https://www.cisco.com/c/en/us/td/docs/solutions/Verticals/IoT_Security_Lab/IEC62443_WP.html).

---

## Kapsam sınırları

Bu proje dürüst olmayı hedefler; yapmadıkları:

- **Standart uygunluğu kararı vermez.** SL değerlerini insan girer ve onaylar. Uygulama sertifikasyon sonucu veya uyum yüzdesi üretmez.
- **Otomatik risk → SL üretimi yoktur.**
- **Uç cihazlara ağ taraması, firewall kuralı uygulama veya cihaz yapılandırması yoktur.** Keşif yalnızca switch'lerden salt-okunur veri okur. Switch'e tek yazma işlemi, açıkça etkinleştirilmiş hedeflerde ayrı kullanıcıyla yapılan port açma/kapatmadır. Conduit kaydı gerçek bir bağlantı veya uygulanmış kural iddiası değildir.
- **Keşif, switch’in sunduğu tablo verileriyle sınırlıdır.** Otomatik testler SNMP yanıtlarını taklit eder. Gerçek cihazlarda erişim izinleri ve port eşlemeleri ayrıca doğrulanmalıdır. Seri konsol üzerinden zamanlanmış tarama yoktur. MAC tablosunun yaşlanması tek başına kalem açmaz.
- SL-C (ürün kapasitesi) tutulmaz.
- Henüz yok: kontrollü toplu CSV aktarımı, dosya/fotoğraf kanıtı yükleme, kontrol şablonu düzenleme, gelişmiş kullanıcı yönetimi, parola yenileme, risk kayıtları ve kanıt matrisi.
- Yeni OT ekranlarının tarayıcı görsel kabulü ve gerçek saha pilotu yapılmamıştır.
