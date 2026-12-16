# PortAtlas · Cisco IE-3300 tarama testi

Tarih __________  Uygulayan __________  Switch **PA-IE3300-01**  İlk başarılı çalışma no. __________

Adresler örnektir. Switch ve bilgisayar için kendi laboratuvarına ait adresleri kullan. Bu senaryoyu ayrılmış laboratuvar ağında uygula. Üretimde kullanılan kabloları sökme. Parolaları veya SNMP anahtarlarını test notlarına yazma.

## 1. Ön koşulları kontrol et

- [ ] PuTTY’de kendi COM portun, 9600 baud, 8 bit, parite yok, 1 dur biti, akış kontrolü yok ayarlarıyla oturum aç.
- [ ] Yönetici komut satırında aşağıdaki salt okunur sorguları çalıştır.

```text
show ip interface brief
show snmp user
```

Vlan1 adresi `192.0.2.2` olmalı. SNMP kullanıcısının `portatlas-ro`, doğrulamanın SHA, şifrelemenin AES128 olduğunu kontrol et. Komut anahtarları göstermez. Kullanıcı yoksa veya iki SNMP anahtarını bilmiyorsan canlı testten önce bu eksikliği gider. Konsol giriş parolasını SNMP anahtarı olarak deneme. Anahtarsız hata testini yine yapabilirsin.

## 2. Anahtarsız denemeyi kontrol et

- [ ] [Keşif ekranını](http://127.0.0.1:8000/#discovery) bir PortAtlas IT/OT sorumlusu hesabıyla aç. Otomatik tarama bölümünde yalnızca PA-IE3300-01 olmalı.
- [ ] Anahtarlar henüz girilmediyse **Şimdi tara** düğmesine bas. Kayıtlı anahtarları bu test için değiştirme.

**Beklenen sonuç** — İki SNMPv3 anahtarını girmeni isteyen bir mesaj görünür. Son deneme güncellenir. Yeni bir gözlem oluşmaz.

## 3. Yönetim bağlantısını kur

- [ ] Bilgisayarın kablolu Ethernet kartını switch’in Gi1/10 portuna bağla. Konsol kablosu bağlı kalabilir.
- [ ] Windows’ta Win+R ile `ncpa.cpl` aç. Kablolu Ethernet bağdaştırıcısının özelliklerinde IPv4 ayarlarını aç. Önce mevcut ayarları not et.
- [ ] Laboratuvarda bu adresin başka bir cihaza atanmadığını doğrula. Kablolu karta `192.0.2.10`, maske `255.255.255.0` gir. Ağ geçidi ve DNS boş kalsın. Wi-Fi ayarlarını değiştirme.
- [ ] PuTTY’de `show interfaces status` çıktısında Gi1/10 için `connected` gör. Windows’ta `ipconfig` ile kablolu kartın adresini doğrula.

## 4. Elle tarama yap

**Keşif → Otomatik tarama → Düzenle** ekranındaki değerleri kontrol et.

| Alan | Test değeri |
| --- | --- |
| Yönetim adresi ve SNMP portu | 192.0.2.2 ve 161 |
| Kullanıcı | portatlas-ro |
| Kimlik doğrulama ve şifreleme | SHA ve AES128 |
| İki anahtar | Switch’te tanımlanmış ilgili SNMPv3 anahtarları |
| Port numaralandırma | Arayüz adındaki son sayı |
| Port eşleme | Boş |
| Atlanacak arayüz ön ekleri | Ap |
| Uplink portları | 10 |
| ARP tablosunu oku | İşaretli |
| Otomatik taramayı etkinleştir | İlk denemede işaretsiz |

- [ ] **Kaydet** ve ardından **Şimdi tara** düğmesine bas.
- [ ] Durum **Başarılı** olmalı. Son deneme ve son başarı saatlerini kaydet. **Switch gözlemleri** bölümünde kaynak SNMP, port sayısı 10 olmalı. MAC sayısı değişebilir.
- [ ] Yeniden **Düzenle** aç. Anahtarlar görünmemeli, tanımlı oldukları belirtilmeli. Değişiklik yapmadan kapat.

**Hata varsa** — Gi1/10 bağlantısını, bilgisayarın kaynak IP’sini, switch üzerindeki kullanıcıyı, iki anahtarı ve UDP 161 erişim iznini kontrol et. Port sayısı yanlışsa Ap ön ekini ve port numaralandırmasını kontrol et. Başarılı okuma olmadan sonraki sonuçları doğrulanmış sayma.

## 5. Yeni cihaz gözlemini doğrula

- [ ] Yönetim bilgisayarı Gi1/10’da kalsın. Boş Gi1/3’e envanterde olmayan ikinci bir test bilgisayarı bağla. Normal ağ trafiği oluşmasını bekle.
- [ ] PuTTY’de `show mac address-table dynamic interface Gi1/3` ile test bilgisayarının MAC adresinin öğrenildiğini doğrula.
- [ ] **Şimdi tara** ile tekrar oku. **Açık kalemler** içinde port 03 ve test MAC’i için **Tanımsız cihaz** önerisini ara. Öneriyi kabul etme.
- [ ] Aynı koşulda bir kez daha tara. Aynı MAC ve port için ikinci açık kalem oluşmamalı. Cihaz envanterinde hâlâ tek switch olmalı.

Gi1/10 uplink olduğu için oradaki yönetim bilgisayarından tanımsız cihaz uyarısı beklenmez. İkinci test cihazın yoksa bu adımı atlandı olarak işaretle.

## 6. Zamanlayıcıyı doğrula

- [ ] **Düzenle** ile aralığı 1 dakika yap, otomatik taramayı etkinleştir ve kaydet. Tanımlı anahtar alanlarını boş bırak.
- [ ] **Şimdi tara** düğmesine basmadan son denemeden itibaren yaklaşık 90 saniye bekle. Sayfayı yenile. Son deneme ve son başarı saatleri ilerlemeli. Tarama sürüyorsa bitince yeniden kontrol et.

## 7. Hata ve geri dönüşü doğrula

- [ ] Zamanlamayı kapat. Son başarılı gözlem saatini kaydet. Yalnızca laboratuvar bilgisayarının Gi1/10 kablosunu çıkar, konsol kablosunu bağlı bırak.
- [ ] **Şimdi tara** düğmesine bas. Hata görünmeli, son başarı ve son gözlem saati değişmemeli. Açık öneriler korunmalı.
- [ ] Gi1/10’u geri tak. Port `connected` olunca tekrar tara. Durum Başarılı olmalı ve önceki hata kaybolmalı.

## 8. Testi bitir

- [ ] İkinci test cihazını ayır. Switch MAC kaydını kaldırdıktan sonra tekrar tara. Açık öneri geçmişte kalabilir ve artık görülmediği işaretlenir. Yalnızca test için açtığın öneriyi gerekçeyle reddedebilirsin.
- [ ] Aralığı 15 dakikaya döndür. Sürekli izleme yapmayacaksan otomatik taramayı kapalı bırak. Bilgisayarı normal ağına döndürürken önceki Ethernet ayarlarını geri yükle.
- [ ] PuTTY’de `exit` ile çıkış yap. Test sonucunu ve varsa hata metnini aşağıya yaz.

| Kontrol | Geçti / Kaldı / Atlandı | Saat veya not |
| --- | --- | --- |
| Anahtarsız deneme | | |
| Elle tarama ve 10 port | | |
| Tanımsız cihaz ve tekrar kontrolü | | |
| Zamanlanmış tarama | | |
| Bağlantı kaybı ve geri dönüş | | |
