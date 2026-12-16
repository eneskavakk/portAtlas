# PortAtlas · Cisco IE-3300 port kontrolü kurulumu ve testi

Tarih __________  Uygulayan __________  Switch **PA-IE3300-01**  Test portu **Gi1/3**

Bu rehber, PortAtlas'ın switch portunu `shutdown` / `no shutdown` yapabilmesi için switch'te **ayrı ve dar yetkili** bir SNMPv3 yazma kullanıcısı tanımlar. Okuma kullanıcısı (`portatlas-ro`) değişmez.

Adresler örnektir. Yalnızca ayrılmış laboratuvar ağında uygula. Anahtarları bu dosyaya, test notlarına veya ekran görüntüsüne yazma.

## Nasıl çalışır

PortAtlas portu kapatmak için `IF-MIB::ifAdminStatus` (`1.3.6.1.2.1.2.2.1.7.<ifIndex>`) değerini `2` (down) yapar, açmak için `1` (up) yapar. CLI karşılığı `shutdown` / `no shutdown`'dır. Ardından aynı nesneyi ve `ifOperStatus`'u tekrar okuyarak sonucu doğrular.

- Yazma kullanıcısı yalnızca `ifAdminStatus` nesnesine yazabilir. VLAN, IP, parola gibi başka hiçbir ayarı değiştiremez.
- PortAtlas **uplink portlarını kapatmaz**. Bu ayar Keşif'teki hedef ayarlarındaki "Uplink portları" alanından gelir; laboratuvarda bu port 10'dur (Gi1/10). Uplink kapatılırsa switch'in yönetim bağlantısı kesilir.
- PortAtlas `write memory` **yapmaz**. Değişiklik yalnızca running-config'te kalır. Switch yeniden başlarsa port startup-config'teki durumuna döner. Birisi switch'te `write memory` çalıştırırsa kapatma kalıcı olur.
- Yazma kullanıcısı, okuma kullanıcısıyla **aynı doğrulama ve şifreleme protokollerini** kullanmalıdır (laboratuvarda SHA ve AES128). PortAtlas protokolleri hedeften tek ayar olarak alır.

## 1. Mevcut SNMP ayarını incele

PuTTY'de kendi COM portunu kullanarak 9600 8N1 ile bağlan ve `enable` ile yönetici moduna geç. Aşağıdaki sorgular hiçbir şeyi değiştirmez:

```text
show running-config | include snmp-server|access-list
show snmp group
show snmp user
show snmp view
```

- [ ] `portatlas-ro` kullanıcısının bağlı olduğu grubun adını yaz: __________
- [ ] Bu gruba bağlı erişim listesinin (ACL) adını veya numarasını yaz. `show snmp group` çıktısında `access-list:` satırında görünür: __________
  ACL yoksa adım 2'deki örnek ACL'yi kullan.
- [ ] `show snmp view` çıktısında `PA-RW-READ` ve `PA-RW-WRITE` adlarının **kullanılmadığını** doğrula. Kullanılıyorsa aşağıdaki adları değiştir.

## 2. Yazma kullanıcısını tanımla

Önce mevcut yapılandırmanın yedeğini al. Bu komut sadece bir kopya oluşturur:

```text
copy running-config flash:pre-portatlas-rw.cfg
```

Sonra yapılandırma moduna geç. `<…>` ile gösterilen yerleri kendi değerlerinle değiştir:

```text
configure terminal

! ifIndex numaraları yeniden başlatmadan sonra değişmesin
snmp-server ifindex persist

! Okuma görünümü: yalnızca portu bulmak ve doğrulamak için gereken tablolar
snmp-server view PA-RW-READ 1.3.6.1.2.1.31.1.1.1.1 included
snmp-server view PA-RW-READ 1.3.6.1.2.1.17.1.4.1.2 included
snmp-server view PA-RW-READ 1.3.6.1.2.1.2.2.1.7 included
snmp-server view PA-RW-READ 1.3.6.1.2.1.2.2.1.8 included

! Yazma görünümü: yalnızca ifAdminStatus
snmp-server view PA-RW-WRITE 1.3.6.1.2.1.2.2.1.7 included

! Yalnızca PortAtlas sunucusunun adresi yazabilsin (mevcut ACL'n varsa onun adını kullan)
ip access-list standard PA-SNMP-RW
 permit host <PORTATLAS_SUNUCU_IP>
 deny any log
 exit

! authPriv grup: şifrelemesiz veya doğrulamasız erişim kabul edilmez
snmp-server group PA-RW v3 priv read PA-RW-READ write PA-RW-WRITE access PA-SNMP-RW

! Kullanıcı: anahtarlar en az 8 karakter olmalı ve okuma kullanıcısının anahtarlarından farklı olmalı
snmp-server user portatlas-rw PA-RW v3 auth sha <YAZMA_AUTH_ANAHTARI> priv aes 128 <YAZMA_PRIV_ANAHTARI>

end
```

