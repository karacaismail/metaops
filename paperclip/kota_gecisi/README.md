# Kota geçişi testleri

Bu klasör kota geçişi testlerini tutar. Kaynak iş AJA-6547 kaydıdır. Plan AJA-6539 işindedir.

Kota geçişi şu demektir: Bir hesap dolunca iş başka hesapla sürer.

## Kurallar

- Testleri yalnız ayrı bir Paperclip kopyasında çalıştırın.
- Canlı Paperclip'e dokunmayın. Canlı adres `http://127.0.0.1:3100` adresidir. Testler bu adresi reddeder.
- Adresi `http://127.0.0.1:<port>` biçiminde yazın. Örneğin `http://127.0.0.1:3101` yazın.
- Adrese yol, soru işareti ya da başka ek yazmayın. Testler böyle adresi reddeder.
- Adresi `kopya_adresi.py` denetler. Kopya testleri ve `olcum.py` aynı denetimi kullanır.
- Kurulu Paperclip dosyalarını değiştirmeyin. Testler bu dosyaları yalnız okur.
- Gerçek sağlayıcı kullanmayın. Sağlayıcıyı `sahte_codex.py` taklit eder.

## Dosyalar

| Dosya | Görevi |
| --- | --- |
| `sahte_codex.py` | Codex'i taklit eder. İstenirse yorum yazar ya da commit atar. Sonra kota hatası verir. |
| `olcum.py` | Üç ölçüyü sayar. |
| `kopya_adresi.py` | Adresi denetler. Canlı Paperclip adresini reddeder. |
| `kurulu_kod.mjs` | Kurulu Paperclip kodunu okur. İzin çevirisini ve havuz kurallarını raporlar. |
| `tests/` | Hızlı testler. GitHub CI bu testleri çalıştırır. |
| `kopya_testleri/` | Ayrı kopya ve kurulu kod isteyen testler. CI bu testleri çalıştırmaz. |

## Üç ölçü

Üç sayı da 0 olmalıdır.

| Ölçü | Anlamı |
| --- | --- |
| `bekleme_kaydi` | Kota yüzünden bekleyen çalışma sayısıdır. |
| `izin_ihlali` | İzni ajan ayarından farklı olan çalışma sayısıdır. |
| `yinelenen_islem` | İki kez yapılan yorum ya da commit sayısıdır. |

`olcum.py` betiği `--api` ile çalışınca çalışmanın gerçek iznini okuyamaz. Betik o zaman `izin_ihlali` için `olculmedi` yazar. Bu durumda çıkış kodu 1 olur. İzni kopya testleri ölçer.

## Hızlı testleri çalıştırma

1. Paperclip'in Codex okuyucusunu bulun. Dosyanın adı `parse.js` adıdır.
2. Dosyanın yolunu `PAPERCLIP_CODEX_PARSE_JS` değişkenine yazın.
3. Şu komutu çalıştırın:

```bash
python3 -I -B -m unittest discover -s paperclip/kota_gecisi/tests
```

## Kurulu kod testlerini çalıştırma

1. Kurulu `@paperclipai` klasörünü bulun.
2. Klasörün yolunu `PAPERCLIP_PAKET_KOKU` değişkenine yazın.
3. Şu komutu çalıştırın:

```bash
python3 -I -B -m unittest discover -s paperclip/kota_gecisi/kopya_testleri -p test_kurulu_kod.py
```

## Kopya testlerini çalıştırma

1. Ayrı bir Paperclip kopyası açın. Örneğin `paperclipai test-drive -d <klasör>` komutunu kullanın.
2. Kopyanın adresini `KOTA_GECISI_API` değişkenine yazın. Örneğin `http://127.0.0.1:3101` yazın.
3. Boş bir çalışma klasörü açın. Yolunu `KOTA_GECISI_KLASOR` değişkenine yazın.
4. Şu komutu çalıştırın:

```bash
python3 -I -B -m unittest discover -s paperclip/kota_gecisi/kopya_testleri -p test_kopya.py
```

5. Testler bitince kopyayı kapatın.

## Bilerek kırmızı kalan testler

Bazı testler Paperclip'te henüz olmayan değişiklikleri anlatır. Bu testler değişiklik gelene kadar kırmızı kalır.

| Test | Beklenen değişiklik |
| --- | --- |
| `test_kota_hatasinda_gorevin_hesap_bagi_kaldirilir` | Kota hatası görevin hesap bağını kaldırır. |
| `test_ayni_yorum_bir_kez_yazilir` | Paperclip aynı tekrar anahtarını ikinci kez işlemez. |
| `test_google_hesabi_agy_yoluyla_havuza_girer` | Havuz, Google hesabını `agy` yoluna bağlar. |
| `test_dar_izinli_ajan_baska_saglayicida_genislemez` | Dar izin başka sağlayıcıda genişlemez. |
| `test_kota_dolunca_bekleme_kaydi_olusmaz` | Hesap havuzu açılınca bekleme kaydı oluşmaz. |
| `test_havuz_sonraki_calismada_claude_hesabini_secer` | Kopyaya hesap havuzu eklentisi kurulur. |

Kırmızı testi silmeyin ve atlatmayın. Değişiklik gelince test kendiliğinden yeşile döner.
