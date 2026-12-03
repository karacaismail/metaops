# Nöbet betikleri

Bu klasör havuz nöbetinin betiklerini tutar. Nöbeti Team SAFe RTE çalıştırır. Nöbet orkestratör oturumuna bağlı değildir.

Tasarım AJA-4267 işindedir. Yetki kararı AJA-4268 işindedir.

## Dosyalar

- `nobet.py` nöbetin giriş betiğidir.
- `baglanti_karti_reddet.py` gereksiz "Connect Anthropic" kartını reddeder.
- `kota_beklemesi_ac.py` Paperclip'in beklettiği ajanları açar.
- `paperclip_baglanti.py` ortak bağlantı kodunu tutar.
- `tests/` klasöründe testler ve sahte Paperclip vardır.

## Çalıştırma

RTE nöbeti ön planda çalıştırır:

```bash
python3 -I nobet/nobet.py
```

Betik on dakikada en çok bir kez iş yapar. Daha erken çağrı yalnız havuz durumunu yazar. `--zorla` bu beklemeyi atlar.

Betik zamanlanmış iş kurmaz. Betik arka planda süreç bırakmaz.

"DİKKAT" ile başlayan satır bir iş bildirir. Bu satırı nöbet işine yazın.

## Süre sınırları

Nöbet varsayılan olarak en çok 450 saniye ayırır. Her adımın ayrı sınırı vardır.

| Adım | Üst sınır |
| --- | --- |
| Hesap sınırı | 10 saniye |
| Kart | 90 saniye |
| Ajan açma | 210 saniye |
| Ölü çalışma | 120 saniye |
| Hesap havuzu | 30 saniye |

Nöbet, hesap havuzu için kalan sürenin dörtte birini ayırır.
Ayrılan süre en çok 30 saniyedir.
Yük sınırına ulaşınca nöbet ajan açma adımını hemen atlar.
Nöbet atlama nedenini yazar.


Toplam süre azalırsa nöbet adımlara daha az süre verir.
Süre dolarsa nöbet adımı kapatır ve bir uyarı yazar.
Nöbet sonraki adımlara geçer ve havuz durumunu yazar.
Havuz durumunu okuyamazsa durumun bilinmediğini yazar.
Nöbet sonunda “Nöbet bitti.” yazar.

## Ortam değişkenleri

Bütün yollar ortam değişkeniyle verilir. Depoda şifre ve anahtar yoktur.

| Değişken | Anlamı | Varsayılan |
| --- | --- | --- |
| `PAPERCLIP_DB_URL` | Veritabanı bağlantı adresi. Nöbet için gerekmez. Bu adresi ajan ortamına koymayın. | yok |
| `PAPERCLIP_PG_MODULE` | Node `pg` modülünün yolu. Yalnız veritabanı adresi varsa gerekir. | yok |
| `OLU_CALISMA_MIN_SANIYE` | Ölü çalışma adımı yalnız bu kadar saniyeden eski kayıtlara bakar. | `180` |
| `OLU_CALISMA_SURE` | Ölü çalışma adımının süre sınırı (saniye). | `120` |
| `PAPERCLIP_API` | Paperclip API adresi. | `http://127.0.0.1:3100/api` |
| `PAPERCLIP_COMPANY_ID` | Bu şirketin kimliği. Nöbet yalnız bu şirketin kayıtlarına bakar. | yok |
| `NOBET_TOPLAM_SURE` | Toplam süre sınırı. 10 ile 450 arasında saniye girin. | `450` |
| `NOBET_DURUM_DIR` | Durum, kilit ve günlük dosyalarının klasörü. | `~/.config/claude-denetim/nobet` |
| `CLAUDE_HAVUZ_DIR` | Havuz klasörü. İşaret dosyaları bunun `durum/` klasöründedir. | `~/.config/claude-denetim/paperclip/claude-havuz` |
| `NOBET_SINIR` | 01 hesabı için raporda gösterilen sınır. | `0.58` |
| `NOBET_HESAPLAR` | Raporlanan hesaplar. | `01 02 03 04 05 06` |
| `NOBET_YUK_SINIR` | Bu yükte hiçbir istek gönderilmez. | `36` |
| `KOTA_AC_DENEME`, `KOTA_AC_SURE` | Elle çalıştırma deneme sayısı ve bekleme saniyesi. | nöbette 1 ve 330 |

## Sınır adımı

Nöbet 01 hesabını ölçmez. Hesabı açmaz ve kapatmaz. Bu işleri havuz yapar.

Nöbet yalnız havuzun iki dosyasını okur:

- `01.dolu` dosyasında kapanış bitiş saati vardır.
- `01.olcum` dosyasında son ölçüm vardır.

`01.olcum` dosyasının beklenen biçimi şudur:

```json
{"oran": 0.42, "yenilenme": 1764550200, "durum": "allowed"}
```

Oran sınırdaysa ve hesap açıksa nöbet "DİKKAT" yazar.

## Ölü çalışma adımı

Ölü çalışma kaydı şudur: Paperclip kaydı "running" der. Ama kaydın süreci artık yoktur.

Bu adım veritabanı adresi istemez. Adım Paperclip API ile yalnız okur. Adım hiçbir kaydı iptal etmez ve değiştirmez.

