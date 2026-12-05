# Devir aracı

Bu araç bir işi başka bir ajana verir. Araç önce devir kurallarını denetler. Kurallar [AJA-6250](/AJA/issues/AJA-6250) kaydındadır.

- **K-3, geri dönüş freni:** Aynı iş son 24 saatte aynı iki ajan arasında ikinci kez dönecekse araç devri reddeder.
- **K-4, devir tavanı:** İş son 24 saatte 5 ya da daha çok kez el değiştirdiyse araç devri reddeder.

- **D-1, devir notu:** Araç, işi bırakan ajanın yorumlarında `### Devir notu` başlığını arar. Başlık yorumun ilk satırında olmalıdır. Araç yorumları yalnız okur.

Kural çiğnenmiyorsa araç tek bir `PATCH` isteği gönderir. İstekte yeni sahip ve devir yorumu birlikte gider. Yorumun son satırı `devir-araci: v1` olur.

## İşi devretmek

Ajan işi şu komutla devreder:

```bash
python3 -I /Users/w6x/Documents/metaops/devir/devir.py AJA-1234 --kime <ajan-id> --yorum dosya.md
```

1. İşe `### Devir notu` başlığıyla başlayan bir yorum ekleyin.
   Notta biten ve kalan adımları yazın. Dalı, commit kodunu ve test sonucunu ekleyin. Sıradaki tek adımı yazın.
2. Devir yorumunu bir Markdown dosyasına yazın.
3. Komutu çalışmanın son adımı yapın. Devir ajanın çalışmasını hemen keser. Bu, K-1 kuralının gereğidir.
4. Komutun çıkış kodunu okuyun.

Çıkış kodları şunlardır:

- Kod `0` ise devir yapıldı.
- Kod `1` ise kural devri reddetti. Araç kuralın adını, nedenini ve sonraki adımı yazar. İş sizde kalır.
- Kod `2` ise bir hata oldu. Örneğin yorum dosyası yoktur ya da Paperclip yanıt vermedi. Devir yapılmadı.

Örnek ret mesajı:

```text
K-3: bu iş son 24 saatte Team B Dev ile Team B QA arasında zaten döndü.
Neden: iki ajan arasında 2 devir var. Bu devir 2. dönüş olurdu.
Sonraki adım: işi devretmeyin. Scrum Master'ı yorumda anın. Scrum Master işe tek bir sahip seçer.
```

## Devirleri ölçmek

RTE nöbet çalışmasında şu komutu çalıştırır:

```bash
python3 -I /Users/w6x/Documents/metaops/devir/devir.py olc
```

- Komut son 24 saatteki ajan devirlerini sayar.
- Devirle aynı çalışmada `devir-araci: v1` işaretli yorum yoksa devir "araçsız" sayılır.
- Komut araçsız devirleri iş numarası ve ajan adıyla yazar.
- `--json` seçeneği özeti JSON olarak verir.
- Kullanıcı ve sistem devirleri ayrı sayılır. Bu devirler araçsız sayılmaz.

Komut yalnız okuma isteği gönderir. Zamanlanmış iş kurulmaz.

## Ortam değişkenleri

Paperclip ajanlarında bu değişkenler zaten tanımlıdır.

- `PAPERCLIP_API_URL` Paperclip adresini verir.
- `PAPERCLIP_API_KEY` ajanın kendi anahtarını verir.
- `PAPERCLIP_COMPANY_ID` şirket kimliğini verir. Bu değeri yalnız `olc` komutu kullanır.
- `PAPERCLIP_RUN_ID` çalışma kimliğini verir. Araç bu değeri devir isteğine ekler.

## Eşikler

Eşikler yalnız `esikler.json` dosyasındadır. Kodda sabit eşik yoktur.

- `pencere_saat` sayımın kaç saati kapsadığını verir. Başlangıç değeri 24'tür.
- `devir_tavani` K-4 kuralının tavanını verir. Başlangıç değeri 5'tir.
- `geri_donus_siniri` K-3 kuralının sınırını verir. Başlangıç değeri 2'dir.
- İki ajan arasında 2 devir varsa araç yeni dönüşü reddeder.

Eşiği RTE değiştirir. RTE her değişikliği Business Owner onayıyla yapar.

## Bilinen sınırlar

- Ajan anahtarı doğrudan `PATCH` isteğine izin verir. Araç bu yolu kapatamaz. `olc` komutu bu devirleri bulur.
- Denetim ile devir arasında kısa bir boşluk vardır. Bu arada başka bir ajan da devir yapabilir. `olc` komutu bu durumu da yakalar.
- `olc` komutu en çok 1000 iş okur. Liste bu sınıra ulaşırsa komut uyarı yazar.

## Testler

```bash
python3 -I -B -m unittest discover -s devir/tests
```

Testler sahte bir Paperclip sunucusu kullanır. Testler gerçek sunucuya istek göndermez.