Notlar:

- Laboratuvarda PortAtlas sunucusu yönetim bilgisayarının kendisidir. Bu durumda `<PORTATLAS_SUNUCU_IP>` değeri `192.0.2.10` olur.
- `snmp-server user` satırı running-config'te görünmez. Anahtarlar switch'te özet olarak saklanır. Komutu yazarken ekran paylaşımı veya kayıt yapma.
- Okuma kullanıcısı SHA256 kullanıyorsa `auth sha` yerine IOS-XE sürümünün desteklediği SHA-256 seçeneğini yaz (çoğu sürümde `auth sha-2 256`; `snmp-server user portatlas-rw PA-RW v3 auth ?` ile kontrol et). İki kullanıcının protokolleri aynı olmalıdır.

Doğrula:

```text
show snmp user portatlas-rw
show snmp group PA-RW
show snmp view
```

- [ ] `show snmp user portatlas-rw` çıktısında `Authentication Protocol: SHA`, `Privacy Protocol: AES128` ve `Group-name: PA-RW` görünüyor.
- [ ] `show snmp group` çıktısında `PA-RW` grubunun `readview` değeri `PA-RW-READ`, `writeview` değeri `PA-RW-WRITE`.
- [ ] Test portunun ifIndex değerini öğren ve not et: `show snmp mib ifmib ifindex GigabitEthernet1/3` → __________

Bu aşamada **`write memory` yapma**. İlk test başarılı olunca adım 6'da kaydedeceksin. Test başarısız olursa yeniden başlatma bu ayarları zaten geri alır.

## 3. PortAtlas'ta port kontrolünü aç

