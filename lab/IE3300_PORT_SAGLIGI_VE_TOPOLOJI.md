# Cisco IE-3300 • Kablo ve port sağlığı ile ağ topolojisi

**Switch kapalıyken** PortAtlas kayıtlı kablo yollarını gösterir. Daha önce alınmış bir tarama varsa kaynak ve tarih, switch kutusunda görünür. Yenile düğmesi veritabanını tekrar okur. Örnek verilerle denemek için [çevrimdışı demo](../README.md#çevrimdışı-ağ-demosu) bölümünü kullan.

**Switch açıldığında** iki modül de aynı salt okunur SNMPv3 taramasını kullanır. Mevcut tarama hesabı gereken sayaçları okuyabiliyorsa switch üzerinde değişiklik gerekmez. Yazma hesabı, port kontrolü, SNMP trap, sayaç sıfırlama veya yeniden başlatma gerekmez.

Bu rehberdeki adresler örnektir. Projedeki [laboratuvar profili](collector.ie3300.example.json) esas alınmıştır. Gerçek switch, IOS XE sürümü ve MIB desteği henüz doğrulanmadı.

## 1. Önce mevcut kurulumu kontrol et

Yetkili laboratuvar oturumunda aşağıdaki salt okunur kontrolleri yap.

```text
show version
show ip interface brief
show interfaces status
show snmp user
show snmp group
show snmp view
show access-lists
show interfaces counters errors
show lldp neighbors
```

- PortAtlas sunucusu veya bağımsız collector, switch yönetim adresine UDP 161 üzerinden erişebilmeli. ACL'ye sadece gerçekten tarama yapan bilgisayarın kaynak IP'sini ekle. Konsol kablosu tek başına SNMP bağlantısı sağlamaz.
- `portatlas-ro` hesabının grubunu, grubun okuma görünümünü ve erişim listesini bul. Yazma görünümü gerekmiyor. Mevcut hesabı kullanabiliyorsan önce 4. adımdaki iki ölçümü dene.
- Kayıtlı makine–kablo–port yolları için LLDP gerekmez. LLDP zaten çalışıyorsa komşu adı ek bilgi olarak gösterilir. PortAtlas adı tek başına doğrulanmış bir switchler arası bağlantıya dönüştürmez. LLDP'yi açmak tüm ağda duyuru davranışını değiştirebilir. Bu örnek LLDP ayarlarını değiştirmez.
- `show interfaces counters errors` desteklenmezse örneğin `show interfaces Gi1/3` ile giriş, CRC ve çıkış hatalarına bak. Anahtarları ve yapılandırma çıktılarını repoya koyma.

## 2. Mevcut hesapla keşif çalışıyor ancak sayaçlar eksikse

Önce mevcut grubun gerçek okuma görünümünü belirle. Görünüm bu dalları zaten içeriyorsa ekleme yapma. Gerekirse yalnızca bu uygulamaya özel okuma görünümüne eksik satırları ekle. Paylaşılan görünümü genişletmek yerine 3. adımdaki ayrı hesap seçeneğini değerlendir.

Aşağıdaki örnekte `PA-HEALTH-RO` bir **görünüm adıdır**. Mevcut grupta başka bir görünüm varsa örnekteki adı o görünümle değiştir. Sadece yeni bir görünüm oluşturmak mevcut gruba hak vermez. Komutlar IOS XE sürümüne göre farklılık gösterebilir. Konsolda `?` ile doğrula.

```text
configure terminal
snmp-server view PA-HEALTH-RO 1.3.6.1.2.1.1.3 included
snmp-server view PA-HEALTH-RO 1.3.6.1.2.1.2.2.1.13 included
snmp-server view PA-HEALTH-RO 1.3.6.1.2.1.2.2.1.14 included
snmp-server view PA-HEALTH-RO 1.3.6.1.2.1.2.2.1.19 included
snmp-server view PA-HEALTH-RO 1.3.6.1.2.1.2.2.1.20 included
snmp-server view PA-HEALTH-RO 1.3.6.1.2.1.10.7.2.1.2 included
snmp-server view PA-HEALTH-RO 1.3.6.1.2.1.10.7.2.1.3 included
snmp-server view PA-HEALTH-RO 1.3.6.1.2.1.31.1.1.1.7 included
snmp-server view PA-HEALTH-RO 1.3.6.1.2.1.31.1.1.1.8 included
snmp-server view PA-HEALTH-RO 1.3.6.1.2.1.31.1.1.1.9 included
snmp-server view PA-HEALTH-RO 1.3.6.1.2.1.31.1.1.1.15 included
snmp-server view PA-HEALTH-RO 1.3.6.1.2.1.31.1.1.1.19 included
end
```

| Okunan değer | Kullanım |
| --- | --- |
| sysUpTime, ifCounterDiscontinuityTime | Yeniden başlatma ve sayaç serisinin kesilmesi |
| ifInErrors, ifOutErrors, ifInDiscards, ifOutDiscards | Genel hata ve atım takibi |
| dot3StatsAlignmentErrors, dot3StatsFCSErrors | Fiziksel bağlantı şüphesi |
| ifHCInUcastPkts, ifHCInMulticastPkts, ifHCInBroadcastPkts | Gelen trafik ve yaklaşık FCS oranı |
| ifHighSpeed | Son ölçümde Mbps |

Görünüm izni bir cihazın desteklemediği sayacı üretmez. FCS ve hizalama yoksa genel hata ve atımlar izlenebilir, fiziksel hata alarmı üretilemez.

## 3. Sadece yeni bir okuma hesabı gerekiyorsa

Örnek, mevcut yönetim IP'si ve çalışan bir yönetim ağı varsayar. Kullanılmayan ACL, görünüm, grup ve kullanıcı adları seç. **Önce 2. adımdaki sayaç görünümünü aynı yeni adla oluştur.** Aşağıdaki satırlar port eşlemesi, bağlantı durumu, MAC, isteğe bağlı ARP ve LLDP adını ekler. `192.0.2.10` yerine tarayıcı sunucunun gerçek kaynak IP'sini, iki yer tutucu yerine ayrı ve güçlü anahtarlar kullan. Anahtarları ekran kaydında veya ortak terminal geçmişinde bırakma.

```text
configure terminal
snmp-server view PA-HEALTH-RO 1.3.6.1.2.1.2.2.1.8 included
snmp-server view PA-HEALTH-RO 1.3.6.1.2.1.31.1.1.1.1 included
snmp-server view PA-HEALTH-RO 1.3.6.1.2.1.17.1.4.1.2 included
snmp-server view PA-HEALTH-RO 1.3.6.1.2.1.17.4.3.1.2 included
snmp-server view PA-HEALTH-RO 1.3.6.1.2.1.17.4.3.1.3 included
snmp-server view PA-HEALTH-RO 1.3.6.1.2.1.17.7.1.2.2.1.2 included
snmp-server view PA-HEALTH-RO 1.3.6.1.2.1.17.7.1.2.2.1.3 included
snmp-server view PA-HEALTH-RO 1.3.6.1.2.1.4.22.1.2 included
snmp-server view PA-HEALTH-RO 1.0.8802.1.1.2.1.4.1.1.9 included
ip access-list standard PA-HEALTH-SRC
 permit host 192.0.2.10
 exit
snmp-server group PA-HEALTH v3 priv read PA-HEALTH-RO access PA-HEALTH-SRC
snmp-server user pa-health-ro PA-HEALTH v3 auth sha <AUTH_ANAHTARI> priv aes 128 <PRIV_ANAHTARI>
end
show snmp user pa-health-ro
show snmp group
show snmp view
```

Örnekte laboratuvar profilindeki SHA ve AES128 kullanılır. Kurumun ve IOS XE sürümünün desteklediği protokolleri iki tarafta eşleştir. Bu hesapta write view tanımlama. Ayarların kalıcı olması için testten sonra yalnızca kontrol ettiğin değişiklikleri kurumun yapılandırma kaydetme sürecinden geçir. Geri dönüşte PortAtlas'ı önceki hesaba al, ardından sadece bu deneme için eklediğin kullanıcı, grup, görünüm satırları ve ACL'yi kaldır. Paylaşılan ayarları silme.

## 4. PortAtlas üzerinden doğrula

1. Mevcut switch kaydını kullan. Kayıt yoksa boş laboratuvar kurulumu için README'deki `python -m scripts.lab_ie3300` adımını incele. Bilinen makine, arayüz, kablo ve port bağlantılarını kaydet. Tek başına MAC gözlemi kablo etiketi üretmez.
2. **Keşif → Otomatik tarama → Düzenle** ekranında gerçek yönetim IP'sini, UDP 161, mevcut okuma kullanıcısını veya yeni `pa-health-ro` kullanıcısını seç. İki anahtarı ve eşleşen protokolleri gir. Port kontrolünü açmana gerek yok.
3. Örnek 10 portlu düzende `if_name`, atlanacak ön ek `Ap`, uplink 10 kullanılır. Gerçek paneli `show interfaces status` ile karşılaştır. Modül veya port sırası farklıysa eşlemeyi doğrulamadan kayıt kararı verme.
4. **Şimdi tara** ile ilk okumayı yap. **Kablo ve port sağlığı** ekranında test portunda toplam FCS değerini kontrol et. İlk okumada fark boş kalır. En az bir dakika sonra tekrar tara. Aynı portta toplam değişmediyse Δ +0 beklenir. Çizgi, o değer için karşılaştırma yapılamadığını gösterir.
5. **Ağ topolojisi** ekranında kayıtlı kabloyu ara, makineye tıklayıp pasaportu, kabloya tıklayıp ölçümleri kontrol et. Gözlem zamanı ile bağlantı kaydını karşılaştır. Eksik MAC veya LLDP adı fiziksel kopma kanıtı değildir.
6. Sonuçlar tutarlıysa ihtiyaca göre otomatik tarama aralığını ayarla. Başlangıç için 15 dakika kullanılabilir. Gerçek kabloyu bozma veya üretim portunu kapatma. Hata artışı ve arıza açma senaryosunu ayrı demo verisinde dene.

Komut biçimleri için [Cisco IE3x00 IOS XE yapılandırma rehberi](https://www.cisco.com/c/en/us/td/docs/switches/lan/cisco_ie3X00/software/17_1/b_17_1x_ie3x00_ess3300_scg.pdf#page=39), sayaç anlamları için [IF-MIB](https://www.rfc-editor.org/rfc/rfc2863.html) ve [EtherLike-MIB](https://www.rfc-editor.org/rfc/rfc3635.html) kullanıldı.
