# Paperclip bekçisi

Bu klasör Paperclip sunucusunu ayakta tutar.

## Sorun neydi?

Paperclip bazı durumlarda kendini bilerek kapatır. Örneğin bilgisayar uykudan uyanınca sunucu veritabanı kilidini yenileyemez ve kapanır. Sunucuyu yeniden açan bir şey yoktu. Sunucu kapalı kalıyordu.

İkinci bir sorun daha vardı. Sunucu, kendisini başlatan oturumun ortam değişkenlerini alıyordu. Sunucu bu değişkenleri bütün ajanlara aktarıyordu. Örneğin ajanların düşünme düzeyi, sunucuyu açan oturumdan geliyordu.

## Çözüm

- `run.sh` sunucuyu ön planda çalıştırır. Betik ayarları tek bir dosyadan okur.
- Bekçi, betik bitince betiği yeniden başlatır. macOS'ta bekçi `launchd` aracıdır. Linux'ta bekçi `systemd` ya da Docker'dır.
- Bekçi belli bir saatte çalışmaz. Bekçi zamanlanmış iş değildir.
- Betik, başka bir Claude oturumuna ait değişkenleri siler.
- Kapıda çalışan başka bir sunucu varsa betik bekler. İki sunucu aynı anda açılmaz.
- Sunucu açılınca betik ölü çalışma kayıtlarını kapatır. Bu kuralın adı L-1'dir.

## Ölü çalışma kaydı nedir?

Paperclip her ajan çalışması için bir kayıt tutar. Sunucu çökerse bazı kayıtlar "çalışıyor" görünür. Oysa o kaydın süreci artık yoktur. Paperclip bu ajana yeni çalışma başlatmaz.

Sunucu yanıt verince `run.sh` şu işi yapar:

1. Betik `olu_calisma_kapat.cjs --apply` komutunu çalıştırır.
2. Süreci olmayan kayıt kapanır. İş kuyruğa döner.
3. Süreci olan kayıt açık kalır.

`olu_calisma_kapat.cjs` iki ortam değişkeni ister: `PAPERCLIP_PG_MODULE` ve `PAPERCLIP_DB_URL`. İkisini yerel ayar dosyasına yazın. Değişken yoksa betik açık bir hatayla çıkar. Sunucu yine açılır.

Karar yalnız sürecin var olup olmadığına göre verilir. Bu kuralda süre sınırı yoktur. Kural bütün ajanları kapsar.

Kapatma başarısız olursa sunucu yine çalışır. Betik hatayı bekçi kaydına yazar. Örneğin "recovery failed" satırı yazılır.

## Dosyalar

- `run.sh` dosyası sunucuyu başlatan betiktir.
- `paperclip.env.example` dosyası bir ayar dosyası örneğidir.
- `macos-launchd.plist.ornek` dosyası macOS bekçi tanımının örneğidir.
- `linux-systemd.service.ornek` dosyası Linux bekçi tanımının örneğidir.
- `tests/test_run.py` dosyası betiğin testlerini içerir.

## macOS kurulumu

`launchd`, `~/Documents` altındaki betiği okuyamaz. Bu yüzden canlı kopya `~/.local/share/metapaperclip` klasöründe durur.

1. `run.sh` dosyasını `~/.local/share/metapaperclip` klasörüne kopyalayın. `orkestrator/olu_calisma_kapat.cjs` dosyasını da aynı klasöre kopyalayın.
2. `paperclip.env.example` dosyasını aynı klasöre `paperclip.local.env` adıyla kopyalayın ve düzenleyin.
3. `macos-launchd.plist.ornek` dosyasını `~/Library/LaunchAgents/com.metaops.paperclip.plist` adıyla kopyalayın. `HOME_DIR` yazan yerlere ev klasörünüzü yazın.
4. Servisi yükleyin:

```bash
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.metaops.paperclip.plist
```

## Günlük kullanım

Sunucuyu yeniden başlatmak için:

```bash
launchctl kickstart -k gui/$(id -u)/com.metaops.paperclip
```

Sunucunun durumunu görmek için:

```bash
curl http://127.0.0.1:3100/api/health
```

Bekçiyi kaldırmak için:

```bash
launchctl bootout gui/$(id -u)/com.metaops.paperclip
```

## Testler

```bash
python3 -I -m unittest discover -s paperclip/tests
```

Testler sahte bir sunucu kullanır. Testler gerçek Paperclip'e dokunmaz.

## Engel raporu

Betik, en çok açık işi bekleten 10 engeli gösterir. Her satırda iş numarası ve bekleyen iş sayısı yer alır.

```sh
python3 -I paperclip/blocker_graph.py
```

Betik, adresi `PAPERCLIP_API_URL` ve şirket kimliğini `PAPERCLIP_COMPANY_ID` değişkeninden alır.
Bu değerleri `--url` ve `--company` seçenekleriyle de verebilirsiniz.
API anahtarı gerekiyorsa betik `PAPERCLIP_API_KEY` değişkenini kullanır.
Hesap, şirketin iş listesinin tamamını okuyabilmelidir.

Betik yalnız okuma isteği gönderir. Bir engel aynı işe birkaç yoldan ulaşırsa betik o işi bir kez sayar.
Betik, `done` ve `cancelled` durumundaki işleri bağlantıdan çıkarır.
Bir döngüde betik engelin kendisini saymaz. Sayılar eşitse iş numarasına göre sıralar.

```sh
python3 -I -B -m unittest discover -s paperclip/tests -p test_blocker_graph.py
```

## İş sırası ölçümü