- [ ] [Keşif ekranını](http://127.0.0.1:8000/#discovery) IT/OT sorumlusu hesabıyla aç. **Otomatik tarama → PA-IE3300-01 → Düzenle**.
- [ ] Mevcut okuma ayarlarına dokunma. Anahtar alanlarını boş bırak, böylece kayıtlı anahtarlar korunur.
- [ ] Formun altındaki alanları doldur:

| Alan | Değer |
| --- | --- |
| Port aç/kapat yetkisini etkinleştir | İşaretli |
| SNMPv3 yazma kullanıcısı | portatlas-rw |
| Yazma kimlik doğrulama anahtarı | Adım 2'deki `<YAZMA_AUTH_ANAHTARI>` |
| Yazma şifreleme anahtarı | Adım 2'deki `<YAZMA_PRIV_ANAHTARI>` |
| Uplink portları | 10 olarak kaldığını kontrol et |

- [ ] **Kaydet**. Satırda "Port kontrolü açık" yazmalı. Düzenle'yi tekrar açtığında yazma anahtarları görünmemeli, yalnızca tanımlı oldukları belirtilmeli.
- [ ] **Şimdi tara** ile bir tarama yap. Okuma kullanıcısının hâlâ çalıştığını doğrular.

## 4. Kapatma ve açma testi

Gi1/3'e **önemsiz bir test bilgisayarı** bağla. Üretim cihazı kullanma.

- [ ] PuTTY'de `show interfaces GigabitEthernet1/3 status` çıktısında durum `connected`.
- [ ] PortAtlas'ta **Tarama sonuçları** ekranında son taramayı aç. Port kontrolü sütununda Gi1/3 için **Kapat** düğmesi var. Gi1/10 (uplink) satırında Kapat düğmesi **olmamalı**.
- [ ] Gi1/3 → **Kapat**. Gerekçe yaz, onay kutusunu işaretle, **Kaydet**.

**Beklenen sonuç:**

- PortAtlas "Port kapatıldı. Bağlantı durumu: Bağlantı yok" bildirimini gösterir.
- PuTTY'de `show interfaces GigabitEthernet1/3 status` çıktısında durum `disabled` olur.
- `show logging | include 1/3` çıktısında `changed state to administratively down` satırı görünür.
- `show running-config interface GigabitEthernet1/3` çıktısında `shutdown` satırı görünür.
- Test bilgisayarı ağ bağlantısını kaybeder.

- [ ] Sayfayı yenile. Gi1/3 satırında "PortAtlas'tan kapatıldı · <ad> · <saat>" notu ve **Aç** düğmesi görünür.
- [ ] Gi1/3 → **Aç**, gerekçe yaz, onayla. PuTTY'de durum yeniden `connected` olmalı.
- [ ] **Şimdi tara** ile yeni tarama al. Gi1/3 yeniden "Bağlı" görünmeli.

## 5. Hata durumlarını kontrol et

- [ ] **Uplink koruması:** Gi1/10 için Kapat düğmesi görünmemeli. Sunucu da bu isteği "Uplink portları PortAtlas'tan kapatılamaz" mesajıyla reddeder (otomatik testte doğrulandı).
- [ ] **Teknisyen:** `teknisyen` hesabıyla Tarama sonuçları ekranında port kontrolü sütunu görünmemeli.
- [ ] **İsteğe bağlı, yanlış anahtar:** Düzenle'de yazma kimlik doğrulama anahtarına bilerek yanlış bir değer gir. Kapatma denemesi "Switch'ten SNMPv3 yanıtı alınamadı…" hatası vermeli ve port **değişmemeli**. Sonra doğru anahtarı yeniden gir.

Hata varsa:

| PortAtlas mesajı | Muhtemel neden |
| --- | --- |
| Switch'ten SNMPv3 yanıtı alınamadı | Yanlış kullanıcı adı veya anahtar, protokol uyuşmazlığı, ACL sunucu adresine izin vermiyor, UDP 161 kapalı |
| Switch yazma isteğini reddetti | `PA-RW-WRITE` görünümü ifAdminStatus'u kapsamıyor veya grup `write` görünümü atanmamış |
| Port switch arayüzleriyle eşleştirilemedi | `PA-RW-READ` görünümünde ifName veya dot1dBasePortIfIndex eksik, port numaralandırma ayarı yanlış |
| Switch komutu kabul etti ancak port durumu beklenen değere geçmedi | Port err-disabled veya başka bir mekanizmanın denetiminde. `show interfaces status err-disabled` çıktısına bak |

Reddedilen istekleri switch'te `show snmp` sayaçlarında (`Illegal operation for community name supplied`, `Unknown user names`, `Wrong digests`) görebilirsin.

## 6. Kalıcı yap veya geri al

**Test başarılıysa** SNMP ayarlarını kaydet. Önce bütün test portlarının açık olduğunu doğrula, yoksa kapalı port da kaydedilir:

```text
show interfaces status | include disabled
write memory
```

**Geri almak için:**

```text
configure terminal
no snmp-server user portatlas-rw PA-RW v3
no snmp-server group PA-RW v3 priv
no snmp-server view PA-RW-WRITE
no snmp-server view PA-RW-READ
no ip access-list standard PA-SNMP-RW
end
```

Daha sonra PortAtlas'ta Düzenle ekranında "Port aç/kapat yetkisini etkinleştir" işaretini kaldır ve kaydet.

## Sonuç

| Kontrol | Geçti / Kaldı / Atlandı | Saat veya not |
| --- | --- | --- |
| Yazma kullanıcısı ve görünümler tanımlandı | | |
| PortAtlas'ta port kontrolü kaydedildi | | |
| Gi1/3 kapatıldı ve switch'te `disabled` görüldü | | |
| Gi1/3 açıldı ve `connected` görüldü | | |
| Uplink Gi1/10 için kapatma yok | | |
| Teknisyende port kontrolü görünmüyor | | |
| Yanlış anahtarla değişiklik yapılmadı | | |
