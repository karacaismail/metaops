# Devir kapısı

Bu klasör Paperclip için küçük bir yamayı tutar. Kaynak iş AJA-7139 kaydıdır. Üst iş AJA-7138 kaydıdır.

Devir, bir işin başka bir ajana verilmesidir. Ajanlar işi devir aracıyla verir. Devir aracı `metaops/devir/devir.py` betiğidir.

Yamadan sonra bir ajan işi araç olmadan başka ajana veremez. Sunucu bu isteği 422 ile reddeder. Hata kodu `handoff_tool_required` olur. Hata metni devir aracının komutunu gösterir.

## Denetim kuralı

Yama `PATCH /api/issues/:id` yoluna bir denetim ekler. Denetim yalnız şu üç koşul birlikte varsa çalışır:

1. İsteği bir ajan gönderir.
2. İstek işin sahibini değiştirir.
3. Yeni sahip, isteği gönderen ajandan başka bir ajandır.

Bu durumda istekteki `comment` alanının son satırı `devir-araci: v1` olmalıdır. Devir aracı bu satırı kendisi yazar.

Şu istekler denetime girmez:

- Ajan işi kendine alır.
- Ajan işi bırakır. Yeni sahip boştur.
- Ajan işi bir kullanıcıya geri verir.
- İsteği kullanıcı ya da sistem gönderir.
- Yeni iş açılır. Alt iş açmak devir değildir.

Bir ajan işareti elle yazarsa denetim geçer. Bu sınır bilerek kabul edildi. Gerekçe AJA-7138 işindedir.

## Onay kapısı

- Yamayı canlı Paperclip'e yalnız orkestratör uygular. Bunun için onay gerekir.
- Paperclip sunucusunu da yalnız orkestratör yeniden başlatır.
- Takım bu iki adımı yapmaz.
- Betik sunucuyu yeniden başlatmaz. Çalışan sunucu, yeniden başlayana kadar eski kodla çalışır.

## Betiğin kullanımı

Betik kurulu `@paperclipai` klasörüyle çalışır. Örneğin `paperclipai` npx ile kuruluysa klasör `~/.npm/_npx/<kod>/node_modules/@paperclipai` olur.

Önce yamanın durumunu okuyun:

```bash
python3 -I paperclip/devir_kapisi/devir_kapisi.py durum --paket <node_modules/@paperclipai>
```

Yamayı uygulamak için şu komutu çalıştırın:

```bash
python3 -I paperclip/devir_kapisi/devir_kapisi.py uygula --paket <node_modules/@paperclipai>
```

Yamayı geri almak için şu komutu çalıştırın:

```bash
python3 -I paperclip/devir_kapisi/devir_kapisi.py geri-al --paket <node_modules/@paperclipai>
```

Her iki komuttan sonra sunucu yeniden başlamalıdır. Yeniden başlatma onay ister.

Betik şu kurallara uyar:

- Betik yamayı iki kez uygulamaz. Yama varsa "zaten uygulanmış" yazar ve dosyaya dokunmaz.
- Betik Paperclip sürümünü denetler. Beklenen sürüm `2026.1117.0` sürümüdür. Sürüm farklıysa betik durur ve dosyaya dokunmaz.
- Betik yamanın yerini tek bir satırla bulur. Satır bulunmazsa ya da birden çok kez geçerse betik durur.
- Geri alma dosyayı bayt bayt eski hâline getirir.
- Yama bloğu elle değiştiyse betik geri alma yapmaz ve durur.

Çıkış kodu 0 ise iş yapıldı ya da yapılacak iş yoktu. Çıkış kodu 1 ise betik durdu ve hiçbir dosya değişmedi.

Paperclip sürümü değişirse yamayı yeni sürüme göre yeniden yazın. Sonra testleri yeniden koşun.

## Dosyalar

| Dosya | Görevi |
| --- | --- |
| `devir_kapisi.py` | Yamayı uygular, geri alır ve durumunu okur. |
| `tests/` | Hızlı testler. GitHub CI bu testleri çalıştırır. |
| `kopya_testleri/` | Ayrı bir Paperclip kopyası isteyen testler. CI bu testleri çalıştırmaz. |

## Hızlı testleri çalıştırma

Hızlı testler `node` ister. Şu komutu çalıştırın:

```bash
python3 -I -B -m unittest discover -s paperclip/devir_kapisi/tests
```

## Kopya testlerini çalıştırma

Kopya testleri canlı Paperclip'e dokunmaz. Testler canlı adresi (`http://127.0.0.1:3100`) reddeder.

1. Kurulu `node_modules` klasörünü iş klasörünüze kopyalayın. macOS'ta `cp -cR` hızlı kopyalar.
2. Yamayı yalnız bu kopyaya uygulayın. Komut `devir_kapisi.py uygula --paket <kopya>/node_modules/@paperclipai` olur.
3. Kopyadan ayrı bir Paperclip açın. Örneğin `<kopya>/node_modules/.bin/paperclipai test-drive -d <veri-klasörü> --no-browser` komutunu kullanın.
4. Bu komutu `env -i` ile ve ayrı bir `HOME` klasörüyle çalıştırın. Böylece canlı ayarlar kopyaya geçmez.
5. Kopyanın adresini `DEVIR_KAPISI_API` değişkenine yazın. Örneğin `http://127.0.0.1:3101` yazın.
6. Boş bir çalışma klasörü açın. Yolunu `DEVIR_KAPISI_KLASOR` değişkenine yazın.
7. Şu komutu çalıştırın:

```bash
python3 -I -B -m unittest discover -s paperclip/devir_kapisi/kopya_testleri -p test_kopya.py
```

8. Testler bitince kopyayı kapatın.

Yamasız kopyada iki ret testi kırmızı kalır. Yamalı kopyada bütün testler yeşildir.

Ajanlar sahte Codex ile çalışır. Sahte Codex `paperclip/kota_gecisi/sahte_codex.py` dosyasıdır. Gerçek sağlayıcı çağrılmaz.
