# CI için Paperclip ayrıştırıcıları

Bu klasör iki Paperclip paketinin kilit dosyasını tutar. Kaynak iş AJA-6605 kaydıdır.

GitHub CI bu paketleri testlerde kullanır. Testler paketlerin içindeki `parse.js` dosyasını okur.

## Kurallar

- Paketleri yalnız `npm ci --ignore-scripts` komutuyla kurun.
- `npm install` komutuyla kurmayın. O komut kilit dosyasını değiştirebilir.
- Kilit dosyası her paketin sürümünü ve özetini taşır. Özet, paketin içeriğinden üretilen bir denetim sayısıdır.
- Paket içeriği değişirse `npm ci` kurulumu durdurur.

## Sürümü yükseltme

1. `package.json` dosyasında iki paketin sürümünü değiştirin.
2. Bu klasörde şu komutu çalıştırın:

```bash
npm install --package-lock-only --ignore-scripts --no-audit --no-fund
```

3. `package.json` ve `package-lock.json` dosyalarını aynı commit'e koyun.
4. PR `.github` ya da bu klasörü değiştirirse SecOps inceler.

## `fsevents` paketi neden yazılı?

Paperclip paketlerinin içinde gömülü bir alt paket vardır. Bu alt paket `fsevents` paketini ister. npm bu isteği kilit dosyasına kendiliğinden yazmaz. O zaman `npm ci` "Missing: fsevents" hatası verir.

Bu yüzden `package.json` dosyası `fsevents` paketini isteğe bağlı paket olarak sabitler. Paket yalnız macOS'ta kurulur. GitHub CI Linux'ta çalışır ve paketi kurmaz.