`is_sirasi_olc.py` aracı iş sırası kuralının altı sayısını ölçer. Kaynak AJA-6848 işindeki "karar" belgesidir. Belgenin 6. bölümü bu sayıları sayar. Araç AJA-6898 işinde yazıldı.

```sh
python3 -I paperclip/is_sirasi_olc.py
```

- Araç Paperclip adresini `PAPERCLIP_API_URL` değişkeninden alır.
- Araç şirket kimliğini `PAPERCLIP_COMPANY_ID` değişkeninden alır. Anahtarı `PAPERCLIP_API_KEY` değişkeninden alır.
- Araç görev panosunu frappesetup kopyasının `origin/main` dalından okur. Kopyanın yolunu `FRAPPESETUP_DEPO` değişkeni ya da `--frappesetup` seçeneği verir. Araç `git fetch` yapmaz.
- Açık PR sayılarını `gh pr list` komutu verir.
- Araç her sayının altına sayım kuralını yazar.
- Bir PR işi kod işinden düşük öncelikteyse araç "DİKKAT" yazar.

Araç varsayılan olarak yalnız okur. `--duzelt` bayrağı açık PR işlerinin önceliğini "high" yapar.

- Bayrak "critical" ve "high" işlere dokunmaz. Bayrak önceliği hiç düşürmez.
- Bayrak bir çalışmada en çok 20 işe yazar. Önce küçük numaralı iş yazılır.

```sh
python3 -I -B -m unittest discover -s paperclip/tests -p test_is_sirasi_olc.py
```

## Bekleme kuralı betiği

`bekleme_kurali_ekle.py` betiği "Bekleme kuralı" bölümünü ajan dosyalarına ekler. Kaynak işler AJA-3467 ve AJA-3479 kayıtlarıdır.

- Kuralın metni `kurallar/bekleme-kurali.md` dosyasındadır. Betik metni yalnız bu dosyadan alır.
- Betik hedefleri Paperclip ajan listesinden alır. Betik yol ya da joker kalıbı kabul etmez.
- Betik varsayılan olarak deneme kipinde çalışır. Deneme kipi hiçbir dosyayı değiştirmez.
- Yazmak için `--yaz` bayrağını verin. Betik önce her dosyanın yedeğini alır.
- Betik eski 3. maddeyi yalnız tam metin eşleşirse değiştirir. Eşleşme yoksa betik dosyayı atlar ve rapora `eslesme-yok` yazar.
- Eski 3. maddenin iki tam biçimi vardır. İkinci biçim şu cümleyle biter: "Örneğin açık kalan bir test sunucusunu kapatın."
- "İş devri kuralı" bölümünde "arka planda" geçen satır olmayabilir. O zaman betik 3. maddeye dokunmaz. Betik yalnız yeni bölümü ekler.

Deneme kipini şöyle çalıştırın:

```bash
python3 -I paperclip/bekleme_kurali_ekle.py --fark
```

Testleri şöyle çalıştırın:

```bash
python3 -I -B -m unittest discover -s paperclip/tests -p test_bekleme_kurali_ekle.py
```

## Kesin kurallar betiği

`kesin_kurallar_ekle.py` betiği iki kural bölümünü ajan dosyalarına ekler. Kaynak işler AJA-6860, AJA-6845 ve AJA-6888 kayıtlarıdır.

- İş sırası kuralının metni `kurallar/is-sirasi-kurali.md` dosyasındadır.
- Talep yolu kuralının metni `kurallar/talep-yolu-kurali.md` dosyasındadır.
- Betik metni yalnız bu iki dosyadan alır.
- Betik hedefleri Paperclip ajan listesinden alır. Betik yol ya da joker kalıbı kabul etmez.
- Betik yeni bölümleri dosyanın sonuna ekler.
- Bölüm dosyada zaten varsa betik o bölümü ikinci kez eklemez. Bu dosya rapora `zaten-var` olarak yazılır.
- Betik varsayılan olarak deneme kipinde çalışır. Deneme kipi hiçbir dosyayı değiştirmez.
- Yazmak için `--yaz` bayrağını verin. Betik önce her dosyanın yedeğini alır.
- Yol denetimi, yedek ve güvenli yazma `bekleme_kurali_ekle.py` betiğinden aynen gelir.

Deneme kipini şöyle çalıştırın:

```bash
python3 -I paperclip/kesin_kurallar_ekle.py --fark
```

Testleri şöyle çalıştırın:

```bash
python3 -I -B -m unittest discover -s paperclip/tests -p test_kesin_kurallar_ekle.py
```

## Ajan maliyet raporu

`python3 -I paperclip/maliyet/maliyet_raporu.py` son 7 günü raporlar.
Farklı bir aralık için `--days 14` gibi bir değer verin.
Rapor her ajan için ham ve düzeltilmiş dolar toplamını gösterir.
Bu tutarlar liste fiyatına dayanan tahminlerdir.

PostgreSQL istemci kitaplığı `libpq` sistemde bulunmalıdır.
Gerekirse `PAPERCLIP_LIBPQ` değişkenine kitaplığın tam yolunu verin.
Kitaplık, sunucu ayarlarını `PGHOST`, `PGPORT`, `PGDATABASE` ve `PGUSER` değişkenlerinden okur.
Parola gerekiyorsa mevcut `.pgpass` dosyasını kullanın.
Araç veritabanını salt okuma kipinde açar.

Birim testi için `python3 -I -B -m unittest discover -s paperclip/tests -p test_maliyet_raporu.py` komutunu çalıştırın.