1. Nöbet canlı çalışma listesini okur. Adres `/companies/<şirket>/live-runs` adresidir.
2. Canlı liste dolarsa nöbet her ajanın çalışma listesini de okur.
3. Nöbet yalnız "running" durumundaki kayıtlara bakar.
4. Nöbet yalnız `OLU_CALISMA_MIN_SANIYE` kadar eski kayıtlara bakar.
5. Nöbet her kaydın süreç numarasını okur. Adres `/heartbeat-runs/<çalışma>` adresidir.
6. Nöbet sürecin bu makinede çalışıp çalışmadığına bakar.
7. Süreç yoksa nöbet "DİKKAT" yazar. Satırda ajanın adı ve çalışmanın kimliği yazar.
8. Ölü kayıt yoksa nöbet "Ölü çalışma kaydı yok." yazar.

Adımın süre sınırı vardır. Adım hata verirse nöbetin diğer adımları yine çalışır.

### Nöbet neden iptal etmez?

Paperclip'in iptal çağrısı sürecin öldüğünü iptal anında doğrulamaz. Okuma ile iptal arasında kayıt değişebilir. O zaman iptal canlı bir çalışmayı durdurabilir. Bu yüzden nöbet yalnız uyarır.

### Nöbet başka ne zaman "DİKKAT" yazar?

- Bir ajanın listesi 1.000 kayıtla dolarsa nöbet "DİKKAT" yazar. Bu liste eksik olabilir. Nöbet diğer ajanları da denetler.
- Eski bir "running" kaydında süreç numarası yoksa nöbet "DİKKAT" yazar. Nöbet bu kaydı denetleyemez.
- Paperclip başka bir makinedeyse nöbet "DİKKAT" yazar. Süreç numarası yalnız aynı makinede anlam taşır.
- Nöbet listenin tamamını okuyamazsa "DİKKAT" yazar.

### Ölü kaydı kim, nasıl kapatır?

1. RTE "DİKKAT" satırını nöbet işine yazar. Satırdaki ajan adını ve çalışma kimliğini de yazar.
2. Kaydı yönetim operatörü kapatır. Nöbeti çalıştıran ajan kaydı kapatmaz.
3. Yönetim operatörü önce sürecin gerçekten öldüğüne bakar. Örneğin `ps -p <süreç numarası>` komutu boş dönmelidir.
4. Yönetim operatörü sonra Paperclip'te o çalışmanın sayfasını açar ve çalışmayı iptal eder.
5. Paperclip sunucusu yeniden açılırsa `paperclip/run.sh` ölü kayıtları kendisi kapatır. Bu kuralın adı L-1'dir. Ayrıntı `../paperclip/README.md` dosyasındadır.

## Yetki ve güvenlik

Betikler Paperclip'e kimlik göndermez. Yerel Paperclip bu çağrıları yönetim kurulu sayar. Bu durum SecOps kararıyla kabul edildi.

Nöbetin beş adımı da veritabanı adresi olmadan çalışır. Veritabanı adresi verilirse veritabanı yalnız okunur:

1. Betik yalnız tek bir `SELECT` sorgusu çalıştırır.
2. Değerler parametreyle verilir. Örneğin `$1` kullanılır.
3. Sorgu salt okunur bir işlem içinde çalışır. İşlem sonunda geri alınır.

Yazma işleri yalnız Paperclip API ile yapılır.

Kart adımı (`cards_step`), şirketin işlerini Paperclip API üzerinden sayfa sayfa okur.
Betik her işin kartlarını ve her uygun kartın kaynak çalışmasını API ile okur.
Bu adım `PAPERCLIP_DB_URL` ve `PAPERCLIP_PG_MODULE` istemez.

Kota beklemesi adımı (`release_step`), her ajanın çalışmalarını Paperclip API üzerinden okur.
Bu adım veritabanı ayarı istemez.
Paperclip her ajan için en çok 1.000 çalışma gösterir.
Liste doluysa nöbet, listenin son 24 saati kapsayıp kapsamadığına bakar.
Bu süre, bir günlük çalışma yoğunluğunda yakın kayıtların listede kalmasını ölçer.
Liste 24 saati kapsamıyorsa bazı yakın beklemeler dışarıda kalabilir.
Nöbet bu durumda “DİKKAT” yazar.
Bekleyen iş listede görünüyorsa nöbet liste doluyken de işleme devam eder.
Nöbet, var olan bir elle çalıştırmayı önce kullanır.

Kart betiği bir kartı reddetmeden önce şunlara bakar:

1. Kartın `sourceRunId` alanındaki çalışma bulunmalıdır.
2. O çalışmanın hata kodu `claude_auth_required` olmalıdır. Hata metni sınır hatası olmalıdır.
3. Kartın `payload.serviceSlug` değeri `anthropic` olmalıdır.
4. Kart ve kaynak çalışma aynı işe ve bu şirkete ait olmalıdır.
5. API, çalışmanın hata kodunu göstermelidir.

Koşullardan biri tutmazsa betik kartı reddetmez. Betik "INCELE" yazar. Betik reddettiği her kartın kimliğini günlüğe yazar.

## Testler

```bash
python3 -I -m unittest discover -s nobet/tests
```

Testler gerçek Paperclip, gerçek veritabanı ve gerçek hesap kullanmaz. Sahte Paperclip test içinde açılan küçük bir HTTP sunucusudur.
